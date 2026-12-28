"""The mixer. Its strips stay with their tracks, so after any edit they must show what newly built ones would."""

import random
import re

import pytest

pytest.importorskip("PySide6.QtWidgets")

LANGUAGES = ["hy", "ru", "en"]


def layout_items() -> int:
    """How many items of layouts (`itemAt()`) have a Python object. Qt deletes such an item without a word to PySide when
    its widget moves to another place; what comes to that address next is taken for it, and crashes when it is deleted."""
    import shiboken6
    from PySide6.QtWidgets import QLayout, QLayoutItem

    return sum(isinstance(o, QLayoutItem) and not isinstance(o, QLayout) for o in shiboken6.getAllValidWrappers())


@pytest.fixture
def mixer(tmp_path):
    """A mixer on the screen with a small song: Drums, Bass (two effects), Vocals and the buses Reverb and Delay."""
    import shiboken6
    from PySide6.QtCore import QSettings
    from PySide6.QtWidgets import QApplication

    from grooveborn.audio.engine import Engine
    from grooveborn.audio.samples import SampleStore
    from grooveborn.core.document import Document
    from grooveborn.core.model import AUDIO, BUS, INSTRUMENT
    from grooveborn.ui import theme
    from grooveborn.ui.context import Context
    from grooveborn.ui.mixer import MixerPanel

    app = QApplication.instance() or QApplication([])
    theme.apply(app)
    before = layout_items()
    doc = Document()
    doc.add_track(INSTRUMENT, "drums")
    bass = doc.add_track(INSTRUMENT, "synth", "Bass")
    doc.add_effect(bass.id, "eq3")
    doc.add_effect(bass.id, "comp")
    doc.add_track(AUDIO, name="Vocals")
    doc.add_track(BUS, name="Reverb")
    doc.add_track(BUS, name="Delay")
    store = SampleStore(48000)
    settings = QSettings(str(tmp_path / "mixer.ini"), QSettings.Format.IniFormat)
    ctx = Context(doc, Engine(store, 48000, 512), store, settings)
    ctx.selected_track = bass.id
    panel = MixerPanel(ctx, lambda: None)
    panel.resize(1100, 420)
    panel.show()
    app.processEvents()
    yield panel
    left = layout_items() - before
    shiboken6.delete(panel)
    ctx.engine.shutdown()
    assert left <= 0, "use layout.indexOf(widget), not layout.itemAt(i)"


def looks(panel) -> list:
    """All that the mixer shows, strip by strip from left to right."""
    *row, master = panel.strips.values()
    assert master is panel.master and [panel.row.indexOf(s) for s in row] == list(range(panel.row.count()))
    return [(tid, s.name.text(), s.name.toolTip(), s.name.styleSheet(), s.styleSheet(),
             [(s.inserts.item(i).text(), s.inserts.item(i).toolTip(), s.inserts.item(i).checkState())
              for i in range(s.inserts.count())],
             [(bus, k.label, k.toolTip(), k.value(), s.sends.getItemPosition(s.sends.indexOf(k)))
              for bus, k in s.send_knobs.items()],
             s.fader.value(), s.db.text(), s.pan.value(), {key: b.isChecked() for key, b in s.btns.items()})
            for tid, s in panel.strips.items()]


def values(panel) -> list:
    """The values the mixer shows, as `wanted()` has them."""
    from PySide6.QtCore import Qt

    return [(tid, s.fader.value(), s.pan.value(), {bus: k.value() for bus, k in s.send_knobs.items()},
             [s.inserts.item(i).checkState() == Qt.CheckState.Checked for i in range(s.inserts.count())],
             "".join(key for key, b in s.btns.items() if b.isChecked())) for tid, s in panel.strips.items()]


