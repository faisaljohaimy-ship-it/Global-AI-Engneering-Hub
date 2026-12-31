"""Generate and inspect a fixed OOXML package shape inside the offline verifier."""

from io import BytesIO
import json
import os
from pathlib import Path, PurePosixPath
import shutil
import sys
from tempfile import TemporaryDirectory
from zipfile import ZipFile


VERSION = "1.2.0"
LXML_VERSION = (6, 2, 1, 0)
INPUT_LIMIT = 8192


def unique(items):
    result = {}
    for key, value in items:
        if key in result:
            raise ValueError("duplicate object member")
        result[key] = value
    return result


def integer_only(_):
    raise ValueError("fixture uses integer heading levels")


def valid_text(value):
    return isinstance(value, str) and 1 <= len(value) <= 120 and value.isprintable()


def valid_level(value, minimum):
    return type(value) is int and minimum <= value <= 3


def validate_structure(value):
    return (isinstance(value, dict) and set(value) == {"heading_levels", "primary_header"}
            and type(value["primary_header"]) is bool and isinstance(value["heading_levels"], list)
            and len(value["heading_levels"]) <= 10 and all(valid_level(x, 1) for x in value["heading_levels"]))


def load_fixture(raw):
    if not 1 <= len(raw) <= INPUT_LIMIT:
        raise ValueError("invalid byte size")
    fixture = json.loads(raw.decode("utf-8"), object_pairs_hook=unique, parse_float=integer_only,
                         parse_constant=integer_only)
    if not isinstance(fixture, dict) or set(fixture) != {"paragraphs", "header", "expected"}:
        raise ValueError("invalid fixture schema")
    if fixture["header"] is not None and not valid_text(fixture["header"]):
        raise ValueError("invalid header text")
    paragraphs = fixture["paragraphs"]
    if not isinstance(paragraphs, list) or not 1 <= len(paragraphs) <= 10:
        raise ValueError("invalid paragraph count")
    for paragraph in paragraphs:
        if (not isinstance(paragraph, dict) or set(paragraph) != {"level", "text"}
                or not valid_level(paragraph["level"], 0) or not valid_text(paragraph["text"])):
            raise ValueError("invalid paragraph")
    if not validate_structure(fixture["expected"]):
        raise ValueError("invalid expected structure")
    return fixture


def stage_wheels(target):
    for package, root in (("docx", "docx"), ("lxml", "lxml"), ("typing", "typing_extensions.py")):
        with ZipFile(f"/tool/{package}.whl") as archive:
            members = [member for member in archive.infolist()
                       if not member.is_dir() and PurePosixPath(member.filename).parts[0] == root]
            if not members or sum(member.file_size for member in members) > 16 * 1024 * 1024:
                raise RuntimeError("unexpected package size or content")
            for member in members:
                relative = PurePosixPath(member.filename)
                if relative.is_absolute() or ".." in relative.parts:
                    raise RuntimeError("unexpected package path")
                path = target.joinpath(*relative.parts)
                path.parent.mkdir(parents=True, exist_ok=True)
                with archive.open(member) as src, path.open("xb") as dest:
                    shutil.copyfileobj(src, dest)


def check_round_trip(docx, fixture):
    from docx.enum.section import WD_HEADER_FOOTER
    from docx.opc.constants import RELATIONSHIP_TYPE

    original = docx.Document()
    for paragraph in fixture["paragraphs"]:
        if paragraph["level"]:
            original.add_heading(paragraph["text"], level=paragraph["level"])
        else:
            original.add_paragraph(paragraph["text"])
    if fixture["header"] is not None:
        original.sections[0].header.paragraphs[0].text = fixture["header"]
    package = BytesIO()
    original.save(package)
    package.seek(0)
    replayed = docx.Document(package)
    if [paragraph.text for paragraph in replayed.paragraphs] != [p["text"] for p in fixture["paragraphs"]]:
        raise RuntimeError("unexpected paragraph round-trip")
    heading_styles = {f"Heading{level}": level for level in (1, 2, 3)}
    styles = [paragraph.style.style_id for paragraph in replayed.paragraphs]
    if any(style not in (*heading_styles, "Normal") for style in styles):
        raise RuntimeError("unexpected generated document style")
    section = replayed.sections[0]
    reference = section._sectPr.get_headerReference(WD_HEADER_FOOTER.PRIMARY)
    if reference is None and fixture["header"] is not None:
        raise RuntimeError("generated primary header is absent")
    if reference is not None:
        relationship = replayed.part.rels[reference.rId]
        if (relationship.is_external or relationship.reltype != RELATIONSHIP_TYPE.HEADER
                or relationship.target_part.partname != "/word/header1.xml"
                or relationship.target_part is not section.header.part
                or section.header.paragraphs[0].text != fixture["header"]):
            raise RuntimeError("unexpected primary header relationship")
    return {"heading_levels": [heading_styles[style] for style in styles if style in heading_styles],
            "primary_header": reference is not None}


def main():
    if os.readlink("/proc/self/ns/net") == os.environ["F1_DOCX_PARENT_NETNS"]:
        return 3
    try:
        fixture = load_fixture(sys.stdin.buffer.read(INPUT_LIMIT + 1))
    except (ValueError, RecursionError):
        return 2
    with TemporaryDirectory(dir="/stage") as directory:
        stage_wheels(Path(directory))
        sys.path.insert(0, directory)
        import docx
        from lxml import etree

        if docx.__version__ != VERSION or etree.LXML_VERSION != LXML_VERSION:
            return 3
        try:
            actual = check_round_trip(docx, fixture)
        except (RuntimeError, KeyError):
            return 3
    print(json.dumps({"version": VERSION, "expected": fixture["expected"], "actual": actual}, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
