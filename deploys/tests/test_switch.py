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
    def test_off_means_off_for_everybody(self):
        for file, event, branch, switch in itertools.product(("deploy.yml", "record-release.yml"), EVENTS, BRANCHES, OFF):
            self.assertEqual(reaches_aws(FILES[file], event, branch, switch), set(), (file, event, branch, switch))

    def test_on_works_only_for_a_push_to_main(self):
        for event, branch in itertools.product(EVENTS, BRANCHES):
            right = (event, branch) == ("push", "refs/heads/main")
            self.assertEqual(reaches_aws(FILES["deploy.yml"], event, branch, "on"), {"build", "production", "back"} if right else set(), (event, branch))
            self.assertEqual(reaches_aws(FILES["deploy.yml"], event, branch, "images"), {"build"} if right else set(), (event, branch))
            self.assertEqual(reaches_aws(FILES["record-release.yml"], event, branch, "images"), set())
        self.assertEqual(reaches_aws(FILES["record-release.yml"], "workflow_dispatch", "refs/heads/main", "on"), {"record"})
        self.assertEqual(reaches_aws(FILES["record-release.yml"], "workflow_dispatch", "refs/heads/try", "on"), set())

    def test_no_other_workflow_knows_aws(self):
        """Without `id-token: write` GitHub gives a run no proof of who it is, so AWS can't let it in. No password is stored anywhere either."""
        for name, workflow in FILES.items():
            rights = [job.get("permissions", workflow.get("permissions")) for job in workflow["jobs"].values()]
            may = any(right == "write-all" or isinstance(right, dict) and right.get("id-token") == "write" for right in rights)
            self.assertEqual(may, name in ("deploy.yml", "record-release.yml"), name)
            self.assertNotIn(None, rights, f"{name}: a job without `permissions` gets the repo's default")
            starts = workflow.get("on", workflow.get(True))
            self.assertFalse({"pull_request_target", "workflow_run"} & set(starts), name)
        self.assertEqual(set(FILES["deploy.yml"].get("on", FILES["deploy.yml"].get(True))), {"workflow_call"})
        self.assertEqual(set(FILES["record-release.yml"].get("on", FILES["record-release.yml"].get(True))), {"workflow_dispatch"})


if __name__ == "__main__":
    unittest.main()
