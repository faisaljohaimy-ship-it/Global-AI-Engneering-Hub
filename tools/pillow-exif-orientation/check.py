"""Check expected EXIF orientation on a generated, bounded JPEG fixture."""

import argparse
import io
import json
import os
from pathlib import Path
import stat


VERSION = "13.0.0"
JPEG_TURBO = "3.2.0"
MAX_BYTES = 2048
COLORS = {
    "red": (200, 35, 35),
    "green": (35, 200, 35),
    "blue": (35, 35, 200),
    "yellow": (200, 200, 35),
}


def distinct_keys(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("repeated fixture key")
        result[key] = value
    return result


def load_fixture(workspace, path):
    parts = path.parts
    if path.is_absolute() or not parts or ".." in parts or path.suffix != ".json":
        raise ValueError("expected a relative JSON fixture under the authorized workspace")
    directories = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    directory = os.open(workspace, directories)
    try:
        for name in parts[:-1]:
            child = os.open(name, directories, dir_fd=directory)
            os.close(directory)
            directory = child
        flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
        with os.fdopen(os.open(parts[-1], flags, dir_fd=directory), "rb") as source:
            info = os.fstat(source.fileno())
            if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_size > MAX_BYTES:
                raise ValueError("expected a regular, single-link fixture up to 2048 bytes")
            content = source.read(MAX_BYTES + 1)
    finally:
        os.close(directory)
    if len(content) > MAX_BYTES:
        raise ValueError("fixture grew beyond 2048 bytes")
    fixture = json.loads(content.decode("utf-8"), object_pairs_hook=distinct_keys)
    if not isinstance(fixture, dict) or set(fixture) != {
        "size", "orientation", "expected_size", "expected_corners",
    }:
        raise ValueError("expected only the synthetic JPEG geometry and orientation fields")
    for key in ("size", "expected_size"):
        size = fixture[key]
        if (not isinstance(size, list) or len(size) != 2
                or any(type(axis) is not int or not 16 <= axis <= 128 for axis in size)):
            raise ValueError("expected two integer axes in 16–128")
    orientation = fixture["orientation"]
    if type(orientation) is not int or not 1 <= orientation <= 8:
        raise ValueError("expected an EXIF orientation integer in 1–8")
    corners = fixture["expected_corners"]
    if (not isinstance(corners, list) or len(corners) != 4
            or any(not isinstance(color, str) for color in corners) or set(corners) != set(COLORS)):
        raise ValueError("expected the four distinct corner names in output order")
    return fixture


def observed_color(pixel):
    for name, color in COLORS.items():
        if max(abs(actual - target) for actual, target in zip(pixel, color, strict=True)) <= 12:
            return name
    raise ValueError("the reviewed JPEG profile did not preserve a synthetic corner marker")


def evaluate(fixture):
    from PIL import Image, ImageOps, __version__, features

    if __version__ != VERSION or features.version_feature("libjpeg_turbo") != JPEG_TURBO:
        raise ValueError("expected the pinned Pillow and libjpeg-turbo versions")
    width, height = fixture["size"]
    middle_x, middle_y = width // 2, height // 2
    # Distinct corner markers reveal wrong rotation direction even on square images.
    buffer = io.BytesIO()
    with Image.new("RGB", (width, height)) as image:
        boxes = (
            (0, 0, middle_x, middle_y), (middle_x, 0, width, middle_y),
            (0, middle_y, middle_x, height), (middle_x, middle_y, width, height),
        )
        for box, color in zip(boxes, COLORS.values(), strict=True):
            image.paste(color, box)
        exif = image.getexif()
        exif[274] = fixture["orientation"]
        image.save(buffer, format="JPEG", exif=exif, quality=95, subsampling=0)
    buffer.seek(0)
    with Image.open(buffer, formats=["JPEG"]) as encoded:
        if encoded.size != (width, height) or encoded.getexif().get(274) != fixture["orientation"]:
            raise ValueError("synthetic JPEG metadata round-trip disagrees with the fixture")
        with ImageOps.exif_transpose(encoded) as corrected:
            out_x, out_y = corrected.size
            points = ((2, 2), (out_x - 3, 2), (2, out_y - 3), (out_x - 3, out_y - 3))
            size = list(corrected.size)
            corners = [observed_color(corrected.getpixel(point)) for point in points]
            orientation_after = corrected.getexif().get(274)
    if fixture["orientation"] != 1 and orientation_after is not None:
        raise ValueError("the applied orientation remains in the corrected image metadata")
    matched = size == fixture["expected_size"] and corners == fixture["expected_corners"]
    return (0 if matched else 1), {
        "status": "passed" if matched else "geometry-mismatch",
        "version": VERSION,
        "orientation": fixture["orientation"],
        "orientation_after": orientation_after,
        "size": size,
        "corners": corners,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("workspace", type=Path)
    parser.add_argument("fixture", type=Path)
    args = parser.parse_args()
    try:
        code, result = evaluate(load_fixture(args.workspace, args.fixture))
    except (ImportError, OSError, RecursionError, ValueError) as error:
        parser.error(str(error))
    print(json.dumps(result, sort_keys=True))
    return code


if __name__ == "__main__":
    raise SystemExit(main())
