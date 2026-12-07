# parse5 HTML parser diagnostics gate

This gate uses [parse5 8.1.1](https://github.com/inikulin/parse5/releases/tag/v8.1.1) by Ivan Nikulin and contributors, MIT licensed, at signed source commit `8eea616557e806822fea140df955f269fb0c51a1`. The [release archive](https://registry.npmjs.org/parse5/-/parse5-8.1.1.tgz) has integrity `sha512-EcR/6WDcU7b2N3vQSxKALCk9lXGtUMQxXio008OEMBE0kavu/7JLfBEeFPzi43nMqVDSbEn3QCK+BMCc9zO//w==`. The only runtime dependency in the audited resolution was entities 9.0.0, BSD-2-Clause, with integrity `sha512-oJFNDJg3kTPwAD1cNn2+WmUq4wFoo09npc3Ydf1D7ED4smRiWrsKnaLxykrTWgyGEcusc87P5dxlAleol9kpkg==`. Keep licenses with the private installation.

Copy the checked-in manifest and lock to a private runtime directory. The reviewed npm 11.19.1 lock SHA-256 is `b3df78cb316983ce3cea2cec06ec903ffcfb1145a851aa3d2906ac50dc30ea77`. Install directly from the lock with lifecycle scripts disabled.

```sh
cp tools/parse5-html-syntax/package.json tools/parse5-html-syntax/package-lock.json "$TOOL_INSTALL_ROOT/"
cd "$TOOL_INSTALL_ROOT"
sha256sum package-lock.json
npm ci --ignore-scripts --omit=dev --no-fund --no-audit
```

Run the installed gate and its fixture from the F1 checkout.

```sh
node tools/parse5-html-syntax/check.mjs "$TOOL_INSTALL_ROOT" "$WORKSPACE" index.html
node scripts/probe_parse5_html_syntax.mjs "$TOOL_INSTALL_ROOT"
```

The Bubblewrap worker receives one regular UTF-8 HTML file up to 256 KiB through standard input. It has no network, project access, or credentials. It returns the diagnostic count and up to 12 parser error locations without executing scripts, navigating, storing the document, or loading configuration. Exit 0 means no reported syntax errors, exit 1 means parser diagnostics, and exit 2 means the comparison was unavailable. Use browser or accessibility testing to verify visual, interactive, and semantic requirements.
