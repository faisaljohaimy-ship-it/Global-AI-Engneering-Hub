"""Run the in-memory dotenv contract and its isolation controls."""

import argparse
import json
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory


CHECKER = Path(__file__).resolve().parents[1] / "tools/dotenv-stream-contract/check.py"
WHEEL = "python_dotenv-1.2.4-py3-none-any.whl"


def probe(wheels):
    results = {}

    def run(name, expected_code, *, args=(), wheelhouse=wheels, cwd=None):
        call = subprocess.run(
            [sys.executable, "-I", "-B", str(CHECKER), "--wheels", str(wheelhouse), *args],
            stdin=subprocess.DEVNULL, capture_output=True, timeout=12, check=False, cwd=cwd,
            env={"PATH":"/usr/bin:/bin", "F1_UNSET":"unrelated synthetic environment"},
        )
        report = json.loads(call.stdout)
        expected = {0:"matched", 1:"dotenv-stream-contract-mismatch", 2:"refused"}
        assert call.returncode == expected_code and report["status"] == expected[expected_code], (name, call, report)
        if expected_code in (0, 1):
            assert report["version"] == "1.2.4"
            assert report["environment_empty_after_parsing"] and report["network_interfaces"] == ["lo"]
            assert report["sandbox_root_read_only"] is True
            assert report["raw"]["F1_REFERENCE"] == "${F1_NAME}/${F1_UNSET:-fallback}"
            assert report["interpolated"]["F1_REFERENCE"] == "opal # sample/fallback"
            assert report["interpolated"]["F1_BARE"] is None and report["interpolated"]["F1_EMPTY"] == ""
            assert report["interpolated"]["F1_REPLACE"] == "last"
        results[name] = {"exit":expected_code, **report}

    run("fixed_stream_and_empty_environment", 0)
    run("wrong_interpolation_expectation", 1, args=("--expect-reference","literal"))
    run("wrong_bare_key_expectation", 1, args=("--expect-bare","empty"))
    with TemporaryDirectory(prefix="f1-dotenv-replay-") as private:
        root = Path(private)
        unrelated = root / ".env"
        unrelated.write_text("F1_NAME=synthetic-unused-file\n")
        before = unrelated.read_bytes()
        run("separate_file_stays_untouched", 0, cwd=root)
        assert unrelated.read_bytes() == before
        run("missing_wheel", 2, wheelhouse=root)
        staged = root / WHEEL
        staged.write_bytes((wheels / WHEEL).read_bytes() + b"modified")
        run("modified_wheel", 2, wheelhouse=root)
        staged.unlink()
        staged.symlink_to(wheels / WHEEL)
        run("linked_wheel", 2, wheelhouse=root)
        staged.unlink()
        shutil.copyfile(wheels / WHEEL, staged)
        (root / "linked-base.whl").hardlink_to(staged)
        run("hard_linked_wheel", 2, wheelhouse=root)
    return {"status":"passed","cases":results}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("wheels", type=Path)
    print(json.dumps(probe(parser.parse_args().wheels.resolve(strict=True)), indent=2))