def wanted(project) -> list:
    """What the project says: buses come after the other tracks, the master last."""
    from grooveborn.core.model import BUS

    buses = project.buses()

    def sends(t) -> dict[str, float]:
        return {} if t is project.master else {b.id: t.sends.get(b.id, 0.0) for b in buses if b is not t}

    return [(t.id, t.volume_db, t.pan, sends(t), [d.enabled for d in t.effects],
             "M" * t.mute + "S" * t.solo + "R" * t.arm)
            for t in [*(t for t in project.tracks if t.kind != BUS), *buses, project.master]]


def looks_new(panel) -> list:
    """All that a mixer shows that is built only now."""
    import shiboken6

    from grooveborn.ui.mixer import MixerPanel

    new = MixerPanel(panel.ctx, lambda: None)
    try:
        return looks(new)
    finally:
        shiboken6.delete(new)


def test_an_edit_builds_only_the_strips_of_new_tracks(mixer, monkeypatch):
    """Each edit built all strips anew: 0.7 s in a song with 100 tracks, a whole second with the mixer on the screen."""
    from grooveborn.core.model import BUS, INSTRUMENT
    from grooveborn.ui.mixer import Strip

    names, real = [], Strip.__init__
    monkeypatch.setattr(Strip, "__init__", lambda self, ctx, track, panel: (names.append(track.name),
                                                                          real(self, ctx, track, panel))[1])
    doc = mixer.ctx.doc

    def built(edit, *args) -> list[str]:
        names.clear()
        edit(*args)
        return list(names)

    drums, bass, vocals = (t.id for t in doc.project.tracks[:3])
    assert built(doc.add_track, INSTRUMENT, "synth", "Lead", 1) == ["Lead"]
    assert built(doc.move_track, vocals, 0) == []
    assert built(doc.duplicate_track, bass) == ["Bass 2"]
    assert built(doc.remove_track, drums) == []
    assert built(doc.undo) == ["Drums"]  # Delete
    assert built(doc.undo) == []  # Duplicate
    assert built(doc.undo) == []  # Move
    assert built(doc.undo) == []  # Add
    assert built(doc.redo) == ["Lead"]
    assert built(doc.add_effect, bass, "reverb") == []
    assert built(doc.add_track, BUS, None, "Room") == ["Room"]  # the others get one more knob
    assert all(len(s.send_knobs) == (2 if t.kind == BUS else 3)
               for t in doc.project.tracks for s in [mixer.strips[t.id]])
    assert looks(mixer) == looks_new(mixer)


@pytest.mark.parametrize("seed", range(3))
def test_kept_strips_show_what_new_ones_would(mixer, seed):
    from PySide6.QtWidgets import QApplication

    from grooveborn.core.devices import EFFECT_KINDS
    from grooveborn.core.model import AUDIO, BUS, INSTRUMENT, TRACK_COLORS

    doc, rnd = mixer.ctx.doc, random.Random(seed)

    def set_values(t) -> None:
        with doc.edit("undo.param", "params"):
            t.volume_db, t.pan = rnd.uniform(-60, 6), rnd.uniform(-1, 1)
            if t is not doc.project.master:
                t.mute, t.solo, t.arm = rnd.random() < 0.5, rnd.random() < 0.5, t.kind != BUS and rnd.random() < 0.5
            t.sends = {b.id: rnd.random() for b in doc.project.buses()}
            for d in t.effects:
                d.enabled = rnd.random() < 0.5

    def rename(t) -> None:
        with doc.edit("undo.param", "structure"):
            t.name = rnd.choice(("A & B", "", "A name too long for its strip", "Կիթառ"))
            t.color = rnd.choice(TRACK_COLORS)

    def edit() -> None:
        tracks = doc.project.tracks
        t = rnd.choice([*tracks, doc.project.master])
        effect = rnd.choice(t.effects).id if t.effects else ""
        rnd.choice([
            lambda: doc.add_track(rnd.choice((INSTRUMENT, AUDIO, BUS)), index=rnd.randrange(len(tracks) + 1)),
            lambda: doc.remove_track(t.id),
            lambda: doc.duplicate_track(t.id),
            lambda: doc.move_track(t.id, rnd.randrange(len(tracks) + 1)),
            lambda: doc.add_effect(t.id, rnd.choice(EFFECT_KINDS)),
            lambda: doc.remove_effect(t.id, effect),
            lambda: doc.move_effect(t.id, effect, rnd.choice((-1, 1))),
            lambda: set_values(t),
            lambda: rename(t),
            lambda: mixer.ctx.select_track(t.id),
            doc.undo, doc.undo, doc.redo,
        ])()

    for _ in range(60):
        steps = len(doc._undo)
        mixer.setVisible(rnd.random() < 0.7)
        edit()
        mixer.show()  # hidden, it catches up only now
        QApplication.processEvents()
        now = doc.project.to_dict()
        assert values(mixer) == wanted(doc.project)
        assert looks(mixer) == looks_new(mixer)
        assert doc.project.to_dict() == now and len(doc._undo) <= steps + 1  # showing the project never edits it


