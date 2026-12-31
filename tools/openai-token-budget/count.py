"""Measure a local UTF-8 text budget using the exact OpenAI o200k_base ranks."""

import argparse
import hashlib
import importlib.metadata
import json
import os
from pathlib import Path
import stat
import sys
import tempfile


VERSION = "0.14.0"
RANK_BYTES = 3_613_922
RANK_SHA256 = "446a9538cb6c348e3516120d7c08b09f57c36495e2acfffe59a5bf8b0cfb1a2d"
# The pinned library addresses this cache entry by the SHA-1 of its public URL.
RANK_CACHE_KEY = "fb374d419588a4632f3f557e76b4b70aebbca790"
MAX_INPUT_BYTES = 16 * 1024


def checked_ranks(path):
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
    with os.fdopen(os.open(path, flags), "rb") as file:
        info = os.fstat(file.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_size != RANK_BYTES:
            raise ValueError("expected the pinned o200k_base ranks file")
        data = file.read(RANK_BYTES + 1)
    if hashlib.sha256(data).hexdigest() != RANK_SHA256:
        raise ValueError("o200k_base ranks checksum mismatch")
    return data


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ranks", required=True, type=Path, help="Previously verified local ranks file")
    parser.add_argument("--max-tokens", required=True, type=int, help="Nonnegative content-token limit")
    args = parser.parse_args()
    if args.max_tokens < 0:
        parser.error("max-tokens must be nonnegative")

    data = sys.stdin.buffer.read(MAX_INPUT_BYTES + 1)
    if len(data) > MAX_INPUT_BYTES:
        parser.error("input exceeds 16 KiB")
    try:
        content = data.decode("utf-8")
        ranks = checked_ranks(args.ranks)
        if importlib.metadata.version("tiktoken") != VERSION:
            parser.error(f"expected tiktoken {VERSION}")
    except importlib.metadata.PackageNotFoundError:
        parser.error(f"tiktoken {VERSION} is unavailable")
    except UnicodeError:
        parser.error("expected UTF-8 input")
    except OSError:
        parser.error("a readable local ranks file is required")
    except ValueError as error:
        parser.error(str(error))

    # Populate a private cache before importing the encoder. A missing or changed
    # input always fails above, before the library can attempt its HTTP fallback.
    with tempfile.TemporaryDirectory(prefix="gaie-token-ranks-") as cache:
        (Path(cache) / RANK_CACHE_KEY).write_bytes(ranks)
        os.environ["TIKTOKEN_CACHE_DIR"] = cache
        import tiktoken

        encoder = tiktoken.get_encoding("o200k_base")
        tokens = encoder.encode_ordinary(content)
        if encoder.decode(tokens) != content:
            parser.error("token round trip changed the input")
    within_budget = len(tokens) <= args.max_tokens
    print(json.dumps({"encoding": "o200k_base", "tokens": len(tokens),
                      "max_tokens": args.max_tokens, "within_budget": within_budget}, sort_keys=True))
    return 0 if within_budget else 1


if __name__ == "__main__":
    raise SystemExit(main())
