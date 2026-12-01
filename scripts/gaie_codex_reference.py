"""Read an installed portable Codex skill reference after checking its source digest."""

import argparse
import hashlib
import json
from pathlib import Path
import re
import sys


SKILL_NAME = re.compile(r"[a-z][a-z0-9]*(?:-[a-z0-9]+)*")
ENGINE_LAYOUT = ("skills", "gaie-master-router", "engine")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("skill")
    parser.add_argument("sha256")
    args = parser.parse_args(argv)
    engine = Path(__file__).resolve().parent
    if engine.parts[-len(ENGINE_LAYOUT):] != ENGINE_LAYOUT:
        parser.error("run the verifier from the installed Codex skills layout")

    sys.dont_write_bytecode = True
    sys.path.insert(0, str(engine))
    from master_docs import DIGEST, MAX_DOCUMENT_BYTES, _read

    if not SKILL_NAME.fullmatch(args.skill) or not DIGEST.fullmatch(args.sha256):
        parser.error("provide a GAIE skill name and its pinned SHA-256")
    relative = f"skills/{args.skill}/REFERENCE.md"
    try:
        if not args.skill.startswith("gaie-"):
            state, detail, policy = _read(engine, "skill-fabric.json", MAX_DOCUMENT_BYTES)
            if state != "present":
                raise ValueError(detail)
            if args.skill not in {row["id"] for row in json.loads(policy)["skills"]}:
                raise ValueError("skill is outside the installed fabric")
        state, detail, content = _read(engine.parents[2], relative, MAX_DOCUMENT_BYTES)
        if state != "present":
            raise ValueError(detail)
        if hashlib.sha256(content).hexdigest() != args.sha256:
            raise ValueError(f"{relative} differs from the pinned skill digest")
    except (OSError, ValueError, TypeError, KeyError) as error:
        print(f"GAIE skill reference refused: {error}", file=sys.stderr)
        return 1
    sys.stdout.buffer.write(content)
    return 0


if __name__ == "__main__":
    sys.exit(main())
