"""Replay bounded, synthetic ONNX MatMul shape-inference cases offline."""

import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory


CHECK = Path(__file__).resolve().parents[1] / "tools/onnx-matmul-shape/check.py"


def fixture(batch="batch", left=3, right=3, columns=5, *, outcome="inferred", shape=None):
    if shape is None and outcome == "inferred":
        shape = [batch, columns]
    return {"batch_name": batch, "left_width": left, "right_height": right, "right_width": columns,
            "expected": {"outcome": outcome, "shape": shape}}


def run(workspace, filename):
    result = subprocess.run(
        [sys.executable, "-I", "-B", CHECK, workspace, filename], capture_output=True, text=True, timeout=12,
        check=False, env={"HOME": str(workspace.parent), "LANG": "C.UTF-8", "OPENBLAS_NUM_THREADS": "1",
                          "OMP_NUM_THREADS": "1", "PROTOCOL_BUFFERS_PYTHON_IMPLEMENTATION": "python"},
    )
    return {"exit": result.returncode, "report": json.loads(result.stdout) if result.stdout else None}


def probe():
    cases = {}
    with TemporaryDirectory(prefix="f1-onnx-matmul-probe-") as location:
        root = Path(location)
        workspace = root / "fixtures"
        workspace.mkdir()
        payloads = {
            "keeps_named_batch": fixture(),
            "preserves_different_symbol": fixture(batch="feature_2", left=1, right=1, columns=1024),
            "incompatible_inner_dimensions": fixture(left=3, right=2, outcome="incompatible"),
            "incorrect_expected_shape": fixture(shape=["batch", 20]),
            "incorrect_expected_outcome": fixture(left=3, right=2),
            "boolean_width_refused": fixture(left=True),
            "excess_dimension_refused": fixture(columns=1025),
            "invalid_symbol_refused": fixture(batch="bad-symbol"),
            "arbitrary_model_refused": {"model": "AAECAw=="},
        }
        for name, payload in payloads.items():
            path = workspace / f"{name}.json"
            contents = json.dumps(payload).encode()
            path.write_bytes(contents)
            cases[name] = run(workspace, path.name)
            assert path.read_bytes() == contents, name
        encoded = json.dumps(fixture())
        (workspace / "duplicate.json").write_text('{"left_width":2,' + encoded[1:], encoding="utf-8")
        outside = root / "outside.json"
        outside.write_text(encoded, encoding="utf-8")
        (workspace / "name-link.json").symlink_to(outside)
        (workspace / "directory-link").symlink_to(root, target_is_directory=True)
        os.link(outside, workspace / "hardlink.json")
        for name, path in (
            ("duplicate_field_refused", "duplicate.json"), ("outside_workspace_refused", "../outside.json"),
            ("external_symlink_refused", "name-link.json"), ("external_directory_symlink_refused", "directory-link/outside.json"),
            ("external_hardlink_refused", "hardlink.json"),
        ):
            cases[name] = run(workspace, path)
        assert cases["keeps_named_batch"] == run(workspace, "keeps_named_batch.json")

    outcomes = {
        "keeps_named_batch": (0, "inferred", ["batch", 5]),
        "preserves_different_symbol": (0, "inferred", ["feature_2", 1024]),
        "incompatible_inner_dimensions": (0, "incompatible", None),
        "incorrect_expected_shape": (1, "inferred", ["batch", 5]),
        "incorrect_expected_outcome": (1, "incompatible", None),
    }
    for name, (exit_code, outcome, shape) in outcomes.items():
        case = cases[name]
        report = case["report"]
        assert (case["exit"], report["outcome"], report["shape"]) == (exit_code, outcome, shape), cases
        assert report["element_type"] == ("float32" if outcome == "inferred" else None), cases
    for name in cases.keys() - outcomes.keys():
        assert cases[name] == {"exit": 2, "report": None}, cases
    return {"status": "passed", "version": "1.23.2", "cases": cases}


if __name__ == "__main__":
    print(json.dumps(probe(), indent=2, sort_keys=True))
