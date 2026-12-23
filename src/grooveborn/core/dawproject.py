"""DAWproject 1.0 export/import (open exchange format by Bitwig & PreSonus).

Exports tracks, mixer volume/pan/mute, tempo, time signature, note clips and
audio clips, so a Grooveborn project can be opened in Bitwig Studio, Studio One /
Fender Studio Pro, Cubase and other supporting DAWs. Built-in Grooveborn devices
are not transferred (DAWproject only carries generic/plug-in devices).
"""

import math
import os
import xml.etree.ElementTree as ET
import zipfile
from collections.abc import Callable
from itertools import count
from pathlib import Path
from xml.parsers import expat

from grooveborn import APP_NAME, __version__
from grooveborn.core.devices import make_device
from grooveborn.core.model import (
    AUDIO,
    AUDIO_EXTENSIONS,
    INSTRUMENT,
    AudioClip,
    MidiClip,
    Note,
    Pattern,
    Project,
    Sample,
    Track,
    new_id,
    one_line,
    safe_color,
)
from grooveborn.core.project_io import (
    file_content,
    local_audio_path,
    plan_unpack,
    read_document,
    remove_unpacked,
    unpack_member,
    unpacked_name,
)
from grooveborn.core.tempo import TempoMap
from grooveborn.core.timeline import clip_notes
from grooveborn.core.validate import MAX_CLIPS, MAX_POINTS, MAX_TRACKS, InvalidProject, read_project


def _db_to_lin(db: float) -> float:
    return 10 ** (db / 20.0)


def _lin_to_db(v: float) -> float:
    return 20 * math.log10(max(v, 1e-6))