def test_a_cleared_row_leaves_no_layout_items_behind():
    """The device panel's row is emptied with `itemAt()`: PySide lets go of an item only when it takes it out itself."""
    from PySide6.QtWidgets import QApplication, QHBoxLayout, QLabel, QWidget

    from grooveborn.ui.widgets import clear_layout

    app = QApplication.instance() or QApplication([])
    panel, before = QWidget(), layout_items()
    row = QHBoxLayout(panel)
    for _ in range(3):
        for text in "abc":
            row.addWidget(QLabel(text))
        row.addStretch()
        clear_layout(panel, row)
        app.processEvents()
        assert row.count() == 0 and layout_items() <= before


def test_a_hidden_mixer_waits_until_it_is_shown(mixer):
    from grooveborn.core.model import AUDIO

    doc = mixer.ctx.doc
    before = dict(mixer.strips)
    mixer.hide()
    doc.add_track(AUDIO, name="Choir")
    with doc.edit("undo.param", "params"):
        doc.project.tracks[0].volume_db = -12.0
    assert mixer.strips == before and before[doc.project.tracks[0].id].fader.value() == 0.0
    mixer.show()
    assert looks(mixer) == looks_new(mixer) and mixer.strips[doc.project.tracks[0].id].db.text() == "-12.0 dB"


@pytest.mark.parametrize("shown", [True, False])
def test_the_strips_of_a_song_appear_in_their_places(mixer, shown):
    """They appeared one by one, squeezed into the window: a fan of 100 strips flashed up."""
    from PySide6.QtCore import QEvent, QObject
    from PySide6.QtWidgets import QApplication

    from grooveborn.core.document import Document
    from grooveborn.core.model import AUDIO
    from grooveborn.ui.mixer import WIDTH
    from grooveborn.ui.widgets import Fader

    places = []

    class Watch(QObject):
        def eventFilter(self, obj, e) -> bool:
            if e.type() == QEvent.Type.Paint and isinstance(obj, Fader):
                places.append((obj.parent().x(), mixer.inner.width()))
            return False

    song = Document()
    for _ in range(30):
        song.add_track(AUDIO)
    mixer.setVisible(shown)
    QApplication.processEvents()
    watch = Watch()
    QApplication.instance().installEventFilter(watch)
    mixer.ctx.doc.reset(song.project)
    mixer.show()
    QApplication.processEvents()
    QApplication.instance().removeEventFilter(watch)
    assert places and all(width > 30 * WIDTH for _x, width in places)
    assert len({x for x, _width in places}) == len(places)  # and none twice


def test_a_hidden_mixer_lets_go_of_a_closed_project(mixer):
    """Its strips would keep the tracks of the closed one in memory, with all clips and the states of plug-ins."""
    import gc

    from grooveborn.core.model import Project, Track

    doc = mixer.ctx.doc
    data = doc.project.to_dict()
    closed = Project.from_dict(data)
    for t in closed.all_tracks():
        t.name = "closed"
    doc.reset(closed)
    del closed, t
    mixer.hide()
    doc.reset(Project.from_dict(data))
    gc.collect()
    assert not [t for t in gc.get_objects() if isinstance(t, Track) and t.name == "closed"]
    mixer.show()
    assert values(mixer) == wanted(doc.project)


