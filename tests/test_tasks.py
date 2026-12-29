"""TASKS.md is a board of epics (rule 5): each has a goal, its work and a way to tell that it is finished."""

import re
from pathlib import Path

BOARD = (Path(__file__).resolve().parents[1] / "TASKS.md").read_text(encoding="utf-8")
SECTIONS = ("In Progress", "To Do", "Waiting", "Backlog")
PARTS = ("**Goal.** ", "**To do**\n- [ ] ", "**Done when**\n- [ ] ")


def _epics(section: str) -> dict[str, str]:
    """id -> text of the epics in a section."""
    found = re.search(rf"^## {section}\b.*?$(.*?)(?=^## |\Z)", BOARD, re.MULTILINE | re.DOTALL)
    assert found, f"the board has no section {section!r}"
    pieces = re.split(r"^### (GB-\d+) · ", found.group(1), flags=re.MULTILINE)
    return dict(zip(pieces[1::2], pieces[2::2], strict=True))


def test_every_epic_says_why_what_and_when_it_is_done():
    epics = {gb: text for section in SECTIONS for gb, text in _epics(section).items()}
    assert len(epics) == len(re.findall(r"^### ", BOARD, re.MULTILINE)), "an id twice, or a heading without `GB-<id> · `"
    for gb, text in epics.items():
        assert re.match(r".+\nP[123] · [^·\n]+ · (depends on|waits for): ", text), f"{gb}: the line under the title"
        assert [part for part in PARTS if part not in text] == [], gb


def test_ids_only_grow():
    following = int(re.search(r"^\*\*Next free id:\*\* GB-(\d+)$", BOARD, re.MULTILINE).group(1))
    assert max(int(n) for n in re.findall(r"^### GB-(\d+)", BOARD, re.MULTILINE)) < following


def test_one_epic_at_a_time():
    assert len(_epics("In Progress")) <= 1
