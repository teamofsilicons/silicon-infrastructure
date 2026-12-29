"""Tests of the release as a whole: which jobs of deploy.yml and release-website.yml run after which result, whether each job has what it uses, and whether the
projects can start it. It reads the real files. No network, no accounts."""
import itertools
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "deploys"))
import check_callers  # noqa: E402

DEPLOY = yaml.safe_load((ROOT / ".github/workflows/deploy.yml").read_text(encoding="utf-8"))
CHECK = yaml.safe_load((ROOT / ".github/workflows/check.yml").read_text(encoding="utf-8"))
SITE = yaml.safe_load((ROOT / ".github/workflows/release-website.yml").read_text(encoding="utf-8"))
JOBS = DEPLOY["jobs"]


def play(ends, jobs=None, *, moved="true", live="true", ref="refs/heads/main", switch="on"):
    """Plays a run the way GitHub does. `ends` says how a job ends if it runs (success otherwise). Returns the result of every job."""
    results = {}
    outputs = {("production", "live"): live, ("website", "moved"): moved}
    for name, job in (jobs or JOBS).items():
        wants = [job["needs"]] if isinstance(job.get("needs"), str) else job.get("needs") or []
        condition = str(job.get("if", "success()"))

        def value(match):
            word = match[0]
            if word[0] == "'":
                return word
            if found := re.fullmatch(r"needs\.(\w+)\.result", word):
                return repr(results[found[1]])
            if found := re.fullmatch(r"needs\.(\w+)\.outputs\.(\w+)", word):
                return repr("" if results[found[1]] == "skipped" else outputs[found[1], found[2]])
            return {"github.ref": repr(ref), "vars.SILICON_DEPLOYS": repr(switch), "github.event_name": "'push'",
                    "always()": "True", "success()": "True", "&&": " and ", "||": " or "}[word]
        text = re.sub(r"'[^']*'|always\(\)|success\(\)|&&|\|\||[a-zA-Z_]+(?:\.[a-zA-Z_]+)+", value, condition)
        good = all(results[w] == "success" for w in wants)
        runs = eval(text, {"__builtins__": {}}) and ("always()" in condition or good)  # noqa: S307  only our own file
        results[name] = ends.get(name, "success") if runs else "skipped"
    return results


