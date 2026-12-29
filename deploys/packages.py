#!/usr/bin/env python3
"""The packages part of a release: programs for people's computers on Silicon Apps, crates, and releases on GitHub.
deploy/packages.toml in the app's repo says what there is. DEPLOYS.md, "Packages", explains it.

On staging:
  packages.py plan [--by-hand]                    Is there a new version, and may it be released?
  packages.py record --files DIR --out DIR        Is every package there, and right? Keeps exactly these files, with their SHA-256.
On main, at the commit that staging tested, after the backend was watched:
  packages.py look   --files DIR                  Fetches the files that staging kept, checks them, and says what is to be published.
  packages.py crates                              Publishes the new crates.
  packages.py github --files DIR                  Makes the release on GitHub.
  packages.py store  --files DIR                  Uploads to Silicon Apps, installs the test release here once, remembers the commit as the tag
                                                  packages-VERSION, and makes the release the live one.

Every one of them can run again: what is there already is left alone. With --dry-run the last three change nothing and say what they would do.
Exit codes: 0 good, 1 failed, 2 wrong use. It needs Python 3.11, git, and gh, cargo or silicon-apps for what they publish. Nothing secret is printed.
"""
import argparse
import fnmatch
import hashlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import time
import tomllib
import urllib.error
import urllib.request
from pathlib import Path

import release
from website import git, output, say

CATALOG = os.environ.get("CATALOG_URL", "https://backend.apps.teamofsilicons.com")
INDEX = os.environ.get("CRATES_INDEX_URL", "https://index.crates.io")
CRATES = os.environ.get("CRATES_FILES_URL", "https://static.crates.io/crates")
POLL = float(os.environ.get("POLL_SECONDS", "10"))
CONFIG = "deploy/packages.toml"
VERSION = re.compile(r"^(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)$")
SIGNED_IN_FOR = 20 * 60  # A sign-in from a job's own token lasts 30 minutes.


# ---------------------------------------------------------------- what there is

def get(address, tries=5):
    """The answer's bytes. None: there is no such thing. No answer at all is Later."""
    for attempt in range(1, tries + 1):
        try:
            with urllib.request.urlopen(urllib.request.Request(address, headers={"User-Agent": "package-release"}), timeout=30) as answer:
                return answer.read()
        except urllib.error.HTTPError as error:
            if error.code == 404:
                return None
            problem = f"answers {error.code}"
        except OSError as error:
            problem = f"can't be reached ({type(error).__name__})"
        if attempt < tries:
            time.sleep(min(POLL, 2 ** attempt))
    raise release.Later(f"{address} {problem}")


def number(version):
    return tuple(map(int, version.split(".")))


class Project:
    """What deploy/packages.toml and the Cargo.toml files say."""

    def __init__(self):
        try:
            data = tomllib.loads(Path(CONFIG).read_text(encoding="utf-8"))
        except (OSError, ValueError) as error:
            raise release.Stop(f"{CONFIG} can't be read: {error}") from None
        known = {"app", "crate", "targets", "code", "notes", "crates", "checked_in_build", "github"}
        if extra := sorted(set(data) - known):
            raise release.Stop(f"{CONFIG} has unknown lines: {', '.join(extra)}")
        if data.get("app") and not (data.get("crate") and data.get("targets") and data.get("code")):
            raise release.Stop(f"{CONFIG} needs crate, targets and code besides app")
        self.app, self.targets, self.code = data.get("app"), data.get("targets", []), data.get("code", [])
        self.crates, self.github, self.checked = data.get("crates", []), data.get("github"), data.get("checked_in_build", False)
        root = tomllib.loads(Path("Cargo.toml").read_text(encoding="utf-8"))
        shared = root.get("workspace", {}).get("package", {}).get("version")
        self.found = {}  # name of a crate: (its folder, its version)
        for file in (git("ls-files", "--", "Cargo.toml", "*/Cargo.toml") or "").splitlines():
            package = tomllib.loads(Path(file).read_text(encoding="utf-8")).get("package")
            if package:
                version = package.get("version")
                self.found[package["name"]] = (Path(file).parent, shared if isinstance(version, dict) else version)
        if missing := sorted({*self.crates, *([data["crate"]] if self.app else [])} - set(self.found)):
            raise release.Stop(f"{CONFIG} names crates that the project doesn't have: {', '.join(missing)}")
        self.version = self.found[data["crate"]][1] if self.app else None
        self.version_file = str(self.found[data["crate"]][0] / "Cargo.toml") if self.app else None
        if self.app and not VERSION.match(self.version or ""):
            raise release.Stop(f"the version {self.version} isn't x.y.z")
        self.notes_name = data.get("notes", "release-notes/{version}.md")
        self.notes_file = self.notes_name.format(version=self.version)

    def notes(self):
        try:
            return Path(self.notes_file).read_text(encoding="utf-8").strip()
        except OSError:
            return ""


