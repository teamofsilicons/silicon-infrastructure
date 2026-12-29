#!/usr/bin/env python3
"""Can GitHub start the project's workflows that call ours? check-project.sh runs this in the project's folder.

GitHub refuses a whole run before it starts ("startup failure"), without a word in any log, when a job calls one of our workflows and
  - gives it fewer rights than one of its jobs asks for,
  - or names an input that it doesn't have, or leaves out one that it needs.
On `main` that means that nothing is released and nobody is told. So a pull request must fail instead.
"""
import re
import sys
from pathlib import Path

import yaml

OURS = Path(__file__).resolve().parents[1] / ".github/workflows"
CALL = re.compile(r"^teamofsilicons/silicon-infrastructure/\.github/workflows/([\w-]+\.yml)@(\S+)$")
RANK = {"none": 0, "read": 1, "write": 2}


def rights(value):
    """`permissions:` as a table. Nothing written means GitHub's default, which nobody should count on."""
    if value in ("write-all", "read-all"):
        return {"*": value.split("-")[0]}
    return dict(value or {})


def problems_of(file, ours=OURS):
    workflow = yaml.safe_load(file.read_text(encoding="utf-8")) or {}
    called = {found[1] for job in (workflow.get("jobs") or {}).values() if (found := CALL.match(str(job.get("uses") or "")))}
    if "release-website.yml" in called and "deploy.yml" not in called:
        yield f"{file.name}: release-website.yml waits for the jobs of deploy.yml, so the same file must call both"
    for name, job in (workflow.get("jobs") or {}).items():
        found = CALL.match(str(job.get("uses") or ""))
        if not found:
            continue
        where, target = f"{file.name}, job {name}", ours / found[1]
        if found[2] != "main":
            yield f"{where}: must call our workflow @main"
        if not target.is_file():
            yield f"{where}: silicon-infrastructure has no workflow {found[1]}"
            continue
        called = yaml.safe_load(target.read_text(encoding="utf-8"))
        given = rights(job.get("permissions", workflow.get("permissions")))
        for inner, its in called["jobs"].items():
            for right, level in rights(its.get("permissions", called.get("permissions"))).items():
                if RANK[given.get(right, given.get("*", "none"))] < RANK[level]:
                    yield f"{where}: needs `{right}: {level}` in its permissions, because the job `{inner}` of {found[1]} uses it"
        inputs = (called.get("on", called.get(True))["workflow_call"] or {}).get("inputs") or {}
        used = job.get("with") or {}
        for extra in sorted(set(used) - set(inputs)):
            yield f"{where}: {found[1]} has no input `{extra}`"
        for missing in sorted(key for key, one in inputs.items() if one.get("required") and key not in used):
            yield f"{where}: {found[1]} needs the input `{missing}`"


def main(folder=".github/workflows"):
    files = sorted([*Path(folder).glob("*.yml"), *Path(folder).glob("*.yaml")])
    found = list(dict.fromkeys(problem for file in files for problem in problems_of(file)))
    for problem in found:
        print(f"::error::{problem}")
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main(*sys.argv[1:]))
