"""Review directional reader/writer compatibility of bounded flat Avro schemas."""

import argparse
from importlib.metadata import version
import json
import math
import os
from pathlib import Path
import stat


VERSION = "1.12.2"
MAX_BYTES = 64 * 1024
PRIMITIVES = {"null", "boolean", "int", "long", "float", "double", "bytes", "string"}


def unique_fields(items):
    result = {}
    for key, value in items:
        if key in result:
            raise ValueError("duplicate Avro JSON key")
        result[key] = value
    return result


def input_schema(workspace, filename):
    source = (workspace / filename).resolve(strict=True)
    if not source.is_relative_to(workspace):
        raise ValueError("schema is outside the authorized workspace")
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
    with os.fdopen(os.open(source, flags), "rb") as file:
        info = os.fstat(file.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_size > MAX_BYTES or source.suffix != ".avsc":
            raise ValueError("expected a regular .avsc file up to 64 KiB")
        content = file.read(MAX_BYTES + 1)
    if len(content) > MAX_BYTES:
        raise ValueError("schema grew beyond 64 KiB")
    return json.loads(content.decode("utf-8"), object_pairs_hook=unique_fields)


def parse_flat(raw):
    from avro.errors import AvroException
    from avro.io import validate
    from avro.schema import RecordSchema, parse

    if not isinstance(raw, dict) or raw.get("type") != "record" or not isinstance(raw.get("fields"), list):
        raise ValueError("expected a flat Avro record")
    if not 1 <= len(raw["fields"]) <= 32:
        raise ValueError("expected one to 32 fields")
    for field in raw["fields"]:
        if not isinstance(field, dict):
            raise ValueError("expected Avro field objects")
        kind = field.get("type")
        primitive = isinstance(kind, str) and kind in PRIMITIVES
        nullable = (isinstance(kind, list) and len(kind) == 2 and kind[0] == "null"
                    and isinstance(kind[1], str) and kind[1] in PRIMITIVES - {"null"})
        if not (primitive or nullable):
            raise ValueError("expected flat primitive fields or a null-first primitive union")

    try:
        parsed = parse(json.dumps(raw, allow_nan=False))
        if not isinstance(parsed, RecordSchema):
            raise ValueError("expected a flat Avro record")
        for field in parsed.fields:
            if not field.has_default:
                continue
            target = field.type.schemas[0] if field.type.type == "union" else field.type
            value = field.default
            if target.type == "bytes" and isinstance(value, str):
                value = value.encode("latin-1")
            if ((target.type in {"int", "long", "float", "double"} and type(value) is bool)
                    or (type(value) is float and not math.isfinite(value))
                    or not validate(target, value)):
                raise ValueError("field default does not match the supported Avro type")
    except (AvroException, RecursionError) as error:
        raise ValueError("invalid Avro record schema") from error
    return parsed


def compare(writer, reader):
    if version("avro") != VERSION:
        raise ValueError("expected the reviewed Apache Avro runtime")
    from avro.compatibility import ReaderWriterCompatibilityChecker, SchemaCompatibilityType

    checked = ReaderWriterCompatibilityChecker().get_compatibility(parse_flat(reader), parse_flat(writer))
    compatible = checked.compatibility == SchemaCompatibilityType.compatible
    return int(not compatible), {
        "version": VERSION,
        "direction": "writer-to-reader",
        "compatible": compatible,
        "rules": sorted({item.value for item in checked.incompatibilities}),
        "locations": sorted(checked.locations),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("workspace", type=Path)
    parser.add_argument("--writer", type=Path, required=True)
    parser.add_argument("--reader", type=Path, required=True)
    args = parser.parse_args()
    try:
        workspace = args.workspace.resolve(strict=True)
        code, report = compare(input_schema(workspace, args.writer), input_schema(workspace, args.reader))
    except (ImportError, OSError, ValueError, RecursionError) as error:
        parser.error(str(error))
    print(json.dumps(report, sort_keys=True))
    return code


if __name__ == "__main__":
    raise SystemExit(main())
