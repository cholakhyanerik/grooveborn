"""Runs a separation in a process of its own (`grooveborn --separate-stems`).

It takes minutes and all the processor it can get. In a process with a low priority the sound and the window come first,
the interpreter lock stays free for the audio callback, Cancel ends it at once, and its memory is given back.

The app writes a request as one line of JSON to the process and keeps the pipe open: when the app is gone, the pipe
closes and the process ends, too. It answers with lines of JSON: `progress`, then `files` or `error`.
"""

import contextlib
import errno
import json
import os
import shutil
import subprocess
import sys
import threading
from collections.abc import Callable
from dataclasses import asdict, dataclass
from pathlib import Path

import numpy as np
lazy import soundfile as sf

from grooveborn.audio.samples import MAX_DECODE_RATIO, SampleStore, decode_cost
from grooveborn.audio.stems.weights import ModelError, Weights, model_path
from grooveborn.core.project_io import DISK_RESERVE

FLAG = "--separate-stems"
RATE = 44_100  # of the network, and of the files it leaves
FRAME = 8  # bytes of a stereo frame in a WAV file, the bigger one of the two formats
WAV_LIMIT = 0xF000_0000  # bytes: the sizes in a plain WAV file have 32 bits
SWITCH = 0.0005  # seconds: with Python's usual 0.005, three of eight threads wait for the interpreter lock
# One thread per matrix product: `layers.Workers` shares the work out itself
ONE_THREAD = {name: "1" for name in ("OPENBLAS_NUM_THREADS", "OMP_NUM_THREADS", "MKL_NUM_THREADS", "VECLIB_MAXIMUM_THREADS")}


@dataclass(frozen=True, slots=True)
class Request:
    source: str  # an audio file
    folder: str  # where the parts go; it belongs to this job alone
    mode: str  # a key of `song.PARTS`
    start: float = 0.0  # seconds: only this piece of the file is separated…
    end: float | None = None  # …up to here (None: its end)
    model: str = ""  # another model file (tests)


class SeparationError(Exception):
    """`reason`: unreadable, silent, model, memory, disk, or failed; `detail` is for the error log."""

    def __init__(self, reason: str, detail: str = "") -> None:
        super().__init__(f"{reason}: {detail}")
        self.reason, self.detail = reason, detail


class Cancelled(Exception):
    pass


