"""Observe structural QR invariants for two fixed in-memory data strings."""

from hashlib import sha256
from importlib.metadata import version
import json
from pathlib import Path
import re
import sys


FIXTURES = {"alpha": b"F1 ALPHA", "beta": b"F1 BETA"}
FINDER = (
    "1111111",
    "1000001",
    "1011101",
    "1011101",
    "1011101",
    "1000001",
    "1111111",
)
BORDER = 4
CORE_SIZE = 21
FORMAT_WORD = 0x5E7C


def unique_keys(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate QR contract member")
        result[key] = value
    return result


def validate(request):
    if not isinstance(request, dict) or set(request) != {"fixture", "expected_sha256"}:
        raise ValueError("Expected a fixture identifier and a matrix digest")
    name, digest = request["fixture"], request["expected_sha256"]
    if not isinstance(name, str) or name not in FIXTURES:
        raise ValueError("Expected alpha or beta synthetic fixture")
    if not isinstance(digest, str) or not re.fullmatch(r"[0-9a-f]{64}", digest):
        raise ValueError("Expected a lowercase SHA-256 digest")
    return name, digest


def format_words(core):
    vertical = [(row, 8) for row in (*range(6), 7, 8, *range(14, 21))]
    horizontal = [(8, column) for column in (*range(20, 12, -1), 7, *range(5, -1, -1))]
    return [sum(int(core[row][col]) << bit for bit, (row, col) in enumerate(positions))
            for positions in (vertical, horizontal)]


def inspect(matrix):
    size = CORE_SIZE + 2 * BORDER
    if len(matrix) != size or any(len(row) != size for row in matrix):
        return {"dimensions": False}
    if not all(type(cell) is bool for row in matrix for cell in row):
        return {"dimensions": True, "boolean_modules": False}
    core = [row[BORDER:-BORDER] for row in matrix[BORDER:-BORDER]]
    corners = ((0, 0), (0, 14), (14, 0))
    finder_count = sum(
        tuple("".join("1" if point else "0" for point in core[row + step][col:col + 7])
              for step in range(7)) == FINDER
        for row, col in corners
    )
    quiet = all(
        not cell for row, line in enumerate(matrix) for col, cell in enumerate(line)
        if row < BORDER or col < BORDER or row >= size - BORDER or col >= size - BORDER
    )
    timing = all(core[6][i] is (i % 2 == 0) and core[i][6] is (i % 2 == 0)
                 for i in range(8, 13))
    return {
        "dimensions": True,
        "boolean_modules": True,
        "quiet_zone": quiet,
        "finder_patterns": finder_count == 3,
        "timing_patterns": timing,
        "format_words": format_words(core) == [FORMAT_WORD, FORMAT_WORD],
        "fixed_dark_module": core[13][8] is True,
    }


def measure(name, expected):
    from qrcode import ERROR_CORRECT_M, QRCode
    from qrcode.util import MODE_ALPHA_NUM, QRData

    code = QRCode(version=1, error_correction=ERROR_CORRECT_M, box_size=1,
                  border=BORDER, mask_pattern=2)
    code.add_data(QRData(FIXTURES[name], mode=MODE_ALPHA_NUM), optimize=0)
    code.make(fit=False)
    matrix = code.get_matrix()
    invariants = inspect(matrix)
    digest = sha256(b"".join(bytes(row) for row in matrix)).hexdigest()
    render_backend_imported = any(
        key in {"PIL", "png"} or key.startswith(("PIL.", "png."))
        for key in sys.modules
    )
    matched = all(invariants.values()) and digest == expected and not render_backend_imported
    return (0 if matched else 1), {
        "status": "matched" if matched else "matrix-mismatch",
        "fixture": name,
        "version": version("qrcode"),
        "qr_version": code.version,
        "error_correction": "M",
        "mask_pattern": code.mask_pattern,
        "matrix_size": len(matrix),
        "quiet_zone_width": BORDER,
        "matrix_sha256": digest,
        "invariants": invariants,
        "render_backend_imported": render_backend_imported,
    }


def main():
    sys.path.insert(0, str(Path.cwd() / sys.argv[1]))
    try:
        request = json.loads(Path("request.json").read_text(encoding="utf-8"),
                             object_pairs_hook=unique_keys)
        code, report = measure(*validate(request))
    except (ValueError, RecursionError) as error:
        code, report = 2, {"status": "refused", "reason": str(error)}
    print(json.dumps(report))
    return code


if __name__ == "__main__":
    raise SystemExit(main())
