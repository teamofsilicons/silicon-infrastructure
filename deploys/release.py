#!/usr/bin/env python3
"""The part of a release that runs in the app's own workflow: asks this repo to record it, then waits for the cluster's answer.

  release.py record --action release --app hook --commit C --images '{"server":"sha256:..."}'
  release.py record --action back    --app hook --failed C          (puts the last good release back, if C is still there)
  release.py wait   --commit C --released-at T --limit 3600 [--until ready]

record takes the key of our release App from AWS (SSM Parameter Store), makes a token that may only start workflows in the
infrastructure repo, starts record-release.yml there and waits for it. It prints what is recorded now, and writes it to
$GITHUB_OUTPUT as `commit` and `released_at`.

wait reads the status that Argo CD writes on the app's commit. Only a status of exactly this release counts. It is `pending` once the
new copies are ready and the watch begins, and `success` after the watch. With `--until ready` the first one is enough.
Exit codes: 0 watched and well (or ready), 1 failed, 2 wrong use, 3 too late.

It needs Python 3, openssl and the AWS command line. Nothing secret is printed.
"""
import argparse
import base64
import json
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.request

API = os.environ.get("GITHUB_API_URL", "https://api.github.com").rstrip("/")
INFRASTRUCTURE = os.environ.get("INFRASTRUCTURE_REPO", "teamofsilicons/silicon-infrastructure")
SECRET = "/silicon/github/release-app"
ENVIRONMENT = "production"      # staging may come later
WORKFLOW = "record-release.yml"
POLL = float(os.environ.get("POLL_SECONDS", "20"))

