"""The shell part of website.yml, in a made-up repository: when the website moves, and when it waits for its server."""
import os, pathlib, subprocess, tempfile, unittest

import yaml

ROOT = pathlib.Path(__file__).resolve().parents[2]
JOB = yaml.safe_load((ROOT / ".github/workflows/website.yml").read_text())
SCRIPT = JOB["jobs"]["move"]["steps"][-1]["run"]
SERVER = JOB[True]["workflow_call"]["inputs"]["server"]["default"]
# Answers a question about the release with the next word of the file `states` (the last one again and again), and notes a move.
GH = """#!/bin/bash
if [ "$2" = --method ]; then echo "$*" >> "$HERE/moves"; exit; fi
state=$(head -1 "$HERE/states"); [ "$(wc -l < "$HERE/states")" -gt 1 ] && sed -i.old 1d "$HERE/states"
[ "$state" = broken ] && exit 1; echo "$state"
"""


class Website(unittest.TestCase):
    def merge(self, changed, states=("none",), deploys="on"):
        """main gets a commit that changes these files. Returns the exit code, what was said and whether the website moved."""
        with tempfile.TemporaryDirectory() as folder:
            here = pathlib.Path(folder); repo = here / "repo"; (here / "bin").mkdir()
            (here / "bin/gh").write_text(GH); (here / "bin/gh").chmod(0o755)
            (here / "bin/sleep").write_text("#!/bin/bash\n"); (here / "bin/sleep").chmod(0o755)
            (here / "states").write_text("\n".join(states) + "\n")
            git = lambda *a: subprocess.run(["git", "-C", repo, "-c", "user.name=t", "-c", "user.email=t@example.test", *a], check=True, capture_output=True, text=True).stdout.strip()
            subprocess.run(["git", "init", "-q", "-b", "main", repo], check=True)
            for name in ("web/page", "crates/server", "README.md"):
                (repo / name).parent.mkdir(exist_ok=True); (repo / name).write_text("before")
            git("add", "."); git("commit", "-qm", "before"); git("update-ref", "refs/remotes/origin/website", "HEAD")
            for name in changed:
                (repo / name).write_text("after")
            git("commit", "-qam", "after")
            env = {**os.environ, "PATH": f"{here / 'bin'}:{os.environ['PATH']}", "HERE": folder, "GITHUB_SHA": git("rev-parse", "HEAD"), "GITHUB_REPOSITORY": "o/r",
                   "GITHUB_STEP_SUMMARY": str(here / "summary"), "BRANCH": "website", "BUILT_FROM": "web", "SERVER_FROM": SERVER, "DEPLOYS": deploys, "PAUSE": "0"}
            ran = subprocess.run(["bash", "-c", SCRIPT], cwd=repo, env=env, capture_output=True, text=True)
            return ran.returncode, ran.stdout + ran.stderr, (here / "moves").exists()

    def test_only_the_website_changed(self):
        code, said, moved = self.merge(["web/page"])
        self.assertEqual((code, moved), (0, True), said); self.assertNotIn("waits", said)

    def test_only_something_else_changed(self):
        code, said, moved = self.merge(["crates/server", "README.md"])
        self.assertEqual((code, moved), (0, False), said)

    def test_both_changed_and_the_server_goes_live(self):
        code, said, moved = self.merge(["web/page", "crates/server"], ["none", "broken", "pending", "pending", "success"])
        self.assertEqual((code, moved), (0, True), said); self.assertIn("waits", said)

    def test_both_changed_and_the_server_fails(self):
        for states in (["pending", "failure"], ["pending"]):  # the second: it never ends
            code, said, moved = self.merge(["web/page", "crates/server"], states)
            self.assertEqual((code, moved), (1, False), said); self.assertIn("Nothing was moved", said)

    def test_releases_are_switched_off(self):
        code, said, moved = self.merge(["web/page", "crates/server"], deploys="images")
        self.assertEqual((code, moved), (0, True), said)


if __name__ == "__main__":
    unittest.main()
