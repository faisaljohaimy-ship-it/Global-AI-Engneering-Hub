# Pillow EXIF orientation contract

This checks width, height, and corner placement after Pillow applies EXIF orientation. The input is a small synthetic JSON description. The checker constructs an RGB JPEG with distinct color quadrants, encodes it in memory, reads it back, and applies `ImageOps.exif_transpose`. For orientations 2–8 it also confirms that applying the orientation clears the corresponding EXIF tag. The checker reads only the named JSON fixture under its authorized workspace, up to 2 KiB.

For example, orientation 6 rotates a 33 by 21 fixture clockwise.

```json
{
  "size": [33, 21],
  "orientation": 6,
  "expected_size": [21, 33],
  "expected_corners": ["blue", "red", "yellow", "green"]
}
```

Use the exact wheel pinned in `requirements.lock` with CPython 3.13 on Debian 13 x86-64. The reviewed wheel bundles libjpeg-turbo 3.2.0. Verify the wheel hash and the runtime manifest before execution. These acceptance results cover generated JPEGs and current pinned library bytes. The native review records host advisory debt and the codec paths used in the test.

From an installed, no-network sandbox with read-only sources and a private writable temporary directory, run the contract.

```sh
/path/to/reviewed-venv/bin/python -I -B tools/pillow-exif-orientation/check.py WORKSPACE fixture.json
```

Run the acceptance probe from the same sandbox.

```sh
/path/to/reviewed-venv/bin/python -I -B scripts/probe_pillow_exif_orientation.py
```

The code uses Pillow under MIT-CMU. Its original terms and the native notices are included with the publisher wheel. [Upstream license](https://github.com/python-pillow/Pillow/blob/293218ad059d994baf1777d882911bed6a49704a/LICENSE) · [Pillow 13.0.0 release](https://pypi.org/project/Pillow/13.0.0/)
