"""Tests for mcp_kdenlive.tools.external_media: no running Kdenlive and no browser needed.

The module does not render anything itself. It records where external media (Blender, ComfyUI)
came from, checks the files technically and syncs the shot list with markers. The verify tests
make their own small media files with ffmpeg in EXTERNAL_MEDIA_WORKDIR (default F:/kdenlive-work/external-media).
"""


import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from mcp_kdenlive.tools.external_media import RenderRequest  # noqa: E402
from mcp_kdenlive.tools.external_media.context import export_timeline_context  # noqa: E402
from mcp_kdenlive.tools.external_media.registry import ExternalMediaRecord, ExternalMediaRegistry  # noqa: E402
from mcp_kdenlive.tools.external_media.renderers.base import workdir  # noqa: E402
from mcp_kdenlive.tools.external_media.renderers.blender import BlenderRenderer  # noqa: E402
from mcp_kdenlive.tools.external_media.verify import alpha_at, has_alpha_pixfmt, probe  # noqa: E402
from mcp_kdenlive.tools.external_media.shotlist import Shot, parse_shotlist, render_shotlist, sync_plan  # noqa: E402

SCENE = Path("scene.blend")


def _have_ffmpeg() -> bool:
    return bool(shutil.which("ffmpeg") and shutil.which("ffprobe"))


class FakeProvider:
    def project_profile(self):
        return {"fps": 25.0, "width": 1920, "height": 1080}

    def markers(self):
        return [{"frame": 250, "comment": "chorus", "color": "red"}, {"frame": 0, "comment": "start", "color": "blue"}]

    def cuts(self):
        return [125, 0, 300]

    def subtitles(self):
        return [{"start": 10, "end": 50, "text": "hello"}]

    def reference_frame(self, frame, out_path):
        if frame > 1000:
            return None
        out_path.write_bytes(b"jpg")
        return out_path


class TestContext(unittest.TestCase):
    def test_export_is_sorted_and_written(self):
        with tempfile.TemporaryDirectory(dir=workdir()) as d:
            ctx = export_timeline_context(FakeProvider(), at_frame=100, out_dir=Path(d), ref_span=50)
            self.assertEqual([m["frame"] for m in ctx["markers"]], [0, 250])
            self.assertEqual(ctx["cuts"], [0, 125, 300])
            self.assertEqual(sorted(ctx["reference_frames"]), ["100", "150"])
            on_disk = json.loads((Path(d) / "timeline_context.json").read_text(encoding="utf-8"))
            self.assertEqual(on_disk["profile"]["fps"], 25.0)

    def test_unrenderable_reference_is_null(self):
        with tempfile.TemporaryDirectory(dir=workdir()) as d:
            ctx = export_timeline_context(FakeProvider(), at_frame=2000, out_dir=Path(d))
            self.assertIsNone(ctx["reference_frames"]["2000"])


class TestRegistry(unittest.TestCase):
    def test_roundtrip_and_replace(self):
        with tempfile.TemporaryDirectory(dir=workdir()) as d:
            reg = ExternalMediaRegistry(Path(d) / "external_media.json")
            rec = ExternalMediaRecord("17", "F:/s/scene.blend", "blender", 0, 75, "prores4444", "F:/o/scene.mov")
            reg.put(rec)
            self.assertEqual(reg.get("17"), rec)
            reg.put(ExternalMediaRecord("17", "F:/s/scene.blend", "blender", 0, 75, "prores4444", "F:/o/scene_v2.mov"))
            self.assertEqual(len(reg.all()), 1)
            self.assertEqual(reg.get("17").output, "F:/o/scene_v2.mov")
            with self.assertRaises(KeyError):
                reg.get("99")


