# FSFE REUSE source attribution gate

The gate uses [FSFE REUSE 6.2.0](https://github.com/fsfe/reuse-tool/releases/tag/v6.2.0) and REUSE Specification 3.3. Free Software Foundation Europe and other contributors publish the source at signed commit `a1bb792acda6fd0724936b4ebbdbc8eceb9c0459`. The tool's program is GPL-3.0-or-later. Its package also contains material under Apache-2.0, CC0-1.0, and CC-BY-SA-4.0. The separate private runtime keeps the upstream source archive and license texts.

Use an authorized [PyPI source archive](https://files.pythonhosted.org/packages/05/35/298d9410b3635107ce586725cdfbca4c219c08d77a3511551f5e479a78db/reuse-6.2.0.tar.gz). The SHA-256 is `4feae057a2334c9a513e6933cdb9be819d8b822f3b5b435a36138bd218897d23`. Create a private tool root outside source control. For a Linux x86-64 Python 3.12 installation, copy the reviewed [dependency hashes](dependencies.txt), whose SHA-256 is `1cee2162ce2a28cfb1a56bf8eacae37525a419863fe00a5b38922e6b5b5b5fc5`. Verify the archive and dependency file before running the following commands.

```sh
mkdir -p "$TOOL_INSTALL_ROOT/src" "$TOOL_INSTALL_ROOT/site" "$TOOL_INSTALL_ROOT/notices"
cp "$REUSE_ARCHIVE" "$TOOL_INSTALL_ROOT/reuse-6.2.0.tar.gz"
cp tools/fsfe-reuse-attribution/dependencies.txt "$TOOL_INSTALL_ROOT/dependencies.txt"
tar -xzf "$TOOL_INSTALL_ROOT/reuse-6.2.0.tar.gz" --strip-components=2 -C "$TOOL_INSTALL_ROOT/src" reuse-6.2.0/src/reuse
tar -xzf "$TOOL_INSTALL_ROOT/reuse-6.2.0.tar.gz" --strip-components=1 -C "$TOOL_INSTALL_ROOT/notices" reuse-6.2.0/LICENSES
uv pip install --only-binary :all: --require-hashes --target "$TOOL_INSTALL_ROOT/site" -r "$TOOL_INSTALL_ROOT/dependencies.txt"
python3 tools/fsfe-reuse-attribution/check.py --tool-root "$TOOL_INSTALL_ROOT" --workspace "$SOURCE_EXPORT"
```

The gate requires Bubblewrap and system libmagic. It checks a source export read-only without network, account access, or lifecycle scripts. Use an export containing the exact files to review, including required license and attribution records. Git and Mercurial are unavailable to the linter, so ignored files and extra working-tree files should be excluded when preparing the export. The gate reports the version, file count, and lint findings. Paths under `/source` refer to files within the export. Exit 0 passes, exit 1 indicates missing or invalid attribution, and exit 2 indicates a runtime failure.
