"""Is an ASIO-enabled PortAudio here? Builds for users leave it out until Steinberg's licence is signed."""

import sys
from pathlib import Path


def asio_available() -> bool:
    """Whether sounddevice can load its ASIO library: with `SD_ENABLE_ASIO` set and no such file it can't be imported."""
    if sys.platform != "win32":
        return False
    try:
        import _sounddevice_data
    except ImportError:
        return False
    return any(True for folder in _sounddevice_data.__path__ for _ in Path(folder).glob("portaudio-binaries/*-asio.dll"))
