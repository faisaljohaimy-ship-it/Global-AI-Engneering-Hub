"""Check an in-memory XML schema with synthetic accepted and rejected files."""

import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

from lxml import etree


def main():
    tool = Path(__file__).resolve().parent.parent / "tools/xml-xsd-contract/check.py"
    valid_schema = '<xs:schema xmlns:xs="http://www.w3.org/2001/XMLSchema"><xs:element name="count" type="xs:integer"/></xs:schema>'
    with TemporaryDirectory(prefix="gaie-xsd-probe-") as folder:
        workspace = Path(folder) / "workspace"
        workspace.mkdir()
        inputs = {
            "local.xsd": valid_schema,
            "external.xsd": valid_schema.replace("<xs:element", '<xs:include schemaLocation="urn:fixture:unavailable"/><xs:element'),
            "string.xsd": valid_schema.replace("xs:integer", "xs:string"),
            "valid.xml": "<count>42</count>",
            "literal.xml": "<count><![CDATA[Documentation can say <!DOCTYPE here]]></count>",
            "wrong.xml": "<count>not-an-integer</count>",
            "doctype.xml": "<!DOCTYPE count><count>42</count>",
            "hint.xml": '<count xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance" xsi:noNamespaceSchemaLocation="urn:fixture:unavailable">42</count>',
            "../outside.xml": "<count>42</count>",
        }
        for name, content in inputs.items():
            (workspace / name).write_text(content, encoding="utf-8")

        def check(schema, xml):
            result = subprocess.run(
                [sys.executable, "-I", "-B", tool, workspace, schema, xml],
                timeout=8, text=True, capture_output=True, check=False, env={"HOME": folder, "LANG": "C.UTF-8"},
            )
            return {"exit": result.returncode, "report": json.loads(result.stdout) if result.stdout else None}

        proof = {
            "valid": check("local.xsd", "valid.xml"),
            "wrong_type": check("local.xsd", "wrong.xml"),
            "literal_text": check("string.xsd", "literal.xml"),
            "includes": check("external.xsd", "valid.xml"),
            "doctype": check("local.xsd", "doctype.xml"),
            "instance_hint": check("local.xsd", "hint.xml"),
            "outside": check("local.xsd", "../outside.xml"),
        }
    assert proof["valid"] == {"exit": 0, "report": {"version": "6.2.1", "valid": True, "issues": []}}, proof
    assert proof["literal_text"] == proof["valid"], proof
    assert proof["wrong_type"]["exit"] == 1 and not proof["wrong_type"]["report"]["valid"], proof
    assert proof["wrong_type"]["report"]["issues"] == [{"line": 1, "rule": "SCHEMAV_CVC_DATATYPE_VALID_1_2_1"}], proof
    for name in ("includes", "doctype", "instance_hint", "outside"):
        assert proof[name] == {"exit": 2, "report": None}, proof
    print(json.dumps({
        "status": "passed", "version": "6.2.1", "cases": proof,
        "native": {"libxml2": etree.LIBXML_VERSION, "libxslt": etree.LIBXSLT_VERSION},
    }, indent=2))


if __name__ == "__main__":
    main()
