#!/usr/bin/env python3
"""For the day we move, and for emergencies: a person starts, stops and records backends from their own computer.

  deploys/by_hand.py first hook ting    records the newest commit of `main` as the first release. The app must be paused, so only `migrate` runs
  deploys/by_hand.py start hook         takes `paused` and `move_data` away: the cluster starts the app
  deploys/by_hand.py again hook         the same once more, with the secrets as they are stored now. Also after a failed migrate or move-data
  deploys/by_hand.py pause hook ting    the way back: every program of these apps stops. The database and the files stay

Each command changes only files of this repo, in one commit on `main`. The cluster follows within about two minutes.
It works in a fresh copy of the repo, so your own folder stays as it is. It needs git, a signed-in `gh`, and for `first` a sign-in to AWS.
"""
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

import yaml

import images
import record_release as rr

ORIGIN = "https://github.com/teamofsilicons/silicon-infrastructure.git"
PAUSED = re.compile(r"^paused:.*\n?", re.M)
MOVE = re.compile(r"^move_data:.*\n?(?:[ \t]+.*\n?)*", re.M)
SECRETS = re.compile(r"^secrets_version:.*\n?", re.M)
WORDS = {"start": "start", "pause": "pause", "again": "once more"}


def changed_text(action, text):
    """The new settings.yaml, or the same one if there is nothing to do."""
    now = yaml.safe_load(text) or {}
    if action == "again":
        return SECRETS.sub("", text).rstrip("\n") + f"\nsecrets_version: {int(now.get('secrets_version', 1)) + 1}\n"
    if (now.get("paused") is True) == (action == "pause"):
        return text
    return PAUSED.sub("", text).rstrip("\n") + "\npaused: true\n" if action == "pause" else MOVE.sub("", PAUSED.sub("", text))


def paused(folder):
    return (yaml.safe_load((folder / "settings.yaml").read_text(encoding="utf-8")) or {}).get("paused") is True


def first(world, known, app, stored):
    """Everything is checked as in a normal release: the images, the commit, and that pod.yaml asks for no more than allowed."""
    if rr.current(world, app):
        raise rr.Refused(f"{app} has a release already")
    if not paused(world.root / rr.folder_of(app)):
        raise rr.Refused(f"{app} isn't paused, so its server would start at once. Put `paused: true` into its settings.yaml")
    commit = world.github(f"/repos/{known[app]}/commits/{rr.BRANCH}")["sha"]
    _, own = rr.pod_at(world, known[app], commit, app)
    found = {name: stored(app, name, commit) for name in ["server", *own]}
    if None in found.values():
        raise rr.Refused(f"the images of {app} {commit[:12]} aren't all in the image store. Set SILICON_DEPLOYS to `images` in its repo and run its pipeline again")
    server = found.pop("server")
    release, _ = rr.record(world, {"action": "release", "app": app, "commit": commit, "digest": server, "worker_digests": found, "failed_commit": ""})
    return release


def switch(world, apps, action, tries=6):
    """Changes the settings.yaml of all these apps in one commit. Returns the apps that really changed."""
    for _ in range(tries):
        world.git("fetch", "--quiet", "origin", rr.BRANCH)
        world.git("reset", "--quiet", "--hard", f"origin/{rr.BRANCH}")
        changed = []
        for app in apps:
            folder = world.root / rr.folder_of(app)
            if not rr.current(world, app):
                raise rr.Refused(f"{app} was never released")
            text = (folder / "settings.yaml").read_text(encoding="utf-8")
            if changed_text(action, text) == text:
                continue
            (folder / "settings.yaml").write_text(changed_text(action, text), encoding="utf-8")
            world.render(app)
            world.git("add", "--", *(f"{rr.folder_of(app)}/{name}" for name in ("settings.yaml", "values.yaml")))
            changed.append(app)
        if not changed:
            return []
        world.git("commit", "--quiet", "-m", f"{', '.join(changed)} {rr.ENVIRONMENT}: {WORDS[action]}")
        if world.git("push", "--quiet", "origin", f"HEAD:{rr.BRANCH}", check=False) is not None:
            return changed
    raise rr.Refused("the change could not be pushed")


def main(arguments):
    if len(arguments) < 2 or arguments[0] not in ("first", *WORDS):
        print(__doc__, file=sys.stderr)
        return 2
    action, apps = arguments[0], list(dict.fromkeys(arguments[1:]))
    with tempfile.TemporaryDirectory() as folder:
        try:
            # gh gives git its own sign-in, only for this copy.
            subprocess.run(["git", "clone", "--quiet", "--branch", rr.BRANCH, "-c", "credential.helper=", "-c", "credential.helper=!gh auth git-credential",
                            ORIGIN, folder], check=True, timeout=120)
            token = subprocess.run(["gh", "auth", "token"], capture_output=True, text=True, timeout=20, check=False).stdout.strip()
            world = rr.World(folder, token)
            known = yaml.safe_load((Path(folder) / "deploys/known-apps.json").read_text(encoding="utf-8"))
            for app in apps:
                if app not in known:
                    raise rr.Refused(f"`{app}` is not in deploys/known-apps.json")
            if action == "first":
                for app in apps:
                    release = first(world, known, app, images.stored)
                    print(f"{app}: recorded {release['commit'][:12]}. Only its migrate runs", flush=True)
            else:
                changed = switch(world, apps, action)
                print(f"{action}: {', '.join(changed) or 'nothing to do, it was so already'}")
        except (rr.Refused, images.Stop, subprocess.SubprocessError) as problem:
            print(f"Stopped: {problem}", file=sys.stderr)
            return 1
    print("Watch it: kubectl -n argocd get applications")
    return 0


if __name__ == "__main__":
    os.umask(0o077)
    sys.exit(main(sys.argv[1:]))
