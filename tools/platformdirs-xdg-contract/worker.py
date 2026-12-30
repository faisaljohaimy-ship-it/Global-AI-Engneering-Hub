"""Check four Unix directory lookups against a fixed synthetic HOME."""

import json
import os
from pathlib import Path
import sys


HOME_PATH = "/fixture/home"
XDG = {
    "data": "XDG_DATA_HOME",
    "config": "XDG_CONFIG_HOME",
    "cache": "XDG_CACHE_HOME",
    "state": "XDG_STATE_HOME",
}
FALLBACKS = {
    "data": ".local/share",
    "config": ".config",
    "cache": ".cache",
    "state": ".local/state",
}
APPLICATION = "f1-sample"
VERSION = "2"


def evaluate(wheel, profile, expectation):
    # CPython can synthesize this locale setting even after env -i.
    if os.environ.get("LC_CTYPE") == "C.UTF-8":
        del os.environ["LC_CTYPE"]
    if os.environ:
        raise RuntimeError("The fixture requires an empty process environment")
    if profile == "explicit":
        bases = {name: f"/fixture/xdg/{name}" for name in XDG}
        variables = {key: bases[name] for name, key in XDG.items()}
    else:
        bases = {name: f"{HOME_PATH}/{suffix}" for name, suffix in FALLBACKS.items()}
        variables = {"XDG_DATA_HOME": "relative-data", "XDG_CONFIG_HOME": ""}
    os.environ.update({"HOME": HOME_PATH, **variables})
    sys.path.insert(0, str(Path(wheel).resolve(strict=True)))
    from platformdirs import __version__
    from platformdirs.unix import Unix

    sample = Unix(
        appname=APPLICATION, version=VERSION, ensure_exists=False, use_site_for_root=False,
    )
    paths = {name: getattr(sample, f"user_{name}_dir") for name in XDG}
    accepted = {name: f"{base}/{APPLICATION}/{VERSION}" for name, base in bases.items()}
    if expectation == "wrong-cache":
        accepted["cache"] = "/fixture/wrong-cache"
    passed = paths == accepted and __version__ == "4.14.9"
    return int(not passed), {
        "status": "matched" if passed else "xdg-contract-mismatch",
        "version": __version__,
        "profile": profile,
        "directories": paths,
    }


if __name__ == "__main__":
    code, output = evaluate(*sys.argv[1:])
    print(json.dumps(output, sort_keys=True))
    raise SystemExit(code)
