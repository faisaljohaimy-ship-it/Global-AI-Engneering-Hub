"""Replay actual MessagePack frame boundaries and typed fields from synthetic fixtures."""

import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory


TOOL = Path(__file__).resolve().parents[1] / "tools/msgpack-message-framing/check.py"
WHEEL = "msgpack-1.2.4-cp313-cp313-manylinux2014_x86_64.manylinux_2_17_x86_64.manylinux_2_28_x86_64.whl"
FIRST = {"seq": 1, "kind": "sample", "reading": -1, "active": True, "payload": [0, 255]}
SECOND = {"seq": 2, "kind": "event", "reading": None, "active": False, "payload": []}
WIRE = "9501a673616d706c65ffc3c40200ff9502a56576656e74c0c2c400"
DECODED = [
    {"seq": 1, "kind": "sample", "reading": -1, "active": True, "payload_hex": "00ff"},
    {"seq": 2, "kind": "event", "reading": None, "active": False, "payload_hex": ""},
]
BASE = {"synthetic_fixture": "f1-msgpack-message-framing-v1", "chunk_size": 7,
        "variant": "complete", "messages": [FIRST, SECOND]}


def call(wheels, workspace, filename, expected_exit, wanted):
    result = subprocess.run(
        [sys.executable, "-I", "-S", "-B", TOOL, "--wheels", wheels, "--workspace", workspace, filename],
        capture_output=True, check=False, timeout=10, env={"PATH": "/usr/bin:/bin", "LANG": "C.UTF-8"},
    )
    report = json.loads(result.stdout)
    assert result.returncode == expected_exit and not result.stderr, (filename, result.returncode, result.stderr, report)
    assert all(report.get(key) == value for key, value in wanted.items()), (filename, report)
    return {"exit": result.returncode, "report": report}


