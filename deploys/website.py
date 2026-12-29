#!/usr/bin/env python3
"""The website part of a release. release-website.yml runs it in the app's repo, next to the jobs of deploy.yml.

  website.py after   --job "Watch production for 15 minutes" --limit 4500
  website.py publish --branch website --paths "web docs" --address https://hook.example.com
  website.py back    --branch website --before C

Vercel builds one branch of the app's repo, `website`, and puts every build of it live. It does not look at `main`. So whoever moves
that branch publishes the website, and nobody needs a key of Vercel for it: GitHub gives this run the right to move it.

after waits until the job of that name in this same run has ended, and fails unless it ended well.

publish compares the branch with this merge, only in the paths the website is built from. When nothing changed, there is no build.
Otherwise it moves the branch here, waits until Vercel says that the build is live, and looks at the address. It writes `before`
(where the branch was) and `moved` to $GITHUB_OUTPUT before it waits, so `back` knows what to do even when the waiting fails.

back moves the branch to where it was and waits for Vercel again. If somebody has moved the branch since, it leaves it alone.

Exit codes: 0 good, 1 failed, 2 wrong use. It needs Python 3 and git. Nothing secret is printed.
"""
import argparse
import os
import subprocess
import sys
import time
import urllib.error
import urllib.request

import release

POLL = float(os.environ.get("POLL_SECONDS", "10"))


def git(*arguments):
    """What git says, or None when it says no."""
    done = subprocess.run(["git", *arguments], capture_output=True, text=True, timeout=120, check=False)
    return done.stdout.strip() if done.returncode == 0 else None


def say(text):
    print(text, flush=True)
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as file:
            file.write(text + "\n")


def output(**values):
    if os.environ.get("GITHUB_OUTPUT"):
        with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as file:
            file.writelines(f"{key}={value}\n" for key, value in values.items())


class GitHub:
    def __init__(self, repo, access):
        self.repo, self.access = repo, access

    def where(self, branch):
        return release.call("GET", f"/repos/{self.repo}/git/ref/heads/{branch}", self.access)["object"]["sha"]

    def move(self, branch, commit, force):
        release.call("PATCH", f"/repos/{self.repo}/git/refs/heads/{branch}", self.access, {"sha": commit, "force": force})

    def builds(self, commit):
        """Vercel writes down every build that goes live as a deployment of the environment Production. None: GitHub gave no answer."""
        found = release.ask(f"/repos/{self.repo}/deployments?sha={commit}&per_page=100", self.access)
        return None if found is None else [d["id"] for d in found if str(d.get("environment")).startswith("Production")]

    def marks(self, commit):
        """Vercel's marks on the commit, newest first: number, name, state, words. None: GitHub gave no answer."""
        found = release.ask(f"/repos/{self.repo}/commits/{commit}/statuses?per_page=100", self.access)
        return None if found is None else [(s["id"], s["context"], s["state"], s.get("description") or "") for s in found if str(s.get("context")).startswith("Vercel")]

    def job(self, run, name):
        """How the run's job of this name ended, "" while it hasn't, None when GitHub gave no answer. The name stands behind the name of
        the job that calls our workflow: "deploy / NAME". After "Re-run failed jobs", GitHub lists the good ones of before again."""
        found = release.ask(f"/repos/{self.repo}/actions/runs/{run}/jobs?filter=latest&per_page=100", self.access)
        if found is None:
            return None
        return next((job["conclusion"] or "" for job in found["jobs"] if job["name"].split(" / ")[-1] == name), "")

    def states(self, build):
        return {s["state"] for s in release.ask(f"/repos/{self.repo}/deployments/{build}/statuses?per_page=100", self.access) or []}


def after(github, options, _):
    start = time.monotonic()
    while True:
        passed, ended = int(time.monotonic() - start), github.job(os.environ["GITHUB_RUN_ID"], options.job)
        if ended == "success":
            print(f"{passed} s: \"{options.job}\" ended well", flush=True)
            return
        if ended:
            raise release.Stop(f"the backend's job \"{options.job}\" ended with: {ended}")
        if passed >= options.limit:
            raise release.Stop(f"the backend's job \"{options.job}\" was not finished after {options.limit} seconds")
        time.sleep(POLL * 2)


def by_marks(marks, before):
    """How the build goes, read from Vercel's marks alone: "" while it isn't finished, otherwise "success", "failure" or "skipped"."""
    names = {}
    for number, name, state, words in marks:
        if number not in before:
            names.setdefault(name, []).append((state, words))
    if not names:
        return ""
    if any(marks[0][0] in ("failure", "error") for marks in names.values()):
        return "failure"
    if any("Ignored Build Step" in marks[0][1] for marks in names.values()):
        return "skipped"      # green as well, but nothing was built
    # A build begins with a pending mark. A green one without it is from a build that began before the branch was moved.
    done = all(marks[0][0] == "success" and any(state == "pending" for state, _ in marks) for marks in names.values())
    return "success" if done else ""


