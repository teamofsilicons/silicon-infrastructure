#!/usr/bin/env python3
"""Records which release of an app production gets. record-release.yml runs it; nobody else needs to.

It trusts nothing it is given. Before it writes anything it checks that
  - the app is in deploys/known-apps.json,
  - the commit is on `main` of that app's repo, and is not older than what production has now,
  - every image is in the app's own place in the image store, with exactly this digest and the tag of exactly this commit,
  - pod.yaml asks for no more than needs.yaml allows (scripts/pod_values.py checks this).
Then it copies deploy/pod.yaml of that commit, writes release.yaml, renders values.yaml, commits and pushes.

ACTION=back puts an earlier release back, with all its images:
  COMMIT empty        the last good one: the newest earlier release that had a green status
  COMMIT              exactly this one, if it was released before (the first 7 characters are enough)
  FAILED_COMMIT       do it only if this commit is still there. So it can run twice, or late, without harm

Settings come from the environment: ACTION, APP, COMMIT, DIGEST, WORKER_DIGESTS, FAILED_COMMIT, GITHUB_TOKEN (to read), PUSH_TOKEN
(to push to `main`), and GITHUB_OUTPUT for the answer.
"""
import base64
import json
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

import yaml

API = os.environ.get("GITHUB_API_URL", "https://api.github.com").rstrip("/")
APP = re.compile(r"^[a-z]([a-z0-9-]{0,28}[a-z0-9])?$")
COMMIT = re.compile(r"^[0-9a-f]{40}$")
SHORT_COMMIT = re.compile(r"^[0-9a-f]{7,40}$")
DIGEST = re.compile(r"^sha256:[0-9a-f]{64}$")
HEADER = "# Written by record-release.yml. Never edit it by hand; to go back, see DEPLOYS.md.\n"
MAX_POD = 64 * 1024
BRANCH = "main"
ENVIRONMENT = "production"      # staging may come later
BACK = "go back to"


class Refused(Exception):
    """The request is not allowed or can't be done. The text says why."""


# ---------------------------------------------------------------- what is asked for

def request_from(env):
    """Reads and checks the form of all inputs. After this, every value has a harmless form."""
    ask = {key: (env.get(key.upper()) or "").strip() for key in ("action", "app", "commit", "digest", "worker_digests", "failed_commit")}
    if ask["action"] not in ("release", "back"):
        raise Refused("action must be release or back")
    if not APP.match(ask["app"]):
        raise Refused("the app's name has a wrong form")
    if ask["failed_commit"] and not COMMIT.match(ask["failed_commit"]):
        raise Refused("failed_commit must be the full commit, 40 characters")
    if ask["action"] == "back":
        if ask["commit"] and not SHORT_COMMIT.match(ask["commit"]):
            raise Refused("the commit must be 7 to 40 characters, 0-9 and a-f")
        return ask
    if not COMMIT.match(ask["commit"]) or not DIGEST.match(ask["digest"]):
        raise Refused("a release needs the full commit and the digest of the image")
    try:
        workers = json.loads(ask["worker_digests"] or "{}")
    except ValueError:
        raise Refused("worker_digests must be JSON") from None
    if not isinstance(workers, dict) or not all(APP.match(k) and isinstance(v, str) and DIGEST.match(v) for k, v in workers.items()):
        raise Refused("worker_digests must be JSON such as {\"renderer\": \"sha256:...\"}")
    ask["worker_digests"] = workers
    return ask


# ---------------------------------------------------------------- the world outside: GitHub, the image store, git

