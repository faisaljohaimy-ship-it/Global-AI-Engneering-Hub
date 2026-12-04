# CycloneDX npm inventory gate

[OWASP CycloneDX npm 7.0.1](https://github.com/CycloneDX/cyclonedx-node-npm/releases/tag/v7.0.1) is Apache-2.0 licensed by the CycloneDX contributors. The npm package and immutable GitHub release point to source commit `40ef5b7fc5f7de7e5573fd6304632f131f13efe4`. The registry publishes this [release archive](https://registry.npmjs.org/@cyclonedx/cyclonedx-npm/-/cyclonedx-npm-7.0.1.tgz) with integrity `sha512-ad9Txz9j8cDrdzlqnqiNEu3axHDy/pv3RjnuaYk4sXvtZdl0GMts3TnKOE9ktg+oDHQiYjrIeZgjxkaRDq1nuA==`.

Keep the tool's dedicated installation outside the checkout. Create a new directory named `npm`, create an empty private package, then resolve the pinned release with lifecycle scripts disabled.

```sh
printf '%s\n' '{"private":true,"dependencies":{"@cyclonedx/cyclonedx-npm":"7.0.1"}}' > package.json
npm install --package-lock-only --ignore-scripts --omit=dev --no-fund --no-audit
sha256sum package-lock.json
```

The reviewed lock SHA-256 is `d8e813a1ab7a17e4bd1df06eb592cb5546acc59d8a8d2300208c5cf2d58871cd`. It covers 15 runtime packages with a recorded source, integrity, and license. If the resolution differs, use the saved reviewed lock or review the new resolution before renewing this evidence. Once the checksum matches, install with `npm ci --ignore-scripts --omit=dev --no-fund --no-audit`. Keep upstream notices with the installed packages. The acceptance fixture used Node.js 24.22.3 and npm 11.19.1.

```sh
python3 tools/cyclonedx-npm-inventory/check.py \
  --tool-root "$TOOL_INSTALL_ROOT" --npm-cli "$NPM_CLI" --workspace "$PACKAGE_WORKSPACE" \
  --require-component 'pkg:npm/example@1.2.3'
```

The gate mounts only the authorized `package.json` and `package-lock.json` from the target workspace and generates the CycloneDX 1.7 inventory in an isolated Linux process. It emits the component count and missing requested package URLs without uploading or writing the inventory. Exit 0 meets the requested component contract, exit 1 reports missing components, and exit 2 identifies an unusable setup. Runtime requires Bubblewrap, Python, Node.js, and a reviewed npm CLI. No registry access, lifecycle execution, service account, or API charge is required to check the lockfile.