# ---- in the process of its own ---------------------------------------------------------------------------------------
def thread_count() -> int:
    """A quarter of the processor stays free. More threads than cores with a vector unit gain nothing anyway."""
    count = os.process_cpu_count() or 1
    return max(1, count - count // 4)


def write_part(folder: Path, name: str, audio: np.ndarray) -> str:
    """Write a part, and return the file's name. FLAC cuts what is louder than full scale, and `SampleStore` refuses
    files that are far bigger in memory than on disk (hours of silence): such parts become WAV files."""
    if _peak(audio) <= 1.0:
        path = folder / f"{name}.flac"
        sf.write(path, audio, RATE, subtype="PCM_24")
        if decode_cost(len(audio), 2, RATE, 192_000) <= MAX_DECODE_RATIO * path.stat().st_size:
            return path.name
        path.unlink()
    path = folder / f"{name}.wav"
    sf.write(path, audio, RATE, subtype="FLOAT", format="RF64" if audio.nbytes > WAV_LIMIT else "WAV")
    return path.name


def _peak(audio: np.ndarray) -> float:
    return max(float(audio.max(initial=0.0)), -float(audio.min(initial=0.0)))


def write_parts(folder: Path, parts: dict[str, np.ndarray]) -> dict[str, str]:
    """Part -> name of its file"""
    try:
        return {name: write_part(folder, name, audio) for name, audio in parts.items()}
    except sf.LibsndfileError as exc:  # it doesn't say why a write failed
        full = shutil.disk_usage(folder).free < max(audio.nbytes for audio in parts.values())
        raise SeparationError("disk" if full else "failed", str(exc)) from exc


def separate_file(request: Request, progress: Callable[[float], None]) -> dict[str, str]:
    """Part -> name of its file in the folder of the request."""
    from grooveborn.audio.stems import song as whole
    from grooveborn.audio.stems.layers import Workers

    weights = Weights(Path(request.model) if request.model else model_path())
    data = SampleStore(RATE).load(request.source)
    if data is None:
        raise SeparationError("unreadable")
    end = len(data.frames) if request.end is None else round(request.end * RATE)
    song = data.frames[max(0, round(request.start * RATE)):end]
    if _peak(song) <= whole.SILENCE:
        raise SeparationError("silent")
    folder = Path(request.folder)
    if shutil.disk_usage(folder).free < len(whole.PARTS[request.mode]) * FRAME * len(song) + DISK_RESERVE:
        raise SeparationError("disk")  # now, not after minutes of work; the reserve is for autosave and recordings
    workers = Workers(thread_count())
    try:
        parts = whole.split(song, request.mode, weights, workers, progress)
    finally:
        workers.close()
    return write_parts(folder, parts)


def _reason(exc: Exception) -> str:
    match exc:
        case SeparationError():
            return exc.reason
        case ModelError():
            return "model"
        case MemoryError():
            return "memory"
        case OSError(errno=errno.ENOSPC):
            return "disk"
        case _:
            return "failed"


def _read_line(pipe: int) -> bytes:
    line = bytearray()
    while not line.endswith(b"\n") and (byte := os.read(pipe, 1)):
        line += byte
    return bytes(line)


def _end_with_the_app(pipe: int) -> None:
    """The app never writes a second line: reading returns when its end of the pipe is closed. It reads the pipe itself:
    Python can't end while a thread waits inside `sys.stdin`."""
    os.read(pipe, 1)
    os._exit(1)


def separate_main() -> int:
    """Entry for `grooveborn --separate-stems`."""
    def say(**what: object) -> None:
        print(json.dumps(what), flush=True)

    pipe = sys.stdin.fileno()
    request = Request(**json.loads(_read_line(pipe)))
    threading.Thread(target=_end_with_the_app, args=(pipe,), daemon=True).start()
    if sys.platform != "win32":
        os.nice(10)
    sys.setswitchinterval(SWITCH)
    shown = -1

    def progress(share: float) -> None:
        nonlocal shown
        if (now := int(share * 1000)) > shown:
            shown = now
            say(progress=share)

    try:
        say(files=separate_file(request, progress))
        return 0
    except Exception as exc:  # the boundary of the process: the app tells the user
        say(error=_reason(exc), detail=f"{type(exc).__name__}: {exc}")
        return 1


# ---- in the app ------------------------------------------------------------------------------------------------------
def command() -> list[str]:
    """-P: from source, Python would first look for its modules in the current folder, which may hold anything."""
    return [sys.executable, FLAG] if getattr(sys, "frozen", False) else [sys.executable, "-P", "-m", "grooveborn", FLAG]


class Job:
    """A separation that is going on. `run()` belongs into a worker thread, `cancel()` works from any other."""

    def __init__(self, request: Request) -> None:
        self.request = request
        self.cancelled = False
        self._process: subprocess.Popen | None = None
        self._lock = threading.Lock()

    def cancel(self) -> None:
        with self._lock:
            self.cancelled = True
            if self._process is not None:
                self._process.kill()

    def run(self, progress: Callable[[float], None]) -> dict[str, Path]:
        """Part -> its file. Raises `Cancelled` or `SeparationError`; the process is gone either way."""
        process = self._start()
        answer: dict = {}
        other = ""  # what isn't JSON: the end of a traceback
        try:
            assert process.stdin and process.stdout
            process.stdin.write(json.dumps(asdict(self.request)).encode() + b"\n")
            process.stdin.flush()
            for line in process.stdout:
                try:
                    said = json.loads(line)
                    answer = said if isinstance(said, dict) else {}
                except ValueError:
                    other = line.decode("utf-8", "replace").strip() or other
                    continue
                if "progress" in answer:
                    progress(float(answer["progress"]))
        except OSError as exc:  # it ended before it had read the request
            other = str(exc)
        finally:
            process.kill()
            process.wait()
            for pipe in (process.stdin, process.stdout):
                with contextlib.suppress(OSError):  # what the process never read can't be sent any more
                    pipe.close()
        if self.cancelled:
            raise Cancelled
        if "files" not in answer:
            raise SeparationError(str(answer.get("error", "failed")), str(answer.get("detail", other)))
        return {part: Path(self.request.folder) / Path(name).name for part, name in answer["files"].items()}

    def _start(self) -> subprocess.Popen:
        flags = subprocess.CREATE_NO_WINDOW | subprocess.BELOW_NORMAL_PRIORITY_CLASS if sys.platform == "win32" else 0
        with self._lock:
            if self.cancelled:
                raise Cancelled
            try:
                self._process = subprocess.Popen(command(), stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                                 stderr=subprocess.STDOUT, env={**os.environ, **ONE_THREAD},
                                                 creationflags=flags)
            except OSError as exc:
                raise SeparationError("failed", str(exc)) from exc
            return self._process
