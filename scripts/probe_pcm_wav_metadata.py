"""Exercise actual WAV-only ffprobe metadata on short synthetic PCM recordings."""

from io import BytesIO
import json
from pathlib import Path
import struct
import subprocess
import sys
from tempfile import TemporaryDirectory
import wave


def synthetic(channels, rate):
    buffer = BytesIO()
    with wave.open(buffer, "wb") as audio:
        audio.setnchannels(channels)
        audio.setsampwidth(2)
        audio.setframerate(rate)
        audio.writeframes(b"\x00" * (200 * channels * 2))
    return buffer.getvalue()


def main():
    binary = Path(sys.argv[1])
    tool = Path(__file__).resolve().parents[1] / "tools/ffprobe-pcm-wav/check.py"
    correct = synthetic(2, 48000)
    extended = b"JUNK" + struct.pack("<I", 4) + b"\x00" * 4
    wrong_riff = b"RIFF" + struct.pack("<I", len(correct) - 8 + len(extended)) + correct[8:12] + extended + correct[12:]
    cases = (
        ("stereo_48khz", correct, 0, []),
        ("mono_instead_of_stereo", synthetic(1, 48000), 1, ["channels", "bit_rate"]),
        ("wrong_sample_frequency", synthetic(2, 44100), 1, ["sample_rate", "bit_rate"]),
        ("extended_riff", wrong_riff, 2, None),
        ("truncated_pcm_data", correct[:-1], 2, None),
    )
    reports = {}
    with TemporaryDirectory(prefix="f1-pcm-wav-") as directory:
        root = Path(directory)

        def run(data, executable):
            (root / "fixture.wav").write_bytes(data)
            result = subprocess.run(
                [sys.executable, str(tool), "--binary", str(executable), "--workspace", directory,
                 "--audio", "fixture.wav", "--channels", "2", "--sample-rate", "48000"],
                capture_output=True, text=True, check=False, timeout=15,
            )
            return result.returncode, json.loads(result.stdout)

        for name, expected_wav, exit_status, mismatched in cases:
            code, report = run(expected_wav, binary)
            assert code == exit_status and report.get("mismatched") == mismatched, report
            reports[name] = {"exit": code, **report}

        modified = root / "modified-ffprobe"
        binary_data = bytearray(binary.read_bytes())
        binary_data[0] ^= 1
        modified.write_bytes(binary_data)
        code, report = run(correct, modified)
        assert code == 2 and report["reason"] == "binary does not match the reviewed WAV-only ffprobe build"
        reports["modified_runtime"] = {"exit": code, **report}

    assert reports["stereo_48khz"]["observed"] == {"channels": 2, "sample_rate": 48000, "bit_rate": 1536000}
    print(json.dumps({"status": "passed", "fixture": "canonical RIFF signed PCM silence",
                      "cases": reports}, indent=2))


if __name__ == "__main__":
    main()
