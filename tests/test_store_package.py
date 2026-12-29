"""What a Store build contains and what its listing says (packaging.md, the `store-release` skill)."""

import csv
import importlib.util
import os
import sys
from pathlib import Path

import pytest

from grooveborn.app import enable_asio
from grooveborn.audio.asio import asio_available

ROOT = Path(__file__).parents[1]
LANGUAGES = ("en-us", "ru-ru", "hy-am")


def _listing_folder():
    path = ROOT / ".claude" / "skills" / "store-release" / "listing_folder.py"
    spec = importlib.util.spec_from_file_location("skill_listing_folder", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def portaudio(tmp_path, monkeypatch):
    """The folder of a sounddevice package without an ASIO library, on Windows."""
    folder = tmp_path / "portaudio-binaries"
    folder.mkdir()
    (folder / "libportaudio64bit.dll").touch()
    package = type(sys)("_sounddevice_data")
    package.__path__ = [str(tmp_path)]
    monkeypatch.setitem(sys.modules, "_sounddevice_data", package)
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.delenv("SD_ENABLE_ASIO", raising=False)
    return folder


def test_a_build_without_asio_ignores_the_setting(portaudio):
    """With SD_ENABLE_ASIO and no such library sounddevice can't be imported: the app would have no sound."""
    chosen = {"audio/asio": "true"}
    settings = type("Settings", (), {"value": lambda self, key, default: chosen.get(key, default)})()
    assert not asio_available()
    os.environ["SD_ENABLE_ASIO"] = "1"  # as if set for the whole computer
    enable_asio(settings)
    assert "SD_ENABLE_ASIO" not in os.environ

    (portaudio / "libportaudio64bit-asio.dll").touch()
    assert asio_available()
    enable_asio(settings)
    assert os.environ.pop("SD_ENABLE_ASIO") == "1"
    chosen["audio/asio"] = "false"
    enable_asio(settings)
    assert "SD_ENABLE_ASIO" not in os.environ


def test_the_spec_leaves_the_asio_libraries_out():
    spec = (ROOT / "packaging" / "grooveborn.spec").read_text(encoding="utf-8")
    for part in ("a.datas", "a.binaries"):
        assert f'{part} = [entry for entry in {part} if not entry[0].lower().endswith("-asio.dll")]' in spec


def test_a_build_takes_the_separation_model_along_or_stops():
    """The app never goes online: without the file "Separate into Tracks" could only say that it is missing."""
    spec = (ROOT / "packaging" / "grooveborn.spec").read_text(encoding="utf-8")
    assert "if not MODEL.is_file() or sha256(MODEL) != MODEL_SHA256:\n    raise SystemExit" in spec
    assert '("LICENSE", "THIRD_PARTY_NOTICES.md")' in spec and 'extra_datas.append((str(MODEL), "models"))' in spec
    build = (ROOT / "packaging" / "windows" / "build_msix.ps1").read_text(encoding="utf-8")
    assert build.index("stem_model.py") < build.index("uv run pyinstaller") < build.index("The build has no separation model")


def test_the_model_never_gets_into_git():
    """455 MB: GitHub refuses files over 100 MB, and a push with one in its history can't be repaired quietly."""
    assert "/models/" in (ROOT / ".gitignore").read_text(encoding="utf-8").splitlines()


def test_the_notices_have_the_licences_of_the_network():
    notices = (ROOT / "THIRD_PARTY_NOTICES.md").read_text(encoding="utf-8")
    assert "Copyright (c) Meta Platforms, Inc. and affiliates." in notices
    assert "Copyright (c) 2026 PupuM2D contributors" in notices
    assert notices.count("The above copyright notice and this permission notice shall be included") == 1


def test_the_listing_fits_the_store():
    tool = _listing_folder()
    listing = tool.read_listing((ROOT / "store" / "listing.md").read_text(encoding="utf-8"))
    assert tuple(listing) == LANGUAGES
    counts = set()
    for code, texts in listing.items():
        cells = tool.cells(texts, [], first_release=True)
        assert texts["name"] == "Grooveborn" and cells["ReleaseNotes"] == ""
        assert 0 < len(cells["ShortDescription"]) <= 270 and 200 < len(cells["Description"]) <= 10_000, code
        assert all(0 < len(v) <= 200 for k, v in cells.items() if k.startswith("Feature")), code
        assert all(0 < len(v) <= 40 for k, v in cells.items() if k.startswith("SearchTerm")), code
        assert not any("**" in v or "---" in v or "ASIO" in v for v in cells.values()), code
        counts.add(len(cells))
    assert len(counts) == 1, "every language has the same features and keywords"


def test_the_import_folder_has_a_table_and_the_pictures(tmp_path):
    tool = _listing_folder()
    fields = ["Description", "ReleaseNotes", "Title", "ShortDescription"]
    fields += [f"DesktopScreenshot{i}" for i in range(1, 11)]
    fields += [f"Feature{i}" for i in range(1, 21)] + [f"SearchTerm{i}" for i in range(1, 8)]
    rows = [["Field", "ID", "Type (Type)", "default", *LANGUAGES]]
    rows += [[name, str(i), "Text", "", *["Grooveborn" if name == "Title" else ""] * 3] for i, name in enumerate(fields)]
    rows[fields.index("Feature20") + 1][4:] = ["a feature of an older version"] * 3
    exported = tmp_path / "exported.csv"
    with exported.open("w", encoding="utf-8-sig", newline="") as f:
        csv.writer(f).writerows([*rows, [""] * 7])

    table = tool.build(exported, tmp_path / "store-listing", first_release=True)
    with table.open(encoding="utf-8-sig", newline="") as f:
        filled = list(csv.reader(f))
    assert [r[:4] for r in filled] == [r[:4] for r in rows] + [[""] * 4]  # Partner Center wants these as exported
    by_field = {r[0]: r[4:] for r in filled}
    assert by_field["Title"] == ["Grooveborn"] * 3 and all(by_field["Description"])
    assert by_field["Feature20"] == [""] * 3
    assert "\n• " in by_field["Description"][0] and "play the built-in synthesizer" in by_field["Description"][0]
    for i, lang in enumerate(("en", "ru", "hy")):
        pictures = [by_field[f"DesktopScreenshot{n}"][i] for n in range(1, 5)]
        assert all(p.startswith(f"store-listing/{lang}/") and (tmp_path / p).is_file() for p in pictures)
    assert len(list((tmp_path / "store-listing").rglob("*.csv"))) == 1