def test_a_kept_strip_changes_the_open_project_after_undo(mixer):
    """Undo makes new Track objects: a strip that kept the old one would move its fader and change nothing."""
    from PySide6.QtCore import Qt

    doc = mixer.ctx.doc
    old = doc.project.tracks[1]
    doc.add_track("audio")
    doc.undo()
    t, strip, bus = doc.project.tracks[1], mixer.strips[old.id], doc.project.buses()[0].id
    assert t.id == old.id and t is not old
    for control, value in ((strip.fader, -6.0), (strip.pan, 0.5), (strip.send_knobs[bus], 0.25)):
        control.pressed.emit()
        control.valueChanged.emit(value)
        control.released.emit()
    strip.btns["M"].click()
    strip.inserts.item(1).setCheckState(Qt.CheckState.Unchecked)
    assert (t.volume_db, t.pan, t.sends[bus], t.mute) == (-6.0, 0.5, 0.25, True)
    assert [d.enabled for d in t.effects] == [True, False]
    assert (old.volume_db, old.mute) == (0.0, False)
    mixer.ctx.select_track("")
    strip.name.click()
    assert mixer.ctx.selected_track == t.id
    for _ in range(5):
        doc.undo()
    assert looks(mixer) == looks_new(mixer) and strip.fader.value() == 0.0


def test_a_drag_ends_when_another_project_opens(mixer):
    """Two versions of a song have the same ids, so the strip stays. What the mouse still holds is of the old one."""
    from PySide6.QtCore import QPoint, Qt
    from PySide6.QtTest import QTest

    from grooveborn.core.model import Project

    doc, left, no = mixer.ctx.doc, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier
    strip = mixer.strips[doc.project.tracks[0].id]
    for control in (strip.fader, strip.pan, next(iter(strip.send_knobs.values()))):
        QTest.mousePress(control, left, no, QPoint(12, 30))
        assert doc.in_transaction and control._drag is not None
        doc.reset(Project.from_dict(doc.project.to_dict()))
        assert mixer.strips[doc.project.tracks[0].id] is strip and control._drag is None
        QTest.mouseRelease(control, left, no, QPoint(12, 30))
        assert not doc.in_transaction and not doc.can_undo()


def test_a_track_of_another_kind_gets_a_strip_of_its_own(mixer):
    """Another project may have a bus under the id of this one's drums: it has no button to arm it for recording."""
    from grooveborn.core.model import Project

    doc = mixer.ctx.doc
    data = doc.project.to_dict()
    drums = data["tracks"][0] = data["tracks"][0] | {"kind": "bus", "instrument": None}
    old = mixer.strips[drums["id"]]
    doc.reset(Project.from_dict(data))
    assert mixer.strips[drums["id"]] is not old and list(mixer.strips[drums["id"]].btns) == ["M", "S"]
    assert values(mixer) == wanted(doc.project) and looks(mixer) == looks_new(mixer)


def test_the_tab_key_goes_through_the_strips_as_they_stand(mixer):
    """Qt puts a new widget last in the tab order and leaves a moved one where it was."""
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication

    doc = mixer.ctx.doc
    doc.move_track(doc.project.tracks[0].id, 2)
    doc.add_track("audio", index=0)
    QApplication.processEvents()  # the new strip appears
    mixer.activateWindow()
    assert QTest.qWaitForWindowActive(mixer)
    fields = [w for s in mixer.strips.values() for w in (s.name, s.inserts, s.add, *s.btns.values())]
    fields[0].setFocus()
    seen = []
    while len(seen) < len(fields):
        seen.append(QApplication.focusWidget())
        QTest.keyClick(seen[-1], Qt.Key.Key_Tab)
    assert seen == fields