def probe(wheels, workspace):
    cases = {}

    def fixture(name, document, expected_exit, wanted):
        data = document if isinstance(document, bytes) else json.dumps(document, sort_keys=True).encode()
        filename = f"{name}.json"
        selected = workspace / filename
        selected.write_bytes(data)
        result = call(wheels, workspace, filename, expected_exit, wanted)
        assert selected.read_bytes() == data
        cases[name] = {**result, "fixture_sha256": sha256(data).hexdigest()}
        return result["report"]

    common = {"msgpack": "1.2.4", "backend": "msgpack.fallback", "network_interfaces": ["lo"]}
    expected_wire = {
        **common, "status": "matched", "wire_hex": WIRE, "wire_bytes": 27, "unconsumed_bytes": 0,
        "wire_sha256": sha256(bytes.fromhex(WIRE)).hexdigest(), "consumed_offsets": [15, 27], "messages": DECODED,
    }
    first = fixture("two_known_frames_split_across_chunks", BASE, 0,
                    {**expected_wire, "complete_frames_per_chunk": [0, 0, 1, 2]})
    repeat = fixture("deterministic_repeat", BASE, 0,
                     {**expected_wire, "complete_frames_per_chunk": [0, 0, 1, 2]})
    assert first == repeat
    fixture("one_byte_chunks_cannot_emit_early", {**BASE, "chunk_size": 1}, 0,
            {**expected_wire, "complete_frames_per_chunk": [0] * 14 + [1] * 12 + [2]})
    fixture("max_chunk_size", {**BASE, "chunk_size": 16}, 0,
            {**expected_wire, "complete_frames_per_chunk": [1, 2]})

    fixture("truncated_second_frame_only_yields_first", {**BASE, "variant": "truncate-last"}, 1, {
        **common, "status": "incomplete-final-frame", "complete_frames_per_chunk": [0, 0, 1, 1],
        "consumed_offsets": [15], "messages": DECODED[:1], "unconsumed_bytes": 11,
        "wire_hex": WIRE[:-2], "wire_bytes": 26,
    })
    fixture("truncated_only_frame_does_not_yield_value", {**BASE, "variant": "truncate-last", "messages": [FIRST]}, 1, {
        **common, "status": "incomplete-final-frame", "complete_frames_per_chunk": [0, 0],
        "consumed_offsets": [], "messages": [], "unconsumed_bytes": 14, "wire_bytes": 14,
    })

    over_two = [
        FIRST, SECOND, {"seq": 3, "kind": "sample", "reading": -65536, "active": False,
                        "payload": [193, 199, 255, 0, 128, 200, 254, 32]},
        {"seq": 65536, "kind": "event", "reading": 65536, "active": True, "payload": [128]},
    ]
    bounded = fixture("four_frames_signed_width_and_opaque_bytes", {**BASE, "messages": over_two, "chunk_size": 3}, 0,
                      {**common, "status": "matched", "unconsumed_bytes": 0})
    assert bounded["messages"] == DECODED + [
        {"seq": 3, "kind": "sample", "reading": -65536, "active": False, "payload_hex": "c1c7ff0080c8fe20"},
        {"seq": 65536, "kind": "event", "reading": 65536, "active": True, "payload_hex": "80"},
    ]
    assert len(set(bounded["consumed_offsets"])) == 4 and bounded["consumed_offsets"][-1] == bounded["wire_bytes"]

    for name, data in {
        "missing_fixture_marker": {key: val for key, val in BASE.items() if key != "synthetic_fixture"},
        "unknown_variant": {**BASE, "variant": "raw"},
        "raw_message_bytes_denied": {**BASE, "raw_wire_hex": "90"},
        "empty_messages": {**BASE, "messages": []},
        "too_many_messages": {**BASE, "messages": over_two + [FIRST]},
        "nonincreasing_sequence": {**BASE, "messages": [SECOND, FIRST]},
        "duplicate_sequence": {**BASE, "messages": [FIRST, {**SECOND, "seq": 1}]},
        "boolean_sequence": {**BASE, "messages": [{**FIRST, "seq": True}]},
        "unsupported_kind": {**BASE, "messages": [{**FIRST, "kind": "ignored"}]},
        "float_reading": {**BASE, "messages": [{**FIRST, "reading": 2.5}]},
        "reading_range": {**BASE, "messages": [{**FIRST, "reading": -65537}]},
        "integer_active": {**BASE, "messages": [{**FIRST, "active": 1}]},
        "text_payload": {**BASE, "messages": [{**FIRST, "payload": "00ff"}]},
        "payload_byte_range": {**BASE, "messages": [{**FIRST, "payload": [256]}]},
        "payload_length": {**BASE, "messages": [{**FIRST, "payload": [1] * 9}]},
        "chunk_too_small": {**BASE, "chunk_size": 0},
        "chunk_too_large": {**BASE, "chunk_size": 17},
        "overlapping_duplicate_json": b'{"variant":"complete","variant":"truncate-last"}',
        "binary_as_fixture": bytes.fromhex(WIRE),
        "fixture_byte_bound": b" " * 2049,
    }.items():
        fixture(name, data, 2, {"status": "refused"})

    local = workspace / "two_known_frames_split_across_chunks.json"
    outside = workspace.parent / "outside.json"
    outside.write_bytes(local.read_bytes())
    (workspace / "linked.json").symlink_to(outside)
    (workspace / "hardlinked.json").hardlink_to(outside)
    os.mkfifo(workspace / "fifo.json")
    for name, filename in (
        ("parent_scope_denied", "../outside.json"),
        ("absolute_scope_denied", str(outside)),
        ("symlink_denied", "linked.json"),
        ("hardlink_denied", "hardlinked.json"),
        ("fifo_denied", "fifo.json"),
    ):
        cases[name] = call(wheels, workspace, filename, 2, {"status": "refused"})

    changed = workspace.parent / "changed"
    changed.mkdir()
    artifact = (wheels / WHEEL).read_bytes()
    (changed / WHEEL).write_bytes(artifact[:-1] + bytes([artifact[-1] ^ 1]))
    cases["same_size_wheel_tamper"] = call(changed, workspace, local.name, 2, {
        "status": "refused", "reason": "Expected the exact reviewed MessagePack wheel",
    })
    return cases


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--wheels", type=Path, required=True)
    wheels = parser.parse_args().wheels
    with TemporaryDirectory(prefix="f1-msgpack-probe-") as directory:
        workspace = Path(directory, "approved")
        workspace.mkdir()
        cases = probe(wheels, workspace)
    print(json.dumps({"status": "passed", "cases": cases}, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
