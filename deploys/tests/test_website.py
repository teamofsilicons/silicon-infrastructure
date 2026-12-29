"""Tests of website.py: in a made-up project, against a made-up GitHub where Vercel writes down its builds. No network, no accounts."""
import os
import re
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from test_scripts import Server, quiet

import release
import website


class World:
    """GitHub with one branch `website`. `builds` says how each build that a move starts goes: a list of the states it gets."""

    def __init__(self, at, builds=(["pending", "success"],), page=200, marks=None):
        """marks: Vercel writes no deployments, only marks on the commit. Then `builds` are lists of marks, and `marks` those from before."""
        self.at, self.plans, self.page, self.marks, self.coming = at, list(builds), page, marks, []
        self.moves, self.deployments, self.looked, self.jobs = [], [], 0, []

    def answers(self, method, path, body=None):
        if path == "/page":
            self.looked += 1
            return (self.page.pop(0) if len(self.page) > 1 else self.page[0]) if isinstance(self.page, list) else self.page, {}
        if method == "PATCH":
            self.moves.append((body["sha"], body["force"]))
            self.at = body["sha"]
            if self.plans and self.marks is not None:
                self.coming = [(self.at, *mark) for mark in self.plans.pop(0)]
            elif self.plans:
                states = self.plans.pop(0)
                if states is not None:
                    # Newer deployments first, as GitHub sends them. A preview of the same commit is no production build.
                    self.deployments.insert(0, {"id": len(self.deployments) + 10, "sha": self.at, "environment": "Preview", "states": ["success"]})
                    self.deployments.insert(0, {"id": len(self.deployments) + 10, "sha": self.at, "environment": "Production", "states": states})
            return 200, {}
        if "/actions/runs/7/jobs?" in path:
            now = self.jobs[0]
            if len(self.jobs) > 1:
                self.jobs.pop(0)
            return (502, {}) if now is None else (200, {"jobs": [{"name": name, "conclusion": end} for name, end in now.items()]})
        if path.endswith("/git/ref/heads/website"):
            return 200, {"object": {"sha": self.at}}
        if found := re.search(r"/commits/(\w+)/statuses\?", path):
            if self.marks is None:
                return 403, {}
            if self.coming:
                self.marks.insert(0, self.coming.pop(0))
            # The last one is the first that was written. GitHub sends the newest first.
            return 200, [{"id": len(self.marks) - n, "context": name, "state": state, "description": words}
                         for n, (commit, name, state, words) in enumerate(self.marks) if commit == found[1]]
        if found := re.search(r"/deployments\?sha=(\w+)", path):
            return 200, [{"id": d["id"], "environment": d["environment"]} for d in self.deployments if d["sha"] == found[1]]
        if found := re.search(r"/deployments/(\d+)/statuses", path):
            one = next(d for d in self.deployments if d["id"] == int(found[1]))
            now = one["states"][0]
            if len(one["states"]) > 1:
                one["states"].pop(0)
            return 200, [{"state": now}]
        return 404, {}