class Flow(unittest.TestCase):
    def ran(self, *arguments, **more):
        return {name for name, result in play(*arguments, **more).items() if result != "skipped"}

    def test_a_merge_into_staging_deploys_nothing(self):
        self.assertEqual(self.ran({}, ref="refs/heads/staging"), {"candidate"})

    def test_a_good_merge_into_main(self):
        self.assertEqual(self.ran({}), {"production", "watch"})
        self.assertEqual(self.ran({}, SITE["jobs"]), {"website", "together"})
        self.assertEqual(self.ran({}, SITE["jobs"], moved=""), {"website"})                                         # the pages hadn't changed

    def test_switched_off_nothing_goes_live_not_even_the_website(self):
        for switch in ("", "off", "images"):
            self.assertEqual(self.ran({}, switch=switch) | self.ran({}, SITE["jobs"], switch=switch, moved=""), set())
        self.assertEqual(self.ran({}, SITE["jobs"], ref="refs/heads/staging", moved=""), set())

    def test_a_backend_that_fails_comes_back(self):
        for result in ("failure", "cancelled"):
            self.assertEqual(self.ran({"watch": result}), {"production", "watch", "back"})
            self.assertEqual(self.ran({"production": result}), {"production", "back"})
            self.assertEqual(self.ran({"production": result}, live=""), {"production"})                             # nothing was asked for yet

    def test_the_website_waits_for_the_backend_and_goes_back_with_it(self):
        """It knows the backend's jobs only by their names, so a new name there would stop every website."""
        steps = {name: job["steps"] for name, job in SITE["jobs"].items()}
        waits = {name: next(i for i, s in enumerate(found) if 'website.py" after' in s.get("run", "")) for name, found in steps.items()}
        for name, waited_for in (("website", "production"), ("together", "watch")):
            step = steps[name][waits[name]]
            self.assertIn(f'--job "{JOBS[waited_for]["name"]}"', step["run"])
            limit = int(re.search(r"--limit (\d+)", step["run"])[1])
            self.assertGreater(limit, JOBS[waited_for]["timeout-minutes"] * 60)
            self.assertGreater(step["timeout-minutes"] * 60, limit)
            self.assertGreaterEqual(SITE["jobs"][name]["timeout-minutes"], sum(s.get("timeout-minutes", 2) for s in steps[name]) - 2)
        publish = next(i for i, s in enumerate(steps["website"]) if 'website.py" publish' in s.get("run", ""))
        self.assertGreater(publish, waits["website"])
        self.assertNotIn("if", steps["website"][publish])                                                         # only after a good end
        last = steps["together"][-1]
        self.assertIn('website.py" back', last["run"])
        self.assertEqual(last["if"], "always() && steps.watched.outcome != 'success'")                            # also when nobody could tell
        self.assertEqual(steps["together"][waits["together"]]["id"], "watched")

    def test_a_website_that_fails_is_put_back_by_itself_and_the_backend_stays(self):
        step = next(s for s in SITE["jobs"]["website"]["steps"] if "failure()" in str(s.get("if")))
        self.assertIn('website.py" back', step["run"])
        # And if the backend fails as well, or somebody stops the run, the second try finds the branch where it should be.
        for result in ("failure", "cancelled"):
            self.assertIn("together", self.ran({"website": result}, SITE["jobs"]))

    def test_every_job_has_our_scripts_where_it_looks_for_them(self):
        """Two jobs once used the folder without putting it there. Every release would have stopped, and every way back too."""
        for name, job in itertools.chain(JOBS.items(), SITE["jobs"].items(), CHECK["jobs"].items()):
            there = False
            for step in job["steps"]:
                there = there or 'mv .infrastructure "$RUNNER_TEMP/infrastructure"' in step.get("run", "")
                if '"$RUNNER_TEMP/infrastructure/' in step.get("run", ""):
                    self.assertTrue(there, f"{name}: {step['name']}")
            self.assertTrue(there, name)

    def test_every_script_that_is_called_exists(self):
        for name, job in itertools.chain(JOBS.items(), SITE["jobs"].items()):
            for step in job["steps"]:
                for file in re.findall(r"\$RUNNER_TEMP/infrastructure/([\w./-]+)", step.get("run", "")):
                    self.assertTrue((ROOT / file).is_file(), f"{name}: {file}")

    def test_only_the_website_may_write_to_the_project(self):
        for name, job in JOBS.items():
            self.assertEqual(job["permissions"]["contents"], "read", name)
        for name, job in SITE["jobs"].items():
            self.assertEqual(job["permissions"], {"actions": "read", "contents": "write", "deployments": "read"}, name)


class Source(unittest.TestCase):
    """The step that finds the tested commit runs here on real merges. Until 29 December 2026 it refused every one of them, and no test ran it."""

    def git(self, *arguments):
        done = subprocess.run(["git", "-c", "user.name=a", "-c", "user.email=a@example.com", *arguments], cwd=self.at, capture_output=True, text=True, check=True)
        return done.stdout.strip()

    def commit(self, text):
        self.git("commit", "--quiet", "--allow-empty", "-m", text)
        return self.git("rev-parse", "HEAD")

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.at = Path(folder.name)
        self.git("init", "--quiet", "--initial-branch=main")
        self.commit("first")
        self.git("remote", "add", "origin", str(self.at))
        self.git("switch", "--quiet", "-c", "staging")
        self.tested = self.commit("tested")
        self.git("switch", "--quiet", "main")

    def source(self):
        """What the step says for the commit that main is at now. None: it refuses."""
        self.git("fetch", "--quiet", "origin")
        step = next(s for s in JOBS["production"]["steps"] if s.get("id") == "source")
        output = self.at / "output"
        output.write_text("")
        done = subprocess.run(["bash", "-c", step["run"]], cwd=self.at, capture_output=True, text=True, timeout=60, check=False,
                              env={**os.environ, "GITHUB_SHA": self.git("rev-parse", "main"), "GITHUB_OUTPUT": str(output)})
        return output.read_text() if done.returncode == 0 else None

    def test_a_merge_of_staging(self):
        self.git("merge", "--quiet", "--no-ff", "-m", "merge", "staging")
        self.assertEqual(self.source(), f"commit={self.tested}\n")
        self.git("switch", "--quiet", "staging")                    # staging may be further by now
        self.commit("later")
        self.assertEqual(self.source(), f"commit={self.tested}\n")

    def test_anything_else_is_refused(self):
        self.commit("straight into main")
        self.assertIsNone(self.source())
        self.git("switch", "--quiet", "-c", "other")
        self.commit("never on staging")
        self.git("switch", "--quiet", "main")
        self.git("merge", "--quiet", "--no-ff", "-m", "merge", "other")
        self.assertIsNone(self.source())


