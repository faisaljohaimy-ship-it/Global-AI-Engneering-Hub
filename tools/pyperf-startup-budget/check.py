"""Check the median local startup time of one approved Python entry point."""

import argparse
import importlib.metadata
import json
from pathlib import Path
import math
import statistics
import subprocess
import sys
import tempfile


TOOL_VERSIONS = {"pyperf": "2.11.0", "psutil": "7.2.2"}


def measure(runtime, workspace, entry):
    distributions = {
        item.metadata["Name"]: item.version
        for item in importlib.metadata.distributions(path=[str(runtime)])
    }
    if distributions != TOOL_VERSIONS:
        raise ValueError("runtime does not match reviewed pyperf 2.11.0 and psutil 7.2.2")
    if entry.is_absolute():
        raise ValueError("entry must be relative to the authorized workspace")
    source = (workspace / entry).resolve(strict=True)
    if not source.is_relative_to(workspace) or not source.is_file() or source.suffix != ".py":
        raise ValueError("entry must be a Python file inside the authorized workspace")

    with tempfile.TemporaryDirectory(prefix="f1-startup-budget-") as report:
        sandbox = [
            "bwrap", "--unshare-all", "--die-with-parent", "--new-session", "--clearenv",
            "--ro-bind", "/usr", "/usr", "--ro-bind", "/lib", "/lib", "--ro-bind", "/lib64", "/lib64",
            "--ro-bind", sys.base_prefix, sys.base_prefix, "--dev", "/dev", "--proc", "/proc",
            "--tmpfs", "/tmp", "--ro-bind", str(workspace), "/src",
            "--ro-bind", str(runtime), "/tool", "--bind", report, "/result", "--chdir", "/src",
            "--setenv", "HOME", "/tmp", "--setenv", "PYTHONPATH", "/tool",
            "--setenv", "PYTHONSAFEPATH", "1",
            sys.executable, "-B", "-m", "pyperf", "command",
            "--inherit-environ", "PYTHONPATH,PYTHONSAFEPATH",
            "--processes", "1", "--values", "5", "--warmups", "1", "--loops", "1", "--quiet",
            "--output", "/result/timing.json", "--",
            # The measured script uses its own directory without the timer's Python environment.
            sys.executable, "-E", "-B", str(Path("/src") / source.relative_to(workspace)),
        ]
        run = subprocess.run(sandbox, stdin=subprocess.DEVNULL, capture_output=True, text=True,
                             timeout=30, check=False)
        if run.returncode:
            raise ValueError(f"the sandboxed pyperf command failed (exit {run.returncode})")
        data = json.loads((Path(report) / "timing.json").read_text(encoding="utf-8"))
    samples = [seconds for run in data["benchmarks"][0]["runs"] for seconds in run.get("values", [])]
    if len(samples) != 5 or any(not math.isfinite(seconds) or seconds <= 0 for seconds in samples):
        raise ValueError("pyperf did not return five positive timing observations")
    return len(samples), statistics.median(samples) * 1000


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--runtime", type=Path, required=True, help="reviewed pyperf and psutil installation")
    parser.add_argument("--workspace", type=Path, required=True, help="authorized synthetic workspace")
    parser.add_argument("--entry", type=Path, required=True, help="Python file relative to workspace")
    parser.add_argument("--max-ms", type=int, required=True, help="maximum median duration in milliseconds")
    args = parser.parse_args()
    if not 1 <= args.max_ms <= 4000:
        parser.error("--max-ms must be a whole number from 1 to 4000")
    try:
        count, median = measure(args.runtime.resolve(strict=True), args.workspace.resolve(strict=True), args.entry)
    except (OSError, ValueError, subprocess.TimeoutExpired) as error:
        print(json.dumps({"status": "unavailable", "reason": str(error)}))
        return 2
    passed = median <= args.max_ms
    print(json.dumps({"status": "passed" if passed else "over-budget", "version": TOOL_VERSIONS["pyperf"],
                      "samples": count, "median_ms": round(median, 3), "max_ms": args.max_ms}))
    return 0 if passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
