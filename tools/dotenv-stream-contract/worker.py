"""Check one synthetic python-dotenv stream without loading an environment file."""

from importlib.metadata import version
from io import StringIO
import codecs
import json
import os
import socket
import sys


VERSION = "1.2.4"
FIXTURE = (
    "# generated for this check\n"
    "export F1_NAME='opal # sample' # inline comment\n"
    "F1_TRIM=  amber  # another comment\n"
    'F1_ESCAPES="line\\ntab\\tquote\\\""\n'
    "F1_BARE\n"
    "F1_EMPTY=\n"
    'F1_REFERENCE="${F1_NAME}/${F1_UNSET:-fallback}"\n'
    "F1_MISSING=${F1_UNSET}\n"
    "F1_NULL_REFERENCE=${F1_BARE:-not-used}\n"
    "F1_EMPTY_REFERENCE=${F1_EMPTY:-not-used}\n"
    "F1_SINGLE_QUOTED='${F1_NAME}'\n"
    "F1_UNBRACED=$F1_NAME\n"
    "F1_REPLACE=first\n"
    "F1_REPLACE=last\n"
)
RAW = {
    "F1_NAME": "opal # sample",
    "F1_TRIM": "amber",
    "F1_ESCAPES": 'line\ntab\tquote"',
    "F1_BARE": None,
    "F1_EMPTY": "",
    "F1_REFERENCE": "${F1_NAME}/${F1_UNSET:-fallback}",
    "F1_MISSING": "${F1_UNSET}",
    "F1_NULL_REFERENCE": "${F1_BARE:-not-used}",
    "F1_EMPTY_REFERENCE": "${F1_EMPTY:-not-used}",
    "F1_SINGLE_QUOTED": "${F1_NAME}",
    "F1_UNBRACED": "$F1_NAME",
    "F1_REPLACE": "last",
}
EXPANDED = {
    **RAW,
    "F1_REFERENCE": "opal # sample/fallback",
    "F1_MISSING": "",
    "F1_NULL_REFERENCE": "",
    "F1_EMPTY_REFERENCE": "",
    "F1_SINGLE_QUOTED": "opal # sample",
}


def refuse_side_effects(event, _args):
    denied = {"open", "os.putenv", "os.unsetenv", "os.system", "os.exec", "os.posix_spawn",
              "os.fork", "os.forkpty", "subprocess.Popen"}
    if event in denied or event.startswith("socket."):
        raise PermissionError("Operation outside the in-memory stream contract")


def evaluate(wheel, expected_reference, expected_bare):
    if os.environ or {name for _, name in socket.if_nameindex()} != {"lo"}:
        raise RuntimeError("Expected empty environment and a private loopback-only namespace")
    root_read_only = bool(os.statvfs("/").f_flag & os.ST_RDONLY)
    if not root_read_only:
        raise RuntimeError("Expected a read-only sandbox root")
    sys.path.insert(0, wheel)
    from dotenv import dotenv_values

    if version("python-dotenv") != VERSION:
        raise RuntimeError("Unexpected reviewed python-dotenv version")
    codecs.lookup("unicode_escape")
    sys.addaudithook(refuse_side_effects)
    raw = dict(dotenv_values(stream=StringIO(FIXTURE), interpolate=False))
    expanded = dict(dotenv_values(stream=StringIO(FIXTURE), interpolate=True))
    reference = EXPANDED["F1_REFERENCE"] if expected_reference == "expanded" else RAW["F1_REFERENCE"]
    bare = None if expected_bare == "null" else ""
    environment_unchanged = not os.environ
    passed = (
        raw == RAW and expanded == EXPANDED and environment_unchanged
        and expanded["F1_REFERENCE"] == reference and expanded["F1_BARE"] == bare
    )
    report = {
        "status": "matched" if passed else "dotenv-stream-contract-mismatch",
        "version": VERSION,
        "network_interfaces": ["lo"],
        "sandbox_root_read_only": root_read_only,
        "environment_empty_after_parsing": environment_unchanged,
        "side_effect_guard": "file-open, environment mutation, process and socket operations denied during parsing",
        "raw": raw,
        "interpolated": expanded,
    }
    return int(not passed), report


if __name__ == "__main__":
    code, result = evaluate(*sys.argv[1:])
    print(json.dumps(result, sort_keys=True))
    raise SystemExit(code)
