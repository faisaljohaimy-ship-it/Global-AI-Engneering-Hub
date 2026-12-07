"""Check one authorized XML document against a standalone local XSD 1.0."""

import argparse
from importlib.metadata import version
import json
import os
from pathlib import Path
import stat


VERSION = "6.2.1"
MAX_BYTES = 64 * 1024
XSD = "{http://www.w3.org/2001/XMLSchema}"
XSI = "{http://www.w3.org/2001/XMLSchema-instance}"
XINCLUDE = "{http://www.w3.org/2001/XInclude}include"
EXTERNAL_XSD = {XSD + name for name in ("include", "import", "redefine", "override")}


def read_input(workspace, filename, suffix):
    source = (workspace / filename).resolve(strict=True)
    if not source.is_relative_to(workspace):
        raise ValueError("input is outside the authorized workspace")
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
    with os.fdopen(os.open(source, flags), "rb") as file:
        info = os.fstat(file.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_size > MAX_BYTES or source.suffix != suffix:
            raise ValueError(f"expected a regular {suffix} file up to 64 KiB")
        content = file.read(MAX_BYTES + 1)
    if len(content) > MAX_BYTES:
        raise ValueError("input grew beyond 64 KiB")
    content.decode("utf-8")
    return content


def has_doctype(content):
    offset = 3 if content.startswith(b"\xef\xbb\xbf") else 0
    while offset < len(content):
        if content[offset] in b" \t\r\n":
            offset += 1
            continue
        if content.startswith(b"<?", offset):
            end = content.find(b"?>", offset + 2)
            terminator_size = 2
        elif content.startswith(b"<!--", offset):
            end = content.find(b"-->", offset + 4)
            terminator_size = 3
        else:
            return content.startswith(b"<!DOCTYPE", offset)
        if end == -1:
            break
        offset = end + terminator_size
    return False


def validate(xsd, xml):
    if version("lxml") != VERSION:
        raise ValueError("expected the reviewed lxml runtime")
    from lxml import etree

    class DenyExternal(etree.Resolver):
        def resolve(self, url, public_id, context):
            raise ValueError("external XML resolution is disabled")

    def parse(content):
        if has_doctype(content):
            raise ValueError("DOCTYPE declarations are outside the XML validation scope")
        parser = etree.XMLParser(
            encoding="UTF-8", resolve_entities=False, load_dtd=False, no_network=True,
            dtd_validation=False, recover=False, huge_tree=False, collect_ids=False,
        )
        parser.resolvers.add(DenyExternal())
        root = etree.fromstring(content, parser=parser)
        if root.getroottree().docinfo.doctype:
            raise ValueError("DOCTYPE declarations are outside the XML validation scope")
        for node in root.iter():
            if (node.tag == XINCLUDE or XSI + "schemaLocation" in node.attrib
                    or XSI + "noNamespaceSchemaLocation" in node.attrib):
                raise ValueError("instance-level external XML directives are outside scope")
        return root

    try:
        structure = parse(xsd)
        document = parse(xml)
        if structure.tag != XSD + "schema" or any(node.tag in EXTERNAL_XSD for node in structure.iter()):
            raise ValueError("expected a standalone XSD with no imported schemas")
        schema = etree.XMLSchema(structure)
        valid = schema.validate(document)
    except (etree.XMLSyntaxError, etree.XMLSchemaParseError, etree.XMLSchemaValidateError) as error:
        raise ValueError("invalid XML or XSD syntax") from error
    issues = [{"line": issue.line, "rule": issue.type_name} for issue in list(schema.error_log)[:16]]
    return int(not valid), {"version": VERSION, "valid": valid, "issues": issues}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("workspace", type=Path)
    parser.add_argument("schema", type=Path)
    parser.add_argument("xml", type=Path)
    args = parser.parse_args()
    try:
        workspace = args.workspace.resolve(strict=True)
        code, report = validate(read_input(workspace, args.schema, ".xsd"), read_input(workspace, args.xml, ".xml"))
    except (ImportError, OSError, ValueError) as error:
        parser.error(str(error))
    print(json.dumps(report, sort_keys=True))
    return code


if __name__ == "__main__":
    raise SystemExit(main())
