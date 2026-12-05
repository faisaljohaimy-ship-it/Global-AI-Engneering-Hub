"""Audit named Python printf placeholders in one bounded gettext catalog."""

import argparse
from collections import Counter
from importlib.metadata import version
from io import StringIO
import json
import os
from pathlib import Path
import stat


VERSION = "2.19.0"
MAX_BYTES = 64 * 1024


def read_source(workspace, filename):
    workspace = workspace.resolve(strict=True)
    source = (workspace / filename).resolve(strict=True)
    if not source.is_relative_to(workspace):
        raise ValueError("PO catalog is outside the authorized workspace")
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
    with os.fdopen(os.open(source, flags), "rb") as file:
        info = os.fstat(file.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_size > MAX_BYTES or source.suffix != ".po":
            raise ValueError("expected a regular UTF-8 .po file up to 64 KiB")
        content = file.read(MAX_BYTES + 1)
    if len(content) > MAX_BYTES:
        raise ValueError("PO catalog grew beyond 64 KiB")
    return content.decode("utf-8")


def audit(content, locale):
    if version("Babel") != VERSION:
        raise ValueError("expected the reviewed Babel runtime")
    from babel import Locale
    from babel.messages.catalog import Catalog, PYTHON_FORMAT
    from babel.messages.plurals import get_plural
    from babel.messages.pofile import PoFileError, PoFileParser

    language = Locale.parse(locale)
    expected_forms = get_plural(language).num_plurals
    catalog = Catalog(locale=language, charset="utf-8")
    keys = set()
    explicit_python_format = set()

    class StrictPoParser(PoFileParser):
        def _add_message(self):
            if not self.obsolete:
                if self.catalog.locale != language or self.catalog.num_plurals != expected_forms:
                    raise ValueError("catalog language or plural count disagrees with the requested locale")
                context = self.context.denormalize() if self.context else None
                key = self.messages[0].denormalize(), context
                indices = [index for index, _ in self.translations]
                limit = expected_forms if len(self.messages) > 1 else 1
                if any(not 0 <= index < limit for index in indices):
                    raise ValueError("translation index is outside the requested locale's forms")
                if key in keys or len(indices) != len(set(indices)):
                    raise ValueError("duplicate gettext message or plural entry")
                keys.add(key)
                if "python-format" in self.flags:
                    explicit_python_format.add(self.offset + 1)
            super()._add_message()

    try:
        StrictPoParser(catalog, ignore_obsolete=True, abort_invalid=True).parse(StringIO(content))
    except PoFileError as error:
        raise ValueError("invalid gettext catalog syntax") from error
    if catalog.locale != language or catalog.num_plurals != expected_forms:
        raise ValueError("catalog language or plural count disagrees with the requested locale")

    def placeholders(text):
        found = Counter()
        offset = 0
        for match in PYTHON_FORMAT.finditer(text):
            if "%" in text[offset:match.start()]:
                return None
            offset = match.end()
            name, _, kind = match.groups()
            if match.group() == "%%":
                continue
            if kind == "%":
                return None
            if name is None:
                raise ValueError("only named Python printf placeholders are supported")
            found[(name, kind)] += 1
        return None if "%" in text[offset:] else found

    issues = []
    count = 0
    for message in catalog:
        if not message.id:
            continue
        count += 1
        if count > 128:
            raise ValueError("expected at most 128 active messages")
        if message.pluralizable:
            sources = message.id
            forms = message.string
            if len(forms) != expected_forms or any(not form for form in forms):
                issues.append({"line": message.lineno, "rule": "missing-plural-form"})
                continue
        else:
            sources = (message.id,)
            forms = (message.string,)
        named_format = any(
            match.group(1) is not None and match.group(3) != "%"
            for source in sources for match in PYTHON_FORMAT.finditer(source)
        )
        if not named_format and message.lineno not in explicit_python_format:
            continue
        expected = placeholders(sources[0])
        if expected is None:
            raise ValueError("unescaped percent in the Python-format source")
        for source in sources[1:]:
            if placeholders(source) != expected:
                raise ValueError("source plural forms must use the same valid named placeholders")
        for index, form in enumerate(forms):
            actual = placeholders(form)
            if actual is None:
                issues.append({"line": message.lineno, "rule": "invalid-percent-format", "form": index})
            elif actual != expected:
                issues.append({"line": message.lineno, "rule": "named-placeholder-mismatch", "form": index})
    if not count:
        raise ValueError("expected an active gettext message")
    return {"version": VERSION, "locale": locale, "messages": count, "plural_forms": expected_forms, "issues": issues}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("workspace", type=Path)
    parser.add_argument("file", type=Path)
    parser.add_argument("--locale", choices=("ar", "en"), required=True)
    args = parser.parse_args()
    try:
        result = audit(read_source(args.workspace, args.file), args.locale)
    except (ImportError, OSError, TypeError, ValueError) as error:
        parser.error(str(error))
    print(json.dumps(result, sort_keys=True))
    return int(bool(result["issues"]))


if __name__ == "__main__":
    raise SystemExit(main())
