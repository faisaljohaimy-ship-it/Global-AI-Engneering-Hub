# TrueType Unicode cmap coverage gate

This tool uses the [fontTools 4.69.1](https://github.com/fonttools/fonttools/releases/tag/4.69.1) cmap reader. The official [pure Python wheel](https://files.pythonhosted.org/packages/43/ef/3575cacafe63d7d78b639e815bb3637cd0a66c6365efc5aed636a92cdb12/fonttools-4.69.1-py3-none-any.whl) has SHA-256 `20e9dfac71694d9eeae48bb53c877bdf43b914794d69a769940728a1929cc835`. Upstream source is commit `ff8c937ebb9184b7b6223dcc7ebd006de14927f3`. The wheel retains MIT attribution for Just van Rossum and fontTools contributors and includes notices for external components.

Store the original wheel in a private tool directory. The checker verifies and reads an allowlisted parser subset from the wheel bytes. It stages no variation library, font build tool, plugins, native expansion, or installed Python packages. The reviewed scope physically excludes the module named in the [varLib advisory](https://github.com/fonttools/fonttools/security/advisories/GHSA-768j-98cg-p3fv). The sandbox uses the base Python executable and keeps the invoking virtual environment outside the mount. User packages and site startup are disabled.

```sh
python3 tools/fonttools-unicode-cmap/check.py --wheel "$FONTTOOLS_WHEEL" \
  --workspace "$WORKSPACE" --font font.ttf --require U+0041 --require U+0627 --require U+0644
python3 scripts/probe_font_unicode_coverage.py "$FONTTOOLS_WHEEL"
```

Inputs are standalone TrueType SFNT files up to 512 KiB, with Unicode cmap format 4 or 12. The reader caps the table count and validates subtable bounds and Unicode ranges before decoding. It checks up to 64 distinct scalar values for nonzero, in-range glyph mapping without opening other files or using the network. This check concerns stored mappings. Shaping and rendering need their own browser or typography evidence.
