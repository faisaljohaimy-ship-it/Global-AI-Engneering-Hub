---
name: pcm-wav-metadata-review
description: Verify channels, sample rate, and bitrate for one canonical signed 16-bit PCM WAV. Use for an explicit offline audio export metadata check.
---

1. Identify the approved WAV asset, its expected channel count, and its sample frequency. Use only the reader scope documented for canonical RIFF with a standard format chunk and data chunk.
2. Run `python3 tools/ffprobe-pcm-wav/check.py --binary FFPROBE --workspace WORKSPACE --audio AUDIO.wav --channels 2 --sample-rate 48000`. The gate checks the RIFF layout and runs the pinned WAV-only ffprobe on standard input.
3. Exit 0 matches the expected channels, sample rate, and computed PCM bitrate. Exit 1 reports a mismatch. Exit 2 refuses an unsupported layout, invalid header, or unavailable tool. Record the asset revision and observed values.
4. Reproduce the isolated synthetic cases with `python3 scripts/probe_pcm_wav_metadata.py FFPROBE`. Playback, perceived quality, and mastering checks require different evidence.
