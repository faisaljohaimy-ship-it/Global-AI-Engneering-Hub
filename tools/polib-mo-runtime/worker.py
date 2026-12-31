"""Compile and load one fixed synthetic GNU gettext catalogue in memory."""

import gettext
from hashlib import sha256
from io import BytesIO
import json
import socket
import sys


PO = r'''msgid ""
msgstr ""
"Language: ar\n"
"Content-Type: text/plain; charset=UTF-8\n"
"Plural-Forms: nplurals=6; plural=(n==0 ? 0 : n==1 ? 1 : n==2 ? 2 : n%100>=3 && n%100<=10 ? 3 : n%100>=11 ? 4 : 5);\n"

msgctxt "menu"
msgid "Open"
msgstr "فتح"

msgctxt "status"
msgid "Open"
msgstr "متاح"

msgctxt "items"
msgid "One item"
msgid_plural "Many items"
msgstr[0] "بدون عناصر"
msgstr[1] "عنصر واحد"
msgstr[2] "عنصران"
msgstr[3] "عناصر قليلة"
msgstr[4] "عناصر كثيرة"
msgstr[5] "عدد آخر"

#, fuzzy
msgid "Draft"
msgstr "مسودة"

#~ msgid "Removed"
#~ msgstr "محذوف"
'''
PLURALS = {
    0: "بدون عناصر",
    1: "عنصر واحد",
    2: "عنصران",
    3: "عناصر قليلة",
    10: "عناصر قليلة",
    11: "عناصر كثيرة",
    99: "عناصر كثيرة",
    100: "عدد آخر",
    102: "عدد آخر",
    103: "عناصر قليلة",
    111: "عناصر كثيرة",
}


def check_catalogue(translations):
    tests = {
        "language_metadata": translations.info().get("language") == "ar",
        "menu_context": translations.pgettext("menu", "Open") == "فتح",
        "status_context": translations.pgettext("status", "Open") == "متاح",
        "missing_context_fallback": translations.pgettext("unknown", "Open") == "Open",
        "singular_plural_fallback": (
            translations.npgettext("unknown", "One item", "Many items", 1) == "One item"
            and translations.npgettext("unknown", "One item", "Many items", 3) == "Many items"
        ),
        "fuzzy_and_obsolete_excluded": (
            translations.gettext("Draft") == "Draft" and translations.gettext("Removed") == "Removed"
        ),
    }
    tests.update({
        f"plural_{count}": translations.npgettext("items", "One item", "Many items", count) == expected
        for count, expected in PLURALS.items()
    })
    return tests


def main():
    if {name for _, name in socket.if_nameindex()} != {"lo"}:
        raise RuntimeError("Expected a freshly isolated loopback-only network namespace")
    fixture, expected_digest = sys.argv[1:]
    sys.path.insert(0, "/polib.whl")
    import polib

    catalogue = polib.pofile(PO, encoding="utf-8", check_for_duplicates=True)
    if fixture == "collapsed-context":
        catalogue.find("Open", msgctxt="status").msgstr = "فتح"
    compiled = catalogue.to_binary()
    digest = sha256(compiled).hexdigest()
    checks = check_catalogue(gettext.GNUTranslations(BytesIO(compiled)))
    failures = sorted(name for name, passed in checks.items() if not passed)
    review_passed = digest == expected_digest and not failures
    print(json.dumps({
        "status": "matched" if review_passed else "mismatch",
        "fixture": fixture,
        "version": polib.__version__,
        "mo_sha256": digest,
        "expected_digest_matched": digest == expected_digest,
        "lookup_checks": len(checks),
        "failed_lookups": failures,
        "network_interfaces": ["lo"],
    }, sort_keys=True))
    return int(not review_passed)


if __name__ == "__main__":
    raise SystemExit(main())
