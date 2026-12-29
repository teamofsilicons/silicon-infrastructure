"""Tests of the release as a whole: which jobs of deploy.yml run after which result, whether each job has what it uses, and whether the
projects can start it. It reads the real files. No network, no accounts."""
import itertools
import re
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
JOBS = DEPLOY["jobs"]


def play(ends, *, moved="true", live="true", website="web", ref="refs/heads/main", switch="on"):
    """Plays a run the way GitHub does. `ends` says how a job ends if it runs (success otherwise). Returns the result of every job."""
    results = {}
    outputs = {("production", "live"): live, ("website", "moved"): moved}
    for name, job in JOBS.items():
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
            return {"github.ref": repr(ref), "vars.SILICON_DEPLOYS": repr(switch), "inputs.website": repr(website),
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
        self.assertEqual(self.ran({}), {"production", "website", "watch"})
        self.assertEqual(self.ran({}, website=""), {"production", "watch"})

    def test_switched_off_nothing_goes_live_not_even_the_website(self):
        for switch in ("", "off", "images"):
            self.assertEqual(self.ran({}, switch=switch), set())

    def test_a_backend_that_fails_takes_its_website_with_it(self):
        for result in ("failure", "cancelled"):
            self.assertEqual(self.ran({"watch": result}), {"production", "website", "watch", "back", "website_back"})
            self.assertEqual(self.ran({"watch": result}, moved=""), {"production", "website", "watch", "back"})     # the pages hadn't changed
            # It never got ready: the website wasn't touched yet.
            self.assertEqual(self.ran({"production": result}), {"production", "back"})
            self.assertEqual(self.ran({"production": result}, live=""), {"production"})                             # nothing was asked for yet

    def test_a_website_that_fails_is_put_back_by_itself_and_the_backend_stays(self):
        self.assertEqual(self.ran({"website": "failure"}), {"production", "website", "watch"})
        step = next(s for s in JOBS["website"]["steps"] if "failure()" in str(s.get("if")))
        self.assertIn('website.py" back', step["run"])
        # And if the backend fails as well, the second try finds the branch where it should be.
        self.assertIn("website_back", self.ran({"website": "failure", "watch": "failure"}))

    def test_every_job_has_our_scripts_where_it_looks_for_them(self):
        """Two jobs once used the folder without putting it there. Every release would have stopped, and every way back too."""
        for name, job in itertools.chain(JOBS.items(), CHECK["jobs"].items()):
            there = False
            for step in job["steps"]:
                there = there or 'mv .infrastructure "$RUNNER_TEMP/infrastructure"' in step.get("run", "")
                if '"$RUNNER_TEMP/infrastructure/' in step.get("run", ""):
                    self.assertTrue(there, f"{name}: {step['name']}")
            self.assertTrue(there, name)

    def test_every_script_that_is_called_exists(self):
        for name, job in JOBS.items():
            for step in job["steps"]:
                for file in re.findall(r"\$RUNNER_TEMP/infrastructure/([\w./-]+)", step.get("run", "")):
                    self.assertTrue((ROOT / file).is_file(), f"{name}: {file}")

    def test_only_the_website_jobs_may_write_to_the_project(self):
        may = {name for name, job in JOBS.items() if job["permissions"].get("contents") == "write"}
        self.assertEqual(may, {"website", "website_back"})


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

    def test_too_few_rights(self):
        """`statuses: read` stopped every release of all projects from 27 to 29 December 2026, without a word."""
        found = self.problems(("statuses: write", "statuses: read"))
        self.assertTrue(found and all("statuses: write" in p for p in found), found)
        self.assertTrue(self.problems(("      deployments: read\n", "")))
        self.assertTrue(self.problems(("      contents: write ", "      contents: read ")))

    def test_inputs_and_names(self):
        self.assertIn("has no input `websites`", self.problems(("      website:", "      websites:"))[0])
        self.assertIn("has no workflow", self.problems(("/deploy.yml@main", "/release.yml@main"))[0])
        self.assertIn("@main", self.problems(("/deploy.yml@main", "/deploy.yml@staging"))[0])

    def test_staging_and_main_never_wait_for_each_other(self):
        """One queue for both once let a new push to staging throw a waiting release of main away."""
        workflow = yaml.safe_load(self.EXAMPLE)
        self.assertEqual(workflow["concurrency"]["group"], "backend-${{ github.ref }}")


if __name__ == "__main__":
    unittest.main()