def export_dawproject(p: Project, path: str, audio_info: dict[str, tuple[float, int, int]]) -> None:
    """audio_info: sample_id -> (duration_seconds, sample_rate, channels)."""
    ids = count(1)
    nid = lambda: f"id{next(ids)}"  # noqa: E731

    root = ET.Element("Project", version="1.0")
    ET.SubElement(root, "Application", name=APP_NAME, version=__version__)
    tr = ET.SubElement(root, "Transport")
    tempo_id = nid()
    ET.SubElement(tr, "Tempo", unit="bpm", value=f"{p.bpm:g}", id=tempo_id, name="Tempo")
    ET.SubElement(tr, "TimeSignature", numerator=str(p.numerator), denominator=str(p.denominator), id=nid())
    structure = ET.SubElement(root, "Structure")

    master_ch = nid()
    track_ids: dict[str, str] = {}

    def channel(parent, t: Track, role: str, ch_id: str | None = None) -> ET.Element:
        ch = ET.SubElement(parent, "Channel", audioChannels="2", role=role, solo=str(t.solo).lower(),
                           id=ch_id or nid())
        if role != "master":
            ch.set("destination", master_ch)
        ET.SubElement(ch, "Mute", value=str(t.mute).lower(), id=nid(), name="Mute")
        ET.SubElement(ch, "Pan", max="1", min="0", unit="normalized", value=f"{(t.pan + 1) / 2:.6g}",
                      id=nid(), name="Pan")
        ET.SubElement(ch, "Volume", max="2", min="0", unit="linear",
                      value=f"{min(2.0, _db_to_lin(t.volume_db)):.6g}", id=nid(), name="Volume")
        return ch

    for t in p.tracks:
        ctype = {INSTRUMENT: "notes", AUDIO: "audio"}.get(t.kind, "audio")
        el = ET.SubElement(structure, "Track", contentType=ctype, loaded="true", id=nid(),
                           name=one_line(t.name), color=t.color)
        track_ids[t.id] = el.get("id")
        channel(el, t, "effect" if t.kind == "bus" else "regular")
    m = ET.SubElement(structure, "Track", contentType="audio notes", loaded="true", id=nid(),
                      name="Master", color=p.master.color)
    channel(m, p.master, "master", master_ch)

    arr = ET.SubElement(root, "Arrangement", id=nid())
    lanes = ET.SubElement(arr, "Lanes", timeUnit="beats", id=nid())
    if p.tempo_points:
        ta = ET.SubElement(arr, "TempoAutomation", unit="bpm", timeUnit="beats", id=nid())
        ET.SubElement(ta, "Target", parameter=tempo_id)
        for b, v in sorted(p.tempo_points):
            ET.SubElement(ta, "RealPoint", time=f"{b:.6g}", value=f"{v:.6g}", interpolation="linear")
    for t in p.tracks:
        if not t.clips:
            continue
        tl = ET.SubElement(lanes, "Lanes", track=track_ids[t.id], id=nid())
        clips_el = ET.SubElement(tl, "Clips", id=nid())
        for c, end in sorted(zip(t.clips, p.clip_ends(t.clips), strict=True), key=lambda x: x[0].start):
            if isinstance(c, MidiClip):
                pat = p.patterns.get(c.pattern_id)
                if not pat:
                    continue
                ce = ET.SubElement(clips_el, "Clip", time=f"{c.start:.6g}", duration=f"{c.length:.6g}",
                                   playStart="0", name=one_line(pat.name), enable=str(not c.muted).lower())
                notes_el = ET.SubElement(ce, "Notes", id=nid())
                for start, length, pitch, vel in clip_notes(c, pat):
                    ET.SubElement(notes_el, "Note", time=f"{start - c.start:.6g}", duration=f"{length:.6g}",
                                  channel="0", key=str(pitch), vel=f"{vel:.4g}", rel=f"{vel:.4g}")
            elif isinstance(c, AudioClip):
                s = p.samples.get(c.sample_id)
                if not s:
                    continue
                dur, sr, chans = audio_info.get(c.sample_id, (c.duration, 48000, 2))
                length = end - c.start
                fades = {"fadeTimeUnit": "seconds", "fadeInTime": f"{c.fade_in:.6g}",
                         "fadeOutTime": f"{c.fade_out:.6g}"}
                if c.warped:  # content follows the tempo: map clip beats -> source seconds
                    ce = ET.SubElement(clips_el, "Clip", time=f"{c.start:.6g}", duration=f"{length:.6g}",
                                       contentTimeUnit="beats", playStart="0", name=one_line(s.name),
                                       enable=str(not c.muted).lower(), **fades)
                    holder = ET.SubElement(ce, "Warps", contentTimeUnit="seconds", timeUnit="beats", id=nid())
                else:
                    ce = ET.SubElement(clips_el, "Clip", time=f"{c.start:.6g}", duration=f"{length:.6g}",
                                       contentTimeUnit="seconds", playStart=f"{c.source_offset:.6g}",
                                       name=one_line(s.name), enable=str(not c.muted).lower(), **fades)
                    holder = ce
                au = ET.SubElement(holder, "Audio", channels=str(chans), duration=f"{dur:.6g}",
                                   sampleRate=str(sr), id=nid())
                if c.warped:
                    ET.SubElement(holder, "Warp", time="0", contentTime=f"{c.source_offset:.6g}")
                    ET.SubElement(holder, "Warp", time=f"{length:.6g}",
                                  contentTime=f"{c.source_offset + c.duration:.6g}")
                ET.SubElement(au, "File", path=f"audio/{s.id}{Path(s.path).suffix.lower() or '.wav'}")

    meta = ET.Element("MetaData")
    ET.SubElement(meta, "Title").text = one_line(p.name)

    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("project.xml", ET.tostring(root, encoding="utf-8", xml_declaration=True))
        z.writestr("metadata.xml", ET.tostring(meta, encoding="utf-8", xml_declaration=True))
        written = set()
        for t in p.tracks:
            for c in t.clips:
                if isinstance(c, AudioClip) and c.sample_id not in written:
                    s = p.samples.get(c.sample_id)
                    if s and Path(s.path).suffix.lower() in AUDIO_EXTENSIONS and os.path.isfile(s.path):
                        try:
                            z.write(s.path, f"audio/{s.id}{Path(s.path).suffix.lower() or '.wav'}",
                                    compress_type=zipfile.ZIP_STORED)
                        except OSError:
                            continue  # unreadable: exported without it, like a missing file
                        written.add(c.sample_id)


