# PNG alpha and pixel dimension gate

This tool uses [LodePNG 20261102](https://github.com/lvandeve/lodepng/tree/079d5f920f602d306fef17e3edeb5810d82c9e55) by Lode Vandevenne, Zlib licensed. Keep the upstream notice with the private source directory. The integration builds the exact upstream PNG decoder with the encoder, direct disk access, ancillary decoding, and C++ features disabled.

| Official source file | SHA-256 |
|---|---|
| [lodepng.cpp](https://raw.githubusercontent.com/lvandeve/lodepng/079d5f920f602d306fef17e3edeb5810d82c9e55/lodepng.cpp) | `32cdd7a395b5476a3fe4615305a99066dc4d37aaea6988643cca8b4eccc352cc` |
| [lodepng.h](https://raw.githubusercontent.com/lvandeve/lodepng/079d5f920f602d306fef17e3edeb5810d82c9e55/lodepng.h) | `a49b98b45ea603a05e2a77bd6b0320e7535a9c6e18aef8ce904692a3e02b87ab` |
| [LICENSE](https://raw.githubusercontent.com/lvandeve/lodepng/079d5f920f602d306fef17e3edeb5810d82c9e55/LICENSE) | `bdafa318b8e637d600ca1b60545e894881977a16a16b74809c95e805701621e3` |

Verify the three files before compiling. The reviewed Linux x86-64 build used Debian GCC 14.2.0 and links only libc. The Python runner verifies the binary SHA-256 `0c42d758ba63aa41e0e8cecb1d7c0451e0222bf9cd681c4485d5a571781310ec`.

```sh
gcc -std=c99 -O2 -Wall -Wextra -Werror -Wl,--build-id=none \
  -DLODEPNG_NO_COMPILE_CPP -DLODEPNG_NO_COMPILE_DISK \
  -DLODEPNG_NO_COMPILE_ANCILLARY_CHUNKS -DLODEPNG_NO_COMPILE_ENCODER \
  -I "$LODEPNG_SOURCE" -x c "$LODEPNG_SOURCE/lodepng.cpp" tools/lodepng-alpha-contract/decoder.c \
  -o "$DECODER"
python3 tools/lodepng-alpha-contract/check.py --binary "$DECODER" \
  --workspace "$WORKSPACE" --image icon.png --width 128 --height 128
python3 scripts/probe_png_alpha_dimension.py "$DECODER"
```

The gate accepts only noninterlaced 8-bit RGBA PNG with at most 256 KiB of source bytes and a maximum of 1024 by 1024 pixels. Decoding is isolated from the workspace, with no network and a fixed decompressed scanline limit. At least one fully transparent pixel and one visible pixel are required. Exit 0 meets dimensions and alpha criteria, exit 1 identifies a mismatched condition, and exit 2 refuses an unusable image or setup.
