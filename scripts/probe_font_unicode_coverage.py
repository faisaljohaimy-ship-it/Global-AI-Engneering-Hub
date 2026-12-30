"""Replay Arabic and Latin coverage criteria on independently generated minimal SFNT inputs."""

import json
from pathlib import Path
import struct
import subprocess
import sys
from tempfile import TemporaryDirectory


def test_font(points, kind=12):
    if kind == 12:
        groups = [struct.pack(">III", value, value, index) for index, value in enumerate(points, 1)]
        subtable = struct.pack(">HHIII", 12, 0, 16 + 12 * len(groups), 0, len(groups)) + b"".join(groups)
        encoding = 10
    else:
        starts = [*points, 0xFFFF]
        size = len(starts)
        power = size.bit_length() - 1
        search = 2 << power
        subtable = struct.pack(">7H", 4, 16 + 8 * size, 0, 2 * size, search, power, 2 * size - search)
        deltas = [(index - point) & 0xFFFF for index, point in enumerate(points, 1)] + [1]
        fields = [*starts, 0, *starts, *deltas, *([0] * size)]
        subtable += struct.pack(f">{len(fields)}H", *fields)
        encoding = 1
    cmap = struct.pack(">HHHHI", 0, 1, 3, encoding, 12) + subtable
    maxp = struct.pack(">IH", 0x00005000, len(points) + 1)
    header = struct.pack(">IHHHH", 0x00010000, 2, 32, 1, 0)
    directory = struct.pack(">4sIII4sIII", b"cmap", 0, 44, len(cmap), b"maxp", 0, 44 + len(cmap), len(maxp))
    return header + directory + cmap + maxp


def main():
    wheel = Path(sys.argv[1])
    tool = Path(__file__).resolve().parents[1] / "tools/fonttools-unicode-cmap/check.py"
    latin, arabic_alif, arabic_lam = 0x41, 0x627, 0x644
    oversized_group = bytearray(test_font((latin,)))
    struct.pack_into(">II", oversized_group, 72, 0, 0x10FFFF)
    cases = (
        ("format_12_mappings", test_font((latin, arabic_alif, arabic_lam)), 0, []),
        ("format_4_mappings", test_font((latin, arabic_alif, arabic_lam), 4), 0, []),
        ("missing_arabic_lam", test_font((latin, arabic_alif)), 1, ["U+0644"]),
        ("truncated_sfnt", b"\x00\x01\x00\x00", 2, None),
        ("oversized_cmap_range", bytes(oversized_group), 2, None),
    )
    reports = {}
    with TemporaryDirectory(prefix="f1-cmap-check-") as folder:
        workspace = Path(folder)

        def run(data, artifact, interpreter=sys.executable):
            (workspace / "synthetic.ttf").write_bytes(data)
            result = subprocess.run(
                [str(interpreter), str(tool), "--wheel", str(artifact), "--workspace", folder,
                 "--font", "synthetic.ttf", "--require", "U+0041", "--require", "U+0627", "--require", "U+0644"],
                capture_output=True, text=True, check=False, timeout=20,
            )
            return result.returncode, json.loads(result.stdout)

        for name, source, expected, missing in cases:
            code, report = run(source, wheel)
            assert code == expected and report.get("missing") == missing, report
            if expected != 2:
                assert report["varlib_present"] is False
            reports[name] = {"exit": code, **report}
        assert reports["oversized_cmap_range"]["reason"] == "cmap mapping count exceeds the limit"

        altered = workspace / "altered.whl"
        content = bytearray(wheel.read_bytes())
        content[0] ^= 1
        altered.write_bytes(content)
        code, report = run(cases[0][1], altered)
        assert code == 2 and report["reason"] == "fontTools wheel does not match the reviewed bytes", report
        reports["altered_artifact"] = {"exit": code, **report}

        venv = workspace / "copied-cpython"
        subprocess.run([sys.executable, "-m", "venv", "--copies", "--without-pip", str(venv)],
                       capture_output=True, check=True, timeout=20)
        copied = venv / "bin/python"
        assert copied.is_file() and not copied.is_symlink()
        identity = subprocess.check_output(
            [str(copied), "-B", "-c", "import json,sys; print(json.dumps([sys.prefix, sys.base_prefix]))"],
            text=True, timeout=10,
        )
        active_prefix, base_prefix = map(Path, json.loads(identity))
        assert active_prefix.resolve() == venv.resolve()
        assert not venv.resolve().is_relative_to(base_prefix.resolve())
        code, report = run(cases[0][1], wheel, copied)
        assert code == 0 and {"exit": code, **report} == reports["format_12_mappings"], report
        reports["copied_virtual_environment"] = {"exit": code, "copied_interpreter": True, **report}
    print(json.dumps({"status": "passed", "fixture": "synthetic TrueType SFNT cmap and maxp tables",
                      "cases": reports}, indent=2))


if __name__ == "__main__":
    main()
