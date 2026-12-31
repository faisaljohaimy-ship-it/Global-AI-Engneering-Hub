"""Convert bounded HTML with the reviewed MarkItDown HTML component."""

from importlib.metadata import version
import json
import sys


PINS = {
    "beautifulsoup4": "4.15.0",
    "markdownify": "1.2.4",
    "soupsieve": "4.1.4",
    "typing-extensions": "4.16.0",
}
MAX_MARKDOWN = 256 * 1024


def main():
    sys.path[:0] = ["/bundle/converter", *(f"/bundle/deps/{index}.whl" for index in range(len(PINS)))]
    if any(version(name) != pin for name, pin in PINS.items()):
        print(json.dumps({"status": "refused", "reason": "unexpected conversion dependency version"}))
        return 2
    from markitdown.converters._html_converter import HtmlConverter

    html = sys.stdin.buffer.read().decode("utf-8")
    result = HtmlConverter().convert_string(html, strict=True, strip=["a", "img", "iframe", "object"])
    content = result.markdown
    if len(content.encode("utf-8")) > MAX_MARKDOWN:
        print(json.dumps({"status": "refused", "reason": "Markdown exceeds the output limit"}))
        return 2
    print(json.dumps({
        "status": "converted" if content else "empty", "format": "html-to-markdown",
        "version": "0.1.10", "markdown": content,
    }, ensure_ascii=False))
    return 0 if content else 1


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (ImportError, LookupError, UnicodeError, RecursionError, ValueError):
        print(json.dumps({"status": "refused", "reason": "HTML conversion failed"}))
        sys.exit(2)
