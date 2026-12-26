"""Run offline without model files or an OpenFilm installation."""
from pathlib import Path
import json
import sys
import tempfile
import unittest
from unittest.mock import patch
import wave

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import assemble
import mambo
from mambo_readback import normalize
from mambo_tracks import build_tracks


class Narration(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.out = Path(self.temp.name) / "配音 1"
        (self.out / "raw").mkdir(parents=True)
        self.lines = mambo.parse_lines([{"id": "One", "text": "1.6 倍", "spoken": "一点六倍", "at": 0.25},
                                        {"id": "Two", "text": "再看一次。"}], 1)
        for line in self.lines:
            with wave.open(str(self.out / "raw" / (line["id"] + ".wav")), "wb") as f:
                f.setparams((1, 2, 32000, 0, "NONE", ""))
                f.writeframes(b"\x00\x10\x00\xf0" * 8000)

    def test_timing_and_visible_words(self):
        voice = build_tracks(self.out, self.lines, gap=0.25)
        self.assertEqual(voice["captions"], [[0.25, 0.75, "1.6 倍"], [1, 1.5, "再看一次。"]])
        self.assertEqual(voice["duration"], 1.5)
        self.assertNotIn("一点六", (self.out / "captions.srt").read_text("utf8"))
        with self.assertRaises(FileExistsError):
            build_tracks(self.out, self.lines)

    def test_conflict_does_not_truncate_speech(self):
        self.lines[1]["at"] = 0.5
        with self.assertRaisesRegex(ValueError, "重叠"):
            build_tracks(self.out, self.lines)
        self.assertFalse((self.out / "voice.json").exists())
        self.assertTrue((self.out / "raw/One.wav").exists())

    def test_reuse_changed_caption_without_inference(self):
        for name, data in (("script", self.lines), ("settings", {"voice_key": "sample"})):
            mambo.save(self.out / (name + ".json"), data)
        changed = [dict(self.lines[0], text="放大 1.6 倍"), self.lines[1]]
        new = self.out.parent / "配音 2"
        with patch.object(mambo, "paths", return_value={}), patch.object(mambo, "check"), \
                patch.object(mambo, "signature", return_value="sample"), patch.object(mambo, "invoke") as call:
            result = mambo.say(new, changed, reuse=self.out)
            call.assert_not_called()
        self.assertEqual(mambo.read(result)["captions"][0][2], "放大 1.6 倍")
        self.assertEqual((new / "raw/One.wav").read_bytes(), (self.out / "raw/One.wav").read_bytes())

    def test_manifest_uses_relative_files(self):
        data = build_tracks(self.out, self.lines)
        plan = {"captions": [[0, 0.2, "片名"]]}
        assemble.add_voice(plan, self.out / "voice.json")
        self.assertEqual(Path(plan["audio"][0]["src"]), (self.out / "voice.wav").resolve())
        self.assertEqual(len(plan["captions"]), 3)
        data["audio"][0]["src"] = "../outside.wav"
        path = self.out / "external.json"
        path.write_text(json.dumps(data), encoding="utf8")
        with self.assertRaises(ValueError):
            assemble.add_voice({}, path)

    def test_bad_lines(self):
        for value in ([], [" "], [{"text": "句子", "id": "COM1"}],
                      [{"text": "句子", "at": -1}], [{"text": "句子", "speed": float("nan")}],
                      [{"text": "句子", "id": "A"}, {"text": "重号", "id": "a"}]):
            with self.subTest(value=value), self.assertRaises(ValueError):
                mambo.parse_lines(value, 1)

    def test_numeral_comparison(self):
        self.assertEqual(normalize("放大 1.6 倍。"), normalize("放大一点六倍"))
        self.assertNotEqual(normalize("1.6"), normalize("16"))
        self.assertNotEqual(normalize("全景"), normalize("前景"))

    def test_missing_configuration_is_optional(self):
        with patch.dict(mambo.os.environ, {"MAMBO_VIDEO_HOME": ""}), \
                patch.object(mambo, "CONFIG", self.out / "nonexistent.json"):
            with self.assertRaisesRegex(ValueError, "configure"):
                mambo.paths()
