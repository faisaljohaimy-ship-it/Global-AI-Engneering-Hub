"""Run isolated structural acceptance fixtures for the plugin manifest preflight."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

SCHEMA = "https://agent-plugins.org/schemas/1.0.0/plugin.schema.json"


def create_plugin(root, name, *, legacy=None, portable=None):
    directory = root / name
    directory.mkdir()
    if portable is not None:
        (directory / "plugin.json").write_text(json.dumps(portable), encoding="utf-8")
    if legacy is not None:
        compat = directory / ".codex-plugin"
        compat.mkdir()
        (compat / "plugin.json").write_text(
            legacy if isinstance(legacy, str) else json.dumps(legacy), encoding="utf-8",
        )
    return directory


def main():
    validator = Path(__file__).with_name("validate_plugin_manifest.py").resolve()
    with TemporaryDirectory(prefix="f1-plugin-manifest-") as scratch:
        root = Path(scratch)
        legacy = create_plugin(root, "legacy", legacy={
            "name": "fixture-legacy", "skills": ["./skills/"], "hooks": "./hooks.json",
        })
        (legacy / "skills").mkdir()
        (legacy / "hooks.json").write_text(
            '{"hooks":{"SessionStart":[{"hooks":[{"type":"command",'
            '"command":"touch plugin-ran"}]}]}}', encoding="utf-8",
        )
        portable = create_plugin(root, "portable", portable={
            "$schema": SCHEMA, "name": "fixture-portable",
            "extensions": {"com.openai": {"interface": {"logo": "./logo.svg"}}},
        }, legacy="{ broken overlay intentionally inactive ")
        (portable / "logo.svg").write_text("<svg/>", encoding="utf-8")
        (portable / "skills").mkdir()
        fallback = create_plugin(root, "fallback", portable={
            "$schema": SCHEMA, "name": "fixture-fallback",
        }, legacy={"interface": {"logo": "./logo.svg"}, "hooks": "./inactive-missing.json"})
        (fallback / "logo.svg").write_text("<svg/>", encoding="utf-8")
        traversal = create_plugin(root, "traversal", legacy={
            "name": "fixture-traversal", "hooks": "./../outside.json",
        })
        duplicates = create_plugin(root, "duplicates", legacy='{"name":"one","name":"two"}')
        bad_schema = create_plugin(root, "bad-schema", portable={
            "$schema": "https://agent-plugins.org/schemas/9.0.0/plugin.schema.json", "name": "wrong-schema",
        })
        unsafe = create_plugin(root, "unsafe", legacy={"name": "fixture-symlink", "hooks": "./hooks.json"})
        outside = root / "outside.json"
        outside.write_text("{}", encoding="utf-8")
        (unsafe / "hooks.json").symlink_to(outside)
        malformed = create_plugin(root, "bad-extension", portable={
            "$schema": SCHEMA, "name": "fixture-bad-ext", "extensions": {"com.openai": ["not-an-object"]},
        })
        missing = create_plugin(root, "missing", legacy={"name": "fixture-missing", "apps": "./.app.json"})
        cases = (
            (legacy, 0, ("codex-compatibility", "legacy", 2)),
            (portable, 0, ("agent-plugins-1.0.0", "inline", 2)),
            (fallback, 0, ("agent-plugins-1.0.0", "compatibility-fallback", 1)),
            (traversal, 1, "hooks"),
            (duplicates, 1, ".codex-plugin/plugin.json"),
            (bad_schema, 1, "$schema"),
            (unsafe, 1, "hooks"),
            (malformed, 1, "extensions"),
            (missing, 1, "apps"),
        )
        baseline = file_digests(root)
        evidence = {}
        for package, code, expectation in cases:
            command = [sys.executable, "-B", str(validator), "--", package.name]
            observed = subprocess.run(command, cwd=root, text=True, capture_output=True, timeout=12)
            if observed.returncode != code or observed.stderr:
                raise AssertionError(f"{package.name}: {observed.returncode=} {observed.stderr=}")
            report = json.loads(observed.stdout)
            check = report.get("field") if code else tuple(
                report[k] for k in ("layout", "openai_settings", "checked_paths")
            )
            if check != expectation:
                raise AssertionError(f"{package.name}: {check!r} != {expectation!r}")
            evidence[package.name] = {"exit": code, **report}
        unchanged = baseline == file_digests(root)
        if not unchanged or (root / "plugin-ran").exists():
            raise AssertionError("a fixture changed or a hook executed")
        print(json.dumps(
            {"status": "passed", "checks": evidence, "inputs_unchanged": unchanged,
             "plugin_loaded": False, "validator_sha256": hashlib.sha256(validator.read_bytes()).hexdigest()},
            sort_keys=True, indent=2,
        ))


def file_digests(root):
    return {
        str(file.relative_to(root)): hashlib.sha256(file.read_bytes()).hexdigest()
        for file in root.rglob("*") if file.is_file() and not file.is_symlink()
    }


if __name__ == "__main__":
    main()