def tag_of(version):
    """Fetches the tag that the last publishing made. False: there is none."""
    name = f"refs/tags/packages-{version}"
    if git("rev-parse", "--verify", "--quiet", name):
        return name
    asked = subprocess.run(["git", "ls-remote", "--exit-code", "origin", name], capture_output=True, text=True, timeout=120, check=False)
    if asked.returncode == 2:
        return False
    if asked.returncode or git("fetch", "--quiet", "--depth=1", "--no-tags", "origin", f"{name}:{name}") is None:
        raise release.Later("GitHub doesn't say which tags there are")
    return name


def crate_changes(name, version, folder):
    """Compares a published crate with today's files. Texts beside the code, such as its README.md, don't count."""
    data = get(f"{CRATES}/{name}/{name}-{version}.crate")
    if data is None:
        raise release.Later(f"crates.io lists {name} {version} but doesn't hand it out")
    changed = []
    with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as crate:
        for one in crate.getmembers():
            path = one.name.split("/", 1)[-1]
            if not one.isfile() or path in ("Cargo.toml", "Cargo.lock", ".cargo_vcs_info.json") or path.endswith(".md") and "/" not in path:
                continue
            here = folder / ("Cargo.toml" if path == "Cargo.toml.orig" else path)
            if not here.is_file() or here.read_bytes() != crate.extractfile(one).read():
                changed.append(str(here))
    return changed


class News:
    """What is new compared with what the world can get today. `problems` stop a release, `remarks` don't."""

    def __init__(self, project):
        self.project, self.problems, self.remarks, self.crates = project, [], [], []
        self.fresh, self.live, self.trial, tag = False, None, None, False
        if project.app:
            answer = get(f"{CATALOG}/v1/apps/{project.app}")
            if answer is None:
                self.problems.append(f"Silicon Apps doesn't know {project.app}. A person creates it and publishes its first version")
            else:
                answer = json.loads(answer)
                self.live, self.trial = ((answer.get(kind) or {}).get("version") for kind in ("latest_production", "latest_development"))
                tag = self.live and tag_of(self.live)
                self.compare(tag)
        for name in project.crates:
            self.compare_crate(name, tag)

    def raise_it(self, what, version, file, changed):
        few = ", ".join(changed[:4]) + (f" and {len(changed) - 4} more" if len(changed) > 4 else "")
        return f"{what} {version} is published, but its code has changed since ({few}). Raise the version in {file}"

    def compare(self, tag):
        project, version = self.project, self.project.version
        if self.live == version:
            changed = tag and git("diff", "--name-only", tag, "HEAD", "--", *project.code)
            if changed is None:
                raise release.Later(f"the project can't be compared with {tag}")
            if changed:
                self.problems.append(self.raise_it(project.app, version, project.version_file, changed.splitlines()) + f", and write its {project.notes_name}")
            elif not tag:
                self.remarks.append(f"There is no tag packages-{version}, so nobody knows whether {project.app} has changed since. If it has, raise its version")
            return
        if self.live and number(version) < number(self.live):
            self.problems.append(f"{project.app} {version} is older than {self.live}, which people have. Raise the version in {project.version_file}")
            return
        self.fresh = True
        if not project.notes():
            self.problems.append(f"{project.app} {version} is new, but nobody told people what is new in it. Write {project.notes_file}")

    def compare_crate(self, name, tag):
        folder, version = self.project.found[name]
        listed = get(f"{INDEX}/{name[:2]}/{name[2:4]}/{name}")
        if listed is None:
            self.problems.append(f"crates.io doesn't know {name}. A person publishes its first version")
            return
        versions = [json.loads(line)["vers"] for line in listed.decode().splitlines()]
        if version in versions:
            if changed := crate_changes(name, version, folder):
                # Until the first release that this script makes, a difference from before is nobody's mistake of today.
                (self.problems if tag else self.remarks).append(self.raise_it(name, version, folder / "Cargo.toml", changed))
        elif any(VERSION.match(old) and number(old) > number(version) for old in versions):
            self.problems.append(f"{name} {version} is older than what crates.io has. Raise the version in {folder / 'Cargo.toml'}")
        else:
            self.crates.append(name)

    def names(self):
        project = self.project
        return ([f"{project.app} {project.version} for {len(project.targets)} systems"] if self.fresh else []) + \
               [f"the crate {name} {project.found[name][1]}" for name in self.crates]


