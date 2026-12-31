"""Inventory CommonMark outline and link tokens without rendering or fetching."""

import argparse
from importlib.metadata import version
import json
import os
from pathlib import Path
import stat


VERSION = "4.3.0"
MAX_BYTES = 64 * 1024
MAX_RECORDS = 128


def read_markdown(workspace, filename):
    workspace = workspace.resolve(strict=True)
    source = (workspace / filename).resolve(strict=True)
    if not source.is_relative_to(workspace):
        raise ValueError("Markdown is outside the authorized workspace")
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
    with os.fdopen(os.open(source, flags), "rb") as file:
        info = os.fstat(file.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_size > MAX_BYTES:
            raise ValueError("expected a regular Markdown file up to 64 KiB")
        data = file.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        raise ValueError("Markdown grew beyond 64 KiB")
    return data.decode("utf-8")


def inventory(source):
    if version("markdown-it-py") != VERSION or version("mdurl") != "0.1.2":
        raise ValueError("expected the reviewed Markdown tokenizer")
    from markdown_it import MarkdownIt

    tokens = MarkdownIt("commonmark", {"html": False, "linkify": False}).parse(source)
    headings, links, jumps = [], [], []
    for offset, token in enumerate(tokens):
        if token.type == "heading_open" and token.level == 0:
            level = int(token.tag[1:])
            line = token.map[0] + 1
            if headings and level > headings[-1]["level"] + 1:
                jumps.append({"line": line, "from": headings[-1]["level"], "to": level})
            headings.append({"level": level, "line": line, "source": tokens[offset + 1].content})
        if token.type == "inline":
            for child in token.children or ():
                if child.type == "link_open":
                    links.append({"line": token.map[0] + 1, "target": child.attrGet("href")})
        if len(headings) + len(links) > MAX_RECORDS:
            raise ValueError("expected at most 128 heading and link records")
    return {"version": VERSION, "headings": headings, "links": links, "heading_jumps": jumps}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("workspace", type=Path)
    parser.add_argument("file", type=Path)
    parser.add_argument("--reject-skipped-levels", action="store_true")
    args = parser.parse_args()
    try:
        report = inventory(read_markdown(args.workspace, args.file))
    except (ImportError, OSError, ValueError) as error:
        parser.error(str(error))
    print(json.dumps(report, ensure_ascii=False, sort_keys=True))
    return int(args.reject_skipped_levels and bool(report["heading_jumps"]))


if __name__ == "__main__":
    raise SystemExit(main())
