# Pixelmatch screenshot gate

Run the gate in a read-only, offline process with two PNGs in an authorized local image workspace. It accepts non-interlaced PNGs up to 8 MiB and 4 Mi pixels per screenshot and compares equal dimensions. It emits JSON counts with no image export. Exit 0 meets the pixel budget, exit 1 exceeds it, and exit 2 means the input or setup is unusable.

The wrapper uses the [Mapbox Pixelmatch 8.0.0 release](https://github.com/mapbox/pixelmatch/releases/tag/v8.0.0), commit `bddb61314b2db3ad7e6f1ec57b38bf2dbae81184`. Pixelmatch is ISC licensed, Copyright © 2025 Mapbox. Its PNG decoder is pngjs 7.0.0, MIT licensed, Copyright © 2015 Luke Page and contributors, based on work Copyright © 2012 Kuba Niegowski. Upstream code is installed in a dedicated tool directory, with the upstream licenses kept in the packages. This checkout includes the bounded runner and its synthetic test.

An authorized one-time setup can fetch the two exact release archives from the npm registry. Compare their SRI values to the table before unpacking or installing them. Disable npm lifecycle scripts. Keep the tool directory and screenshots outside the checkout. The comparison itself requires no network, secrets, service account, or API charges.

| Package | Release archive | SHA-512 SRI |
|---|---|---|
| pixelmatch 8.0.0 | [npm](https://registry.npmjs.org/pixelmatch/-/pixelmatch-8.0.0.tgz) | `sha512-cIqOLfh5k52us715qf3B3+kTOxZv+WDv77HN7xokLScYQGYQHi4m/ynoDIPpvF2LvCyUJGyvzY64i0QCXtzu1g==` |
| pngjs 7.0.0 | [npm](https://registry.npmjs.org/pngjs/-/pngjs-7.0.0.tgz) | `sha512-LKWqWJRhstyYo9pGvgor/ivk2w94eSjE3RGVuzLGlr3NmD8bf7RcYGze1mNdEHRP6TRP6rMuDHk5t44hnTRyow==` |

Print the SRI for a downloaded `ARCHIVE` with the command below. Use the verified archives as local-file dependencies in the private npm directory.

```sh
printf 'sha512-%s\n' "$(openssl dgst -sha512 -binary "$ARCHIVE" | openssl base64 -A)"
npm install --ignore-scripts --save-exact --omit=dev --prefix "$TOOL_INSTALL_ROOT" "$PIXELMATCH_ARCHIVE" "$PNGJS_ARCHIVE"
node tools/pixelmatch/diff.mjs "$TOOL_INSTALL_ROOT" "$IMAGE_WORKSPACE" baseline.png current.png 0
```

Use the [screenshot drift skill](../../skills/screenshot-drift-review/SKILL.md) to capture the browser baselines and repeat the isolated acceptance fixture.
