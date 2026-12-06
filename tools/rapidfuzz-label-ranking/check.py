"""Check a bounded synthetic label ranking using compiled RapidFuzz Levenshtein distance."""

import argparse
from importlib.metadata import version
import json
import os
from pathlib import Path
import stat
import unicodedata


VERSION = "3.14.7"
MAX_BYTES = 4096
MAX_LABEL = 64
MAX_CANDIDATES = 8


def distinct_keys(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("repeated fixture key")
        result[key] = value
    return result


def normalize_label(value):
    if not isinstance(value, str) or not 1 <= len(value) <= MAX_LABEL:
        raise ValueError("expected synthetic labels of up to 64 code points")
    normalized = unicodedata.normalize("NFC", value)
    if (len(normalized) > MAX_LABEL or normalized != normalized.strip()
            or not any(ch.isalpha() for ch in normalized)
            or any(ch not in " -" and unicodedata.category(ch)[0] not in "LMN" for ch in normalized)):
        raise ValueError("expected plain synthetic labels with letters, spaces or hyphens")
    return normalized


def load_fixture(workspace, path):
    parts = path.parts
    if path.is_absolute() or not parts or ".." in parts or path.suffix != ".json":
        raise ValueError("expected a relative JSON fixture under the authorized workspace")
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    directory = os.open(workspace, flags)
    try:
        for name in parts[:-1]:
            child = os.open(name, flags, dir_fd=directory)
            os.close(directory)
            directory = child
        file_flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
        with os.fdopen(os.open(parts[-1], file_flags, dir_fd=directory), "rb") as source:
            info = os.fstat(source.fileno())
            if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_size > MAX_BYTES:
                raise ValueError("expected a single-link regular fixture up to 4096 bytes")
            content = source.read(MAX_BYTES + 1)
    finally:
        os.close(directory)
    if len(content) > MAX_BYTES:
        raise ValueError("fixture grew beyond 4096 bytes")
    fixture = json.loads(content.decode("utf-8"), object_pairs_hook=distinct_keys)
    if not isinstance(fixture, dict) or set(fixture) != {
        "query", "labels", "expected_order", "expected_distances",
    }:
        raise ValueError("expected query, labels, expected_order and expected_distances")
    candidates = fixture["labels"]
    if not isinstance(candidates, list) or not 2 <= len(candidates) <= MAX_CANDIDATES:
        raise ValueError("expected two to eight synthetic labels")
    labels = [normalize_label(label) for label in candidates]
    if len(set(labels)) != len(labels):
        raise ValueError("expected distinct labels after NFC normalization")
    order, distances = fixture["expected_order"], fixture["expected_distances"]
    if (not isinstance(order, list) or len(order) != len(labels)
            or any(type(index) is not int for index in order)
            or sorted(order) != list(range(len(labels)))):
        raise ValueError("expected_order must be a permutation of candidate indices")
    if (not isinstance(distances, list) or len(distances) != len(labels)
            or any(type(distance) is not int or not 0 <= distance <= MAX_LABEL for distance in distances)):
        raise ValueError("expected one bounded expected distance per ranked index")
    return normalize_label(fixture["query"]), labels, order, distances


def evaluate(query, labels, expected_order, expected_distances):
    if version("rapidfuzz") != VERSION:
        raise ValueError("expected the pinned RapidFuzz release")
    from rapidfuzz.distance import metrics_cpp

    if metrics_cpp.levenshtein_distance.__module__ != "rapidfuzz.distance.metrics_cpp":
        raise ValueError("expected the reviewed compiled RapidFuzz backend")
    distances = [metrics_cpp.levenshtein_distance(query, label, weights=(1, 1, 1)) for label in labels]
    order = sorted(range(len(labels)), key=lambda index: (distances[index], index))
    ranked_distances = [distances[index] for index in order]
    matches = order == expected_order and ranked_distances == expected_distances
    return (0 if matches else 1), {
        "status": "passed" if matches else "ranking-mismatch",
        "version": VERSION,
        "backend": "metrics_cpp",
        "order": order,
        "distances": ranked_distances,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("workspace", type=Path)
    parser.add_argument("fixture", type=Path)
    args = parser.parse_args()
    try:
        code, result = evaluate(*load_fixture(args.workspace, args.fixture))
    except (ImportError, OSError, RecursionError, ValueError) as error:
        parser.error(str(error))
    print(json.dumps(result, sort_keys=True))
    return code


if __name__ == "__main__":
    raise SystemExit(main())