class Callers(unittest.TestCase):
    """The file every project copies, and what goes wrong when it is changed."""
    EXAMPLE = (ROOT / "deploys/backend.example.yml").read_text(encoding="utf-8")

    def problems(self, *changes):
        text = self.EXAMPLE
        for old, new in changes:
            self.assertIn(old, text)
            text = text.replace(old, new)
        with tempfile.TemporaryDirectory() as folder:
            file = Path(folder) / "backend.yml"
            file.write_text(text, encoding="utf-8")
            return list(check_callers.problems_of(file))

    def test_the_example_can_be_started(self):
        self.assertEqual(self.problems(), [])

    # What more than ten projects still have. We can't change them all in one moment, so our files must go on working with it.
    OLDER = """
permissions: {}
jobs:
  check:
    permissions: {contents: read}
    uses: teamofsilicons/silicon-infrastructure/.github/workflows/check.yml@main
  deploy:
    permissions: {contents: read, id-token: write, statuses: write}
    uses: teamofsilicons/silicon-infrastructure/.github/workflows/deploy.yml@main
    secrets: {aws_account: "1"}
  website:
    permissions: {contents: write}
    uses: teamofsilicons/silicon-infrastructure/.github/workflows/website.yml@main
    with: {branch: website, paths: web}
"""

    def test_the_older_projects_can_still_be_started(self):
        with tempfile.TemporaryDirectory() as folder:
            file = Path(folder) / "backend.yml"
            file.write_text(self.OLDER, encoding="utf-8")
            self.assertEqual(list(check_callers.problems_of(file)), [])

    def test_too_few_rights(self):
        """`statuses: read` stopped every release of all projects from 27 to 29 December 2026, without a word."""
        found = self.problems(("statuses: write", "statuses: read"))
        self.assertTrue(found and all("statuses: write" in p for p in found), found)
        for right in ("      deployments: read\n", "      actions: read\n"):
            self.assertTrue(self.problems((right, "")), right)
        self.assertTrue(self.problems(("      contents: write ", "      contents: read ")))

    def test_inputs_and_names(self):
        self.assertIn("has no input `path`", self.problems(("      paths:", "      path:"))[0])
        self.assertIn("needs the input `paths`", self.problems(("      paths:", "      path:"))[1])
        self.assertIn("has no workflow", self.problems(("/check.yml@main", "/checks.yml@main"))[0])
        self.assertIn("@main", self.problems(("/deploy.yml@main", "/deploy.yml@staging"))[0])
        self.assertIn("must call both", self.problems(("/deploy.yml@main", "/check.yml@main"))[0])

    def test_staging_and_main_never_wait_for_each_other(self):
        """One queue for both once let a new push to staging throw a waiting release of main away."""
        workflow = yaml.safe_load(self.EXAMPLE)
        self.assertEqual(workflow["concurrency"]["group"], "backend-${{ github.ref }}")


if __name__ == "__main__":
    unittest.main()