def plan(project, options):
    news = News(project)
    if news.fresh and news.trial == project.version:  # new builds are other files, and those can't become this version any more
        news.problems.append(f"{project.app} {project.version} has a test release already that isn't live. If it isn't being published right now, start the "
                             f"failed publishing on main again, or raise the version in {project.version_file}")
    for remark in news.remarks:
        print(f"::warning::{remark}", flush=True)
    for problem in news.problems:
        print(f"::{'warning' if options.by_hand else 'error'}::{problem}", flush=True)
    say(f"New: {', '.join(news.names()) or 'nothing'}.")
    if news.problems and not options.by_hand:
        return 1
    output(build=str(bool(project.app) and (news.fresh or options.by_hand)).lower(), version=project.version or "", crates=" ".join(news.crates))
    return 0


# ---------------------------------------------------------------- the files

def sha256(path):
    with open(path, "rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()


def manifest_of(path):
    """What apps.yaml in a package says. None: this archive is no package for Silicon Apps."""
    import yaml
    with tarfile.open(path, "r:gz") as archive:
        found = [one for one in archive.getmembers() if one.name.removeprefix("./") == "apps.yaml" and one.isfile()]
        return yaml.safe_load(archive.extractfile(found[0]).read()) if found else None


def record(project, options):
    files, out = {}, Path(options.out)
    for path in sorted(Path(options.files).rglob("*")):
        if path.is_file():
            if path.name in files:
                raise release.Stop(f"two builds made a file {path.name}")
            files[path.name] = path
    for name, path in files.items():
        if name.endswith(".sha256") and (of := files.get(name.removesuffix(".sha256"))) and path.read_text().split()[0] != sha256(of):
            raise release.Stop(f"{of.name} is not what its build made: another SHA-256")
    ran = set()  # which package was started on its own system
    for name, path in files.items():
        if name.endswith(".verification.json"):
            proof = json.loads(path.read_text(encoding="utf-8"))
            if proof.get("native_verified", True):
                ran.add((proof.get("target"), proof.get("sha256")))
    packages, covered = [], []
    for name, path in files.items():
        if not name.endswith(".tar.gz") or not (manifest := manifest_of(path)):
            continue
        if (manifest.get("app_id"), str(manifest.get("version"))) != (project.app, project.version):
            raise release.Stop(f"{name} is {manifest.get('app_id')} {manifest.get('version')}, not {project.app} {project.version}")
        digest = sha256(path)
        for target in manifest["targets"]:
            if not target.startswith("linux-") and not project.checked and (target, digest) not in ran:
                raise release.Stop(f"nothing says that {name} was started on {target}")
        covered += manifest["targets"]
        packages.append({"file": name, "sha256": digest, "targets": sorted(manifest["targets"]), "command": manifest["command"]})
    if sorted(covered) != sorted(project.targets):
        raise release.Stop(f"there must be one package for each of {', '.join(sorted(project.targets))}, but there are {', '.join(sorted(covered)) or 'none'}")
    shutil.rmtree(out, ignore_errors=True)
    out.mkdir(parents=True)
    also = []
    if project.github:
        wanted = [path for name, path in files.items() if any(fnmatch.fnmatch(name, one) for one in project.github["files"])]
        wanted += [Path(one) for one in project.github.get("add", [])]
        for path in wanted:
            shutil.copy2(path, out / path.name)
        (out / "SHA256SUMS").write_text("".join(f"{sha256(path)}  {path.name}\n" for path in sorted(wanted, key=lambda one: one.name)))
        also = [{"file": name, "sha256": sha256(out / name)} for name in sorted([*(path.name for path in wanted), "SHA256SUMS"])]
    for one in packages:
        shutil.copy2(files[one["file"]], out / one["file"])
    (out / "packages.json").write_text(json.dumps({"app": project.app, "version": project.version, "commit": git("rev-parse", "HEAD"),
                                                   "packages": packages, "github": also}, indent=2) + "\n")
    say(f"Kept {project.app} {project.version}:\n\n" + "\n".join(f"- {', '.join(one['targets'])}: `{one['sha256']}`" for one in packages))
    return 0


def kept_by_staging(repo, commit, folder):
    """Downloads the files that the push of this commit to staging kept."""
    access = os.environ.get("GITHUB_TOKEN")
    runs = release.call("GET", f"/repos/{repo}/actions/runs?head_sha={commit}&branch=staging&event=push&per_page=100", access)["workflow_runs"]
    ours = [run["id"] for run in runs if (run.get("head_repository") or {}).get("full_name") == repo and run["head_sha"] == commit]
    for run in sorted(ours, reverse=True):
        found = release.call("GET", f"/repos/{repo}/actions/runs/{run}/artifacts?name=packages&per_page=100", access)["artifacts"]
        if any(one["name"] == "packages" and not one["expired"] for one in found):
            done = subprocess.run(["gh", "run", "download", str(run), "--repo", repo, "--name", "packages", "--dir", folder], capture_output=True, text=True,
                                  timeout=600, check=False, env={**os.environ, "GH_TOKEN": access or ""})
            if done.returncode:
                raise release.Stop(f"the packages of the run {run} can't be downloaded: {done.stderr.strip()[-300:]}")
            return
    raise release.Stop(f"staging kept no packages for {commit[:8]}, or not any more (they stay for 90 days). Merge into staging once more")


def kept(project, folder):
    """The files, after checking that they are exactly those that staging built for this commit."""
    commit, folder = git("rev-parse", "HEAD"), Path(folder)
    if not (folder / "packages.json").is_file():
        kept_by_staging(os.environ["GITHUB_REPOSITORY"], commit, str(folder))
    data = json.loads((folder / "packages.json").read_text(encoding="utf-8"))
    if (data["app"], data["version"], data["commit"]) != (project.app, project.version, commit):
        raise release.Stop(f"these are the packages of {data['app']} {data['version']} at {data['commit'][:8]}, not of {project.app} {project.version} at {commit[:8]}")
    named = {one["file"]: one["sha256"] for one in [*data["packages"], *data["github"]]}
    if extra := {path.name for path in folder.iterdir()} - {*named, "packages.json"}:
        raise release.Stop(f"files that staging didn't write down: {', '.join(sorted(extra))}")
    for name, digest in named.items():
        if not (folder / name).is_file() or sha256(folder / name) != digest:
            raise release.Stop(f"{name} is not the file that staging built")
    if sorted(target for one in data["packages"] for target in one["targets"]) != sorted(project.targets):
        raise release.Stop("staging didn't keep a package for every system")
    return data


def look(project, options):
    news, on = News(project), os.environ.get("SWITCH") == "on"
    for remark in news.remarks:
        print(f"::warning::{remark}", flush=True)
    problems = list(news.problems)
    if news.fresh and not problems:
        try:
            for one in kept(project, options.files)["packages"]:
                print(f"{one['sha256']}  {one['file']}", flush=True)
        except release.Stop as problem:
            problems.append(str(problem))
    for problem in problems:
        print(f"::{'error' if on else 'warning'}::{problem}", flush=True)
    names = ", ".join(news.names())
    if not names:
        say("No new packages.")
    elif not on:
        print(f"::notice::Not published: {names}. The variables SILICON_PACKAGES and SILICON_DEPLOYS of this repo must both be `on`", flush=True)
    output(publish=str(bool(names) and on and not problems).lower(), fresh=str(news.fresh).lower(), crates=" ".join(news.crates))
    return 1 if problems and on else 0


# ---------------------------------------------------------------- publishing

def run(*command, dry=False, quiet=False, env=None, limit=1800):
    """Runs a program and gives what it prints. Its mistakes are printed, its answers only when asked for."""
    if dry:
        print("would run: " + " ".join(command), flush=True)
        return ""
    done = subprocess.run(command, capture_output=quiet, text=True, timeout=limit, check=False, env=env)
    if done.returncode:
        raise release.Stop(f"`{' '.join(command[:3])}` failed{': ' + (done.stderr or done.stdout).strip()[-1500:] if quiet else ''}")
    return done.stdout or ""


def crates(project, options):
    for name in News(project).crates:
        version = project.found[name][1]
        run("cargo", "publish", "--locked", "--package", name, dry=options.dry_run)
        if options.dry_run:
            continue
        for _ in range(60):  # the next crate may need this one
            if version in [json.loads(line)["vers"] for line in (get(f"{INDEX}/{name[:2]}/{name[2:4]}/{name}") or b"").decode().splitlines()]:
                break
            time.sleep(POLL)
        else:
            raise release.Stop(f"crates.io doesn't list {name} {version} yet. Start this job again in a while")
        say(f"crates.io has {name} {version}.")
    return 0


def github(project, options):
    if not project.github:
        print("This project makes no releases on GitHub.")
        return 0
    data, repo, folder = kept(project, options.files), os.environ["GITHUB_REPOSITORY"], Path(options.files)
    tag, title = (project.github[key].format(version=project.version) for key in ("tag", "title"))
    ours = {one["file"]: one["sha256"] for one in data["github"]}
    found = subprocess.run(["gh", "release", "view", tag, "--repo", repo, "--json", "assets,isDraft"], capture_output=True, text=True, timeout=60, check=False)
    if found.returncode and "not found" not in found.stderr.lower():
        raise release.Stop(f"GitHub doesn't say whether there is a release {tag}: {found.stderr.strip()[-300:]}")
    if found.returncode:
        run("gh", "release", "create", tag, "--repo", repo, "--target", data["commit"], "--title", title, "--notes-file", project.notes_file,
            *(str(folder / name) for name in ours), dry=options.dry_run)
        say(f"{'Would make' if options.dry_run else 'Made'} the release {tag} on GitHub with {len(ours)} files.")
        return 0
    found = json.loads(found.stdout)
    there = {one["name"]: str(one.get("digest") or "").removeprefix("sha256:") for one in found["assets"]}
    if other := sorted(name for name in ours if there.get(name, ours[name]) != ours[name]):
        raise release.Stop(f"GitHub's release {tag} has other files with these names: {', '.join(other)}. Raise the version")
    if missing := [str(folder / name) for name in ours if name not in there]:
        run("gh", "release", "upload", tag, "--repo", repo, *missing, dry=options.dry_run)
    if found["isDraft"]:  # making it was interrupted, and so far nobody can see it
        run("gh", "release", "edit", tag, "--repo", repo, "--draft=false", dry=options.dry_run)
    say(f"GitHub's release {tag} is complete.")
    return 0


class Store:
    """Silicon Apps, through its own command-line tool, signed in as our Silicon with this job's token from GitHub. Nothing is stored anywhere."""

    def __init__(self, project, silicon):
        self.app, self.silicon, self.since = project.app, silicon, None

    def sign_in(self):
        if self.since is None or time.monotonic() - self.since > SIGNED_IN_FOR:
            run("silicon-accounts", "login", "--silicon", self.silicon, "--federated", "--github-actions", quiet=True, limit=120)
            once = run("silicon-accounts", "login", "--app", "silicon-apps", "-q", quiet=True, limit=120).strip()
            if subprocess.run(["silicon-apps", "login", "--slt", once], capture_output=True, timeout=120, check=False).returncode:
                raise release.Stop(f"Silicon Apps doesn't let {self.silicon} sign in")
            self.since = time.monotonic()

    def ask(self, *command, key=None):
        self.sign_in()
        return json.loads(run("silicon-apps", "--json", *(["--idempotency-key", key] if key else []), *command, quiet=True))

    def key(self, version, what, digest):
        return f"packages/{self.app}/{version}/{what}/{digest[:40]}"


def try_it(app, wanted, command, version):
    """Installs it the way people do, in an empty home, without any sign-in or key of this job."""
    with tempfile.TemporaryDirectory(prefix="trial-") as home:
        env = {"PATH": os.environ["PATH"], "HOME": home, "SILICON_HOME": home, "SILICON_APPS_NO_DAEMON": "1"}
        run("silicon-apps", "--home", home, "install", f"{app}{wanted}", quiet=True, env=env, limit=300)
        said = run(str(Path(home, ".apps/bin", command)), "--version", quiet=True, env=env, limit=60)
    if version not in re.findall(r"\d+\.\d+\.\d+", said):
        raise release.Stop(f"{app}{wanted} was installed, but `{command} --version` says {said.strip()[:80]!r}")
    print(f"{app}{wanted} installs and starts: {said.strip()[:80]}", flush=True)


def tag(version, commit):
    """Remembers which commit these packages are, so that `plan` can compare. From its test release on, the version belongs to this commit."""
    if found := tag_of(version):
        if git("rev-parse", f"{found}^{{commit}}") != commit:
            raise release.Stop(f"the tag packages-{version} stands at another commit")
        return
    release.call("POST", f"/repos/{os.environ['GITHUB_REPOSITORY']}/git/refs", os.environ.get("GITHUB_TOKEN"), {"ref": f"refs/tags/packages-{version}", "sha": commit})


def store(project, options):
    data, app, version, client = kept(project, options.files), project.app, project.version, Store(project, options.silicon)
    wanted = {target: one for one in data["packages"] for target in one["targets"]}
    all_of_it = hashlib.sha256("".join(f"{target}={wanted[target]['sha256']}\n" for target in sorted(wanted)).encode()).hexdigest()
    command = data["packages"][0]["command"]
    if options.dry_run:
        for target, one in sorted(wanted.items()):
            print(f"would upload {one['file']} for {target}, with the key {client.key(version, target, one['sha256'])}")
        print(f"would make the test release {version}, install it here and make it the live one, with the key {client.key(version, 'release', all_of_it)}", flush=True)
        if live := News(project).live:
            try_it(app, f"@{live}", command, live)
        return 0
    there = {(one["target"], one["sha256"]): one["id"] for one in client.ask("packages", app)["items"]}
    ids = []
    for target, one in sorted(wanted.items()):
        if not (known := there.get((target, one["sha256"]))):
            # The build started it on its own system (`record` looked for the proof). Silicon Apps itself can only do that for Linux.
            sure = [] if target.startswith("linux-") else ["--confirm-platform-checks"]
            known = client.ask("upload", app, "--target", target, str(Path(options.files, one["file"])), *sure, key=client.key(version, target, one["sha256"]))["id"]
            print(f"uploaded for {target}: {known}", flush=True)
        ids.append(known)

    def made(channel):
        found = next((one for one in client.ask("releases", app, "--channel", channel)["items"] if one["version"] == version and not one.get("withdrawn")), None)
        if found and set(found["package_ids"]) != set(ids):
            raise release.Stop(f"{app} {version} exists already in {channel}, with other packages. Raise the version in {project.version_file}")
        return found
    if made("production"):
        tag(version, data["commit"])
        say(f"{app} {version} is live already.")
        return 0
    trial = made("development")
    if not trial:
        trial = client.ask("release", app, "--version", version, *(word for one in ids for word in ("--package", one)), f"--notes={project.notes()}",
                           key=client.key(version, "release", all_of_it))
    try_it(app, f">dev@{version}", command, version)
    tag(version, data["commit"])
    client.ask("promote", app, trial["id"], "--version", version, key=client.key(version, "promote", all_of_it))
    now = (json.loads(get(f"{CATALOG}/v1/apps/{app}") or "{}").get("latest_production") or {}).get("version")
    if now != version:
        raise release.Stop(f"Silicon Apps took {app} {version}, but shows {now} as the live one")
    say(f"{app} {version} is live on Silicon Apps for {len(wanted)} systems.")
    return 0


def main(arguments=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    sub = commands.add_parser("plan")
    sub.add_argument("--by-hand", action="store_true")
    for name in ("record", "look", "crates", "github", "store"):
        sub = commands.add_parser(name)
        if name != "crates":
            sub.add_argument("--files", required=True)
        if name == "record":
            sub.add_argument("--out", required=True)
        elif name != "look":
            sub.add_argument("--dry-run", action="store_true")
        if name == "store":
            sub.add_argument("--silicon", default="si:tos")
    options = parser.parse_args(arguments)
    try:
        return {"plan": plan, "record": record, "look": look, "crates": crates, "github": github, "store": store}[options.command](Project(), options)
    except release.Stop as problem:
        print(f"::error::{problem}", flush=True)
        return 1


if __name__ == "__main__":
    sys.exit(main())
