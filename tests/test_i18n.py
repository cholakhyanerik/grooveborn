import pathlib
import re
import string

from grooveborn.core.devices import SPECS
from grooveborn.i18n_strings import STRINGS

SRC = pathlib.Path(__file__).resolve().parents[1] / "src" / "grooveborn"


def used_keys() -> set[str]:
    keys = set()
    for f in SRC.rglob("*.py"):
        s = f.read_text(encoding="utf-8")
        keys |= set(re.findall(r"(?<![\w.])tr\(\s*['\"]([a-z_]+\.[a-z0-9_]+)['\"]", s))
        keys |= set(re.findall(r"\.(?:edit|begin)\(\s*['\"]([^'\"]+)['\"]", s))  # undo steps: the Edit menu names them
    for spec in SPECS.values():
        keys.add(spec.label)
        for p in spec.params:
            keys.add(p.label)
            keys |= {c for c in p.choices if "." in c and not c[0].isdigit()}
    keys |= {"kind.audio", "kind.bus", "kind.instrument", "kind.master"}
    return keys


def test_all_used_keys_translated():
    keys = used_keys()
    for lang, table in STRINGS.items():
        missing = sorted(k for k in keys if k not in table)
        assert not missing, f"{lang} is missing {missing}"


def test_same_keys_and_placeholders():
    en = STRINGS["en"]
    fmt = string.Formatter()
    for lang, table in STRINGS.items():
        assert set(table) == set(en), f"{lang}: {set(en) ^ set(table)}"
        for k, v in table.items():
            ph = {f for _, f, _, _ in fmt.parse(v) if f}
            assert ph == {f for _, f, _, _ in fmt.parse(en[k]) if f}, (lang, k)


def test_armenian_punctuation():
    """i18n.md: an Armenian abbreviation ends with `․` (U+2024) and a sentence with `։`, never an ASCII `.`."""
    wrong = {k: v for k, v in STRINGS["hy"].items() if re.search(r"[\u0531-\u0587]\.", v)}
    assert not wrong, wrong
