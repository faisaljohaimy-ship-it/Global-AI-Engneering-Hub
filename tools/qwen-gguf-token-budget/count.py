"""Gate one UTF-8 raw prompt against a pinned local Qwen vocabulary.

SPDX-License-Identifier: MIT
"""

import argparse
from hashlib import file_digest
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import tarfile
from tempfile import TemporaryDirectory


BUILD = "b13000"
MODEL = "Qwen2.5-0.5B-Instruct-GGUF Q4_K_M"
ARCHIVE_SHA = "a36d4c8c7e7cd80f6bef6d99289a6141d5adc6810c3854eaf3e0fe193179ed7a"
MODEL_SHA = "74a4da8c9fdbcd15bd1f6d01d621410d31c6fc00986f5eb687824e7b93d7a9db"
MODEL_BYTES = 491400032
MAX_PROMPT = 8192
RUNTIME_FILES = {
    "llama-tokenize": "llama-tokenize",
    "libllama-common.so.1": "libllama-common.so.1.1.1",
    "libllama.so.1": "libllama.so.1.1.1",
    "libggml-base.so.1": "libggml-base.so.1.2.0",
    "libggml.so.1": "libggml.so.1.2.0",
    "libggml-cpu-x64.so": "libggml-cpu-x64.so",
}


def open_regular(path, limit):
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
    stream = os.fdopen(os.open(path, flags), "rb")
    info = os.fstat(stream.fileno())
    if not stat.S_ISREG(info.st_mode) or not 0 < info.st_size <= limit:
        stream.close()
        raise ValueError("input is not a regular file within the selected limit")
    return stream


def prompt_bytes(workspace, file):
    if file.is_absolute() or ".." in file.parts or file.suffix != ".txt":
        raise ValueError("select one relative .txt path within the authorized workspace")
    workspace = workspace.resolve(strict=True)
    source = workspace / file
    if not source.parent.resolve(strict=True).is_relative_to(workspace):
        raise ValueError("prompt is outside the authorized workspace")
    with open_regular(source, MAX_PROMPT) as stream:
        content = stream.read(MAX_PROMPT + 1)
    if not 0 < len(content) <= MAX_PROMPT or b"\x00" in content:
        raise ValueError("prompt must be one bounded UTF-8 text file")
    content.decode("utf-8", errors="strict")
    return content


def verify_digest(stream, digest):
    if file_digest(stream, "sha256").hexdigest() != digest:
        raise ValueError("runtime or model does not match the reviewed SHA-256")
    stream.seek(0)


def stage_runtime(archive, directory):
    with open_regular(archive, 128 * 1024 * 1024) as stream:
        verify_digest(stream, ARCHIVE_SHA)
        with tarfile.open(fileobj=stream, mode="r:gz") as bundle:
            for destination, name in RUNTIME_FILES.items():
                member = bundle.getmember(f"llama-{BUILD}/{name}")
                if not member.isfile() or not 0 < member.size <= 32 * 1024 * 1024:
                    raise ValueError("reviewed runtime member is unavailable")
                with bundle.extractfile(member) as source:
                    (directory / destination).write_bytes(source.read())
    (directory / "llama-tokenize").chmod(0o700)


def tokenize(content, runtime, model_path):
    with open_regular(model_path, MODEL_BYTES) as model, TemporaryDirectory(prefix="f1-token-budget-") as temp:
        if os.fstat(model.fileno()).st_size != MODEL_BYTES:
            raise ValueError("expected the reviewed Qwen GGUF artifact")
        verify_digest(model, MODEL_SHA)
        directory = Path(temp)
        stage_runtime(runtime, directory)
        command = [
            str(directory / "llama-tokenize"), "--model", f"/proc/self/fd/{model.fileno()}",
            "--offline", "--stdin", "--no-escape", "--no-parse-special", "--no-bos",
            "--ids", "--show-count", "--log-disable",
        ]
        run = subprocess.run(
            command, input=content, capture_output=True, check=False, timeout=25, cwd=directory,
            env={"HOME": temp, "LANG": "C.UTF-8", "OMP_NUM_THREADS": "1"},
            pass_fds=(model.fileno(),),
        )
    if run.returncode != 0:
        raise ValueError("tokenizer could not open the verified runtime or vocabulary")
    output = run.stdout.decode("ascii", errors="strict").strip().splitlines()
    summary = re.fullmatch(r"Total number of tokens: ([0-9]+)", output[1]) if len(output) == 2 else None
    if not summary:
        raise ValueError("unexpected tokenizer receipt format")
    ids = json.loads(output[0])
    count = int(summary[1])
    if (
        not isinstance(ids, list)
        or len(ids) != count
        or not 0 < count <= len(content)
        or any(type(identifier) is not int or identifier < 0 for identifier in ids)
    ):
        raise ValueError("tokenizer receipt did not report a bounded raw token count")
    return count


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workspace", type=Path, required=True)
    parser.add_argument("--runtime", type=Path, required=True)
    parser.add_argument("--model", type=Path, required=True)
    parser.add_argument("--max-tokens", type=int, required=True)
    parser.add_argument("prompt", type=Path)
    args = parser.parse_args()
    if not 1 <= args.max_tokens <= MAX_PROMPT:
        parser.error("max-tokens must be between 1 and 8192")
    try:
        count = tokenize(prompt_bytes(args.workspace, args.prompt), args.runtime, args.model)
    except (OSError, ValueError, tarfile.TarError, subprocess.SubprocessError, KeyError):
        print(json.dumps({"status": "unavailable", "reason": "scope, runtime, or tokenizer receipt refused"}))
        return 2
    print(json.dumps({
        "status": "passed" if count <= args.max_tokens else "over-budget",
        "raw_tokens": count, "max_tokens": args.max_tokens,
        "tokenizer": "llama-tokenize", "runtime": BUILD, "model": MODEL,
        "scope": "raw text; no BOS, special-token parsing, or inference",
    }, sort_keys=True))
    return int(count > args.max_tokens)


if __name__ == "__main__":
    raise SystemExit(main())
