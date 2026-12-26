#!/usr/bin/env python3
"""Rules for our workflows. Fails when a workflow puts ${{ ... }} directly into a shell script. A strange branch name could then run commands.
The safe way is `env:`, and "$NAME" in the script. Every job needs a time limit and its own small permissions. Usage: workflow_rules.py WORKFLOW..."""
import sys

import yaml

bad = 0
for file in sys.argv[1:]:
    with open(file, encoding="utf-8") as text:
        workflow = yaml.safe_load(text)
    for name, job in workflow["jobs"].items():
        for number, step in enumerate(job.get("steps") or [], 1):
            if "${{" in str(step.get("run") or ""):
                bad += 1
                print(f"{file}: job {name}, step {number}: use env: instead of ${{{{ }}}} in the script")
        if "uses" not in job and "timeout-minutes" not in job:
            bad += 1
            print(f"{file}: job {name} has no timeout-minutes")
        if "permissions" not in job:
            bad += 1
            print(f"{file}: job {name} doesn't say its permissions")
    if workflow.get("permissions") != {}:
        bad += 1
        print(f"{file}: must start with `permissions: {{}}`")
sys.exit(1 if bad else 0)
