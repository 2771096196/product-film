"""Offline tests for public source checks. Run python -m unittest discover -s tests."""
import base64
import hashlib
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import openfilm_updates as up
import product_film as pf


class UpdateChecks(unittest.TestCase):
    def test_included_guides_match_git_objects(self):
        self.assertEqual(up.local_issues(), [])

    def test_commit_change_discovers_new_skill(self):
        commit = "a" * 40
        names = [*up.SNAPSHOT["skills"], "example"]
        tree = {"sha": commit, "tree": [
            {"path": up.skill_path(name), "sha": "b" * 40} for name in names
        ]}
        replies = [{"object": {"sha": commit}}, tree, {"version": "9.0.0"}]
        with patch.object(up, "get", side_effect=list(map(json.dumps, replies))):
            self.assertEqual(set(up.read_skills()["skills"]), set(names))

    def test_disagreeing_desktop_channels_stop_download(self):
        feed = b"version: 1.2.3\npath: 1.2.3/OpenFilm-Setup-x64.exe\nsize: 234\n"
        with patch.object(up, "get", side_effect=[feed, b'{"tag_name":"v1.2.4"}']):
            with self.assertRaises(ValueError):
                up.desktop_release()

    def test_both_hashes_and_size_required(self):
        data = b"installer test fixture"
        with tempfile.TemporaryDirectory() as root:
            file = Path(root) / "fixture"
            file.write_bytes(data)
            info = {"sha256": hashlib.sha256(data).hexdigest(), "size": len(data),
                    "sha512": base64.b64encode(hashlib.sha512(data).digest()).decode()}
            up.verify(file, info)
            for key in info:
                with self.subTest(key=key), self.assertRaises(ValueError):
                    up.verify(file, {**info, key: "incorrect"})

    def test_engine_selection_respects_pin_and_explicit_choice(self):
        version = up.SNAPSHOT["desktop"]["version"]
        with patch.dict(os.environ, PRODUCT_FILM_ENGINE="auto"):
            with patch.object(pf, "desktop", return_value=(Path("desktop"), version)):
                self.assertEqual(pf.selected()[2], "desktop")
                os.environ["PRODUCT_FILM_ENGINE"] = "npm"
                self.assertEqual(pf.selected()[2], "npm")
            os.environ["PRODUCT_FILM_ENGINE"] = "auto"
            with patch.object(pf, "desktop", return_value=(Path("other"), "9.9.9")):
                self.assertEqual(pf.selected()[2], "npm")
                os.environ["PRODUCT_FILM_ENGINE"] = "desktop"
                with self.assertRaises(RuntimeError):
                    pf.selected()
