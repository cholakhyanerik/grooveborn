"""Fill Partner Center's exported listing table from store/listing.md, as a folder for "Import listings".

    uv run --no-project python .claude/skills/store-release/listing_folder.py <exported.csv> dist/store-listing

The folder must not exist yet. It gets the table and the screenshots; image cells hold paths that begin with its name.
Standard library only.
"""

import csv
import re
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
LABELS = ("name", "short", "description", "features", "keywords", "news")  # the order of the bold labels per language
MAX_FEATURES, MAX_KEYWORDS = 20, 7


def paragraphs(text: str) -> str:
    """The text without the line breaks that only keep listing.md narrow: blank lines and bullets start new lines."""
    out: list[str] = []
    for line in (raw.strip() for raw in text.strip().splitlines()):
        if out and line and out[-1] and not line.startswith("•"):
            out[-1] += " " + line
        else:
            out.append(line)
    return "\n".join(out)


def read_listing(markdown: str) -> dict[str, dict[str, str]]:
    """Language code -> the texts of its section, by `LABELS`."""
    listing = {}
    for section in re.split(r"^## ", markdown, flags=re.MULTILINE)[1:]:
        head, _, body = section.partition("\n")
        code = re.search(r"\((\w+-\w+)\)\s*$", head)
        if code is None:
            continue
        parts = re.split(r"^\*\*.+?\*\*", body.replace("\n---", ""), flags=re.MULTILINE)[1:]
        if len(parts) != len(LABELS):
            raise ValueError(f"{head}: {len(parts)} labels instead of {len(LABELS)}")
        listing[code[1]] = dict(zip(LABELS, (p.strip() for p in parts), strict=True))
    return listing


def cells(texts: dict[str, str], pictures: list[str], first_release: bool) -> dict[str, str]:
    """Field of the table -> its value for one language."""
    features = [line.strip() for line in texts["features"].splitlines() if line.strip()]
    keywords = [word.strip() for word in texts["keywords"].split(",")]
    if len(features) > MAX_FEATURES or len(keywords) > MAX_KEYWORDS:
        raise ValueError(f"{len(features)} features (at most {MAX_FEATURES}), {len(keywords)} keywords ({MAX_KEYWORDS})")
    out = {"Description": paragraphs(texts["description"]), "ShortDescription": paragraphs(texts["short"]),
           "ReleaseNotes": "" if first_release else paragraphs(texts["news"])}
    for field, values in (("Feature", features), ("SearchTerm", keywords), ("DesktopScreenshot", pictures)):
        out |= {f"{field}{i}": value for i, value in enumerate(values, 1)}
    return out


def build(exported: Path, out: Path, first_release: bool = False) -> Path:
    """Write the folder and return the path of its table."""
    with exported.open(encoding="utf-8-sig", newline="") as f:
        rows = list(csv.reader(f))
    header, by_field = rows[0], {row[0]: row for row in rows[1:] if row[0]}
    pictures: dict[str, Path] = {}  # path in the table -> file
    for code, texts in read_listing((ROOT / "store" / "listing.md").read_text(encoding="utf-8")).items():
        lang, column = code.split("-")[0], header.index(code)
        shots = {f"{out.name}/{lang}/{p.name}": p for p in sorted((ROOT / "store" / "screenshots" / lang).glob("*.png"))}
        pictures |= shots
        for field, row in by_field.items():
            if re.fullmatch(r"(Feature|SearchTerm|DesktopScreenshot)\d+", field):
                row[column] = ""  # nothing of an older version stays
        for field, value in cells(texts, list(shots), first_release).items():
            by_field[field][column] = value
    out.mkdir(parents=True)
    for name, picture in pictures.items():
        target = out.parent / name
        target.parent.mkdir(exist_ok=True)
        shutil.copy2(picture, target)
    table = out / "listing.csv"
    with table.open("w", encoding="utf-8-sig", newline="") as f:
        csv.writer(f).writerows(rows)
    return table


if __name__ == "__main__":
    args = [a for a in sys.argv[1:] if a != "--first-release"]
    if len(args) != 2:
        raise SystemExit(__doc__)
    print(build(Path(args[0]), Path(args[1]), first_release="--first-release" in sys.argv))