class World:
    def __init__(self, root, token):
        self.root, self.token, self.sign_in = Path(root), token, {}
        if os.environ.get("PUSH_TOKEN"):      # given to git through the environment, so it is in no file and in no list of programs
            value = base64.b64encode(f"x-access-token:{os.environ['PUSH_TOKEN']}".encode()).decode()
            self.sign_in = {"GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": "http.https://github.com/.extraheader",
                            "GIT_CONFIG_VALUE_0": f"Authorization: basic {value}"}

    def github(self, path, raw=False):
        request = urllib.request.Request(API + path, headers={
            "Accept": "application/vnd.github.raw+json" if raw else "application/vnd.github+json",
            "X-GitHub-Api-Version": "2026-03-10", "User-Agent": "record-release"})
        if self.token:
            request.add_header("Authorization", f"Bearer {self.token}")
        for attempt in range(1, 5):
            try:
                with urllib.request.urlopen(request, timeout=20) as answer:
                    text = answer.read(4 * 1024 * 1024)
                    return text.decode("utf-8") if raw else json.loads(text)
            except urllib.error.HTTPError as error:
                if error.code in (404, 422):
                    return None
                if error.code < 500 and error.code != 429:
                    raise Refused(f"GitHub answered {error.code} to {path.split('?')[0]}") from None
            except (urllib.error.URLError, TimeoutError, ConnectionError):
                pass
            time.sleep(attempt * 2)
        raise Refused("GitHub can't be reached. Try again later")

    def image(self, repository, digest):
        """The tags of this image in the image store, or None if it isn't there."""
        done = subprocess.run(["aws", "ecr", "describe-images", "--repository-name", repository, "--image-ids", f"imageDigest={digest}",
                               "--output", "json"], capture_output=True, text=True, timeout=60, check=False)
        if done.returncode != 0:
            if "NotFoundException" in done.stderr:
                return None
            raise Refused("the image store can't be asked. Does the role silicon-record-release work?")
        found = json.loads(done.stdout)["imageDetails"][0]
        return found.get("imageTags", []) if found["imageDigest"] == digest else None

    def git(self, *arguments, check=True, env=None):
        done = subprocess.run(["git", "-C", str(self.root), *arguments], capture_output=True, text=True, timeout=120, check=False,
                              env={**os.environ, **self.sign_in, **(env or {})})
        if check and done.returncode != 0:
            raise Refused(f"git {arguments[0]} failed")
        return done.stdout if done.returncode == 0 else None

    def render(self, app):
        done = subprocess.run([sys.executable, str(self.root / "scripts/pod_values.py"), "render", "--app", app, "--env", ENVIRONMENT],
                              capture_output=True, text=True, timeout=60, check=False)
        if done.returncode != 0:
            raise Refused("the values can't be made for this release:\n" + (done.stderr or done.stdout).strip())


# ---------------------------------------------------------------- the checks

def folder_of(app):
    return f"apps/{app}/{ENVIRONMENT}"


def current(world, app):
    file = world.root / folder_of(app) / "release.yaml"
    return yaml.safe_load(file.read_text(encoding="utf-8")) if file.is_file() else None


def digests_of(release):
    return {"server": release["image"]["digest"], **{name: image["digest"] for name, image in (release.get("images") or {}).items()}}


def green(world, repo, release):
    """Did Argo CD ever say that exactly this release was watched and well?"""
    for status in world.github(f"/repos/{repo}/commits/{release['commit']}/statuses?per_page=100") or []:
        if (status.get("state") == "success" and status.get("context") == f"silicon/{ENVIRONMENT}"
                and f"[{release.get('released_at')}]" in (status.get("description") or "")):
            return True
    return False


def check_commit(world, repo, commit, now):
    """The commit must be on main, and not older than what runs now. So a late or repeated request can't bring old code back."""
    on_main = world.github(f"/repos/{repo}/compare/{BRANCH}...{commit}")
    if not on_main or on_main.get("status") not in ("behind", "identical"):
        raise Refused(f"commit {commit[:12]} is not on {BRANCH} of {repo}")
    if now and now["commit"] != commit:
        step = world.github(f"/repos/{repo}/compare/{now['commit']}...{commit}")
        if not step or step.get("status") != "ahead":
            raise Refused(f"commit {commit[:12]} is older than {now['commit'][:12]}, which is there now. To go back, use the action `back`")


