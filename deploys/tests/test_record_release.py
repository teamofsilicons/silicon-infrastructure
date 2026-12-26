"""Tests of record_release.py with a real git repo, and made-up answers from GitHub and the image store."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "deploys"))
import record_release as rr  # noqa: E402

OLD, GOOD, NEW, STRANGE = "1" * 40, "2" * 40, "3" * 40, "f" * 40
ORDER = [OLD, GOOD, NEW]                       # as they are on main of the app's repo
REPO = "teamofsilicons/silicon-present"


def digest(commit, name="server"):
    return "sha256:" + ("a" if name == "server" else "b") + commit[0] * 63


class World(rr.World):
    """The real git part. GitHub, the image store and the values script are made up."""

    def __init__(self, root, workers=("renderer",)):
        super().__init__(root, None)
        self.statuses, self.workers, self.name, self.refuse, self.before_push = {}, list(workers), "present", None, None
        self.thrown_away = set()                # commits whose images the image store no longer has

    def github(self, path, raw=False):
        path = path.removeprefix(f"/repos/{REPO}")
        if path.startswith("/compare/"):
            first, second = path.removeprefix("/compare/").split("...")
            if second not in ORDER:
                return None
            first = NEW if first == "main" else first
            step = ORDER.index(second) - ORDER.index(first)
            return {"status": "identical" if not step else "ahead" if step > 0 else "behind"}
        if path.startswith("/contents/"):
            return yaml.safe_dump({"name": self.name, "commit_for_test": path[-40:],
                                   "workers": [{"name": w, "dockerfile": f"{w}/Dockerfile"} for w in self.workers]})
        return self.statuses.get(path.split("/")[2], [])

    def image(self, repository, value):
        for commit in set(ORDER) - self.thrown_away:
            for name in ("server", "renderer"):
                if value == digest(commit, name) and repository == ("silicon/present" if name == "server" else "silicon/present-renderer"):
                    return [commit]
        return None

    def git(self, *arguments, check=True, env=None):
        if arguments[0] == "push" and self.before_push:
            action, self.before_push = self.before_push, None
            action()
        return super().git(*arguments, check=check, env=env)

    def render(self, app):
        if self.refuse:
            raise rr.Refused(self.refuse)
        folder = self.root / "apps" / app / "production"
        (folder / "values.yaml").write_text((folder / "release.yaml").read_text() + (folder / "settings.yaml").read_text())

    def turn_green(self, release):
        self.statuses.setdefault(release["commit"], []).insert(0, {
            "state": "success", "context": "silicon/production", "description": f"[{release['released_at']}] live"})


def git(folder, *arguments):
    return subprocess.run(["git", "-C", str(folder), *arguments], check=True, capture_output=True, text=True).stdout


class RecordRelease(unittest.TestCase):
    def setUp(self):
        folder = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, folder)
        self.server, self.other = folder / "server.git", folder / "other"
        for name, value in (("GIT_CONFIG_GLOBAL", "/dev/null"), ("GIT_AUTHOR_NAME", "t"), ("GIT_AUTHOR_EMAIL", "t@example.com"),
                            ("GIT_COMMITTER_NAME", "t"), ("GIT_COMMITTER_EMAIL", "t@example.com")):
            os.environ[name] = value
        subprocess.run(["git", "init", "--quiet", "--bare", "--initial-branch=main", self.server], check=True)
        subprocess.run(["git", "clone", "--quiet", self.server, self.other], check=True, capture_output=True)
        git(self.other, "checkout", "-q", "-B", "main")
        (self.other / "apps/present/production").mkdir(parents=True)
        (self.other / "apps/present/production/settings.yaml").write_text("env: {}\n")
        (self.other / "deploys").mkdir()
        (self.other / "deploys/known-apps.json").write_text(json.dumps({"present": REPO, "ring": "teamofsilicons/silicon-ring"}))
        git(self.other, "add", "."), git(self.other, "commit", "-qm", "start"), git(self.other, "push", "-q", "origin", "main")
        subprocess.run(["git", "clone", "--quiet", self.server, folder / "work"], check=True)
        self.world = World(folder / "work")

    def ask(self, commit, **change):
        """A normal release of this commit."""
        env = {"ACTION": "release", "APP": "present", "COMMIT": commit, "DIGEST": digest(commit),
               "WORKER_DIGESTS": json.dumps({"renderer": digest(commit, "renderer")})}
        return rr.record(self.world, rr.request_from({**env, **change}))

    def back(self, commit="", failed=""):
        return rr.record(self.world, rr.request_from({"ACTION": "back", "APP": "present", "COMMIT": commit, "FAILED_COMMIT": failed}))

    def good(self, commit):
        release, _ = self.ask(commit)
        self.world.turn_green(release)
        return release

    def refused(self, words, action, *arguments, **change):
        before = git(self.server, "rev-parse", "main")
        with self.assertRaises(rr.Refused) as caught:
            action(*arguments, **change)
        self.assertIn(words, str(caught.exception))
        self.assertEqual(git(self.server, "rev-parse", "main"), before, "nothing may be written")

    def pushed(self, file):
        return git(self.server, "show", f"main:apps/present/production/{file}")

    def test_release_writes_all_files_in_one_commit(self):
        release, new = self.ask(GOOD)
        self.assertTrue(new)
        self.assertEqual(yaml.safe_load(self.pushed("release.yaml")), {
            "image": {"repository": "silicon/present", "digest": digest(GOOD)},
            "images": {"renderer": {"repository": "silicon/present-renderer", "digest": digest(GOOD, "renderer")}},
            "commit": GOOD, "repo": REPO, "released_at": release["released_at"]})
        self.assertIn(GOOD, self.pushed("pod.yaml"))
        self.assertEqual(sorted(git(self.server, "show", "--name-only", "--format=", "main").split()),
                         [f"apps/present/production/{n}.yaml" for n in ("pod", "release", "values")])
        self.assertEqual(git(self.server, "log", "-1", "--format=%ad", "--date=format:%Y-%m-%dT%H:%M:%SZ", "main").strip(), release["released_at"])

    def test_asked_twice_changes_nothing(self):
        first, _ = self.ask(GOOD)
        before = git(self.server, "rev-parse", "main")
        self.assertEqual(self.ask(GOOD), (first, False))
        self.assertEqual(git(self.server, "rev-parse", "main"), before)

    def test_input_is_not_trusted(self):
        self.refused("wrong form", self.ask, GOOD, APP="../x")
        self.refused("wrong form", self.ask, GOOD, APP="$(id)")
        self.refused("full commit", self.ask, GOOD, COMMIT="main")
        self.refused("full commit", self.ask, GOOD, COMMIT=GOOD[:12])
        self.refused("action", self.ask, GOOD, ACTION="delete")
        self.refused("digest", self.ask, GOOD, DIGEST="latest")
        self.refused("worker_digests", self.ask, GOOD, WORKER_DIGESTS="[1]")
        self.refused("known-apps", self.ask, GOOD, APP="stranger")
        self.refused("not on main", self.ask, STRANGE, DIGEST=digest(GOOD))
        self.refused("7 to 40", self.back, "main")

    def test_every_image_is_checked(self):
        self.refused("no image", self.ask, GOOD, DIGEST="sha256:" + "0" * 64)
        self.refused("not built from", self.ask, GOOD, DIGEST=digest(OLD))
        self.refused("not built from", self.ask, GOOD, WORKER_DIGESTS=json.dumps({"renderer": digest(OLD, "renderer")}))
        self.refused("no image", self.ask, GOOD, WORKER_DIGESTS=json.dumps({"renderer": digest(GOOD)}))
        self.refused("the request names", self.ask, GOOD, WORKER_DIGESTS="{}")
        self.refused("the request names", self.ask, GOOD, WORKER_DIGESTS=json.dumps({"renderer": digest(GOOD, "renderer"), "more": digest(GOOD)}))

    def test_pod_yaml_of_another_app_and_rights_that_nobody_approved(self):
        self.world.name = "ring"
        self.refused("is for `ring`", self.ask, GOOD)
        self.world.name, self.world.refuse = "present", "needs.yaml doesn't allow this"
        self.refused("needs.yaml", self.ask, GOOD)

    def test_an_older_commit_cannot_come_late(self):
        self.ask(NEW)
        self.refused("is older", self.ask, GOOD)

    def test_back_goes_to_the_last_good_release_with_all_images(self):
        first = self.good(OLD)
        self.ask(GOOD)                                                   # never became ready, and nobody put it back
        self.ask(NEW)
        release, new = self.back(failed=NEW)
        self.assertTrue(new)
        self.assertEqual((release["commit"], rr.digests_of(release)), (OLD, {"server": digest(OLD), "renderer": digest(OLD, "renderer")}))
        self.assertGreater(release["released_at"], first["released_at"])
        self.assertIn(OLD, self.pushed("pod.yaml"))
        self.assertIs(yaml.safe_load(self.pushed("release.yaml"))["back"], True)

    def test_back_never_picks_what_we_went_back_from(self):
        self.good(OLD)
        self.good(GOOD)                                                  # well at first, but then a person went back
        self.back(OLD)                                                   # its new status hasn't come yet
        self.ask(NEW)
        self.assertEqual(self.back(failed=NEW)[0]["commit"], OLD)

    def test_back_twice_or_late_does_nothing(self):
        self.good(OLD)
        self.ask(GOOD)
        self.back(failed=GOOD)
        self.assertEqual(self.back(failed=GOOD)[1], False)
        self.ask(NEW)
        release, new = self.back(failed=GOOD)
        self.assertEqual((release["commit"], new), (NEW, False))

    def test_a_person_chooses_a_version(self):
        self.good(OLD), self.good(GOOD), self.good(NEW)
        self.assertEqual(self.back()[0]["commit"], GOOD)
        self.assertEqual(self.back(OLD[:7])[0]["commit"], OLD)
        self.assertEqual(self.back(OLD[:7])[1], False)
        self.refused("no earlier release", self.back, STRANGE[:7])

    def test_images_that_are_thrown_away_cant_come_back(self):
        self.good(OLD), self.good(GOOD), self.ask(NEW)
        self.world.thrown_away = {GOOD}
        self.refused("has no image", self.back, GOOD[:7])
        self.assertEqual(self.back(failed=NEW)[0]["commit"], OLD)

    def test_back_without_an_earlier_release(self):
        self.refused("never released", self.back)
        self.ask(GOOD)
        self.refused("no earlier release", self.back, failed=GOOD)

    def test_after_going_back_the_same_commit_may_be_tried_again(self):
        self.good(OLD)
        second, _ = self.ask(GOOD)
        self.back(failed=GOOD)
        third, new = self.ask(GOOD)
        self.assertTrue(new)
        self.assertNotIn("back", third, "a normal release runs migrate again")
        self.assertGreater(third["released_at"], second["released_at"])

    def test_another_app_pushes_at_the_same_moment(self):
        def other_push():
            (self.other / "other.txt").write_text("x")
            git(self.other, "add", "."), git(self.other, "commit", "-qm", "ring production: release"), git(self.other, "push", "-q", "origin", "main")
        self.world.before_push = other_push
        self.assertTrue(self.ask(GOOD)[1])
        self.assertIn(GOOD, self.pushed("release.yaml"))
        self.assertEqual(git(self.server, "show", "main:other.txt"), "x")

    def test_settings_must_be_there_first(self):
        shutil.rmtree(self.other / "apps/present/production")
        git(self.other, "add", "-A"), git(self.other, "commit", "-qm", "without settings"), git(self.other, "push", "-q", "origin", "main")
        self.refused("settings.yaml is missing", self.ask, GOOD)

    def test_never_in_somebodys_own_folder(self):
        """record() resets the folder to main. So main() must stop before that, outside of GitHub and with work in the folder."""
        note = self.world.root / "my-work.txt"
        note.write_text("important")
        script = [sys.executable, str(ROOT / "deploys/record_release.py")]
        env = {"PATH": os.environ["PATH"], "HOME": str(self.world.root), "ACTION": "back", "APP": "present"}
        for more, words in (({}, "only in GitHub Actions"), ({"GITHUB_ACTIONS": "true"}, "not committed")):
            done = subprocess.run(script, cwd=self.world.root, env=env | more, capture_output=True, text=True, timeout=30, check=False)
            self.assertEqual(done.returncode, 1)
            self.assertIn(words, done.stderr)
            self.assertEqual(note.read_text(), "important")


if __name__ == "__main__":
    unittest.main()
