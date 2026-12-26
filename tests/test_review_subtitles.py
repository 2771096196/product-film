"""Subtitle checks without media, external services or model downloads."""
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import assemble
import review


class SubtitleReview(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.srt = self.root / "captions.srt"
        self.vtt = self.root / "captions.vtt"
        self.voice = self.root / "voice.json"
        self.report = {"errors": []}
        self.srt.write_text("1\n00:00:00,000 --> 00:00:00,900\n片头\n\n"
                            "2\n00:00:01,000 --> 00:00:02,000\n核对甲 & 乙\n\n"
                            "3\n00:00:03,000 --> 00:00:04,000\n第 2 段\n", "utf8")

    def srt_cues(self):
        return review.srt_review(self.srt, 5, self.report)

    def compare_voice(self, data):
        self.voice.write_text(json.dumps(data, ensure_ascii=False), "utf-8-sig")
        review.voice_review(self.voice, self.srt_cues(), self.report)

    def test_actual_assembler_format(self):
        plan = self.root / "edit.json"
        (self.root / "source.mp4").touch()
        plan.write_text(json.dumps({"shots": [{"id": "First", "src": "source.mp4"}],
                                    "captions": [[0.12, 2.27, """<A> & "B" 'C'""", 80]]}), "utf8")
        project = self.root / "project"
        with patch.object(assemble, "probe", return_value={
            "streams": [{"codec_type": "video", "duration": "5"}]
        }):
            assemble.build(plan, project)
        self.srt = project / "captions.srt"
        review.vtt_review(project / "captions.vtt", self.srt_cues(), self.report)
        self.assertEqual(self.report["errors"], [])
        self.assertEqual(self.report["vtt"]["cues"], 1)

    def test_settings_comments_styling_and_short_timestamps(self):
        self.vtt.write_text(
            "WEBVTT test\nKind: captions\n\nNOTE comment\ncomment\n\n"
            "REGION\nid:bottom\n\n00:00.000 --> 00:00.900\n片头\n\n"
            "my-cue\n00:01.002 --> 00:02.000 line:80% align:center\n"
            "<v 甲><i>核对甲</i> &amp; 乙</v>\n\n"
            "00:00:03.000 --> 00:00:04.000\n<c.title>第 2</c>\n段\n",
            "utf-8-sig")
        review.vtt_review(self.vtt, self.srt_cues(), self.report)
        self.assertEqual(self.report["errors"], [])

    def test_vtt_difference_and_missing_header(self):
        self.vtt.write_text("WEBVTT\n\n00:00.050 --> 00:00.900\n不同正文\n", "utf8")
        review.vtt_review(self.vtt, self.srt_cues(), self.report)
        errors = " ".join(self.report["errors"])
        for label in ("条数", "时码", "正文"):
            self.assertIn(label, errors)
        self.assertNotIn("不同正文", errors)
        self.vtt.write_text("00:00.000 --> 00:00.900\n片头\n", "utf8")
        review.vtt_review(self.vtt, self.srt_cues(), self.report)
        self.assertIn("文件头", " ".join(self.report["errors"]))

    def test_voice_skips_titles_and_uses_screen_text(self):
        self.compare_voice({"captions": [[1.0019, 2, "核对甲 & 乙"], [3, 4, "第 2 段", 80]],
                            "lines": [{"spoken": "第二段"}]})
        self.assertEqual(self.report["errors"], [])
        self.assertEqual(self.report["voice_json"]["matched"], 2)
        self.assertNotIn("核对甲", json.dumps(self.report, ensure_ascii=False))

    def test_voice_and_replacement_fallbacks(self):
        for field, start in (("lines", "at"), ("segments", "start")):
            with self.subTest(field=field):
                self.compare_voice({field: [{start: 3, "end": 4, "text": "第 2 段", "spoken": "第二段"}]})
                self.assertEqual(self.report["errors"], [])
                self.assertEqual(self.report["voice_json"]["matched"], 1)

    def test_missing_wrong_time_or_wording_and_duplicate(self):
        self.compare_voice({"captions": [[0.91, 0.99, "漏掉的句子"], [1, 2.01, "核对甲 & 乙"],
                                          [3, 4, "另一段"], [3, 4, "第 2 段"], [3, 4, "第 2 段"]]})
        self.assertEqual(self.report["voice_json"]["matched"], 1)
        self.assertEqual(len(self.report["errors"]), 4)
        errors = " ".join(self.report["errors"])
        for label in ("缺少", "时码", "正文"):
            self.assertIn(label, errors)
        self.assertNotIn("漏掉的句子", errors)

    def test_invalid_voice_rows(self):
        for data in ({}, {"captions": []}, {"captions": [[True, 2, "x"]]},
                     {"lines": [{}]}, {"captions": [[2, 1, "x"]]}):
            with self.subTest(data=data):
                self.report = {"errors": []}
                self.compare_voice(data)
                self.assertTrue(self.report["errors"])

    def test_arguments_require_srt(self):
        for arg in ("--vtt", "--voice-json"):
            with patch.object(sys, "argv", ["review", "file", "--out", "new", arg, "file"]), \
                    redirect_stderr(StringIO()), self.assertRaises(SystemExit) as stop:
                review.main()
            self.assertEqual(stop.exception.code, 2)

    def test_cli_preserves_srt_only_and_reports_mismatch(self):
        source = self.root / "source.mp4"
        source.touch()
        self.voice.write_text('{"captions":[[1,2,"redacted"]]}', "utf8")
        for n, extra in enumerate(([], ["--voice-json", str(self.voice)])):
            out = self.root / str(n)
            argv = ["review", str(source), "--out", str(out), "--srt", str(self.srt), *extra]
            with patch.object(sys, "argv", argv), redirect_stdout(StringIO()), \
                    patch.object(review, "probe", return_value=({}, [], {"index": 0, "duration": 5}, None)), \
                    patch.object(review, "video_review"):
                self.assertEqual(review.main(), n)
            result = (out / "report.json").read_text("utf8")
            self.assertNotIn("redacted", result)
            self.assertEqual(json.loads(result)["srt"]["cues"], 3)


if __name__ == "__main__":
    unittest.main()
