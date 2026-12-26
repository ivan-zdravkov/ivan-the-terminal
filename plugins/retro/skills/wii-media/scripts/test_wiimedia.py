"""Tests for wiimedia: the crop/scale/pad maths, fps and audio decisions, WiiMC checks, holes and plans."""
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import wiimedia  # noqa: E402


def v(w, h, sar="1:1", fps="25/1", field="progressive", **kw):
    return {"codec_type": "video", "index": 0, "width": w, "height": h, "sample_aspect_ratio": sar,
            "avg_frame_rate": fps, "field_order": field, **kw}


class Filter(unittest.TestCase):
    def test_16x9_square_pixels_gets_14x9_crop(self):
        # the recipe used for Mr. Bean: 720x404 -> crop 628, 640x412 + 34 px bars
        self.assertEqual(wiimedia.video_filter(v(720, 404)), "crop=628:404,scale=640:412,pad=640:480:0:34,setsar=1")

    def test_wider_source_same_picture(self):
        self.assertEqual(wiimedia.video_filter(v(896, 504)), "crop=784:504,scale=640:412,pad=640:480:0:34,setsar=1")

    def test_anamorphic_pal_dvd_uses_display_aspect(self):
        # 720x576 at SAR 64:45 is 16:9 on screen: the crop is in stored pixels
        self.assertEqual(wiimedia.video_filter(v(720, 576, "64:45")), "crop=630:576,scale=640:412,pad=640:480:0:34,setsar=1")

    def test_4x3_source_fills_the_screen(self):
        self.assertEqual(wiimedia.video_filter(v(640, 480)), "scale=640:480,pad=640:480:0:0,setsar=1")

    def test_full_43_crop_and_letterbox(self):
        self.assertEqual(wiimedia.video_filter(v(1280, 720), "4:3"), "crop=960:720,scale=640:480,pad=640:480:0:0,setsar=1")
        self.assertEqual(wiimedia.video_filter(v(1280, 720), "letterbox"), "scale=640:360,pad=640:480:0:60,setsar=1")

    def test_50fps_is_halved_and_interlaced_deinterlaced(self):
        self.assertTrue(wiimedia.video_filter(v(720, 404, fps="50/1")).endswith(",fps=25/1"))
        self.assertTrue(wiimedia.video_filter(v(720, 404, fps="60000/1001")).endswith(",fps=30000/1001"))
        self.assertNotIn("fps=", wiimedia.video_filter(v(720, 404, fps="24000/1001")))
        self.assertTrue(wiimedia.video_filter(v(720, 576, "16:15", field="tt")).startswith("yadif,"))


class Audio(unittest.TestCase):
    def test_stereo_aac_is_copied_rest_reencoded(self):
        self.assertEqual(wiimedia.audio_args({"codec_name": "aac", "profile": "LC", "channels": 2, "sample_rate": "48000"}), ["-c:a", "copy"])
        self.assertIn("aac", wiimedia.audio_args({"codec_name": "ac3", "channels": 6, "sample_rate": "48000"}))
        self.assertIn("2", wiimedia.audio_args({"codec_name": "aac", "profile": "LC", "channels": 6, "sample_rate": "48000"}))
        self.assertEqual(wiimedia.audio_args(None), ["-an"])

    def test_language_pick(self):
        info = {"streams": [{"codec_type": "audio", "index": 1, "tags": {"language": "eng"}, "disposition": {"default": 1}},
                            {"codec_type": "audio", "index": 2, "tags": {"language": "bul"}, "disposition": {"default": 0}}]}
        self.assertEqual(wiimedia.pick_audio(info, "bul")["index"], 2)
        self.assertEqual(wiimedia.pick_audio(info, None)["index"], 1)
        self.assertEqual(wiimedia.pick_audio(info, "fre")["index"], 1)


class Check(unittest.TestCase):
    def info(self, video, audio="aac", channels=2):
        return {"streams": [video, {"codec_type": "audio", "codec_name": audio, "channels": channels}]}

    def test_plays_as_is(self):
        self.assertEqual(wiimedia.wiimc_problems(self.info(v(640, 480, codec_name="mpeg4"), "mp3")), [])
        self.assertEqual(wiimedia.wiimc_problems(self.info(v(640, 480, codec_name="h264", profile="High", level=30, refs=2))), [])

    def test_flags_what_wiimc_chokes_on(self):
        p = wiimedia.wiimc_problems(self.info(v(720, 404, fps="50/1", codec_name="hevc"), "opus"))
        self.assertTrue(any("hevc" in x for x in p))
        self.assertTrue(any("14:9" in x for x in p))
        self.assertTrue(any("fps" in x for x in p))
        self.assertTrue(any("opus" in x for x in p))
        self.assertTrue(any("High@4" in x for x in wiimedia.wiimc_problems(self.info(v(640, 480, codec_name="h264", profile="High", level=40)))))


class Files(unittest.TestCase):
    def test_holes_counts_zero_blocks_after_the_header(self):
        with tempfile.TemporaryDirectory() as d:
            f = Path(d, "a.avi")
            blk = wiimedia.HOLE
            f.write_bytes(bytes(blk * 4) + b"\1" * blk + bytes(blk * 2) + b"\1" * blk)
            self.assertEqual(wiimedia.holes(f), 2)

    def test_plan_reads_tab_pairs_and_rejects_bad_lines(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d, "plan.tsv")
            p.write_text("# comment\n\na.mkv\tSeason 1/S01E01 Pilot.mp4\n", encoding="utf-8")
            self.assertEqual(wiimedia.read_plan(p), [(Path("a.mkv"), Path("Season 1/S01E01 Pilot.mp4"))])
            p.write_text("a.mkv Season 1\n", encoding="utf-8")
            with self.assertRaises(SystemExit):
                wiimedia.read_plan(p)


if __name__ == "__main__":
    unittest.main()
