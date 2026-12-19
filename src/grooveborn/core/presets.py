"""Factory synth presets, default project template and the demo song."""

from grooveborn.core.devices import make_device
from grooveborn.core.document import Document
from grooveborn.core.model import AUDIO, BUS, INSTRUMENT, Note, Project

SYNTH_PRESETS: dict[str, dict[str, float]] = {
    "Init": {},
    "Bass · Saw Sub": dict(osc1_wave=1, osc2_wave=2, osc2_semi=-12, osc2_fine=0, osc_mix=0.45, amp_a=0.003,
                           amp_d=0.25, amp_s=0.8, amp_r=0.12, cutoff=520, reso=1.3, flt_env=3.2,
                           flt_a=0.002, flt_d=0.22, flt_s=0.15, flt_r=0.15, gain=-4),
    "Sub Bass": dict(osc1_wave=0, osc2_wave=3, osc2_semi=0, osc2_fine=0, osc_mix=0.15, amp_a=0.004,
                     amp_d=0.1, amp_s=1.0, amp_r=0.1, cutoff=20000, flt_env=0, gain=-3),
    "Lead · Bright": dict(osc1_wave=1, osc2_wave=1, osc2_semi=0, osc2_fine=11, osc_mix=0.5, amp_a=0.008,
                          amp_d=0.4, amp_s=0.75, amp_r=0.3, cutoff=3200, reso=1.6, flt_env=2.0,
                          flt_d=0.35, flt_s=0.35, gain=-9),
    "Pluck": dict(osc1_wave=2, osc2_wave=1, osc2_semi=12, osc2_fine=4, osc_mix=0.35, amp_a=0.001,
                  amp_d=0.35, amp_s=0.0, amp_r=0.25, cutoff=700, reso=2.2, flt_env=4.5, flt_a=0.001,
                  flt_d=0.18, flt_s=0.0, flt_r=0.2, gain=-8),
    "Pad · Warm": dict(osc1_wave=1, osc2_wave=3, osc2_semi=0, osc2_fine=14, osc_mix=0.5, amp_a=0.7,
                       amp_d=1.2, amp_s=0.8, amp_r=1.6, cutoff=1100, reso=0.8, flt_env=1.5, flt_a=0.9,
                       flt_d=1.6, flt_s=0.5, flt_r=1.5, gain=-12),
    "Keys · Soft": dict(osc1_wave=0, osc2_wave=3, osc2_semi=12, osc2_fine=0, osc_mix=0.3, amp_a=0.002,
                        amp_d=1.3, amp_s=0.25, amp_r=0.45, cutoff=5200, reso=0.7, flt_env=0.8, gain=-8),
    "Square Chip": dict(osc1_wave=2, osc2_wave=2, osc2_semi=12, osc2_fine=0, osc_mix=0.25, amp_a=0.001,
                        amp_d=0.15, amp_s=0.6, amp_r=0.06, cutoff=20000, flt_env=0, gain=-12),
}


def new_project_template(doc: Document) -> None:
    """Empty-but-ready project: drums, synth, audio track."""
    doc.reset(Project())
    doc.add_track(INSTRUMENT, "drums")
    doc.add_track(INSTRUMENT, "synth")
    doc.add_track(AUDIO)
    doc.project.master.effects.append(make_device("limiter"))
    doc.reset(doc.project)


def build_demo(doc: Document) -> None:
    doc.reset(Project(name="Grooveborn Demo", bpm=122.0, loop_enabled=True, loop_start=0.0, loop_end=32.0))
    p = doc.project
    rev = doc.add_track(BUS, name="Reverb")
    rev.effects = [make_device("reverb", mix=1.0, size=0.82)]
    dly = doc.add_track(BUS, name="Delay")
    dly.effects = [make_device("delay", mix=1.0, feedback=0.42, time=2)]

    drums = doc.add_track(INSTRUMENT, "drums", "Drums", index=0)
    dn = []
    for bar in range(4):
        b = bar * 4.0
        dn += [Note(36, b + i, 0.25, 1.0) for i in range(4)]
        dn += [Note(39, b + 1, 0.25, 0.9), Note(39, b + 3, 0.25, 0.9)]
        dn += [Note(42, b + i * 0.5, 0.125, 0.55 + 0.25 * (i % 2)) for i in range(8)]
        dn += [Note(46, b + i + 0.5, 0.25, 0.6) for i in range(4)]
    dn.append(Note(49, 0, 1, 0.8))
    c = doc.add_midi_clip(drums.id, 0, 16, dn, "Beat")
    doc.duplicate_clips([c.id])

    roots = [45, 41, 48, 43]  # A F C G
    bass = doc.add_track(INSTRUMENT, "synth", "Bass", index=1)
    bass.instrument.params.update(SYNTH_PRESETS["Bass · Saw Sub"])
    bn = []
    for bar, r in enumerate(roots):
        b = bar * 4.0
        for i in range(8):
            bn.append(Note(r - 12 + (12 if i in (3, 7) else 0), b + i * 0.5, 0.4, 0.9 if i % 2 == 0 else 0.7))
    c = doc.add_midi_clip(bass.id, 0, 16, bn, "Bassline")
    doc.duplicate_clips([c.id])

    chords = {45: (57, 60, 64), 41: (57, 60, 65), 48: (55, 60, 64), 43: (55, 59, 62)}
    pad = doc.add_track(INSTRUMENT, "synth", "Pad", index=2)
    pad.instrument.params.update(SYNTH_PRESETS["Pad · Warm"])
    pn = [Note(n, bar * 4.0, 4.0, 0.7) for bar, r in enumerate(roots) for n in chords[r]]
    c = doc.add_midi_clip(pad.id, 0, 16, pn, "Chords")
    doc.duplicate_clips([c.id])
    pad.sends[rev.id] = 0.45

    lead = doc.add_track(INSTRUMENT, "synth", "Lead", index=3)
    lead.instrument.params.update(SYNTH_PRESETS["Pluck"])
    melody = [(76, 0), (72, 0.75), (69, 1.5), (72, 2.5), (74, 3), (72, 4), (69, 4.75), (65, 5.5), (67, 6.5),
              (69, 7), (72, 8), (67, 8.75), (64, 9.5), (67, 10.5), (72, 11), (74, 12), (71, 12.75),
              (67, 13.5), (69, 14.5), (71, 15)]
    ln = [Note(pt, st, 0.5, 0.85) for pt, st in melody]
    doc.add_midi_clip(lead.id, 16, 16, ln, "Melody")
    lead.sends[rev.id] = 0.3
    lead.sends[dly.id] = 0.35
    lead.effects.append(make_device("chorus", mix=0.3))

    doc.add_track(AUDIO, name="Vocals")
    p.master.effects.append(make_device("limiter", drive=2.0))
    doc.reset(p)