def build_and_wait(github, branch, commit, force, limit):
    """Moves the branch and waits for the build that this starts. A build of the same commit from before doesn't count.

    Vercel says how it goes in two places: a deployment, and a mark on the commit. A project at Vercel can be set to write no deployments
    (Payments and Stream, December 2026), so the marks decide when a build has ended without any deployment."""
    old = next((found for found in (github.builds(commit) for _ in range(5)) if found is not None), None)
    if old is None:
        raise release.Stop("GitHub doesn't say which builds there are. The website's branch was not moved")
    marks = github.marks(commit)
    github.move(branch, commit, force)
    start, seen = time.monotonic(), None
    while True:
        passed = int(time.monotonic() - start)
        for build in github.builds(commit) or []:
            if build in old:
                continue
            if seen != build:
                seen = build
                print(f"{passed} s: Vercel builds {commit[:8]}", flush=True)
            states = github.states(build)
            if "success" in states:
                print(f"{passed} s: Vercel says it is live", flush=True)
                return
            if states & {"failure", "error"}:
                raise release.Stop(f"Vercel could not build the website at {commit[:8]}. The page of the build says why")
        if seen is None and marks is not None:
            end = by_marks(github.marks(commit) or [], {mark[0] for mark in marks})
            if end == "success":
                print(f"{passed} s: Vercel's mark on the commit says it is live", flush=True)
                return
            if end:
                raise release.Stop(f"Vercel {'skipped the build of' if end == 'skipped' else 'could not build'} the website at {commit[:8]}. Its mark on the commit leads to the reason")
        if passed >= limit:
            raise release.Stop(f"Vercel {'was not finished' if seen else 'started no build'} after {limit} seconds")
        time.sleep(POLL)


def look(address, tries=6):
    """A build can succeed and the page be broken all the same. Only clear signs count: no such page, a server error, no answer."""
    problem = ""
    for _ in range(tries):
        try:
            with urllib.request.urlopen(urllib.request.Request(address, headers={"User-Agent": "website-release"}), timeout=20) as answer:
                code = answer.status
        except urllib.error.HTTPError as error:
            code = error.code
        except OSError as error:
            code, problem = 0, f"can't be reached ({type(error).__name__})"
        if code and code != 404 and code < 500:
            print(f"{address} answers {code}", flush=True)
            return
        problem = f"answers {code}" if code else problem
        time.sleep(POLL)
    raise release.Stop(f"the website was built, but {address} {problem}")


def publish(github, options, commit):
    if options.branch == "main":
        raise release.Stop("the website's branch can't be main")
    built = git("rev-parse", "--verify", "--quiet", f"refs/remotes/origin/{options.branch}")
    if not built:
        raise release.Stop(f"there is no branch {options.branch}")
    paths = options.paths.split()
    if not paths:
        raise release.Stop("no paths were given")
    for path in paths:
        if git("rev-parse", "--verify", "--quiet", f"{commit}:{path}") is None:
            raise release.Stop(f"main has no {path}. Is the list of paths right?")
    if git("merge-base", "--is-ancestor", commit, built) is not None:
        say(f"The website is at {built[:8]} already, which is this commit or a newer one.")
        return
    if git("merge-base", "--is-ancestor", built, commit) is None:
        raise release.Stop(f"{options.branch} holds a commit that isn't on main")
    changed = git("diff-tree", "-r", "--name-only", "--no-renames", built, commit, "--", *paths)
    if changed is None:
        raise release.Stop("the website can't be compared with the one before")
    if not changed:
        say(f"The website is the same as in {built[:8]}. No build.")
        return
    print(changed, flush=True)
    output(before=built, moved="true")
    build_and_wait(github, options.branch, commit, False, options.limit)
    if options.address:
        look(options.address)
    say(f"The website is live at {commit[:8]}. Before, it was {built[:8]}.")


def back(github, options, commit):
    if not release.COMMIT.match(options.before):
        raise release.Stop("--before must be a full commit")
    now = github.where(options.branch)
    if now != commit:
        say(f"The website is at {now[:8]}, not at {commit[:8]}. Nothing to put back.")
        return
    build_and_wait(github, options.branch, options.before, True, options.limit)
    say(f"The website of before is back: {options.before[:8]}.")


def main(arguments=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    sub = commands.add_parser("after")
    sub.add_argument("--job", required=True)
    sub.add_argument("--limit", type=int, required=True)
    sub = commands.add_parser("publish")
    sub.add_argument("--branch", required=True)
    sub.add_argument("--paths", required=True)
    sub.add_argument("--address", default="")
    sub.add_argument("--limit", type=int, default=1500)
    sub = commands.add_parser("back")
    sub.add_argument("--branch", required=True)
    sub.add_argument("--before", required=True)
    sub.add_argument("--limit", type=int, default=1500)
    options = parser.parse_args(arguments)
    github = GitHub(os.environ["GITHUB_REPOSITORY"], os.environ.get("GITHUB_TOKEN"))
    try:
        {"after": after, "publish": publish, "back": back}[options.command](github, options, os.environ["GITHUB_SHA"])
    except release.Stop as problem:
        print(f"::error::{problem}", flush=True)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
