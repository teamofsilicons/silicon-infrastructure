"""Tests of by_hand.py with a real git server in a folder. GitHub and the image store are made up, as in test_record_release.py."""
import sys
import unittest
from pathlib import Path

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_record_release as other  # noqa: E402
from test_record_release import GOOD, NEW, REPO, digest, git, rr  # noqa: E402

import by_hand  # noqa: E402

KNOWN = {"present": REPO}


class ByHand(unittest.TestCase):
    refused, pushed, ask = other.RecordRelease.refused, other.RecordRelease.pushed, other.RecordRelease.ask

    def setUp(self):
        other.RecordRelease.setUp(self)
        self.world.statuses["main"] = {"sha": NEW}

    def settings(self, text):
        """Somebody else changes the settings on main."""
        git(self.other, "pull", "-q", "origin", "main")
        (self.other / "apps/present/production/settings.yaml").write_text(text)
        git(self.other, "commit", "-qam", "settings"), git(self.other, "push", "-q", "origin", "main")
        self.world.git("pull", "-q", "origin", "main", check=False)     # fails when the world has an own commit, as in the third test

    def release(self, stored=lambda app, name, commit: digest(commit, name), app="present"):
        return by_hand.release(self.world, KNOWN, app, stored)

    def test_the_first_release_is_the_newest_commit_and_only_when_paused(self):
        self.refused("isn't paused", self.release)
        self.settings("env: {}\npaused: true\n")
        self.refused("aren't all in the image store", self.release, lambda app, name, commit: digest(commit) if name == "server" else None)
        self.assertEqual(self.release()[0]["commit"], NEW)
        self.assertEqual(yaml.safe_load(self.pushed("release.yaml"))["images"]["renderer"]["digest"], digest(NEW, "renderer"))
        self.assertFalse(self.release()[1], "asked twice")
        self.settings("env: {}\n")                                     # it runs now, and a second release needs no pause
        self.world.statuses["main"] = {"sha": GOOD}
        self.refused("is older than", self.release)

    def test_a_release_can_name_an_older_commit_that_has_an_image(self):
        self.settings("env: {}\npaused: true\n")
        only_old = lambda app, name, commit: digest(commit, name) if commit == GOOD else None  # noqa: E731
        self.refused("release present@COMMIT", self.release, only_old)
        self.world.statuses[GOOD[:7]] = {"sha": GOOD}
        self.assertEqual(self.release(only_old, f"present@{GOOD[:7]}")[0]["commit"], GOOD)
        self.world.statuses["0000000"] = None
        self.refused("has no commit 0000000", self.release, app="present@0000000")

    def test_start_and_pause(self):
        self.refused("was never released", by_hand.switch, self.world, ["present"], "start")
        self.settings("env: {}\npaused: true   # until its data has arrived\nmove_data:\n  commands: [[/x]]\n  room: 1Gi\nscale: { min: 1 }\n")
        self.release()
        self.assertEqual(by_hand.switch(self.world, ["present"], "start"), ["present"])
        self.assertEqual(self.pushed("settings.yaml"), "env: {}\nscale: { min: 1 }\n")
        self.assertNotIn("paused", self.pushed("values.yaml"))
        self.assertEqual(by_hand.switch(self.world, ["present"], "start"), [])
        self.assertEqual(by_hand.switch(self.world, ["present"], "pause"), ["present"])
        self.assertEqual(self.pushed("settings.yaml"), "env: {}\nscale: { min: 1 }\npaused: true\n")
        self.assertIn("paused: true", self.pushed("values.yaml"))
        self.assertIn(NEW, self.pushed("release.yaml"))
        for number in (2, 3):
            self.assertEqual(by_hand.switch(self.world, ["present"], "again"), ["present"])
            self.assertEqual(self.pushed("settings.yaml"), f"env: {{}}\nscale: {{ min: 1 }}\npaused: true\nsecrets_version: {number}\n")

    def test_a_push_in_between_is_not_lost(self):
        self.settings("env: {}\npaused: true\n")
        self.ask(GOOD)
        self.world.before_push = lambda: self.settings("env: { A: b }\npaused: true\n")
        self.assertEqual(by_hand.switch(self.world, ["present"], "start"), ["present"])
        self.assertEqual(self.pushed("settings.yaml"), "env: { A: b }\n")


if __name__ == "__main__":
    unittest.main()
