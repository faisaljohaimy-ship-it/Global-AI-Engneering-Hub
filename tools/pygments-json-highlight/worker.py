"""Run the fixed JSON lexer and verify that the HTML retains the exact text."""

import hashlib
from html.parser import HTMLParser
from io import StringIO
import json
import re
import sys


def unique_object(pairs):
    values = {}
    for key, value in pairs:
        if key in values:
            raise ValueError("Duplicate keys are outside the contract")
        values[key] = value
    return values


def refuse_constant(_):
    raise ValueError("Nonstandard JSON literal")


class SpanText(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.text = []
        self.in_span = False

    def handle_starttag(self, name, attrs):
        if (self.in_span or name != "span" or len(attrs) != 1 or attrs[0][0] != "class"
                or not re.fullmatch(r"[a-z0-9]+", attrs[0][1] or "")):
            raise ValueError("Unexpected markup from the formatter")
        self.in_span = True

    def handle_endtag(self, name):
        if name != "span" or not self.in_span:
            raise ValueError("Unexpected markup from the formatter")
        self.in_span = False

    def handle_data(self, data):
        self.text.append(data)

    def handle_comment(self, _):
        raise ValueError("Unexpected comment from the formatter")

    def handle_decl(self, _):
        raise ValueError("Unexpected declaration from the formatter")

    def handle_pi(self, _):
        raise ValueError("Unexpected processing instruction from the formatter")


def main():
    sys.path.insert(0, "/tool/pygments.whl")
    from pygments import __version__
    from pygments.formatters.html import HtmlFormatter
    from pygments.lexers.data import JsonLexer
    from pygments.token import Error, Name

    if __version__ != "2.21.0":
        raise ValueError("Unexpected Pygments version")
    contract = json.load(sys.stdin, object_pairs_hook=unique_object)
    if not isinstance(contract, dict) or set(contract) != {"document", "expected_properties"}:
        raise ValueError("Supply a JSON document and the expected property count")
    source, expected = contract["document"], contract["expected_properties"]
    if (not isinstance(source, str) or len(source.encode("utf-8")) > 8192
            or type(expected) is not int or not 0 <= expected <= 8192):
        raise ValueError("Source text or property count exceeds the contract")
    json.loads(source, object_pairs_hook=unique_object, parse_constant=refuse_constant)
    tokens = [(token, value) for _, token, value in JsonLexer().get_tokens_unprocessed(source)]
    if any(token in Error for token, _ in tokens) or "".join(value for _, value in tokens) != source:
        raise ValueError("The fixed JSON lexer could not preserve the document")
    stream = StringIO()
    HtmlFormatter(nowrap=True).format(iter(tokens), stream)
    fragment = stream.getvalue()
    parser = SpanText()
    parser.feed(fragment)
    parser.close()
    formatted = "".join(parser.text)
    if parser.in_span or formatted not in (source, source + "\n"):
        raise ValueError("The highlighted text did not match the input")
    observed = sum(token is Name.Tag for token, _ in tokens)
    print(json.dumps({
        "status": "matched" if observed == expected else "mismatch", "version": __version__,
        "expected_properties": expected, "properties": observed, "tokens": len(tokens),
        "html_sha256": hashlib.sha256(fragment.encode("utf-8")).hexdigest(),
    }))
    return 0 if observed == expected else 1


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (ImportError, ValueError, RecursionError) as error:
        print(json.dumps({"status": "refused", "reason": str(error)}))
        sys.exit(2)
