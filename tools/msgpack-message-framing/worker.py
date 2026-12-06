"""Check a fixed typed batch through the actual MessagePack incremental decoder."""

from hashlib import sha256
from importlib.metadata import version
from itertools import accumulate
import json
import socket
import sys


VERSION = "1.2.4"
MARKER = "f1-msgpack-message-framing-v1"


def distinct_pairs(pairs):
    result = dict(pairs)
    if len(pairs) != len(result):
        raise ValueError("Duplicate JSON fixture member")
    return result


def bounded_int(value, minimum, maximum):
    return type(value) is int and minimum <= value <= maximum


def row_from(fields):
    if not isinstance(fields, dict) or set(fields) != {"seq", "kind", "reading", "active", "payload"}:
        raise ValueError("Expected a fixed synthetic message")
    seq, kind, reading, active, payload = (fields[key] for key in ("seq", "kind", "reading", "active", "payload"))
    if (not bounded_int(seq, 0, 65536) or kind not in ("sample", "event")
            or (reading is not None and not bounded_int(reading, -65536, 65536))
            or type(active) is not bool or not isinstance(payload, list) or len(payload) > 8
            or not all(bounded_int(byte, 0, 255) for byte in payload)):
        raise ValueError("Expected bounded typed message fields")
    return seq, kind, reading, active, bytes(payload)


def fixture_from(data):
    document = json.loads(data.decode("utf-8"), object_pairs_hook=distinct_pairs)
    if (not isinstance(document, dict) or set(document) != {"synthetic_fixture", "chunk_size", "variant", "messages"}
            or document["synthetic_fixture"] != MARKER or not bounded_int(document["chunk_size"], 1, 16)
            or document["variant"] not in ("complete", "truncate-last")
            or not isinstance(document["messages"], list) or not 1 <= len(document["messages"]) <= 4):
        raise ValueError("Expected a marked and bounded synthetic batch")
    rows = [row_from(message) for message in document["messages"]]
    if any(left[0] >= right[0] for left, right in zip(rows, rows[1:])):
        raise ValueError("Expected strictly increasing sequence numbers")
    return rows, document["chunk_size"], document["variant"]


def consume(Unpacker, encoded, chunk_size, expected_offsets):
    reader = Unpacker(raw=False, use_list=False, strict_map_key=True, max_buffer_size=256,
                      max_str_len=6, max_bin_len=8, max_array_len=5, max_map_len=0, max_ext_len=0)
    offsets = []
    decoded = []
    per_chunk = []
    for start in range(0, len(encoded), chunk_size):
        chunk = encoded[start:start + chunk_size]
        reader.feed(chunk)
        for row in reader:
            decoded.append(row)
            offsets.append(reader.tell())
        visible_frames = sum(offset <= start + len(chunk) for offset in expected_offsets)
        if offsets != expected_offsets[:visible_frames]:
            raise RuntimeError("Unexpected decoder boundary or premature message")
        per_chunk.append(len(decoded))
    return decoded, offsets, per_chunk


def typed_equal(observed, expected):
    if type(observed) is not tuple or observed != expected:
        return False
    return tuple(map(type, observed)) == tuple(map(type, expected))


def wire_replay(rows, chunk_size, variant):
    if {name for _, name in socket.if_nameindex()} != {"lo"}:
        raise RuntimeError("Expected an isolated loopback-only network namespace")
    sys.path.insert(0, sys.argv[1])
    from msgpack import Packer, Unpacker

    if version("msgpack") != VERSION or {Packer.__module__, Unpacker.__module__} != {"msgpack.fallback"}:
        raise RuntimeError("Unexpected MessagePack version or backend")
    packer = Packer(use_bin_type=True)
    data_frames = [packer.pack(row) for row in rows]
    full_wire = b"".join(data_frames)
    expected_offsets = list(accumulate(map(len, data_frames)))
    wire = full_wire if variant == "complete" else full_wire[:-1]
    decoded, offsets, per_chunk = consume(Unpacker, wire, chunk_size, expected_offsets)
    if not all(typed_equal(observed, expected) for observed, expected in zip(decoded, rows)):
        raise RuntimeError("Decoded message differs in value or type")
    if b"".join(packer.pack(row) for row in decoded) != wire[:offsets[-1] if offsets else 0]:
        raise RuntimeError("Decoded messages did not reproduce their wire bytes")

    remaining = len(wire) - (offsets[-1] if offsets else 0)
    complete = len(decoded) == len(rows) and remaining == 0
    if complete != (variant == "complete"):
        raise RuntimeError("Unexpected final frame result")
    return (0 if complete else 1), {
        "status": "matched" if complete else "incomplete-final-frame",
        "msgpack": VERSION,
        "backend": "msgpack.fallback",
        "network_interfaces": ["lo"],
        "wire_bytes": len(wire),
        "wire_sha256": sha256(wire).hexdigest(),
        "wire_hex": wire.hex(),
        "consumed_offsets": offsets,
        "complete_frames_per_chunk": per_chunk,
        "unconsumed_bytes": remaining,
        "messages": [{"seq": seq, "kind": kind, "reading": reading, "active": active, "payload_hex": payload.hex()}
                     for seq, kind, reading, active, payload in decoded],
    }


def main():
    try:
        code, report = wire_replay(*fixture_from(sys.stdin.buffer.read(2049)))
    except (ValueError, RecursionError):
        code, report = 2, {"status": "refused", "reason": "Invalid or out-of-scope synthetic message batch"}
    print(json.dumps(report, sort_keys=True))
    return code


if __name__ == "__main__":
    raise SystemExit(main())
