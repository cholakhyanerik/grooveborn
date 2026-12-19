"""One version everywhere, and the Python pin agrees with pyproject.toml (CLAUDE.md rules 1 and 7)."""

from __future__ import annotations

import re
import tomllib
from pathlib import Path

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


def test_repo_url_points_at_this_repository():
    assert grooveborn.REPO_URL == "https://github.com/cholakhyanerik/grooveborn"
