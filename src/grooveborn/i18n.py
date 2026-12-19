"""Tiny translation layer: tr("key") -> text in the current UI language.

Languages: Armenian (hy), Russian (ru), English (en). Missing keys fall back to
English and then to the key itself. All strings live in `i18n_strings.py`.
"""

import locale

from grooveborn.i18n_strings import STRINGS

LANGUAGES = {"hy": "Հայերեն", "ru": "Русский", "en": "English"}
_lang = "en"


def set_language(code: str) -> None:
    global _lang
    _lang = code if code in LANGUAGES else "en"


def language() -> str:
    return _lang


def system_language() -> str:
    try:
        from PySide6.QtCore import QLocale

        name = QLocale.system().name()
    except Exception:
        name = locale.getlocale()[0] or ""
    code = (name or "en")[:2].lower()
    return code if code in LANGUAGES else "en"


def tr(key: str, **kw) -> str:
    s = STRINGS.get(_lang, {}).get(key) or STRINGS["en"].get(key) or key
    return s.format(**kw) if kw else s
