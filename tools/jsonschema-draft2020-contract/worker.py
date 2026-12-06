"""Run a fixed local Draft 2020-12 schema against a selected synthetic instance."""

from importlib.metadata import version
import json
import socket
import sys


SCHEMA = {
    "$schema": "https://json-schema.org/draft/2020-12/schema",
    "$id": "urn:f1:jsonschema:asset-contract",
    "type": "object",
    "required": ["asset", "mode"],
    "properties": {
        "asset": {"$ref": "#/$defs/asset"},
        "mode": {"enum": ["local", "reviewed"]},
        "reference": {"type": "string", "pattern": "^ticket-[0-9]{3}$", "maxLength": 10},
    },
    "$defs": {
        "asset": {
            "type": "object",
            "required": ["id"],
            "properties": {"id": {"type": "string", "pattern": "^item-[0-9]{3}$", "maxLength": 8}},
            "additionalProperties": False,
        },
    },
    "allOf": [{
        "if": {"properties": {"mode": {"const": "reviewed"}}, "required": ["mode"]},
        "then": {"properties": {"evidence": {"type": "string", "pattern": "^ref-[0-9]{3}$", "maxLength": 7}}},
    }],
    "dependentRequired": {"reference": ["evidence"]},
    "unevaluatedProperties": False,
}


def unique_keys(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate JSON key")
        result[key] = value
    return result


def reject_constant(_constant):
    raise ValueError("Expected standard JSON values")


def selected_fixture(data):
    fixture = json.loads(data, object_pairs_hook=unique_keys, parse_constant=reject_constant)
    if (not isinstance(fixture, dict) or set(fixture) != {"synthetic_fixture", "expected_valid", "instance"}
            or fixture["synthetic_fixture"] != "f1-jsonschema-draft2020-v1"
            or type(fixture["expected_valid"]) is not bool or not isinstance(fixture["instance"], dict)):
        raise ValueError("Expected the approved synthetic fixture envelope")
    stack = [(fixture["instance"], 1)]
    while stack:
        value, depth = stack.pop()
        if depth > 12:
            raise ValueError("Synthetic instance exceeds its nesting limit")
        if isinstance(value, dict):
            stack.extend((child, depth + 1) for child in value.values())
        elif isinstance(value, list):
            stack.extend((child, depth + 1) for child in value)
    return fixture


def validate(fixture):
    if {name for _, name in socket.if_nameindex()} != {"lo"}:
        raise RuntimeError("Expected a freshly isolated loopback-only network namespace")
    sys.path[:0] = ["/native", *(f"/wheels/{name}" for name in sys.argv[1:])]
    from jsonschema import Draft202012Validator
    from referencing import Registry
    from referencing.exceptions import NoSuchResource, Unresolvable

    sentinel = "https://example.invalid/f1-disabled"
    rejected = []

    def refuse_external(uri):
        rejected.append(uri)
        raise NoSuchResource(ref=uri)

    registry = Registry(retrieve=refuse_external)
    try:
        Draft202012Validator({"$ref": sentinel}, registry=registry).validate({})
    except Unresolvable:
        if rejected != [sentinel]:
            raise RuntimeError("Expected the disabled registry to handle the sentinel")
    else:
        raise RuntimeError("External schema registry did not refuse the sentinel")
    Draft202012Validator(Draft202012Validator.META_SCHEMA, registry=registry).validate(SCHEMA)
    validator = Draft202012Validator(SCHEMA, registry=registry, format_checker=None)
    keywords = sorted({error.validator for error in validator.iter_errors(fixture["instance"])})
    is_valid = not keywords
    matched = is_valid == fixture["expected_valid"]
    return (0 if matched else 1), {
        "status": "matched" if matched else "mismatch",
        "draft": "2020-12",
        "jsonschema": version("jsonschema"),
        "valid": is_valid,
        "keywords": keywords,
        "external_registry_refused": True,
        "network_interfaces": ["lo"],
    }


def main():
    try:
        fixture = selected_fixture(sys.stdin.buffer.read(8193))
    except (ValueError, RecursionError):
        code, report = 2, {"status": "refused", "reason": "Invalid or unapproved synthetic JSON fixture"}
    else:
        code, report = validate(fixture)
    print(json.dumps(report, sort_keys=True))
    return code


if __name__ == "__main__":
    raise SystemExit(main())
