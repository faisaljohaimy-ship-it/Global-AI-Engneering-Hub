"""Read the Unicode cmap with the selected fontTools parser modules."""

import json
from pathlib import Path
import struct
import sys


MAX_TABLES = 64
MAX_MAPPINGS = 131_072
VERSION = "4.69.1"
PRIORITY = ((3, 10), (0, 6), (0, 4), (3, 1), (0, 3), (0, 2), (0, 1), (0, 0))


class GlyphSlots:
    def __init__(self, count):
        self.count = count

    def getGlyphNameMany(self, indexes):
        return ["mapped" if 0 < index < self.count else ".notdef" for index in indexes]


def tables(raw):
    if len(raw) < 12 or raw[:4] != b"\x00\x01\x00\x00":
        raise ValueError("expected a standalone TrueType SFNT")
    table_count = struct.unpack_from(">H", raw, 4)[0]
    header_end = 12 + 16 * table_count
    if not 1 <= table_count <= MAX_TABLES or header_end > len(raw):
        raise ValueError("invalid SFNT directory bounds")
    result = {}
    for tag, _, position, length in struct.iter_unpack(">4sIII", raw[12:header_end]):
        if position < header_end or position + length > len(raw) or tag in result:
            raise ValueError("invalid SFNT table bounds")
        if tag in {b"cmap", b"maxp"}:
            result[tag] = raw[position:position + length]
    if len(result.get(b"cmap", b"")) < 4 or len(result.get(b"maxp", b"")) < 6:
        raise ValueError("SFNT lacks a usable cmap or maxp table")
    return result[b"cmap"], struct.unpack_from(">H", result[b"maxp"], 4)[0]


def unicode_subtable(cmap):
    version, count = struct.unpack_from(">HH", cmap)
    directory_end = 4 + 8 * count
    if version != 0 or not 1 <= count <= MAX_TABLES or directory_end > len(cmap):
        raise ValueError("invalid cmap table directory")
    supported = {}
    for platform, encoding, offset in struct.iter_unpack(">HHI", cmap[4:directory_end]):
        if not directory_end <= offset <= len(cmap) - 2:
            raise ValueError("invalid cmap subtable offset")
        kind = struct.unpack_from(">H", cmap, offset)[0]
        if kind in (4, 12) and (platform, encoding) in PRIORITY:
            supported.setdefault((platform, encoding), (kind, offset))
    for identity in PRIORITY:
        if identity in supported:
            kind, offset = supported[identity]
            length_format, length_offset = (">H", 2) if kind == 4 else (">I", 4)
            length = struct.unpack_from(length_format, cmap, offset + length_offset)[0]
            if offset + length > len(cmap):
                raise ValueError("invalid cmap subtable length")
            return kind, cmap[offset:offset + length]
    raise ValueError("no supported Unicode cmap format 4 or 12")


def check_ranges(kind, data):
    if kind == 4:
        segment_bytes = struct.unpack_from(">H", data, 6)[0]
        if not segment_bytes or segment_bytes % 2 or len(data) % 2 or len(data) < 16 + 4 * segment_bytes:
            raise ValueError("invalid cmap format 4 segments")
        ends = [end for end, in struct.iter_unpack(">H", data[14:14 + segment_bytes])]
        starts = [start for start, in struct.iter_unpack(">H", data[16 + segment_bytes:16 + 2 * segment_bytes])]
        ranges = zip(starts, ends)
        limit = 0xFFFF
    else:
        count = struct.unpack_from(">I", data, 12)[0]
        if len(data) != 16 + 12 * count:
            raise ValueError("invalid cmap format 12 ranges")
        ranges = ((start, end) for start, end, _ in struct.iter_unpack(">III", data[16:]))
        limit = 0x10FFFF
    previous = -1
    total = 0
    for start, end in ranges:
        if not previous < start <= end <= limit:
            raise ValueError("overlapping or invalid Unicode cmap range")
        total += end - start + 1
        previous = end
    if total > MAX_MAPPINGS:
        raise ValueError("cmap mapping count exceeds the limit")


def main():
    if Path("/runtime/fontTools/varLib").exists():
        raise ValueError("font variation modules are outside the admitted runtime")
    sys.path.insert(0, "/runtime")
    from fontTools import version
    from fontTools.ttLib import TTLibError
    from fontTools.ttLib.tables._c_m_a_p import CmapSubtable

    if version != VERSION:
        raise ValueError("unexpected fontTools version")
    raw = sys.stdin.buffer.read()
    required = [int(codepoint, 16) for codepoint in sys.argv[1:]]
    try:
        cmap, count = tables(raw)
        if not count:
            raise ValueError("font lacks glyph slots")
        kind, selected = unicode_subtable(cmap)
        check_ranges(kind, selected)
        parsed = CmapSubtable.newSubtable(kind)
        parsed.decompile(selected, GlyphSlots(count))
    except (TTLibError, AssertionError, IndexError, KeyError, OverflowError, struct.error) as error:
        raise ValueError("invalid TrueType Unicode mapping") from error
    missing = [f"U+{point:04X}" for point in required if parsed.cmap.get(point) != "mapped"]
    print(json.dumps({
        "status": "missing-codepoints" if missing else "covered",
        "version": VERSION, "cmap_format": kind, "required": len(required), "missing": missing,
        "varlib_present": False,
    }))
    return 1 if missing else 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (ImportError, OSError, UnicodeError, ValueError) as error:
        print(json.dumps({"status": "refused", "reason": str(error)}))
        sys.exit(2)