MAX_ELEMENTS = 2_000_000  # a huge arrangement has a few hundred thousand; each costs about 90 bytes in memory
MAX_XML = 256 << 20  # project.xml carries no plug-in states; attributes take about 5 times their size in memory


def _check_xml(data: bytes) -> None:
    """A fast pass before ElementTree builds anything: no DTD (entities multiply a small file in memory, and
    DAWproject never uses one), at most MAX_ELEMENTS elements, and no more tracks and clips than a project may have
    (each becomes an object with a device or notes)."""
    room = {"Track": MAX_TRACKS + 1, "Clip": MAX_CLIPS}  # + 1: the master is a Track element too
    count = 0

    def no_dtd(*_args) -> None:
        raise InvalidProject("project.xml", "it declares a DTD; DAWproject files never do")

    def element(name: str, _attributes: object) -> None:
        nonlocal count
        count += 1
        if count > MAX_ELEMENTS:
            raise InvalidProject("project.xml", f"more than {MAX_ELEMENTS} elements")
        if name in room:
            room[name] -= 1
            if room[name] < 0:
                raise InvalidProject("project.xml", f"too many {name} elements")

    parser = expat.ParserCreate()
    parser.StartDoctypeDeclHandler = no_dtd
    parser.EntityDeclHandler = no_dtd
    parser.StartElementHandler = element
    parser.Parse(data, True)


def import_dawproject(path: str, extract_dir: str) -> Project:
    """Import tracks, tempo, notes and audio clips from a .dawproject file.

    Raises InvalidProject if its content isn't valid and ArchiveTooLarge if it would unpack too much; whatever fails,
    the audio it unpacked is removed again."""
    unpacked: dict[str, Path] = {}
    try:
        with file_content("ZIP"), zipfile.ZipFile(path) as z, file_content("project.xml"):
            xml = read_document(z, "project.xml", MAX_XML)
            _check_xml(xml)
            p = _import_project(z, ET.fromstring(xml), Path(extract_dir), unpacked)
            p.name = Path(path).stem
            return read_project(p.to_dict())  # the numbers other DAWs wrote, held to a project's own limits
    except BaseException:
        remove_unpacked(unpacked.values())
        raise


def _import_project(z: zipfile.ZipFile, root: ET.Element, dest: Path, unpacked: dict[str, Path]) -> Project:
    """The project in `root`; `unpacked` collects the audio files written to `dest`."""
    p = Project()
    dest.mkdir(parents=True, exist_ok=True)
    audio = {f.get("path", "") for a in root.iter("Audio") if (f := a.find("File")) is not None}
    plan = plan_unpack(z, audio & set(z.namelist()), dest)  # only what _import_clip may use (no video)
    by_path: dict[str, Sample] = {}  # one sample per file, however many clips play it (as add_sample)

    def unpack(arc: str) -> str | None:
        """The member `arc` unpacked once, however many clips use it; None if the archive doesn't hold it."""
        if arc not in plan:
            return None
        if arc not in unpacked:
            unpacked[arc] = dest / unpacked_name(new_id(), arc)
            unpack_member(z, plan[arc], unpacked[arc])
        return str(unpacked[arc])

    tempo = root.find("./Transport/Tempo")
    if tempo is not None:
        p.bpm = float(tempo.get("value", 120))
    sig = root.find("./Transport/TimeSignature")
    if sig is not None:
        p.numerator = int(sig.get("numerator", 4))
        p.denominator = int(sig.get("denominator", 4))

    ta = root.find("./Arrangement/TempoAutomation")
    if ta is not None and ta.get("timeUnit", "beats") == "beats":
        points = ta.findall("RealPoint")
        if len(points) > MAX_POINTS:  # before a tempo map is built from them
            raise InvalidProject("project.xml", f"more than {MAX_POINTS} tempo points")
        p.tempo_points = sorted((float(pt.get("time", 0)), float(pt.get("value", p.bpm))) for pt in points)
        if p.tempo_points:
            p.bpm = p.tempo_points[0][1]
    tm = p.tempo_map()

    by_xml_id: dict[str, Track] = {}
    for el in root.iter("Track"):
        ch = el.find("Channel")
        if ch is not None and ch.get("role") == "master":
            continue
        ctype = el.get("contentType", "")
        is_notes = "notes" in ctype and "audio" not in ctype
        t = Track(new_id(), el.get("name", "Track"), INSTRUMENT if is_notes else AUDIO,
                  safe_color(el.get("color"), p.next_color()))
        if is_notes:
            t.instrument = make_device("synth")
        if ch is not None:
            vol, pan, mute = ch.find("Volume"), ch.find("Pan"), ch.find("Mute")
            if vol is not None:
                t.volume_db = max(-60.0, min(6.0, _lin_to_db(float(vol.get("value", 1)))))
            if pan is not None:
                t.pan = float(pan.get("value", 0.5)) * 2 - 1
            if mute is not None:
                t.mute = mute.get("value") == "true"
        p.tracks.append(t)
        by_xml_id[el.get("id", "")] = t

    def walk_clips(lanes_el, track: Track | None) -> None:
        tid = lanes_el.get("track")
        if tid in by_xml_id:
            track = by_xml_id[tid]
        for child in lanes_el:
            if child.tag == "Lanes":
                walk_clips(child, track)
            elif child.tag == "Clips" and track is not None:
                for clip in child.findall("Clip"):
                    _import_clip(p, tm, track, clip, unpack, by_path)

    for lanes in root.findall("./Arrangement/Lanes"):
        walk_clips(lanes, None)
    return p


