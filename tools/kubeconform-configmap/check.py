"""Check one Kubernetes v1 ConfigMap against a pinned strict local schema.

SPDX-License-Identifier: MIT
"""

import argparse
from hashlib import file_digest, sha256
import json
import os
import re
from pathlib import Path
import stat
import subprocess
from tempfile import TemporaryDirectory


VERSION = "0.8.0"
KUBERNETES_VERSION = "1.35.0"
SCHEMA = "configmap-v1.json"
SCHEMA_SHA256 = "e0eaddebd677c08aa092b2da2264d86ac4fc34eed112b9fac2945b3f00c1e9b1"
BINARY_SHA256 = "457722b36e98d7bdbc91525e594951ef5d7ea3a29da2d13b9b28a2fb8a5097b7"
BINARY_BYTES = 13944911
MAX_INPUT = 128 * 1024
DIR_FLAGS = os.O_RDONLY | os.O_NOFOLLOW | os.O_DIRECTORY
FILE_FLAGS = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK

YAML_LINE_BREAK = re.compile(r"\r\n|[\r\n\x85\u2028\u2029]")
DOCUMENT_MARKER = re.compile(r"^(---|\.\.\.)(?=$|[ \t])")


def open_regular(path):
    path = path.absolute()
    if ".." in path.parts or len(path.parts) < 2:
        raise ValueError("a parent-free file path is required")
    directory = os.open(path.anchor, DIR_FLAGS)
    try:
        for part in path.parts[1:-1]:
            child = os.open(part, DIR_FLAGS, dir_fd=directory)
            os.close(directory)
            directory = child
        stream = os.fdopen(os.open(path.name, FILE_FLAGS, dir_fd=directory), "rb")
    finally:
        os.close(directory)
    info = os.fstat(stream.fileno())
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
        stream.close()
        raise ValueError("one regular file is required")
    return stream


def require_one_document(text):
    """Guard against trailing YAML that a first-document decoder can omit."""
    started = False
    ended = False
    for line in YAML_LINE_BREAK.split(text.removeprefix("\ufeff")):
        if line.startswith("\ufeff"):
            raise ValueError("expected a single YAML document")
        content = line.lstrip(" \t")
        if not content or content.startswith("#"):
            continue
        if ended:
            raise ValueError("unexpected data after YAML end marker")
        marker = DOCUMENT_MARKER.match(line)
        if marker:
            if marker[1] == "---":
                if started:
                    raise ValueError("expected a single YAML document")
                started = True
            else:
                suffix = line[marker.end():].lstrip(" \t")
                if suffix and not suffix.startswith("#"):
                    raise ValueError("unexpected data after YAML end marker")
                ended = True
        elif line.startswith("%"):
            if started:
                raise ValueError("unexpected YAML directive after document start")
        else:
            started = True


def manifest_bytes(workspace, name):
    if name.is_absolute() or ".." in name.parts or name.suffix not in {".yaml", ".yml", ".json"}:
        raise ValueError("choose a relative YAML or JSON file in the workspace")
    with open_regular(workspace / name) as stream:
        data = stream.read(MAX_INPUT + 1)
    if not 0 < len(data) <= MAX_INPUT or b"\x00" in data:
        raise ValueError("expected a bounded UTF-8 manifest")
    require_one_document(data.decode("utf-8", errors="strict"))
    return data


def native_check(binary, data):
    with open_regular(Path(__file__).with_name(SCHEMA)) as source:
        schema = source.read(MAX_INPUT + 1)
    if sha256(schema).hexdigest() != SCHEMA_SHA256:
        raise ValueError("local ConfigMap schema does not match the reviewed digest")
    with open_regular(binary) as stream, TemporaryDirectory(prefix="f1-kube-schema-") as folder:
        info = os.fstat(stream.fileno())
        read_only_mount = os.fstatvfs(stream.fileno()).f_flag & os.ST_RDONLY
        if info.st_size != BINARY_BYTES or info.st_mode & 0o022 or (info.st_mode & 0o200 and not read_only_mount):
            raise ValueError("expected the reviewed read-only executable")
        if file_digest(stream, "sha256").hexdigest() != BINARY_SHA256:
            raise ValueError("executable fingerprint mismatch")
        local_schema = Path(folder) / SCHEMA
        local_schema.write_bytes(schema)
        descriptor = stream.fileno()
        command = [
            "bwrap", "--unshare-all", "--die-with-parent", "--new-session", "--clearenv",
            "--dev", "/dev", "--proc", "/proc", "--tmpfs", "/tmp",
            "--ro-bind", f"/proc/self/fd/{descriptor}", "/kubeconform",
            "--ro-bind", str(local_schema), "/schema/configmap-v1.json", "--chdir", "/tmp",
            "--", "/kubeconform", "-strict", "-n", "1",
            "-kubernetes-version", KUBERNETES_VERSION,
            "-schema-location", "/schema/configmap-v1.json",
            "-output", "json", "-summary", "-verbose",
        ]
        return subprocess.run(command, input=data, capture_output=True, timeout=15,
                              check=False, pass_fds=(descriptor,))


def receipt(result):
    if result.returncode not in (0, 1) or result.stderr:
        raise ValueError("isolated kubeconform did not complete")
    document = json.loads(result.stdout)
    resources = document["resources"]
    if not isinstance(resources, list) or len(resources) != 1:
        raise ValueError("the scope requires one ConfigMap")
    resource = resources[0]
    if resource["kind"] != "ConfigMap" or resource["version"] != "v1":
        raise ValueError("the scope requires a core/v1 ConfigMap")
    classifications = {
        "statusValid": (0, "passed", None, "valid"),
        "statusInvalid": (1, "invalid", "configmap-schema", "invalid"),
        "statusError": (1, "invalid", "manifest-structure", "errors"),
    }
    expected, status, diagnostic, category = classifications[resource["status"]]
    summary = {key: int(key == category) for key in ("valid", "invalid", "errors", "skipped")}
    if result.returncode != expected or document["summary"] != summary:
        raise ValueError("inconsistent kubeconform result")
    return {
        "status": status, "diagnostic": diagnostic, "resources": 1,
        "tool_version": VERSION, "kubernetes_version": KUBERNETES_VERSION,
        "kind": "ConfigMap", "api_version": "v1",
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workspace", type=Path, required=True)
    parser.add_argument("--kubeconform", type=Path, required=True)
    parser.add_argument("manifest", type=Path)
    args = parser.parse_args()
    try:
        report = receipt(native_check(args.kubeconform, manifest_bytes(args.workspace, args.manifest)))
    except (ValueError, OSError, KeyError, TypeError, subprocess.SubprocessError):
        print(json.dumps({"status": "refused", "reason": "manifest scope or reviewed runtime unavailable"}))
        return 2
    print(json.dumps(report, sort_keys=True))
    return int(report["status"] == "invalid")


if __name__ == "__main__":
    raise SystemExit(main())