def pod_at(world, repo, commit, app):
    text = world.github(f"/repos/{repo}/contents/deploy/pod.yaml?ref={commit}", raw=True)
    if text is None:
        raise Refused(f"{repo} has no deploy/pod.yaml at commit {commit[:12]}")
    if len(text) > MAX_POD:
        raise Refused("deploy/pod.yaml is too large")
    try:
        pod = yaml.safe_load(text)
        name = pod["name"]
        own = sorted(w["name"] for w in pod.get("workers") or [] if w.get("dockerfile"))
    except (yaml.YAMLError, KeyError, TypeError, AttributeError):
        raise Refused("deploy/pod.yaml can't be read") from None
    if name != app:
        raise Refused(f"deploy/pod.yaml of {repo} is for `{name}`, not for `{app}`")
    return text, own


def check_images(world, app, commit, digests):
    """All images of a release are checked the same way: right place, right digest, tag of this commit."""
    for name, value in digests.items():
        repository = f"silicon/{app}" if name == "server" else f"silicon/{app}-{name}"
        tags = world.image(repository, value)
        if tags is None:
            raise Refused(f"{repository} has no image {value[:19]}")
        if commit not in tags:
            raise Refused(f"the image {value[:19]} in {repository} was not built from commit {commit[:12]}")


def history(world, app):
    """Every recorded release, the newest first: commit of this repo, was it a way back, the release."""
    file, found = f"{folder_of(app)}/release.yaml", []
    for line in (world.git("log", "--format=%H %s", "-n", "500", "--", file) or "").splitlines():
        number, _, subject = line.partition(" ")
        try:
            release = yaml.safe_load(world.git("show", f"{number}:{file}", check=False) or "")
            if COMMIT.match(release["commit"]):
                found.append((number, f": {BACK} " in subject, release))
        except (yaml.YAMLError, KeyError, TypeError):
            continue
    return found


def earlier(world, repo, app, now, wanted):
    """The release to go back to, and its pod.yaml. A release that we went back from is never the last good one, even if it
    was ready for a moment. Images that the image store has already thrown away can't come back."""
    past, reason = history(world, app), "was well once and still has its images"
    left = {now["commit"]} | {older[2]["commit"] for newer, older in zip(past, past[1:]) if newer[1]}
    for number, _, release in past:
        if wanted and not release["commit"].startswith(wanted):
            continue
        if not wanted and (release["commit"] in left or not green(world, repo, release)):
            continue
        try:
            check_images(world, app, release["commit"], digests_of(release))
        except Refused as problem:
            reason = f"can come back ({problem})"
            continue
        pod = world.git("show", f"{number}:{folder_of(app)}/pod.yaml", check=False)
        if pod:
            return release, pod
    raise Refused(f"{app} has no earlier release {wanted + ' ' if wanted else ''}that {reason}")


# ---------------------------------------------------------------- writing

def write(world, app, release, pod):
    folder = world.root / folder_of(app)
    if not (folder / "settings.yaml").is_file():
        raise Refused(f"{folder_of(app)}/settings.yaml is missing. A person writes it before the first release")
    (folder / "pod.yaml").write_text(pod, encoding="utf-8")
    (folder / "release.yaml").write_text(HEADER + yaml.safe_dump(release, sort_keys=False), encoding="utf-8")
    world.render(app)


def after(now):
    """The time of a release is its name, so the next one is always at least a second later."""
    moment = datetime.now(timezone.utc).replace(microsecond=0)
    if now and now.get("released_at"):
        moment = max(moment, datetime.fromisoformat(str(now["released_at"]).replace("Z", "+00:00")) + timedelta(seconds=1))
    return moment.strftime("%Y-%m-%dT%H:%M:%SZ")


