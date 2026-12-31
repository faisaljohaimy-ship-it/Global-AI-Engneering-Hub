# WAV-only ffprobe metadata gate

This gate uses the [FFmpeg 9.1 official source release](https://ffmpeg.org/releases/ffmpeg-9.1.tar.xz), source commit `74e4393595cf2b5857f0da925c4e0dd74ea306e5`. The archive SHA-256 is `1a4d394ae63d190a526cd052eb4415c156b5c5e2df37efab41a7de0b8fde2433`. The [detached signature](https://ffmpeg.org/releases/ffmpeg-9.1.tar.xz.asc) was verified against FFmpeg release key fingerprint `FCF986EA15E6E293A5644F10B4322F04D67658D8`. FFmpeg contributors publish the selected configuration under LGPL-2.1-or-later. Preserve the publisher's license and source archive with the private runtime.

Verify the archive and unpack it into a dedicated build directory outside the checkout. In the reviewed Debian x86-64 GCC 14.2.0 environment, the following build enables only the WAV demuxer, PCM signed 16-bit little-endian decoder, and pipe protocol. It yields exactly one program, ffprobe, with no networking or external media libraries. The executable remains in the private source directory.

```sh
bwrap --unshare-all --die-with-parent --ro-bind / / --dev-bind /dev /dev --proc /proc --tmpfs /tmp \
  --bind "$FFMPEG_BUILD" /tmp/ffmpeg-build --chdir /tmp/ffmpeg-build \
  --clearenv --setenv PATH /usr/bin:/bin --setenv HOME /tmp --setenv LANG C.UTF-8 \
  bash -eu -c '
    export SOURCE_DATE_EPOCH=1795133900
    ./configure --cc=gcc --disable-everything --disable-autodetect --disable-network \
      --disable-programs --enable-ffprobe --disable-doc --disable-debug --disable-x86asm \
      --enable-small --disable-avdevice --disable-avfilter --disable-swscale --disable-swresample \
      --enable-demuxer=wav --enable-decoder=pcm_s16le --enable-protocol=pipe \
      --extra-cflags=-ffile-prefix-map=/tmp/ffmpeg-build=. --extra-ldflags=-Wl,--build-id=none
    make -j3 ffprobe
  '
sha256sum "$FFMPEG_BUILD/ffprobe"
```

The runner compares the Linux x86-64 executable against the SHA-256 in `check.py`, then runs the verified bytes in a new network namespace with no workspace mount or user configuration.

```sh
python3 tools/ffprobe-pcm-wav/check.py --binary "$FFPROBE" --workspace "$WORKSPACE" \
  --audio export.wav --channels 2 --sample-rate 48000
python3 scripts/probe_pcm_wav_metadata.py "$FFPROBE"
```

The input is one authorized RIFF WAV up to 256 KiB with only a standard format chunk and a nonempty data chunk. It must contain one or two channels of PCM signed 16-bit little-endian audio at 8–96 kHz. The tool checks chunk sizes and byte rate before starting ffprobe and compares the observed metadata with the RIFF header. Exit 0 matches the requested metadata, exit 1 reports a mismatch, and exit 2 refuses unsupported input or setup. The report contains metadata only.
