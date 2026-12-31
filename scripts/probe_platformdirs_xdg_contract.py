"""Verify synthetic Unix paths, mismatch behavior, and artifact refusal."""

import argparse
import json
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory


CHECKER = Path(__file__).resolve().parents[1] / "tools/platformdirs-xdg-contract/check.py"
WHEEL = "platformdirs-4.14.9-py3-none-any.whl"


def probe(wheelhouse):
    cases = {}

    def check(name, code, *, options=(), wheels=wheelhouse):
        child = subprocess.run(
            ["/usr/bin/python3.13", "-I", "-B", str(CHECKER), "--wheels", str(wheels), *options],
            stdin=subprocess.DEVNULL, capture_output=True, timeout=12, check=False,
            env={"PATH": "/usr/bin:/bin", "HOME": "/unrelated", "XDG_CACHE_HOME": "/unrelated-cache"},
        )
        result = json.loads(child.stdout)
        expected = {0: "matched", 1: "xdg-contract-mismatch", 2: "refused"}
        assert child.returncode == code and result["status"] == expected[code], (name, result)
        assert not child.stderr, name
        if code < 2:
            assert result["version"] == "4.14.9"
            assert result["isolation"] == {"filesystem": True, "network": True}
            assert all(path.startswith("/fixture/") for path in result["directories"].values())
        cases[name] = {"exit": code, **result}

    check("absolute_xdg_overrides", 0)
    check("relative_empty_and_unset_fallbacks", 0, options=("--profile", "fallback"))
    check("cache_mismatch", 1, options=("--expect", "wrong-cache"))
    check("fallback_cache_mismatch", 1, options=("--profile", "fallback", "--expect", "wrong-cache"))
    with TemporaryDirectory(prefix="f1-platformdirs-probe-") as private:
        fixture = Path(private)
        path = fixture / WHEEL
        check("missing_wheel", 2, wheels=fixture)
        path.write_bytes((wheelhouse / WHEEL).read_bytes() + b"altered")
        check("modified_wheel", 2, wheels=fixture)
        path.unlink()
        path.symlink_to(wheelhouse / WHEEL)
        check("symbolic_wheel", 2, wheels=fixture)
    return {"status": "passed", "cases": cases}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("wheels", type=Path)
    print(json.dumps(probe(parser.parse_args().wheels.resolve(strict=True)), indent=2))