COMMIT = re.compile(r"^[0-9a-f]{40}$")
DIGEST = re.compile(r"^sha256:[0-9a-f]{64}$")
APP = re.compile(r"^[a-z]([a-z0-9-]{0,28}[a-z0-9])?$")
RELEASED_AT = re.compile(r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$")
# The answer of record-release.yml is the name of a file it leaves behind. Names are visible without opening the file.
ANSWER = re.compile(r"^recorded-([0-9a-f]{40})-(\d{4})(\d\d)(\d\d)T(\d\d)(\d\d)(\d\d)Z$")


class Stop(Exception):
    """Something is wrong, and waiting longer doesn't help."""


class Later(Stop):
    """GitHub gave no usable answer: too many requests, a short problem, no network. This says nothing about the release."""


def call(method, path, token, body=None, tries=6, short=()):
    """One request to GitHub. Tries again when GitHub or the network has a short problem. `short` adds codes that are one here."""
    for attempt in range(1, tries + 1):
        request = urllib.request.Request(API + path, method=method, data=None if body is None else json.dumps(body).encode())
        request.add_header("Accept", "application/vnd.github+json")
        request.add_header("X-GitHub-Api-Version", "2026-03-10")
        request.add_header("User-Agent", "backend-release")
        if token:
            request.add_header("Authorization", f"Bearer {token}")
        try:
            with urllib.request.urlopen(request, timeout=20) as response:
                text = response.read()
                return json.loads(text) if text else {}
        except urllib.error.HTTPError as error:
            again = error.code >= 500 or error.code in (403, 429, *short)    # 403 and 429 can mean "too many requests"
            if not again or attempt == tries:
                raise (Later if again else Stop)(f"GitHub answered {error.code} to {method} {path.split('?')[0]}") from None
        except (urllib.error.URLError, TimeoutError, ConnectionError) as error:
            if attempt == tries:
                raise Later(f"GitHub can't be reached: {type(error).__name__}") from None
        time.sleep(min(POLL, 2 ** attempt))


def ask(path, token, short=()):
    """For questions that are asked again and again anyway. No answer from GitHub is None, never an error."""
    try:
        return call("GET", path, token, tries=1, short=short)
    except Later as problem:
        print(f"no answer, asking again later: {problem}", flush=True)
        time.sleep(POLL * 2)
        return None


# ---------------------------------------------------------------- the short-lived token

def app_key():
    """Reads the App's key with the short-lived AWS sign-in of this job."""
    done = subprocess.run(["aws", "ssm", "get-parameter", "--with-decryption", "--name", SECRET, "--query", "Parameter.Value", "--output", "text"],
                          capture_output=True, text=True, timeout=60, check=False)
    if done.returncode != 0:
        raise Stop(f"the parameter {SECRET} can't be read. Does this job's AWS role exist, and may it read this one?")
    try:
        data = json.loads(done.stdout)
        return str(data["app_id"]), str(data["installation_id"]), data["private_key"]
    except (ValueError, KeyError, TypeError):
        raise Stop(f"the parameter {SECRET} must be JSON with app_id, installation_id and private_key") from None


def signed(app_id, private_key):
    """A signed note that says who we are (JWT, RS256), valid for 9 minutes. The key never touches the disk."""
    def part(data):
        return base64.urlsafe_b64encode(data).rstrip(b"=")
    now = int(time.time())
    text = part(b'{"alg":"RS256","typ":"JWT"}') + b"." + part(json.dumps({"iat": now - 60, "exp": now + 540, "iss": app_id}).encode())
    reading, writing = os.pipe()
    try:
        os.write(writing, private_key.encode())
        os.close(writing)
        done = subprocess.run(["openssl", "dgst", "-sha256", "-sign", f"/dev/fd/{reading}"], input=text, capture_output=True,
                              pass_fds=[reading], timeout=30, check=False)
    finally:
        os.close(reading)
    if done.returncode != 0 or not done.stdout:
        raise Stop("the App's private key can't be used")
    return (text + b"." + part(done.stdout)).decode()


def token():
    app_id, installation, key = app_key()
    if not re.match(r"^\d+$", installation):
        raise Stop("installation_id must be a number")
    # Even if the App could do more one day: this token can't.
    answer = call("POST", f"/app/installations/{installation}/access_tokens", signed(app_id, key),
                  {"repositories": [INFRASTRUCTURE.split("/")[1]], "permissions": {"actions": "write"}})
    value = answer["token"]
    if os.environ.get("GITHUB_ACTIONS"):
        print(f"::add-mask::{value}")
    return value


# ---------------------------------------------------------------- record

def record(options):
    if not APP.match(options.app) or not COMMIT.match(options.commit or options.failed or ""):
        raise Stop("the app's name or the commit has a wrong form")
    inputs = {"action": options.action, "app": options.app}
    if options.action == "release":
        images = json.loads(options.images or "{}")
        if "server" not in images or not all(isinstance(d, str) and DIGEST.match(d) for d in images.values()):
            raise Stop("--images must be JSON such as {\"server\": \"sha256:...\"}")
        inputs |= {"commit": options.commit, "digest": images.pop("server"), "worker_digests": json.dumps(images, sort_keys=True)}
    else:
        inputs["failed_commit"] = options.failed
    access = token()
    try:
        run = call("POST", f"/repos/{INFRASTRUCTURE}/actions/workflows/{WORKFLOW}/dispatches", access, {"ref": "main", "inputs": inputs})
        number = run["workflow_run_id"]
        print(f"asked for: {options.action} {options.app} (run {number} in the infrastructure repo)", flush=True)
        end = time.monotonic() + options.limit
        while True:
            # GitHub can answer 404 for a run that it has just started.
            state = ask(f"/repos/{INFRASTRUCTURE}/actions/runs/{number}", access, short=(404,)) or {"status": "unknown"}
            if state["status"] == "completed":
                break
            if time.monotonic() > end:
                raise Stop(f"run {number} in the infrastructure repo isn't finished after {options.limit} seconds")
            time.sleep(POLL)
        if state["conclusion"] != "success":
            raise Stop(f"the infrastructure repo refused or could not record it ({state['conclusion']}). The reason is in its run {number}")
        for file in call("GET", f"/repos/{INFRASTRUCTURE}/actions/runs/{number}/artifacts", access)["artifacts"]:
            found = ANSWER.match(file["name"])
            if found:
                commit, y, mo, d, h, mi, s = found.groups()
                return commit, f"{y}-{mo}-{d}T{h}:{mi}:{s}Z"
        raise Stop(f"run {number} in the infrastructure repo left no answer")
    finally:
        try:
            call("DELETE", "/installation/token", access, tries=1)
        except Stop:
            pass                      # it ends by itself after an hour


# ---------------------------------------------------------------- wait

def find(statuses, released_at):
    """The newest status of exactly this release, or None. GitHub sends the newest first."""
    for status in statuses:
        if status.get("context") == f"silicon/{ENVIRONMENT}" and f"[{released_at}]" in (status.get("description") or ""):
            return status
    return None


def wait(options, repo, access):
    if not COMMIT.match(options.commit) or not RELEASED_AT.match(options.released_at):
        raise Stop("the commit or the time of the release has a wrong form")
    start, said = time.monotonic(), None
    while True:
        # Only the cluster can say that a release failed. When GitHub doesn't answer, we ask again: that alone brings nothing back.
        status = find(ask(f"/repos/{repo}/commits/{options.commit}/statuses?per_page=100", access) or [], options.released_at)
        passed = int(time.monotonic() - start)
        if status:
            if status["state"] != said:
                said = status["state"]
                print(f"{passed} s: {said}: {status['description']}", flush=True)
            if said == "success" or (said == "pending" and options.until == "ready"):
                return 0
            if said in ("failure", "error"):
                return 1
        if passed >= options.limit:
            print(f"{passed} s: the cluster gave no answer in time. This counts as failed.", flush=True)
            return 3
        time.sleep(min(POLL, max(0.1, options.limit - passed)))


def main(arguments=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    sub = commands.add_parser("record")
    sub.add_argument("--action", choices=("release", "back"), required=True)
    sub.add_argument("--app", required=True)
    sub.add_argument("--commit")
    sub.add_argument("--failed")
    sub.add_argument("--images")
    sub.add_argument("--limit", type=int, default=600)
    sub = commands.add_parser("wait")
    sub.add_argument("--commit", required=True)
    sub.add_argument("--released-at", required=True)
    sub.add_argument("--limit", type=int, default=3600)
    sub.add_argument("--until", choices=("ready", "watched"), default="watched")
    options = parser.parse_args(arguments)
    try:
        if options.command == "wait":
            return wait(options, os.environ["GITHUB_REPOSITORY"], os.environ.get("GITHUB_TOKEN"))
        commit, released_at = record(options)
    except Stop as problem:
        print(f"Stopped: {problem}", file=sys.stderr)
        return 1
    print(f"recorded: {options.app} gets {commit}, release {released_at}")
    if os.environ.get("GITHUB_OUTPUT"):
        with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as file:
            file.write(f"commit={commit}\nreleased_at={released_at}\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