class TestShotlist(unittest.TestCase):
    TEXT = "| shot | frame | title |\n|---|---|---|\n| 02 | 125 | Cup |\n| 01 | 0 | Opening |\n"

    def test_parse_skips_header_and_sorts(self):
        shots = parse_shotlist(self.TEXT)
        self.assertEqual([(s.shot, s.frame) for s in shots], [("01", 0), ("02", 125)])

    def test_roundtrip(self):
        shots = parse_shotlist(self.TEXT)
        self.assertEqual(parse_shotlist(render_shotlist(shots)), shots)

    def test_plan_add_conflict_and_extra(self):
        shots = parse_shotlist(self.TEXT) + [Shot("03", 300, "Wall")]
        markers = [{"frame": 0, "comment": "Opening"}, {"frame": 125, "comment": "Other"}, {"frame": 500, "comment": "x"}]
        plan = sync_plan(shots, markers)
        self.assertEqual([s.frame for s in plan.add_markers], [300])
        self.assertEqual([(s.frame, m["comment"]) for s, m in plan.conflicts], [(125, "Other")])
        self.assertEqual([m["frame"] for m in plan.add_shots], [500])

    def test_duplicate_frames_reported(self):
        plan = sync_plan([Shot("1", 10, "a"), Shot("2", 10, "b")], [])
        self.assertEqual(plan.duplicates, [10])


class TestRenderRequest(unittest.TestCase):
    def test_validation(self):
        base = dict(scene=SCENE, out_dir=Path("."), fps=25.0, width=320, height=180)
        with self.assertRaises(ValueError):
            RenderRequest(start=5, end=5, **base).validate()
        with self.assertRaises(ValueError):
            RenderRequest(start=0, end=5, fmt="gif", **base).validate()
        RenderRequest(start=0, end=5, **base).validate()


class TestBlender(unittest.TestCase):
    def test_builds_command_without_running(self):
        req = RenderRequest(scene=Path("scene.blend"), out_dir=Path("out"), start=10, end=20, fps=25.0, width=1920, height=1080)
        cmd = BlenderRenderer("blender").build_command(req)
        self.assertEqual(cmd[:3], ["blender", "-b", "scene.blend"])
        self.assertIn("-s", cmd)
        self.assertEqual(cmd[cmd.index("-s") + 1], "10")
        self.assertEqual(cmd[cmd.index("-e") + 1], "19")        # end is exclusive
        self.assertTrue(any("film_transparent=True" in c for c in cmd))
        with self.assertRaises(NotImplementedError):
            BlenderRenderer().render(req)


@unittest.skipUnless(_have_ffmpeg(), "needs ffmpeg and ffprobe")
class TestVerify(unittest.TestCase):
    """25 frames of 64x64 at 25 fps; red at alpha 0.5 on the left half, transparent on the right half."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp(dir=workdir()))
        src = ("color=c=red@0.5:s=32x64:r=25:d=1[l];color=c=black@0.0:s=32x64:r=25:d=1[r];"
               "[l][r]hstack,format=yuva444p10le")
        cls.mov = cls.tmp / "test.mov"
        subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", src, "-c:v", "prores_ks",
                        "-profile:v", "4444", "-pix_fmt", "yuva444p10le", str(cls.mov)], check=True)
        cls.plain = cls.tmp / "plain.mp4"
        subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", "color=c=red:s=64x64:r=25:d=1",
                        "-c:v", "libx264", "-pix_fmt", "yuv420p", str(cls.plain)], check=True)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def test_probe_frames_codec_and_size(self):
        info = probe(self.mov)
        self.assertEqual(info["frames"], 25)
        self.assertEqual(info["codec"], "prores")
        self.assertEqual((info["width"], info["height"]), (64, 64))
        self.assertEqual(info["rate"], "25/1")

    def test_alpha_pixfmt_detected(self):
        self.assertTrue(has_alpha_pixfmt(probe(self.mov)["pix_fmt"]))
        self.assertFalse(has_alpha_pixfmt(probe(self.plain)["pix_fmt"]))

    def test_alpha_values(self):
        self.assertTrue(120 <= alpha_at(self.mov, 10, 30, frame=0) <= 136)   # 0.5 * 255
        self.assertEqual(alpha_at(self.mov, 50, 30, frame=0), 0)
        self.assertTrue(120 <= alpha_at(self.mov, 10, 30, frame=24) <= 136)  # last frame


if __name__ == "__main__":
    unittest.main()