def test_the_focus_stays_in_a_strip_that_stays(mixer):
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication

    doc = mixer.ctx.doc
    mixer.activateWindow()
    assert QTest.qWaitForWindowActive(mixer)
    first, second = (mixer.strips[t.id].btns["M"] for t in doc.project.tracks[:2])
    second.setFocus()
    doc.add_track("audio", index=0)
    doc.move_track(doc.project.tracks[2].id, 0)
    doc.remove_track(doc.project.tracks[2].id)  # the first strip of the song
    assert QApplication.focusWidget() is second and first is not second
    doc.remove_track(doc.project.tracks[0].id)
    assert QApplication.focusWidget() is mixer


def test_a_menu_is_freed_when_it_closes(mixer):
    """Menus stayed in memory until their strip was built anew; now a strip stays as long as its track."""
    from PySide6.QtCore import QCoreApplication, QEvent, QPoint, Qt, QTimer
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication, QMenu

    empty, strip = (mixer.strips[t.id] for t in mixer.ctx.project.tracks[:2])
    texts = []

    def close() -> None:
        menu = QApplication.activePopupWidget()
        texts.append([a.text() for a in menu.actions() if a.text()])
        menu.close()

    for s, open_menu, *spot in ((strip, "_add_menu"), (strip, "_insert_menu", QPoint(20, 10)),
                                (empty, "_insert_menu", QPoint(20, 10))):
        QTimer.singleShot(0, close)
        getattr(s, open_menu)(*spot)
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        assert not s.findChildren(QMenu)
    assert [len(t) for t in texts] == [10, 4, 1]  # nine effects and the plug-ins; up, down, remove and add; add

    def pick() -> None:
        menu = QApplication.activePopupWidget()
        menu.setActiveAction(next(a for a in menu.actions() if a.text() == "Chorus"))
        QTest.keyClick(menu, Qt.Key.Key_Return)

    QTimer.singleShot(0, pick)
    strip._add_menu()
    assert [d.kind for d in mixer.ctx.project.tracks[1].effects] == ["eq3", "comp", "chorus"]


@pytest.mark.parametrize("lang", LANGUAGES)
def test_a_strip_shows_its_texts_in_every_language(mixer, lang):
    """The Armenian word for pan was cut at the strip's edge, a long name showed only its middle, and one effect with a
    long name put a scroll bar over the second."""
    from PySide6.QtGui import QFontInfo, QFontMetrics
    from PySide6.QtWidgets import QApplication

    from grooveborn import i18n
    from grooveborn.ui.mixer import MixerPanel

    name = "A very long name, longer than its strip"
    bass = mixer.ctx.project.tracks[1]
    mixer.ctx.doc.add_effect(bass.id, "reverb")  # the third: a scroll bar takes some of the room
    with mixer.ctx.doc.edit("undo.param", "structure"):
        bass.name = name
    i18n.set_language(lang)
    try:
        panel = MixerPanel(mixer.ctx, lambda: None)
        panel.resize(1100, 420)
        panel.show()
        QApplication.processEvents()
        for s in panel.strips.values():
            assert s.rect().adjusted(4, 4, -4, -4).contains(s.pan.geometry())
            assert not s.inserts.horizontalScrollBar().isVisible()  # the rows end in "…" instead
            assert all(s.inserts.visualItemRect(it).width() <= s.inserts.viewport().width() for it in s._items)
        if QFontInfo(panel.font()).family() == "Segoe UI":  # the design's font; with a wider one it may end in "…"
            small = panel.font()
            small.setPointSizeF(7.5)
            assert QFontMetrics(small).horizontalAdvance(i18n.tr("p.pan")) <= panel.master.pan.width()
        assert panel.strips[bass.id].inserts.verticalScrollBar().isVisible()
        button = panel.strips[bass.id].name
        assert re.fullmatch(r"A very.*…", button.text())
        assert name in button.toolTip() and button.accessibleName() == name  # the whole of it
        assert button.fontMetrics().horizontalAdvance(button.text()) <= button.width() - 6
        panel.close()
    finally:
        i18n.set_language("en")
