"""Measure a bounded generated graph with the pinned Graphviz WASM dot engine.

SPDX-License-Identifier: MIT
"""

import argparse
from contextlib import ExitStack
from hashlib import file_digest, sha256
import json
import os
from pathlib import Path
import stat
import subprocess
from tarfile import open as open_tar
from tempfile import TemporaryDirectory


NODE_SHA = "20cde0b1c49e2e26eb1807a4db216f18b015dd4c94e7a04fcab6b1bbaed35ec7"
ARCHIVE_SHA = "7dc0189874849cca2fed7cbe88bf334cd0e6e012db16657794a812ad6f2b8c70"
BUNDLE_SHA = "82c763a472c24669c9b3ee87bf896c01b24c21f4a68694d3eb963aa231b05408"
HOST = Path("/usr/lib/x86_64-linux-gnu")
LIBRARIES = {
    "libc.so.6": "9792e3cbb541c8f44c7acf5f14f4022ea62998ecc787d326bed4d8b6547dfd92",
    "libdl.so.2": "295fa521a03cd2faa99974f378c9e23dd622021ec7d32bcad4f8ea61aec8a872",
    "libstdc++.so.6": "972bb2a18b71140dab0240f8a1f68ab3fb1d56bcd4c4f824a91b70888faf5a00",
    "libm.so.6": "6d567d53e895273ca14a1f9dc164fc6c8d39aed2f60aa46a733c2784228915f3",
    "libgcc_s.so.1": "30c61ab012a4241bed033725a09b61f5fdd3bb7df95ee852d0b096520524c7af",
    "libpthread.so.0": "85e21f7dba0394411d00959176fd18b470e575b0b05f1f4f41e5636802ce0500",
    "ld-linux-x86-64.so.2": "c8438e4fde1934e61c88311633f00949ff645d5c04cdb8671fa3d78164d2f307",
}
LOADER = "ld-linux-x86-64.so.2"


def open_regular(path):
    path = path.absolute()
    if ".." in path.parts or len(path.parts) < 2:
        raise ValueError("expected one file path")
    directory_flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    parent = os.open(path.anchor, directory_flags)
    try:
        for component in path.parts[1:-1]:
            child = os.open(component, directory_flags, dir_fd=parent)
            os.close(parent)
            parent = child
        stream = os.fdopen(os.open(path.name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=parent), "rb")
    finally:
        os.close(parent)
    info = os.fstat(stream.fileno())
    if not stat.S_ISREG(info.st_mode):
        stream.close()
        raise ValueError("expected a regular file")
    return stream


def unique_fields(pairs):
    fields = {}
    for key, value in pairs:
        if key in fields:
            raise ValueError("duplicate graph field")
        fields[key] = value
    return fields


def read_graph(workspace, path):
    if path.is_absolute() or ".." in path.parts or path.suffix != ".json":
        raise ValueError("choose one relative graph JSON file")
    with open_regular(workspace / path) as source:
        data = source.read(16 * 1024 + 1)
    if not 0 < len(data) <= 16 * 1024:
        raise ValueError("graph input exceeds the byte limit")
    return json.loads(data.decode("utf-8"), object_pairs_hook=unique_fields)


def checked_member(archive):
    with open_regular(archive) as source:
        if os.fstat(source.fileno()).st_size != 1907571 or file_digest(source, "sha256").hexdigest() != ARCHIVE_SHA:
            raise ValueError("expected the reviewed npm archive")
        source.seek(0)
        with open_tar(fileobj=source, mode="r:gz") as package:
            member = package.getmember("package/dist/viz.cjs")
            if not member.isfile() or member.size != 1189132:
                raise ValueError("expected the single reviewed Viz bundle member")
            with package.extractfile(member) as asset:
                bundle = asset.read()
    if sha256(bundle).hexdigest() != BUNDLE_SHA:
        raise ValueError("Viz bundle digest mismatch")
    return bundle


def mount_runtime(stack, path, digest):
    stream = stack.enter_context(open_regular(path))
    info = os.fstat(stream.fileno())
    if info.st_mode & 0o022 or (info.st_mode & 0o200 and os.getuid() == info.st_uid
                                 and not os.fstatvfs(stream.fileno()).f_flag & os.ST_RDONLY):
        raise ValueError("the runtime must be read-only to the caller")
    if file_digest(stream, "sha256").hexdigest() != digest:
        raise ValueError("runtime fingerprint mismatch")
    return stream.fileno()


def render(binary, archive, graph, nodes, edges):
    bundle = checked_member(archive)
    worker = Path(__file__).resolve().with_name("worker.cjs")
    with ExitStack() as stack, TemporaryDirectory(prefix="f1-graphviz-wasm-") as directory:
        staged = Path(directory) / "viz.cjs"
        staged.write_bytes(bundle)
        node = mount_runtime(stack, binary, NODE_SHA)
        mounts = {
            name: mount_runtime(stack, (HOST / name).resolve(strict=True), digest)
            for name, digest in LIBRARIES.items()
        }
        command = [
            "bwrap", "--unshare-all", "--die-with-parent", "--new-session", "--clearenv",
            "--dev", "/dev", "--proc", "/proc", "--tmpfs", "/tmp", "--chdir", "/tmp",
            "--ro-bind", f"/proc/self/fd/{node}", "/node",
            "--ro-bind", str(staged), "/viz.cjs", "--ro-bind", str(worker), "/worker.cjs",
        ]
        for name, fd in mounts.items():
            target = "/lib64/" + name if name == LOADER else "/lib/x86_64-linux-gnu/" + name
            command.extend(("--ro-bind", f"/proc/self/fd/{fd}", target))
        command.extend((
            "--", "/node", "--permission", "--allow-fs-read=/viz.cjs", "--allow-fs-read=/worker.cjs",
            "/worker.cjs", str(nodes), str(edges),
        ))
        result = subprocess.run(command, input=json.dumps(graph, separators=(",", ":")).encode("utf-8"),
                                capture_output=True, check=False, timeout=15,
                                pass_fds=(node, *mounts.values()))
    report = json.loads(result.stdout)
    if result.stderr or result.returncode != {"passed": 0, "mismatch": 1, "refused": 2}[report["status"]]:
        raise ValueError("isolated Graphviz check did not complete")
    return result.returncode, report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workspace", type=Path, required=True)
    parser.add_argument("--node", type=Path, required=True)
    parser.add_argument("--viz-archive", type=Path, required=True)
    parser.add_argument("--expect-nodes", type=int, choices=range(1, 25), required=True)
    parser.add_argument("--expect-edges", type=int, choices=range(49), required=True)
    parser.add_argument("graph", type=Path)
    args = parser.parse_args()
    try:
        code, report = render(args.node, args.viz_archive, read_graph(args.workspace, args.graph),
                              args.expect_nodes, args.expect_edges)
    except (ValueError, OSError, KeyError, TypeError, RecursionError, subprocess.SubprocessError):
        code, report = 2, {"status": "refused", "reason": "scope or reviewed Graphviz runtime unavailable"}
    print(json.dumps(report, sort_keys=True))
    return code


if __name__ == "__main__":
    raise SystemExit(main())
