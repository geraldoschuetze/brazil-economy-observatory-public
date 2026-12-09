"""Compile one Superset translation catalog at image-build time.

The official ``apache/superset`` image ships the translation SOURCES
(``messages.po``) but not the compiled artifacts — it is built with
``BUILD_TRANSLATIONS=false`` — so setting ``BABEL_DEFAULT_LOCALE`` alone changes
nothing: the UI stays in English. This script produces the two files Superset
actually reads for a locale:

* ``messages.mo``   — gettext binary, used by the Flask backend (server-rendered
  strings, flash messages);
* ``messages.json`` — the language pack the React frontend loads, in the
  ``jed1.x`` layout that Superset's own ``po2json`` step emits.

It only needs ``babel``, which Superset already depends on — no Node toolchain.

Fuzzy entries are skipped on purpose: gettext marks a translation "fuzzy" when
it was guessed from a similar string and never reviewed, and a wrong label is
worse than an English one (the UI falls back to English for a missing key).

Frontend alias. Superset hands the browser only the LANGUAGE part of the locale
(``get_locale().language`` — "pt" for "pt_BR"), and the browser then requests
``/superset/language_pack/pt/``. A pack written only under ``pt_BR/`` is therefore
never fetched and the UI silently stays in English. Passing the alias makes the
script also write the pack under that folder, so "pt" serves the Brazilian
catalog (the European-Portuguese ``pt`` catalog is not used by this project).

Usage (see infra/superset/Dockerfile):
    python build_translations.py pt_BR pt
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

from babel.messages.mofile import write_mo
from babel.messages.pofile import read_po

DOMAIN = "superset"
CONTEXT_SEPARATOR = "\u0004"  # gettext's msgctxt/msgid glue, as Jed expects it


def build_language_pack(catalog, locale: str) -> dict:
    """Render a babel catalog as a jed1.x language pack (what po2json emits)."""
    messages: dict[str, object] = {
        "": {
            "domain": DOMAIN,
            "plural_forms": catalog.plural_forms,
            "lang": locale,
        }
    }
    for message in catalog:
        if not message.id or message.fuzzy:
            continue  # the header entry, or an unreviewed guess
        if isinstance(message.id, (list, tuple)):  # plural: keyed by the singular
            key = message.id[0]
            values = [text for text in message.string if text]
        else:
            key = message.id
            values = [message.string] if message.string else []
        if not values:
            continue  # untranslated: let the UI fall back to English
        if message.context:
            key = f"{message.context}{CONTEXT_SEPARATOR}{key}"
        messages[key] = values
    return {"domain": DOMAIN, "locale_data": {DOMAIN: messages}}


def main(locale: str, frontend_aliases: list[str]) -> None:
    import superset

    translations = Path(superset.__file__).parent / "translations"
    folder = translations / locale / "LC_MESSAGES"
    with (folder / "messages.po").open("rb") as source:
        catalog = read_po(source, locale=locale)

    with (folder / "messages.mo").open("wb") as target:
        write_mo(target, catalog)  # babel leaves fuzzy entries out by default

    pack = json.dumps(build_language_pack(catalog, locale), ensure_ascii=False)
    for name in [locale, *frontend_aliases]:
        target_folder = translations / name / "LC_MESSAGES"
        target_folder.mkdir(parents=True, exist_ok=True)
        (target_folder / "messages.json").write_text(pack, encoding="utf-8")

    translated = len(json.loads(pack)["locale_data"][DOMAIN]) - 1
    served_as = ", ".join([locale, *frontend_aliases])
    print(f"{locale}: {translated} translated strings (language pack as: {served_as})")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "pt_BR", sys.argv[2:])
