"""Export the reviewed F1 fade-in recipe as a bounded offline artifact."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
SKILL = "motion-ui"
ENGINE = "f1-css-motion-compiler"
INPUTS = ("motion-library/compile.py", "motion-library/compiler.py", "motion-library/specs/fade-in.json")
OUTPUT_SHA = "3f51ca1d6dc5137ef2054f391464452c2af6456331c64fe37e313309fa5ef193"

def checked_input(relative):
    source = ROOT / relative
    if source.is_symlink() or source.resolve() != source or not source.is_file():
        raise ValueError("Approved source is not a regular repository path")
    with source.open("rb") as stream:
        data = stream.read(65537)
    if len(data) > 65536:
        raise ValueError("Approved source exceeds budget")
    return sha256(data).hexdigest()

def export(skill):
    if skill != SKILL:
        raise ValueError("Creative capability has no approved adapter")
    inputs = {relative: checked_input(relative) for relative in INPUTS}
    completed = subprocess.run(
        [sys.executable, "-B", str(ROOT / INPUTS[0]), str(ROOT / INPUTS[2])],
        env={"PYTHONNOUSERSITE": "1", "PYTHONDONTWRITEBYTECODE": "1"},
        cwd=ROOT, check=True, capture_output=True, timeout=8,
    )
    if len(completed.stdout) > 4096 or sha256(completed.stdout).hexdigest() != OUTPUT_SHA:
        raise ValueError("Creative artifact changed; requalify before export")
    return {"skill": SKILL, "engine": ENGINE, "status": "passed", "execution": True,
            "inputs_sha256": inputs, "output_sha256": OUTPUT_SHA, "css": completed.stdout.decode("utf-8")}

def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("skill")
    args=parser.parse_args(argv)
    try:
        record=export(args.skill)
    except (ValueError, OSError, subprocess.SubprocessError):
        print(json.dumps({"status": "blocked", "execution": False}))
        return 2
    print(json.dumps(record, indent=2))
    return 0

if __name__=="__main__":
    raise SystemExit(main())
