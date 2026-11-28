"""The video encoder tags every frame BT.709 (setparams after the YUV conversion), so FFmpeg 7.1, which takes the
encoder's colour tags from the frames, writes them; the stream -color_* options stay as well."""

import copy
import json
import pathlib
import shutil
import subprocess
import tempfile
import unittest

from engineering_os import video_pipeline as vp

SETPARAMS = "setparams=range=tv:color_primaries=bt709:color_trc=bt709:colorspace=bt709"


class Bt709FrameTagTests(unittest.TestCase):

    def command(self, root):
        sb = vp.validate_storyboard(copy.deepcopy(vp.SAMPLE_STORYBOARD))
        plan = vp.build_plan(sb)
        outputs = [{**variant, "path": root / f"{variant['name']}.mp4"} for variant in vp._variants(sb)]
        return sb, vp.encode_command(sb, plan, root / "audio.wav", outputs), outputs

    def test_each_output_chain_tags_frames_right_after_the_yuv_conversion(self):
        with tempfile.TemporaryDirectory() as temp:
            _, command, outputs = self.command(pathlib.Path(temp))
        graph = command[command.index("-filter_complex") + 1].split(";")
        chains = [chain for chain in graph if chain.endswith(tuple(f"[v{i}]" for i in range(len(outputs))))]
        self.assertEqual(len(chains), len(outputs))
        for chain in chains:
            self.assertIn(f"format=yuv420p,{SETPARAMS}", chain)
        for option in ("-colorspace", "-color_primaries", "-color_trc"):
            self.assertEqual(command.count(option), len(outputs), option)
        self.assertEqual(vp.BT709_SETPARAMS, SETPARAMS)

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "ffmpeg/ffprobe not installed")
    def test_the_chain_writes_bt709_tags_into_an_encoded_stream(self):
        with tempfile.TemporaryDirectory() as temp:
            out = pathlib.Path(temp) / "tagged.mp4"
            subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-nostdin", "-y", "-f", "lavfi", "-i",
                            "testsrc2=size=64x36:rate=10:duration=0.3", "-vf",
                            f"scale=out_color_matrix=bt709:out_range=tv,format=yuv420p,{SETPARAMS}",
                            "-c:v", "libx264", str(out)], check=True, capture_output=True, timeout=120)
            probe = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
                                    "stream=color_range,color_space,color_transfer,color_primaries", "-of", "json",
                                    str(out)], check=True, capture_output=True, text=True, timeout=60)
        stream = json.loads(probe.stdout)["streams"][0]
        self.assertEqual((stream.get("color_range"), stream.get("color_space"), stream.get("color_transfer"),
                          stream.get("color_primaries")), ("tv", "bt709", "bt709", "bt709"))


if __name__ == "__main__":
    unittest.main()
