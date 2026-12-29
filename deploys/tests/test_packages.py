"""Tests of packages.py, and of the two workflows that run it: in a made-up project, against a made-up GitHub, crates.io and Silicon Apps.
No network, no accounts."""
import gzip
import hashlib
import io
import json
import os
import re
import subprocess
import sys
import tarfile
import tempfile
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread
from unittest import mock

import yaml
from test_scripts import quiet

import check_callers
import packages
import release

ROOT = Path(__file__).resolve().parents[2]
TARGETS = ["linux-x86_64", "macos-aarch64", "windows-x86_64"]
CONFIG = """
app = "hook"
crate = "hook-cli"
targets = ["linux-x86_64", "macos-aarch64", "windows-x86_64"]
code = ["crates/cli", ":(exclude)crates/cli/tests"]
crates = ["hook-client"]
"""
GITHUB = '\n[github]\ntag = "v{version}"\ntitle = "Hook {version}"\nfiles = ["hook-*"]\nadd = ["install.sh"]\n'
# Stand-ins for the programs that a runner has. Each writes down how it was called; what they say is in files beside it.
PROGRAM = """#!/usr/bin/env python3
import json, os, sys
from pathlib import Path
name, words, here = Path(sys.argv[0]).name, sys.argv[1:], Path(os.environ.get("STANDINS") or Path(sys.argv[0]).parents[1])
with open(here / "calls", "a") as file:
    file.write(json.dumps([name, *words]) + "\\n")
"""
APPS = PROGRAM + """
world = json.loads((here / "store").read_text())
def answer(value):
    (here / "store").write_text(json.dumps(world)); print(json.dumps(value)); sys.exit(0)
if "install" in words:
    home = Path(words[words.index("--home") + 1]); wanted = words[-1]
    assert os.environ["HOME"] == str(home) and "GITHUB_TOKEN" not in os.environ
    program = home / ".apps/bin/hook"; program.parent.mkdir(parents=True)
    program.write_text("#!/bin/sh\\necho hook " + (world.get("says") or wanted.split("@")[-1]) + "\\n"); program.chmod(0o755); sys.exit(0)
if words[0] == "login":
    sys.exit(0 if words[-1] == "once" else 1)
key = words[words.index("--idempotency-key") + 1] if "--idempotency-key" in words else None
words = [w for w in words if w not in ("--json", "--idempotency-key", key)]
if words[0] == "packages":
    answer({"items": world["packages"]})
if words[0] == "releases":
    answer({"items": [r for r in world["releases"] if r["channel"] == words[-1]]})
if words[0] == "upload":
    import hashlib
    target = words[3]
    if world.get("refuses") == target:
        print("this package does not start", file=sys.stderr); sys.exit(1)
    one = {"id": "p-" + target, "target": target, "sha256": hashlib.sha256(Path(words[4]).read_bytes()).hexdigest()}
    world["packages"].append(one); answer(one)
if words[0] == "release":
    one = {"id": "r1", "channel": "development", "version": words[3], "package_ids": [words[i + 1] for i, w in enumerate(words) if w == "--package"], "notes": words[-1].removeprefix("--notes=")}
    world["releases"].append(one); answer(one)
if words[0] == "promote":
    dev = next(r for r in world["releases"] if r["id"] == words[2])
    world["releases"].append({**dev, "id": "r2", "channel": "production"}); answer({})
sys.exit(2)
"""


def package(version, target, app="hook", more=None):
    """A package as a project's build makes it."""
    said = yaml.safe_dump({"schema_version": 1, "app_id": app, "version": version, "command": "hook", "targets": {one: {"binary": "bin/hook"} for one in [target, *(more or [])]}})
    data = io.BytesIO()
    with tarfile.open(fileobj=data, mode="w:gz") as archive:
        for name, body in (("apps.yaml", said.encode()), ("bin/hook", f"{target} {version}".encode())):
            info = tarfile.TarInfo(name)
            info.size = len(body)
            archive.addfile(info, io.BytesIO(body))
    return data.getvalue()


