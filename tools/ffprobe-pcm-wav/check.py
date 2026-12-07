"""Check metadata on one simple PCM WAV using the reviewed WAV-only ffprobe build."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import stat
import struct
import subprocess
from tempfile import TemporaryDirectory


VERSION = "9.1"
BINARY_SHA256 = "18d45f66c22dfd3d2e493c2d755c40775e3ea3b70dc24227335f280047580343"
WAV_LIMIT = 256 * 1024
BINARY_LIMIT = 8 * 1024 * 1024
FIELDS = ("channels", "sample_rate", "bit_rate")


def read_regular(path, limit):
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC
    with os.fdopen(os.open(path, flags), "rb") as stream:
        info = os.fstat(stream.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
            raise ValueError("expected an independently stored regular file")
        data = stream.read(limit + 1)
    if len(data) > limit:
        raise ValueError("file exceeds the configured byte limit")
    return data


def parse_header(data):
    if (len(data) <= 44 or data[:4] != b"RIFF" or data[8:16] != b"WAVEfmt "
            or data[36:40] != b"data"):
        raise ValueError("expected a canonical RIFF WAV with only fmt and data chunks")

    riff_size = struct.unpack_from("<I", data, 4)[0]
    fmt_size, audio_format, channels, sample_rate, byte_rate, alignment, bits = struct.unpack_from("<IHHIIHH", data, 16)
    payload_size = struct.unpack_from("<I", data, 40)[0]
    if riff_size != len(data) - 8 or fmt_size != 16 or payload_size != len(data) - 44:
        raise ValueError("RIFF or WAV chunk sizes do not agree with the source")
    if audio_format != 1 or bits != 16 or channels not in (1, 2) or not 8000 <= sample_rate <= 96000:
        raise ValueError("expected one or two channels of signed 16-bit PCM at 8–96 kHz")
    if alignment != channels * 2 or byte_rate != sample_rate * alignment or payload_size % alignment:
        raise ValueError("PCM byte rate or sample frame size is inconsistent")
    return {"channels": channels, "sample_rate": sample_rate, "bit_rate": byte_rate * 8}


def probe(binary, data):
    contents = read_regular(binary, BINARY_LIMIT)
    if hashlib.sha256(contents).hexdigest() != BINARY_SHA256:
        raise ValueError("binary does not match the reviewed WAV-only ffprobe build")
    with TemporaryDirectory(prefix="f1-ffprobe-") as directory:
        executable = Path(directory) / "ffprobe"
        executable.write_bytes(contents)
        executable.chmod(0o500)
        command = [
            "bwrap", "--unshare-all", "--die-with-parent", "--new-session", "--clearenv",
            "--dev", "/dev", "--proc", "/proc", "--tmpfs", "/tmp",
            "--ro-bind", "/lib", "/lib", "--ro-bind", "/lib64", "/lib64",
            "--ro-bind", str(executable), "/ffprobe", "--chdir", "/tmp",
            "/ffprobe", "-hide_banner", "-v", "error", "-max_alloc", "16777216",
            "-protocol_whitelist", "pipe", "-format_whitelist", "wav", "-f", "wav",
            "-probesize", "8192", "-analyzeduration", "0", "-select_streams", "a:0",
            "-show_entries", "stream=codec_name,channels,sample_rate,bit_rate",
            "-of", "json", "-i", "pipe:0",
        ]
        run = subprocess.run(command, input=data, capture_output=True, timeout=10, check=False)
    if run.returncode or not run.stdout:
        raise ValueError(f"isolated ffprobe did not return stream metadata (exit {run.returncode})")
    try:
        report = json.loads(run.stdout)
        streams = report["streams"]
        if len(streams) != 1 or streams[0]["codec_name"] != "pcm_s16le":
            raise ValueError("ffprobe stream did not match the required PCM codec")
        return {key: int(streams[0][key]) for key in FIELDS}
    except (KeyError, TypeError, IndexError) as error:
        raise ValueError("ffprobe returned an incomplete stream report") from error


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binary", required=True, type=Path)
    parser.add_argument("--workspace", required=True, type=Path)
    parser.add_argument("--audio", required=True, type=Path)
    parser.add_argument("--channels", required=True, type=int, choices=(1, 2))
    parser.add_argument("--sample-rate", required=True, type=int)
    args = parser.parse_args()
    try:
        if not 8000 <= args.sample_rate <= 96000:
            raise ValueError("expected sample rate must be in the 8–96 kHz range")
        workspace = args.workspace.resolve(strict=True)
        audio = (workspace / args.audio).resolve(strict=True)
        if args.audio.is_absolute() or not audio.is_relative_to(workspace) or audio.suffix.lower() != ".wav":
            raise ValueError("expected a relative WAV file inside the authorized workspace")
        data = read_regular(audio, WAV_LIMIT)
        header = parse_header(data)
        observed = probe(args.binary, data)
        if observed != header:
            raise ValueError("ffprobe metadata does not agree with the validated PCM header")
        expected = {"channels": args.channels, "sample_rate": args.sample_rate,
                    "bit_rate": args.channels * args.sample_rate * 16}
        mismatched = [key for key in FIELDS if expected[key] != observed[key]]
        result = {"status": "mismatch" if mismatched else "matched", "version": VERSION,
                  "codec": "pcm_s16le", "observed": observed, "expected": expected, "mismatched": mismatched}
        code = 1 if mismatched else 0
    except (OSError, ValueError, subprocess.TimeoutExpired) as error:
        code, result = 2, {"status": "refused", "reason": str(error)}
    print(json.dumps(result))
    return code


if __name__ == "__main__":
    raise SystemExit(main())
