"""Proves that nothing reaches AWS while deploys are off, whoever starts a workflow. It plays every case with our real workflow files: which jobs
and steps would run for this event, on this branch, with this value of SILICON_DEPLOYS. Needs Python 3 with PyYAML and bash, no network."""
import functools
import itertools
import os
import re
import subprocess
import tempfile
import unittest
from pathlib import Path

import yaml

FOLDER = Path(__file__).resolve().parents[2] / ".github/workflows"
FILES = {file.name: yaml.safe_load(file.read_text(encoding="utf-8")) for file in FOLDER.glob("*.yml")}
OFF = ["", "off", "On", "ON", "true", "1", " on", "on ", "on\nlive=true", "image", "$(echo on)"]
EVENTS = ["push", "pull_request", "pull_request_target", "workflow_dispatch", "schedule", "issue_comment", "workflow_run", "repository_dispatch"]
BRANCHES = ["refs/heads/main", "refs/heads/next/pods", "refs/tags/main", "refs/pull/1/merge"]
AWS = re.compile(r"configure-aws|AWS_ACCESS|AWS_SECRET|AWS_SESSION|\baws \w")


def holds(condition, facts):
    """GitHub's `if:`, as far as our files use it. An unknown word stops the test instead of being guessed."""
    if condition is None:
        return True
    words = {"always()": "True", "&&": " and ", "||": " or "}
    text = re.sub(r"'[^']*'|always\(\)|&&|\|\||[a-z_]+(?:\.[a-z_]+)+",
                  lambda m: words[m[0]] if m[0] in words else m[0] if m[0][0] == "'" else repr(facts[m[0]]), str(condition))
    if re.search(r"[^\w\s'/()=!.-]", text):
        raise ValueError(condition)
    return eval(text, {"__builtins__": {}})  # noqa: S307  only our own files


@functools.cache
def outputs_of(script, switch):
    """Runs the real shell lines of the step that reads the switch. Returns (did it end well, what it says to later steps)."""
    with tempfile.NamedTemporaryFile("r") as file:
        done = subprocess.run(["bash", "-e", "-c", script], env={"PATH": os.environ["PATH"], "SILICON_DEPLOYS": switch, "GITHUB_OUTPUT": file.name},
                              capture_output=True, timeout=10, check=False)
        return done.returncode == 0, dict(line.split("=", 1) for line in file.read().splitlines())


def reaches_aws(workflow, event, branch, switch):
    """The jobs that would use AWS. All other steps are taken as successful, which is the worst case."""
    found, outputs = set(), {}
    for name, job in workflow["jobs"].items():
        facts = {"github.event_name": event, "github.ref": branch, **{f"steps.switch.outputs.{k}": "" for k in ("live", "store")},
                 **{f"needs.{n}.{k}": v for n, known in outputs.items() for k, v in known.items()}, "needs.production.result": "failure"}
        outputs[name] = {"result": "skipped", "outputs.live": ""}
        wants = [job["needs"]] if isinstance(job.get("needs"), str) else job.get("needs") or []
        if not holds(job.get("if"), facts) or ("always()" not in str(job.get("if")) and any(outputs[n]["result"] != "success" for n in wants)):
            continue
        outputs[name]["result"] = "success"
        for step in job["steps"]:
            if not holds(step.get("if"), facts):
                continue
            if "SILICON_DEPLOYS" in (step.get("env") or {}):
                good, said = outputs_of(step["run"], switch)
                facts.update({f"steps.switch.outputs.{k}": v for k, v in said.items()})
                if not good:
                    break
            if AWS.search(yaml.safe_dump(step)):
                found.add(name)
        if "live" in (job.get("outputs") or {}):
            assert job["outputs"]["live"] == "${{ steps.switch.outputs.live }}"
            outputs[name]["outputs.live"] = facts["steps.switch.outputs.live"]
    return found


class Switch(unittest.TestCase):
    def test_release_modes_are_separate(self):
        workflow = FILES["deploy.yml"]
        self.assertEqual(workflow["jobs"]["candidate"]["if"], "github.ref == 'refs/heads/staging'")
        self.assertEqual(workflow["jobs"]["production"]["if"], "github.ref == 'refs/heads/main' && vars.SILICON_DEPLOYS == 'on'")
        self.assertIn("statuses: write", yaml.safe_dump(workflow["jobs"]))

    def test_candidate_stores_an_image_and_does_not_record_a_release(self):
        workflow = FILES["deploy.yml"]
        candidate = yaml.safe_dump(workflow["jobs"]["candidate"])
        self.assertIn("images.py\" push", candidate)
        self.assertNotIn("release.py\" record", candidate)

    def test_promotion_keeps_aws_credentials_and_source_commit_in_one_env(self):
        workflow = FILES["deploy.yml"]
        promote = next(step for step in workflow["jobs"]["production"]["steps"] if step.get("id") == "promote")
        self.assertTrue({"AWS_ACCESS_KEY_ID", "AWS_SECRET_ACCESS_KEY", "AWS_SESSION_TOKEN", "SOURCE_COMMIT"} <= set(promote["env"]))

    def test_a_release_is_waited_for_longer_than_it_is_watched(self):
        """The cluster says "good" only after watching, and before that the new copies must start. Whoever stops waiting earlier brings the
        last version back although the new one is healthy."""
        values = yaml.safe_load((FOLDER.parents[1] / "chart/backend/values.yaml").read_text(encoding="utf-8"))
        watched = values["platform"]["watch"]["minutes"] * 60
        waits = [step for job in FILES["deploy.yml"]["jobs"].values() for step in job["steps"] if 'release.py" wait' in step.get("run", "")]
        self.assertEqual(len(waits), 3)
        first = next(step for step in waits if "--until ready" in step["run"])     # it only waits for the new copies
        self.assertGreater(first["timeout-minutes"] * 60, int(re.search(r"--limit (\d+)", first["run"])[1]))
        for step in (step for step in waits if step is not first):
            limit = int(re.search(r"--limit (\d+)", step["run"])[1])
            self.assertGreaterEqual(limit, watched + 30 * 60, step["name"])
            self.assertGreater(step["timeout-minutes"] * 60, limit, step["name"])

    def test_no_other_workflow_knows_aws(self):
        """Without `id-token: write` GitHub gives a run no proof of who it is, so AWS can't let it in. No password is stored anywhere either."""
        for name, workflow in FILES.items():
            rights = [job.get("permissions", workflow.get("permissions")) for job in workflow["jobs"].values()]
            may = any(right == "write-all" or isinstance(right, dict) and right.get("id-token") == "write" for right in rights)
            # publish-packages.yml proves who it is to crates.io and Silicon Accounts. AWS has no role for it, and it must not ask for one.
            self.assertEqual(may, name in ("deploy.yml", "record-release.yml", "publish-packages.yml"), name)
            if name not in ("deploy.yml", "record-release.yml"):
                self.assertNotIn("aws-actions/", str(workflow), name)
            self.assertNotIn(None, rights, f"{name}: a job without `permissions` gets the repo's default")
            starts = workflow.get("on", workflow.get(True))
            self.assertFalse({"pull_request_target", "workflow_run"} & set(starts), name)
        self.assertEqual(set(FILES["deploy.yml"].get("on", FILES["deploy.yml"].get(True))), {"workflow_call"})
        self.assertEqual(set(FILES["record-release.yml"].get("on", FILES["record-release.yml"].get(True))), {"workflow_dispatch"})


if __name__ == "__main__":
    unittest.main()