class Release(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name).resolve()
        self.repo, self.built, self.files = self.folder / "repo", self.folder / "built", self.folder / "files"
        self.live, self.trial, self.crates, self.crate_text, self.down = "1.0.0", "1.0.0", ["0.1.0", "0.2.0"], "client", False
        self.made, self.runs, self.artifacts, self.release_on_github = [], [], {}, None
        subprocess.run(["git", "init", "-q", "-b", "main", self.folder / "github"], check=True)
        subprocess.run(["git", "clone", "-q", self.folder / "github", self.repo], check=True, capture_output=True)
        self.write("Cargo.toml", '[workspace]\nmembers = ["crates/*"]\n[workspace.package]\nversion = "1.0.0"\n')
        self.write("crates/cli/Cargo.toml", '[package]\nname = "hook-cli"\nversion.workspace = true\n')
        self.write("crates/client/Cargo.toml", '[package]\nname = "hook-client"\nversion = "0.2.0"\n')
        self.write("crates/cli/src/main.rs", "cli")
        self.write("crates/client/src/lib.rs", "client")
        self.write("install.sh", "installer")
        self.write("deploy/packages.toml", CONFIG)
        self.commit()
        server = ThreadingHTTPServer(("127.0.0.1", 0), self.handler())
        Thread(target=server.serve_forever, args=(0.02,), daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        self.url = f"http://127.0.0.1:{server.server_port}"
        self.bin = self.folder / "bin"
        self.bin.mkdir()
        for name, text in (("silicon-apps", APPS), ("cargo", PROGRAM + 'Path(here / "crates").touch()\n'), ("gh", PROGRAM + 'import subprocess\nsys.exit(subprocess.run([str(here / "gh.sh"), *words]).returncode)\n'),
                           ("silicon-accounts", PROGRAM + 'print("once" if "-q" in words else "hello")\n')):
            (self.bin / name).write_text(text)
            (self.bin / name).chmod(0o755)
        self.gh("exit 1")
        self.store()

    def handler(outer):  # noqa: N805
        class Handler(BaseHTTPRequestHandler):
            def answer(self):
                body = self.rfile.read(int(self.headers.get("content-length") or 0))
                code, data = outer.answers(self.command, self.path, json.loads(body or "null"))
                data = data if isinstance(data, bytes) else json.dumps(data).encode()
                self.send_response(code)
                self.send_header("content-length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)
            do_GET = do_POST = answer

            def log_message(self, *_):
                pass
        return Handler

    def answers(self, method, path, body):
        if self.down:
            return 503, {}
        if path == "/catalog/v1/apps/hook":
            now = [r["version"] for r in json.loads((self.folder / "store").read_text())["releases"] if r["channel"] == "production"]
            live = now[-1] if now else self.live
            return (200, {"latest_production": live and {"version": live}, "latest_development": {"version": self.trial}}) if self.live else (404, {})
        if path == "/index/ho/ok/hook-client":
            new = ["0.3.0"] if (self.folder / "crates").exists() else []
            return (200, "\n".join(json.dumps({"vers": v}) for v in [*self.crates, *new]).encode()) if self.crates else (404, {})
        if found := re.fullmatch(r"/files/hook-client/hook-client-([\d.]+)\.crate", path):
            data = io.BytesIO()
            with tarfile.open(fileobj=data, mode="w:gz") as crate:
                for name, text in (("Cargo.toml", "made by cargo"), ("README.md", "old"), ("src/lib.rs", self.crate_text),
                                   ("Cargo.toml.orig", (self.repo / "crates/client/Cargo.toml").read_text().replace("0.3.0", "0.2.0"))):
                    info = tarfile.TarInfo(f"hook-client-{found[1]}/{name}")
                    info.size = len(text)
                    crate.addfile(info, io.BytesIO(text.encode()))
            return 200, data.getvalue()
        if path.startswith("/repos/o/r/actions/runs?"):
            return 200, {"workflow_runs": self.runs}
        if found := re.match(r"/repos/o/r/actions/runs/(\d+)/artifacts", path):
            return 200, {"artifacts": self.artifacts.get(int(found[1]), [])}
        if (method, path) == ("POST", "/repos/o/r/git/refs"):
            self.made.append(body)
            return 201, {}
        return 404, {}

    # ---- the made-up world

    def write(self, name, text):
        path = self.repo / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)

    def git(self, *arguments):
        return subprocess.run(["git", "-C", self.repo, "-c", "user.name=t", "-c", "user.email=t@example.test", *arguments], check=True, capture_output=True, text=True).stdout.strip()

    def commit(self, **files):
        self.git("add", ".")
        self.git("commit", "-qm", "change", "--allow-empty")
        return self.git("rev-parse", "HEAD")

    def tag(self, version="1.0.0"):
        """The tag that a publishing leaves on GitHub. This clone doesn't have it yet, like a runner's."""
        self.git("push", "-q", "origin", f"HEAD:refs/tags/packages-{version}")

    def raise_to(self, version, notes="- It is faster."):
        self.write("Cargo.toml", (self.repo / "Cargo.toml").read_text().replace("1.0.0", version))
        if notes is not None:
            self.write(f"release-notes/{version}.md", notes)
        return self.commit()

    def gh(self, script):
        (self.folder / "gh.sh").write_text("#!/bin/sh\n" + script + "\n")
        (self.folder / "gh.sh").chmod(0o755)

    def store(self, **more):
        (self.folder / "store").write_text(json.dumps({"packages": [], "releases": [], **more}))

    def stored(self):
        return json.loads((self.folder / "store").read_text())

    def calls(self, name=None):
        file = self.folder / "calls"
        found = [json.loads(line) for line in file.read_text().splitlines()] if file.exists() else []
        return [one[1:] for one in found if one[0] == name] if name else found

    def build(self, version="1.1.0", targets=TARGETS, verified=True, app="hook"):
        for target in targets:
            folder = self.built / f"cli-{target}"
            folder.mkdir(parents=True, exist_ok=True)
            data, name = package(version, target, app), f"hook-{version}-{target}.tar.gz"
            digest = hashlib.sha256(data).hexdigest()
            (folder / name).write_bytes(data)
            (folder / f"{name}.sha256").write_text(f"{digest}  {name}\n")
            (folder / f"{name}.verification.json").write_text(json.dumps({"target": target, "sha256": digest, "native_verified": verified}))

    def run_it(self, *arguments, **env):
        """Returns the exit code, what was said, and the outputs of the step."""
        said, here = self.folder / "output", os.getcwd()
        said.write_text("")
        env = {"GITHUB_REPOSITORY": "o/r", "GITHUB_OUTPUT": str(said), "GITHUB_STEP_SUMMARY": str(self.folder / "summary"), "GITHUB_TOKEN": "t", "STANDINS": str(self.folder),
               "PATH": f"{self.bin}:{os.environ['PATH']}", **env}
        os.chdir(self.repo)
        try:
            with mock.patch.multiple(packages, CATALOG=f"{self.url}/catalog", INDEX=f"{self.url}/index", CRATES=f"{self.url}/files", POLL=0.001), \
                    mock.patch.multiple(release, API=self.url, POLL=0.001), mock.patch.dict(os.environ, env):
                code, text = quiet(packages.main, list(arguments))
        finally:
            os.chdir(here)
        return code, text, dict(line.split("=", 1) for line in said.read_text().splitlines())

    def staged(self, version="1.1.0"):
        """Staging has built and kept a new version, and main has it now."""
        commit = self.raise_to(version)
        self.build(version)
        code, said, _ = self.run_it("record", "--files", str(self.built), "--out", str(self.files))
        self.assertEqual(code, 0, said)
        return commit

    # ---- on staging: is there something new?

    def test_nothing_new(self):
        self.tag()
        code, said, out = self.run_it("plan")
        self.assertEqual((code, out), (0, {"build": "false", "version": "1.0.0", "crates": ""}), said)
        self.assertNotIn("::", said)

    def test_changed_code_needs_a_new_version(self):
        self.tag()
        self.write("crates/cli/tests/a.rs", "a test isn't in the package")
        self.write("crates/server.rs", "and the server isn't either")
        self.commit()
        self.assertEqual(self.run_it("plan")[0], 0)
        self.write("crates/cli/src/main.rs", "changed")
        self.commit()
        code, said, out = self.run_it("plan")
        self.assertEqual((code, out), (1, {}), said)
        self.assertIn("crates/cli/src/main.rs", said)
        self.assertIn("Raise the version in crates/cli/Cargo.toml", said)
        self.assertIn("release-notes/{version}.md", said)
        self.assertEqual(self.run_it("plan", "--by-hand")[2]["build"], "true")

    def test_without_a_tag_nobody_knows(self):
        self.write("crates/cli/src/main.rs", "changed")
        self.crate_text = "client of before"
        self.commit()
        code, said, out = self.run_it("plan")
        self.assertEqual((code, out["build"]), (0, "false"), said)
        self.assertEqual(said.count("::warning::"), 2, said)

    def test_a_new_version_is_built_when_it_has_notes(self):
        self.raise_to("1.1.0", notes=None)
        code, said, out = self.run_it("plan")
        self.assertEqual((code, out), (1, {}), said)
        self.assertIn("Write release-notes/1.1.0.md", said)
        self.write("release-notes/1.1.0.md", "It is faster.")
        self.commit()
        code, said, out = self.run_it("plan")
        self.assertEqual((code, out["build"], out["version"]), (0, "true", "1.1.0"), said)

    def test_versions_that_can_not_be(self):
        self.raise_to("0.9.0")
        code, said, _ = self.run_it("plan")
        self.assertEqual(code, 1, said)
        self.assertIn("older than 1.0.0", said)
        self.live, self.trial = "0.8.0", "0.9.0"  # another build has this test release already
        code, said, _ = self.run_it("plan")
        self.assertEqual(code, 1, said)
        self.assertIn("test release already", said)
        self.live = None
        self.assertIn("A person creates it", self.run_it("plan")[1])

    def test_crates(self):
        self.tag()
        self.crate_text = "client of before"
        code, said, _ = self.run_it("plan")
        self.assertEqual(code, 1, said)
        self.assertIn("Raise the version in crates/client/Cargo.toml", said)
        self.write("crates/client/Cargo.toml", '[package]\nname = "hook-client"\nversion = "0.3.0"\n')
        self.commit()
        code, said, out = self.run_it("plan")
        self.assertEqual((code, out["crates"], out["build"]), (0, "hook-client", "false"), said)
        self.crates = ["0.4.0"]
        self.assertIn("older than what crates.io has", self.run_it("plan")[1])
        self.crates = []
        self.assertIn("A person publishes its first version", self.run_it("plan")[1])

    def test_nobody_answers(self):
        self.down = True
        self.assertEqual(self.run_it("plan")[0], 1)

    def test_a_wrong_file_is_named(self):
        for text, words in ((CONFIG + 'nots = "x"', "unknown lines: nots"), (CONFIG.replace('"hook-cli"', '"hook-tool"'), "hook-tool"), ("app = ", "can't be read"), ('app = "hook"', "needs crate")):
            self.write("deploy/packages.toml", text)
            code, said, _ = self.run_it("plan")
            self.assertEqual(code, 1, said)
            self.assertIn(words, said)

    # ---- on staging: the files

    def test_record_keeps_exactly_the_packages(self):
        self.write("deploy/packages.toml", CONFIG + GITHUB)
        commit = self.staged()
        data = json.loads((self.files / "packages.json").read_text())
        self.assertEqual((data["app"], data["version"], data["commit"], [t for one in data["packages"] for t in one["targets"]]), ("hook", "1.1.0", commit, TARGETS))
        self.assertEqual(len(data["github"]), 3 * 3 + 2)  # package, SHA-256 and proof of each system; the installer and SHA256SUMS
        sums = dict(reversed(line.split("  ")) for line in (self.files / "SHA256SUMS").read_text().splitlines())
        self.assertEqual(sums["install.sh"], hashlib.sha256(b"installer").hexdigest())

    def test_record_refuses(self):
        self.raise_to("1.1.0")
        for change, words in (
            (lambda: self.build(targets=TARGETS[:2]), "one package for each"),
            (lambda: self.build(verified=False), "was started on macos-aarch64"),
            (lambda: self.build(version="1.2.0"), "not hook 1.1.0"),
            (lambda: self.build(app="other"), "not hook 1.1.0"),
            (lambda: (self.build(), next(self.built.rglob("*linux*.sha256")).write_text("0" * 64 + "  x\n")), "another SHA-256"),
            (lambda: (self.build(), (self.built / "again").mkdir(), (self.built / "again/hook-1.1.0-linux-x86_64.tar.gz").write_bytes(b"")), "two builds"),
        ):
            subprocess.run(["rm", "-rf", self.built], check=True)
            change()
            code, said, _ = self.run_it("record", "--files", str(self.built), "--out", str(self.files))
            self.assertEqual(code, 1, said)
            self.assertIn(words, said)
            self.assertFalse(self.files.exists())

    def test_one_package_for_every_system(self):
        """Ting has one archive with all programs in it, and its build starts them before they are packed."""
        self.write("deploy/packages.toml", CONFIG + "checked_in_build = true\n")
        self.raise_to("1.1.0")
        self.built.mkdir()
        (self.built / "hook.tar.gz").write_bytes(package("1.1.0", TARGETS[0], more=TARGETS[1:]))
        (self.built / "plain.tar.gz").write_bytes(gzip.compress(b"\0" * 10240))
        code, said, _ = self.run_it("record", "--files", str(self.built), "--out", str(self.files))
        self.assertEqual(code, 0, said)
        self.assertEqual(sorted(path.name for path in self.files.iterdir()), ["hook.tar.gz", "packages.json"])
        self.assertEqual(self.run_it("store", "--files", str(self.files))[0], 0)
        self.assertEqual(sorted(one["target"] for one in self.stored()["packages"]), TARGETS)

    # ---- on main: what is there to publish?

    def look(self, switch="on"):
        return self.run_it("look", "--files", str(self.files), SWITCH=switch)

    def test_look(self):
        self.assertEqual(self.look()[2], {"publish": "false", "fresh": "false", "crates": ""})
        self.staged()
        self.trial = "1.1.0"  # the same publishing once more
        self.assertEqual(self.look()[2], {"publish": "true", "fresh": "true", "crates": ""})

    def test_switched_off_it_only_says_so(self):
        self.staged()
        code, said, out = self.look("off")
        self.assertEqual((code, out["publish"]), (0, "false"), said)
        self.assertIn("::notice::Not published: hook 1.1.0 for 3 systems", said)
        subprocess.run(["rm", "-rf", self.files], check=True)
        code, said, out = self.look("off")
        self.assertEqual((code, out["publish"]), (0, "false"), said)
        self.assertNotIn("::error::", said)

    def test_only_the_files_of_staging_count(self):
        commit = self.staged()
        kept = self.folder / "kept"
        self.files.rename(kept)
        self.gh(f'[ "$1 $2 $3" = "run download 7" ] && cp -R "{kept}" "$9"')
        run = {"head_sha": commit, "head_repository": {"full_name": "o/r"}}
        self.runs = [{"id": 5, **run}, {"id": 7, **run}, {"id": 9, **run, "head_repository": {"full_name": "stranger/r"}}]
        self.artifacts = {5: [{"name": "packages", "expired": False}], 7: [{"name": "packages", "expired": False}], 9: [{"name": "packages", "expired": False}]}
        code, said, out = self.look()
        self.assertEqual((code, out["publish"]), (0, "true"), said)
        for gone in ({7: [{"name": "packages", "expired": True}]}, {}):
            self.artifacts = gone
            subprocess.run(["rm", "-rf", self.files], check=True)
            code, said, out = self.look()
            self.assertEqual((code, out["publish"]), (1, "false"), said)
            self.assertIn("kept no packages", said)

    def test_changed_files_are_refused(self):
        self.staged()
        one = next(self.files.glob("*linux*"))
        good = one.read_bytes()
        for change, words in ((lambda: one.write_bytes(b"other"), "is not the file"), (lambda: (self.files / "more").write_text(""), "didn't write down"), (self.commit, "not of hook")):
            change()
            for command in ("look", "store"):
                code, said, _ = self.run_it(command, "--files", str(self.files), SWITCH="on")
                self.assertEqual(code, 1, said)
                self.assertIn(words, said)
            one.write_bytes(good)
            (self.files / "more").unlink(missing_ok=True)
        self.assertEqual(self.stored()["packages"], [])

    # ---- on main: publishing

    def test_everything_is_published(self):
        commit = self.staged()
        code, said, _ = self.run_it("store", "--files", str(self.files))
        self.assertEqual(code, 0, said)
        world = self.stored()
        self.assertEqual([(r["channel"], r["version"], r["notes"]) for r in world["releases"]], [("development", "1.1.0", "- It is faster."), ("production", "1.1.0", "- It is faster.")])
        self.assertIn("--notes=- It is faster.", next(call for call in self.calls("silicon-apps") if "release" in call))  # a word that begins with a dash is an option
        self.assertEqual(self.made, [{"ref": "refs/tags/packages-1.1.0", "sha": commit}])
        uploads = {call[call.index("--target") + 1]: call for call in self.calls("silicon-apps") if "upload" in call}
        self.assertEqual([("--confirm-platform-checks" in uploads[t]) for t in TARGETS], [False, True, True])
        order = [next(w for w in call if w in ("login", "packages", "releases", "upload", "release", "install", "promote")) for call in self.calls("silicon-apps")]
        self.assertLess(order.index("install"), order.index("promote"))
        self.assertNotIn("once", said)  # the sign-in is not printed

        before = len(self.calls("silicon-apps"))
        self.assertEqual(self.run_it("store", "--files", str(self.files))[0], 0)  # once more: only questions
        self.assertFalse([call for call in self.calls("silicon-apps")[before:] if {"upload", "release", "promote", "install"} & set(call)])

    def test_it_goes_on_where_it_stopped(self):
        self.staged()
        self.store(refuses="windows-x86_64")
        code, said, _ = self.run_it("store", "--files", str(self.files))
        self.assertEqual(code, 1, said)
        self.assertIn("does not start", said)
        self.assertEqual((len(self.stored()["packages"]), self.stored()["releases"], self.made), (2, [], []))
        self.store(packages=self.stored()["packages"])
        before = len([c for c in self.calls("silicon-apps") if "upload" in c])
        self.assertEqual(self.run_it("store", "--files", str(self.files))[0], 0)
        self.assertEqual(len([c for c in self.calls("silicon-apps") if "upload" in c]) - before, 1)

    def test_a_package_that_says_another_version_stays_a_test(self):
        self.staged()
        self.store(says="1.0.0")
        code, said, _ = self.run_it("store", "--files", str(self.files))
        self.assertEqual(code, 1, said)
        self.assertEqual([r["channel"] for r in self.stored()["releases"]], ["development"])

    def test_the_version_exists_with_other_packages(self):
        self.staged()
        self.store(releases=[{"id": "x", "channel": "development", "version": "1.1.0", "package_ids": ["other"]}])
        code, said, _ = self.run_it("store", "--files", str(self.files))
        self.assertEqual(code, 1, said)
        self.assertIn("Raise the version", said)

    def test_crates_are_published_once(self):
        self.write("crates/client/Cargo.toml", '[package]\nname = "hook-client"\nversion = "0.3.0"\n')
        self.commit()
        for _ in range(2):
            self.assertEqual(self.run_it("crates")[0], 0)
        self.assertEqual(self.calls("cargo"), [["publish", "--locked", "--package", "hook-client"]])

    def test_the_release_on_github(self):
        self.write("deploy/packages.toml", CONFIG + GITHUB)
        self.staged()
        self.gh('[ "$2" = view ] && { echo "release not found" >&2; exit 1; }; exit 0')
        self.assertEqual(self.run_it("github", "--files", str(self.files))[0], 0)
        made = self.calls("gh")[-1]
        self.assertEqual((made[:3], len([w for w in made if w.startswith(str(self.files))])), (["release", "create", "v1.1.0"], 11))
        ours = {one["file"]: one["sha256"] for one in json.loads((self.files / "packages.json").read_text())["github"]}
        for there, code, words in ((ours, 0, "complete"), ({**ours, "install.sh": "0" * 64}, 1, "other files"), ({k: v for k, v in ours.items() if k != "install.sh"}, 0, "complete")):
            said = json.dumps({"isDraft": len(there) < len(ours), "assets": [{"name": k, "digest": f"sha256:{v}"} for k, v in there.items()]})
            self.gh(f"""[ "$2" = view ] && echo '{said}'; exit 0""")
            found, text, _ = self.run_it("github", "--files", str(self.files))
            self.assertEqual(found, code, text)
            self.assertIn(words, text)
        self.assertEqual([call[:3] for call in self.calls("gh")[-2:]], [["release", "upload", "v1.1.0"], ["release", "edit", "v1.1.0"]])

    def test_a_dry_run_changes_nothing(self):
        self.write("deploy/packages.toml", CONFIG + GITHUB)
        self.write("crates/client/Cargo.toml", '[package]\nname = "hook-client"\nversion = "0.3.0"\n')
        self.staged()
        self.gh('echo "release not found" >&2; exit 1')
        for command in (["crates"], ["github", "--files", str(self.files)], ["store", "--files", str(self.files)]):
            code, said, _ = self.run_it(*command, "--dry-run")
            self.assertEqual(code, 0, said)
        self.assertEqual((self.stored()["packages"], self.made, self.calls("cargo")), ([], [], []))
        self.assertFalse([call for call in self.calls("gh") if "view" not in call])


class Workflows(unittest.TestCase):
    """The two shared workflows, and what a project writes to call them."""

    def setUp(self):
        text = (ROOT / "DEPLOYS.md").read_text(encoding="utf-8")
        part = text[text.index("## Packages"):]
        self.staging, self.main = (yaml.safe_load(one) for one in re.findall(r"```yaml\n(.*?)```", part, re.S)[:2])

    def test_the_example_can_be_started(self):
        for example in (self.staging, self.main):
            with tempfile.TemporaryDirectory() as folder:
                file = Path(folder, "packages.yml")
                file.write_text(yaml.safe_dump({"permissions": {}, **example} if "jobs" in example else {"jobs": example}))
                self.assertEqual(list(check_callers.problems_of(file)), [])

    def test_publishing_waits_for_the_backend_and_takes_nothing_with_it(self):
        self.assertEqual(self.main["packages"]["needs"], "deploy")
        self.assertIn("refs/heads/main", self.main["packages"]["if"])
        jobs = yaml.safe_load((ROOT / ".github/workflows/publish-packages.yml").read_text(encoding="utf-8"))["jobs"]
        self.assertEqual((jobs["publish"]["needs"], jobs["publish"]["environment"]), ("look", "release"))
        self.assertNotIn("environment", jobs["look"])  # GitHub makes an environment that doesn't exist, without any rule
        self.assertNotIn("write", json.dumps(jobs["look"]["permissions"]))

    def test_neither_can_reach_aws(self):
        """AWS trusts the names of branches (repo:...:ref:refs/heads/main). A job with a GitHub environment has another name, so its proof is only
        good for crates.io and Silicon Accounts."""
        for name in ("packages", "publish-packages"):
            text = (ROOT / f".github/workflows/{name}.yml").read_text(encoding="utf-8")
            self.assertNotRegex(text, r"configure-aws|AWS_|\baws \w")
            workflow = yaml.safe_load(text)
            self.assertEqual((set(workflow[True]), workflow["permissions"]), ({"workflow_call"}, {}))
            proving = [job.get("environment") for job in workflow["jobs"].values() if "id-token" in job["permissions"]]
            self.assertEqual(proving, ["release"] if name == "publish-packages" else [])
            if name == "packages":  # the caller on staging has only the right to read
                self.assertNotIn("write", json.dumps([job["permissions"] for job in workflow["jobs"].values()]))

    def test_every_command_exists(self):
        for name in ("packages", "publish-packages"):
            for job in yaml.safe_load((ROOT / f".github/workflows/{name}.yml").read_text(encoding="utf-8"))["jobs"].values():
                for step in job["steps"]:
                    for command in re.findall(r'packages\.py" (\w+)', step.get("run", "")):
                        with self.assertRaises(SystemExit) as end:
                            quiet(packages.main, [command, "--help"])
                        self.assertEqual(end.exception.code, 0)


if __name__ == "__main__":
    sys.exit(unittest.main())