def attempt(world, ask, repo):
    """Checks everything against the newest state and prepares the files. Returns the release, and whether it is new."""
    app, now = ask["app"], current(world, ask["app"])
    if ask["action"] == "back":
        if not now:
            raise Refused(f"{app} was never released")
        if ask["failed_commit"] and now["commit"] != ask["failed_commit"]:
            return now, False                  # somebody or something was faster
        if ask["commit"] and now["commit"].startswith(ask["commit"]):
            return now, False
        release, pod = earlier(world, repo, app, now, ask["commit"])
    else:
        digests = {"server": ask["digest"], **ask["worker_digests"]}
        if now and now["commit"] == ask["commit"] and digests_of(now) == digests:
            return now, False                  # asked twice
        check_commit(world, repo, ask["commit"], now)
        pod, own = pod_at(world, repo, ask["commit"], app)
        if sorted(ask["worker_digests"]) != own:
            raise Refused(f"pod.yaml has these workers with their own image: {own}, but the request names {sorted(ask['worker_digests'])}")
        check_images(world, app, ask["commit"], digests)
        release = {"image": {"repository": f"silicon/{app}", "digest": ask["digest"]}}
        if own:
            release["images"] = {name: {"repository": f"silicon/{app}-{name}", "digest": digests[name]} for name in own}
        release["commit"] = ask["commit"]
    # Going back never changes the database: the old `migrate` could refuse to run after a newer one. So `back` leaves it out.
    release = {**{k: v for k, v in release.items() if k != "back"}, "repo": repo, "released_at": after(now), **({"back": True} if ask["action"] == "back" else {})}
    write(world, app, release, pod)
    return release, True


def record(world, ask, tries=6):
    """Writes the release and pushes it. If another app's release was pushed in between, everything is checked again from the start."""
    known = json.loads((world.root / "deploys/known-apps.json").read_text(encoding="utf-8"))
    if ask["app"] not in known:
        raise Refused(f"`{ask['app']}` is not in deploys/known-apps.json")
    repo = known[ask["app"]]
    folder = folder_of(ask["app"])
    for number in range(1, tries + 1):
        world.git("fetch", "--quiet", "origin", BRANCH)
        world.git("reset", "--quiet", "--hard", f"origin/{BRANCH}")
        release, new = attempt(world, ask, repo)
        if not new:
            return release, False
        world.git("add", "--", *(f"{folder}/{name}" for name in ("pod.yaml", "release.yaml", "values.yaml")))
        word = BACK if ask["action"] == "back" else "release"
        # Argo CD compares the time of the commit with released_at, so both must be the same.
        world.git("-c", "user.name=release", "-c", "user.email=release@users.noreply.github.com", "commit", "--quiet",
                  "-m", f"{ask['app']} {ENVIRONMENT}: {word} {release['commit'][:12]}",
                  env={"GIT_AUTHOR_DATE": release["released_at"], "GIT_COMMITTER_DATE": release["released_at"]})
        if world.git("push", "--quiet", "origin", f"HEAD:{BRANCH}", check=False) is not None:
            return release, True
        print(f"try {number}: another release was faster, starting again", flush=True)
        time.sleep(number)
    raise Refused("the release could not be pushed. Is the recorder App on the bypass list of the rule for `main`?")


def main():
    try:
        ask = request_from(os.environ)
        release, new = record(World(Path.cwd(), os.environ.get("GITHUB_TOKEN")), ask)
    except (Refused, subprocess.TimeoutExpired) as problem:
        print(f"::error::Refused: {str(problem).splitlines()[0]}")
        print(problem, file=sys.stderr)
        return 1
    print(f"{ask['app']}: {'recorded' if new else 'nothing to do, there now:'} {release['commit']} ({release['released_at']})")
    if os.environ.get("GITHUB_OUTPUT"):
        moment = release["released_at"].replace("-", "").replace(":", "")
        with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as file:
            file.write(f"answer=recorded-{release['commit']}-{moment}\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
