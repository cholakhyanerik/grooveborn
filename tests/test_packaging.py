"""One version everywhere, and the Python pin agrees with pyproject.toml and README (CLAUDE.md rules 1, 7 and 20)."""

from __future__ import annotations

import importlib.util
import json
import re
import tomllib
from pathlib import Path

from PySide6.QtGui import QColor, QImage

import grooveborn

ROOT = Path(__file__).parents[1]
PYPROJECT = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))


def test_package_version_matches_pyproject():
    assert grooveborn.__version__ == PYPROJECT["project"]["version"]


def test_version_is_semver():
    assert re.fullmatch(r"\d+\.\d+\.\d+", grooveborn.__version__)


def test_python_pin_matches_requires_python():
    pinned = (ROOT / ".python-version").read_text(encoding="utf-8").strip()
    major_minor = ".".join(pinned.split(".")[:2])
    minor = int(major_minor.split(".")[1])
    assert PYPROJECT["project"]["requires-python"] == f">={major_minor},<3.{minor + 1}"
    assert f"Programming Language :: Python :: {major_minor}" in PYPROJECT["project"]["classifiers"]


def _clean_computer() -> str:
    """README's section that takes a new computer from nothing to the running app (rule 20)."""
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    section = re.search(r"^## Clean computer\n(.*?)(?=^## )", readme, re.MULTILINE | re.DOTALL)
    assert section, 'README needs its section "Clean computer"'
    return section.group(1)


def test_clean_computer_names_the_versions_that_are_needed():
    section = _clean_computer()
    versions = dict(re.findall(r"^\| *(.+?) *\| *(.+?) *\|", section, re.MULTILINE))
    python = (ROOT / ".python-version").read_text(encoding="utf-8").strip()
    lock = json.loads((ROOT / "web" / "package-lock.json").read_text(encoding="utf-8"))
    node = lock["packages"]["node_modules/wrangler"]["engines"]["node"].removeprefix(">=").removesuffix(".0")
    assert versions["Python"] == python
    assert f"Python.Python.{python.rpartition('.')[0]}" in section  # what winget installs
    assert versions["Node.js"] == f"{node} or newer"


def test_clean_computer_has_its_steps_in_order():
    section = _clean_computer()
    commands = section.partition("```powershell\n")[2].partition("```")[0]
    steps = ["winget install", "git clone", 'private_sync.py" restore', "\nuv sync", "\nuv run grooveborn"]
    places = [commands.find(step) for step in steps]
    assert -1 not in places and places == sorted(places)
    assert "uv run pytest" in section


def test_repo_url_points_at_this_repository():
    assert grooveborn.REPO_URL == "https://github.com/cholakhyanerik/grooveborn"


def _make_assets():
    spec = importlib.util.spec_from_file_location("make_assets", ROOT / "packaging" / "make_assets.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_icons_are_written_only_when_the_picture_changes(tmp_path):
    """Every Store build runs make_assets.py: it must not change committed files that look the same."""
    assets = _make_assets()
    image = QImage(64, 64, QImage.Format.Format_ARGB32)
    image.fill(QColor("#336699"))
    icon = tmp_path / "icon.png"
    assert image.save(str(icon), "PNG", 100)  # not compressed: other bytes, the same picture
    before = icon.read_bytes()
    assert before != assets.png_bytes(image)

    assets.write_image(icon, assets.png_bytes(image))
    assert icon.read_bytes() == before

    image.setPixelColor(5, 5, QColor("#ffffff"))
    assets.write_image(icon, assets.png_bytes(image))
    assert icon.read_bytes() == assets.png_bytes(image)


def test_the_committed_exe_icon_can_be_compared():
    """An .ico whose pictures can't be read would be written again by every build."""
    pictures = _make_assets().pictures((ROOT / "packaging" / "windows" / "grooveborn.ico").read_bytes())
    assert [p.width() for p in pictures] == [16, 24, 32, 48, 64, 128, 256]