class Website(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder, self.repo = Path(folder.name), Path(folder.name) / "repo"
        subprocess.run(["git", "init", "-q", "-b", "main", self.repo], check=True)
        for name in ("web/page", "docs/text", "crates/server"):
            (self.repo / name).parent.mkdir(exist_ok=True)
            (self.repo / name).write_text("before")
        self.git("add", ".")
        self.git("commit", "-qm", "before")
        self.before = self.git("rev-parse", "HEAD")
        self.git("update-ref", "refs/remotes/origin/website", "HEAD")

    def git(self, *arguments):
        return subprocess.run(["git", "-C", self.repo, "-c", "user.name=t", "-c", "user.email=t@example.test", *arguments],
                              check=True, capture_output=True, text=True).stdout.strip()

    def merge(self, *names):
        for name in names:
            (self.repo / name).write_text("after")
        self.git("commit", "-qam", "after")
        return self.git("rev-parse", "HEAD")

    def run_it(self, world, commit, *arguments, address=False):
        """Returns the exit code, what was said, and the outputs of the step."""
        said = self.folder / "output"
        said.write_text("")
        here = os.getcwd()
        with Server(lambda method, path, _: world.answers(method, path, server.asked[-1][2])) as server:
            more = ["--address", f"{server.url}/page"] if address else []
            env = {"GITHUB_REPOSITORY": "o/r", "GITHUB_SHA": commit, "GITHUB_RUN_ID": "7", "GITHUB_OUTPUT": str(said), "GITHUB_STEP_SUMMARY": str(self.folder / "summary")}
            os.chdir(self.repo)
            try:
                with mock.patch.object(release, "API", server.url), mock.patch.object(release, "POLL", 0.01), mock.patch.object(website, "POLL", 0.01), \
                        mock.patch.dict(os.environ, env):
                    code, text = quiet(website.main, [*arguments, *(() if arguments[0] == "after" else ("--branch", "website")), "--limit", "1", *more])
            finally:
                os.chdir(here)
        return code, text, dict(line.split("=", 1) for line in said.read_text().splitlines())

    def publish(self, world, commit, paths="web docs", address=False):
        return self.run_it(world, commit, "publish", "--paths", paths, address=address)

    def test_a_changed_website_goes_live(self):
        for name in ("web/page", "docs/text"):          # also what the build reads from outside its own folder
            commit = self.merge(name)
            world = World(self.before)
            code, said, out = self.publish(world, commit, address=True)
            self.assertEqual((code, world.moves, out), (0, [(commit, False)], {"before": self.before, "moved": "true"}), said)
            self.assertEqual(world.looked, 1)
            self.git("reset", "-q", "--hard", self.before)

    def test_vercel_writes_only_marks(self):
        good, wait = ("Vercel", "success", "Deployment has completed"), ("Vercel", "pending", "Vercel is deploying your app")
        bad, skipped = ("Vercel", "failure", "Deployment has failed"), ("Vercel", "success", "Canceled by Ignored Build Step")
        commit = self.merge("web/page")
        older = [(commit, *good), (commit, *wait)]           # this very commit was built once before
        other = (commit, "silicon/production", "success", "live")
        for before, build, code, words in (([], [wait, good], 0, "says it is live"), (older, [wait, good], 0, "says it is live"), (older, [], 1, "started no build"),
                                           ([], [wait, bad], 1, "could not build"), ([], [skipped], 1, "skipped the build"), ([], [good], 1, "started no build"),
                                           ([other], [wait], 1, "started no build"), ([], [wait, ("Vercel – two", "pending", ""), good], 1, "started no build")):
            with self.subTest(build=build, before=len(before)):
                world = World(self.before, builds=[build], marks=list(before))
                got, said, out = self.publish(world, commit)
                self.assertEqual((got, world.moves), (code, [(commit, False)]), said)
                self.assertIn(words, said)

    def test_only_the_server_changed(self):
        world = World(self.before)
        code, said, out = self.publish(world, self.merge("crates/server"))
        self.assertEqual((code, world.moves, out), (0, [], {}), said)

    def test_a_missed_change_is_made_up_for(self):
        """It compares with what was built last. The merge before failed, and this one changes only the server."""
        self.merge("web/page")
        world, commit = World(self.before), self.merge("crates/server")
        code, said, _ = self.publish(world, commit)
        self.assertEqual((code, world.moves), (0, [(commit, False)]), said)

    def test_the_build_fails_or_never_comes(self):
        commit = self.merge("web/page")
        for builds, words in (([["pending", "failure"]], "could not build"), ([["pending"]], "not finished"), ([None], "started no build")):
            code, said, out = self.publish(World(self.before, builds), commit)
            self.assertEqual((code, out["moved"], out["before"]), (1, "true", self.before), said)    # so the next step puts it back
            self.assertIn(words, said)

    def test_the_build_is_good_but_the_page_is_broken(self):
        commit = self.merge("web/page")
        for page, code in ((500, 1), (404, 1), ([503, 502, 200], 0), (401, 0), (200, 0)):
            found, said, out = self.publish(World(self.before, page=page), commit, address=True)
            self.assertEqual((found, out["moved"]), (code, "true"), f"{page}: {said}")

    def test_wrong_settings_move_nothing(self):
        commit = self.merge("web/page")
        for paths in ("web nowhere", " "):
            world = World(self.before)
            code, said, out = self.publish(world, commit, paths=paths)
            self.assertEqual((code, world.moves, out), (1, [], {}), said)
        self.git("update-ref", "refs/remotes/origin/website", self.git("commit-tree", "HEAD^{tree}", "-m", "not on main"))
        world = World(self.before)
        code, said, _ = self.publish(world, commit)
        self.assertEqual((code, world.moves), (1, []), said)

    def test_after_waits_for_exactly_this_job(self):
        name, others = "Watch it", {"deploy / Watch it again": "failure", "check / Something": "success"}
        for jobs, code, words in (
                ([{}, None, {**others, f"deploy / {name}": None}, {**others, f"deploy / {name}": "success"}], 0, "ended well"),   # not there yet, no answer, running
                ([{**others, name: "success"}], 0, "ended well"),
                ([{**others, f"deploy / {name}": "failure"}], 1, "ended with: failure"),
                ([{f"deploy / {name}": "cancelled"}], 1, "ended with: cancelled"),
                ([{f"deploy / {name}": "skipped"}], 1, "ended with: skipped"),
                ([{**others, f"deploy / {name}": None}], 1, "not finished"),
                ([None], 1, "not finished")):
            world = World(self.before)
            world.jobs = jobs
            found, said, _ = self.run_it(world, self.before, "after", "--job", name)
            self.assertEqual((found, world.moves), (code, []), said)
            self.assertIn(words, said)

    def test_back(self):
        commit = self.merge("web/page")
        world = World(self.before)
        self.publish(world, commit)
        # The old commit was built once already. Only a new build of it counts.
        world.deployments.append({"id": 1, "sha": self.before, "environment": "Production", "states": ["success"]})
        world.plans = [["pending", "success"]]
        code, said, _ = self.run_it(world, commit, "back", "--before", self.before)
        self.assertEqual((code, world.moves[-1]), (0, (self.before, True)), said)
        code, said, _ = self.run_it(world, commit, "back", "--before", self.before)      # twice does no harm
        self.assertEqual((code, len(world.moves)), (0, 2), said)
        world.at, world.plans = commit, [None]
        code, said, _ = self.run_it(world, commit, "back", "--before", self.before)
        self.assertEqual(code, 1, said)
        self.assertIn("started no build", said)

    def test_back_leaves_a_newer_website_alone(self):
        world = World("c" * 40)
        code, said, _ = self.run_it(world, self.merge("web/page"), "back", "--before", self.before)
        self.assertEqual((code, world.moves), (0, []), said)


if __name__ == "__main__":
    unittest.main()
