# Autoprefixer browser target gate

Use [Autoprefixer 10.7.1](https://github.com/postcss/autoprefixer/releases/tag/10.7.1) from signed source commit `00c2c833e433b245f8d338101bfb52d8cda819d9`, MIT licensed by Andrey Sitnik and contributors. The [npm release archive](https://registry.npmjs.org/autoprefixer/-/autoprefixer-10.7.1.tgz) has integrity `sha512-31gytPEDUG/d6BMWYKP32EyyLmA0fxcR1sRuLsaOXrxq4qNVFcRLx9SUuWRqqoNzpynlxcyDHvCuOMjnWNJ9mQ==`. The reviewed dependency lock has SHA-256 `b754c5cd7cfc1ed7cbdb617697e9aaa917276446cd012a315453304481c6311f`. It includes PostCSS 8.5.34 and the exact local browser support data. Keep third-party license notices with the private installation.

Copy the reviewed tool package manifest and lock to the private tool installation, then install without dependency lifecycle scripts.

```sh
cp tools/autoprefixer-target-review/package.json tools/autoprefixer-target-review/package-lock.json "$TOOL_INSTALL_ROOT"
npm ci --prefix "$TOOL_INSTALL_ROOT" --ignore-scripts --omit=dev --no-fund --no-audit
python3 tools/autoprefixer-target-review/check.py --tool-root "$TOOL_INSTALL_ROOT" \
  --workspace "$WORKSPACE" --source ui.css --target 'safari 13' --require-property=-webkit-appearance
```

The gate reads a single regular UTF-8 stylesheet up to 256 KiB and an explicit browser name and version. It runs the fixed transformation in Bubblewrap with no network or project configuration. It emits the number of declarations of the requested property. Exit 0 means the property is present, exit 1 means it is absent, and exit 2 means setup or source failure. Use the actual browser or device for rendering claims.
