"""Prove targeted grammar decisions and refusal paths through the no-network launcher."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import tempfile
import time

BASE = Path(__file__).resolve().parents[1]
TOOL = BASE / "tools/cpython-syntax-compat"
MATCH = b"match value:\n    case 1:\n        pass\n"
TYPE_ALIAS = b"type IntOrText = int | str\n"


def observe(name, source, target, expected, status, launcher=None):
    started = time.perf_counter()
    process = subprocess.run(
        ["/bin/sh", launcher or TOOL / "run.sh", "--target", target], input=source,
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=False, timeout=9,
        env={"PATH": "/usr/bin:/bin", "LANG": "C.UTF-8"},
    )
    elapsed = time.perf_counter() - started
    result = json.loads(process.stdout)
    assert process.returncode == expected and result["status"] == status, result
    assert result["target"] == target, result
    assert result["debian_runtime"] == (None if name == "runtime-pin-refusal" else "3.13.5-2+deb13u5"), result
    assert set(result) <= {"schema", "debian_runtime", "target", "status", "line", "column", "reason"}, result
    return {"case": name, "exit": process.returncode, "wall_ms": round(elapsed * 1_000, 3), "result": result}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scratch", required=True, type=Path)
    parser.add_argument("--outer-net", required=True)
    args = parser.parse_args()
    assert os.readlink("/proc/self/ns/net") != args.outer_net
    with tempfile.TemporaryDirectory(prefix="cpython-probe-", dir=args.scratch) as folder:
        scratch = Path(folder)
        marker = scratch / "source-executed.txt"
        source = (
            f"open({str(marker)!r}, 'w').write('executed')\n"
            "import gaie_fixture_nonexistent_source_module\n"
        ).encode()
        cases = [
            observe("source-code-remains-inert", source + MATCH, "3.10", 0, "compatible-syntax"),
            observe("match-requires-3.10", MATCH, "3.9", 1, "incompatible-syntax"),
            *(observe("match-accepted", MATCH, f"3.{minor}", 0, "compatible-syntax") for minor in range(10, 14)),
            observe("3.9-simple-statement", b"value = 1\n", "3.9", 0, "compatible-syntax"),
            observe("type-alias-requires-3.12", TYPE_ALIAS, "3.11", 1, "incompatible-syntax"),
            observe("type-alias-accepted", TYPE_ALIAS, "3.12", 0, "compatible-syntax"),
            observe("grammar-only-return", b"return 1\n", "3.13", 0, "compatible-syntax"),
            observe("oversize-refusal", b" " * 65_537, "3.13", 2, "refused"),
            observe("invalid-utf8-refusal", b"\xff", "3.13", 2, "refused"),
            observe("nul-refusal", b"x=1\0", "3.13", 2, "refused"),
        ]
        assert not marker.exists()
        altered = scratch / "altered"
        altered.mkdir()
        for file in ("check.py", "run.sh"):
            (altered / file).write_bytes((TOOL / file).read_bytes())
        lock = json.loads((TOOL / "runtime-lock.json").read_bytes())
        lock["installed"]["files"]["/usr/bin/python3.13"] = "0" * 64
        (altered / "runtime-lock.json").write_text(json.dumps(lock), encoding="utf-8")
        cases.append(observe("runtime-pin-refusal", MATCH, "3.10", 2, "refused", launcher=altered / "run.sh"))
        for name, reason in (("oversize-refusal", "source-byte-limit"), ("invalid-utf8-refusal", "source-is-not-utf8"),
                             ("nul-refusal", "source-contains-null"), ("runtime-pin-refusal", "runtime-pin-mismatch")):
            assert next(row["result"]["reason"] for row in cases if row["case"] == name) == reason
    runtime = json.loads((TOOL / "runtime-lock.json").read_bytes())
    package_record = subprocess.check_output(
        ["/usr/bin/dpkg-query", "-W", "-f=${binary:Package}\t${Version}\t${source:Package}\t${source:Version}\n",
         *runtime["installed"]["python_packages"]],
        text=True,
    )
    packages = [line.split("\t") for line in package_record.splitlines()]
    assert all(row[1:] == ["3.13.5-2+deb13u5", "python3.13", "3.13.5-2+deb13u5"] for row in packages)
    proof = {
        "schema": "gaie.cpython-syntax-compat.probe/1",
        "outer_network_namespace_isolated": True,
        "installed_packages": packages,
        "upstream": runtime["upstream"],
        "runtime_files": runtime["installed"]["files"],
        "artifact_sha256": {name: hashlib.sha256((TOOL / name).read_bytes()).hexdigest() for name in
                            ("check.py", "run.sh", "runtime-lock.json", "README.md")},
        "probe_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        "input_side_effect_seen": False,
        "cases": cases,
    }
    print(json.dumps(proof, ensure_ascii=True, indent=2))


if __name__ == "__main__":
    main()