def _import_clip(p: Project, tm: TempoMap, t: Track, clip: ET.Element, unpack: Callable[[str], str | None],
                 by_path: dict[str, Sample]) -> None:
    start = float(clip.get("time", 0))
    duration = float(clip.get("duration", 4))
    play_start = float(clip.get("playStart", 0))
    notes_el = clip.find(".//Notes")
    if notes_el is not None and t.kind == INSTRUMENT:
        notes = [Note(int(n.get("key", 60)), float(n.get("time", 0)), float(n.get("duration", 0.25)),
                      float(n.get("vel", 0.8))) for n in notes_el.findall("Note")]
        pat = Pattern(new_id(), clip.get("name") or f"Pattern {len(p.patterns) + 1}", duration, notes)
        p.patterns[pat.id] = pat
        t.clips.append(MidiClip(new_id(), pat.id, start, duration, play_start))
        return
    audio = clip.find(".//Audio")
    if audio is not None and t.kind == AUDIO:
        f = audio.find("File")
        if f is None:
            return
        arc = f.get("path", "")
        if inside := unpack(arc):
            target = inside
        elif (local := local_audio_path(arc)) and os.path.isfile(local):  # a local audio file, never a network path
            target = local
        else:
            return
        s = by_path.get(target)
        if s is None:
            s = by_path[target] = Sample(new_id(), Path(arc).stem, target)
            p.samples[s.id] = s
        fade_in, fade_out = float(clip.get("fadeInTime", 0)), float(clip.get("fadeOutTime", 0))
        if clip.get("fadeTimeUnit") == "beats":  # Bitwig's files; ours say seconds
            fade_in = tm.seconds(start + fade_in) - tm.seconds(start)
            fade_out = tm.seconds(start + duration) - tm.seconds(start + duration - fade_out)
        fades = {"fade_in": fade_in, "fade_out": fade_out}
        warps = sorted((float(w.get("time", 0)), float(w.get("contentTime", 0))) for w in clip.iter("Warp"))
        if len(warps) >= 2 and warps[-1][0] > warps[0][0] and warps[-1][1] > warps[0][1]:
            (t0, c0), (t1, c1) = warps[0], warps[-1]
            rate = (c1 - c0) / (t1 - t0)  # source seconds per beat
            t.clips.append(AudioClip(new_id(), s.id, start, max(0.0, c0 + (play_start - t0) * rate),
                                     duration * rate, warp="stretch", source_bpm=60.0 / rate, **fades))
            return
        if clip.get("contentTimeUnit") == "beats":
            play_start = tm.seconds(start + play_start) - tm.seconds(start)
        secs = float(tm.seconds(start + duration) - tm.seconds(start))  # clip duration is in beats
        t.clips.append(AudioClip(new_id(), s.id, start, play_start, secs, **fades))
