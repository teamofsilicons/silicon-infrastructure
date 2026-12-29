"""Tests of release.py, images.py and the chart's watch.py. They need Python 3, PyYAML and openssl, no network and no accounts."""
import contextlib
import io
import json
import os
import ssl
import subprocess
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "deploys"), str(ROOT / "chart/backend/files")]
import images  # noqa: E402
import release  # noqa: E402
import watch  # noqa: E402

C1, C2 = "a" * 40, "b" * 40
D1, D2 = "sha256:" + "1" * 64, "sha256:" + "2" * 64
T1, T2 = "2026-01-02T03:04:05Z", "2026-01-02T03:14:05Z"


class Server:
    """A small web server that answers with what a test says, and remembers what it was asked."""

    def __init__(self, answers):
        self.asked, outer = [], self

        class Handler(BaseHTTPRequestHandler):
            def handle_any(self):
                size = int(self.headers.get("content-length") or 0)
                outer.asked.append((self.command, self.path, json.loads(self.rfile.read(size) or "null"), self.headers.get("authorization")))
                code, body = answers(self.command, self.path, len(outer.asked))
                data = json.dumps(body).encode()
                self.send_response(code)
                self.send_header("content-length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)
            do_GET = do_POST = do_PATCH = do_DELETE = handle_any

            def log_message(self, *_):
                pass
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_port}"

    def __enter__(self):
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        return self

    def __exit__(self, *_):
        self.server.shutdown()
        self.server.server_close()


def quiet(function, *arguments):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = function(*arguments)
    return code, out.getvalue() + err.getvalue()


def status(state, text, context="silicon/production"):
    return {"state": state, "context": context, "description": text}


class Wait(unittest.TestCase):
    def run_wait(self, answers, limit="1", released_at=T2, until="watched"):
        with Server(answers) as server, mock.patch.object(release, "API", server.url), mock.patch.object(release, "POLL", 0.05), \
                mock.patch.dict(os.environ, {"GITHUB_REPOSITORY": "o/r"}):
            return quiet(release.main, ["wait", "--commit", C1, "--released-at", released_at, "--limit", limit, "--until", until])

    def test_green_of_this_release(self):
        self.assertEqual(self.run_wait(lambda *_: (200, [status("success", f"[{T2}] ready")]))[0], 0)

    def test_ready_is_enough_for_the_website_but_not_for_the_release(self):
        ready = [status("pending", f"[{T2}] ready, and now being watched")]
        self.assertEqual(self.run_wait(lambda *_: (200, ready), until="ready")[0], 0)
        self.assertEqual(self.run_wait(lambda *_: (200, ready))[0], 3)
        self.assertEqual(self.run_wait(lambda _m, _p, number: (200, ready if number < 4 else [status("success", f"[{T2}] live"), *ready]), limit="5")[0], 0)
        self.assertEqual(self.run_wait(lambda _m, _p, number: (200, ready if number < 4 else [status("failure", f"[{T2}] crashed"), *ready]), limit="5")[0], 1)
        # Another release is ready, or this one failed before it was: no website.
        self.assertEqual(self.run_wait(lambda *_: (200, [status("pending", f"[{T1}] ready, and now being watched")]), until="ready")[0], 3)
        self.assertEqual(self.run_wait(lambda *_: (200, [status("failure", f"[{T2}] migrate did not finish")]), until="ready")[0], 1)

    def test_red_of_this_release(self):
        code, text = self.run_wait(lambda *_: (200, [status("failure", f"[{T2}] the update failed Job hook-migrate")]))
        self.assertEqual(code, 1)
        self.assertIn("hook-migrate", text)

    def test_answers_that_are_not_for_this_release_dont_count(self):
        for other in (status("success", f"[{T1}] ready"), status("success", f"[{T2}] ready", "silicon/staging"),
                      status("success", "ready"), status("success", None), status("failure", f"[{T1}] failed")):
            code, text = self.run_wait(lambda *_, other=other: (200, [other]))
            self.assertEqual(code, 3, other)
            self.assertIn("in time", text)

    def test_comes_after_a_while_and_github_has_a_short_problem(self):
        def answers(_method, _path, number):
            return (502, {}) if number == 2 else (200, [status("success", f"[{T2}] ready")] if number > 4 else [])
        self.assertEqual(self.run_wait(answers, limit="5")[0], 0)

    def test_too_many_requests_is_never_a_failed_release(self):
        """GitHub's own limit must not bring an old version back. It answers 403 or 429 then."""
        for refusal in (403, 429, 500):
            code, text = self.run_wait(lambda _method, _path, number, r=refusal: (200, [status("success", f"[{T2}] ready")]) if number > 6 else (r, {}), limit="9")
            self.assertEqual(code, 0, refusal)
            self.assertIn("asking again later", text)
            code, _ = self.run_wait(lambda _method, _path, number, r=refusal: (200, [status("failure", f"[{T2}] crashed")]) if number > 6 else (r, {}), limit="9")
            self.assertEqual(code, 1, "a real red still counts afterwards")

    def test_wrong_form(self):
        self.assertEqual(self.run_wait(lambda *_: (200, []), released_at="now")[0], 1)


class Record(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.folder.cleanup)
        key = subprocess.run(["openssl", "genrsa", "2048"], capture_output=True, text=True, check=True).stdout
        cls.public = subprocess.run(["openssl", "rsa", "-pubout"], input=key, capture_output=True, text=True, check=True).stdout
        cls.secret = json.dumps({"app_id": 7, "installation_id": 42, "private_key": key})

    def run_record(self, conclusion="success", files=(f"recorded-{C1}-20260102T030405Z",), action="release", given=None, aws=0):
        folder = Path(self.folder.name)
        (folder / "secret.json").write_text(self.secret)
        (folder / "aws").write_text(f"#!/bin/sh\ncat '{folder}/secret.json'\nexit {aws}\n")
        (folder / "aws").chmod(0o755)
        output = folder / "output"
        output.write_text("")

        def answers(method, path, number):
            if path.endswith("/access_tokens"):
                return 201, {"token": "short-lived"}
            if path.endswith("/dispatches"):
                return 200, {"workflow_run_id": 99, "run_url": "", "html_url": ""}
            if path.endswith("/runs/99") and number in (3, 4):
                return (403 if number == 3 else 404), {}         # too many requests, or GitHub doesn't know its new run yet: we ask again
            if path.endswith("/runs/99"):
                return 200, {"status": "completed" if number > 5 else "queued", "conclusion": conclusion}
            if path.endswith("/artifacts"):
                return 200, {"artifacts": [{"name": n} for n in files]}
            return 200, {}
        with Server(answers) as server, mock.patch.object(release, "API", server.url), mock.patch.object(release, "POLL", 0.02), \
                mock.patch.dict(os.environ, {"PATH": f"{folder}:{os.environ['PATH']}", "GITHUB_OUTPUT": str(output), "GITHUB_ACTIONS": "true"}):
            code, text = quiet(release.main, ["record", "--action", action, "--app", "hook", "--failed" if action == "back" else "--commit", C1,
                                              "--images", given or json.dumps({"server": D1, "renderer": D2})])
        return code, text, server.asked, output.read_text()

    def test_release(self):
        code, text, asked, output = self.run_record()
        self.assertEqual(code, 0, text)
        self.assertEqual(output, f"commit={C1}\nreleased_at={T1}\n")
        self.assertEqual(asked[0][2], {"repositories": ["silicon-infrastructure"], "permissions": {"actions": "write"}})
        dispatch = asked[1]
        self.assertEqual(dispatch[1], "/repos/teamofsilicons/silicon-infrastructure/actions/workflows/record-release.yml/dispatches")
        self.assertEqual(dispatch[2], {"ref": "main", "inputs": {"action": "release", "app": "hook", "commit": C1,
                                                                 "digest": D1, "worker_digests": json.dumps({"renderer": D2})}})
        self.assertEqual(asked[-1][:2], ("DELETE", "/installation/token"))
        # Only GitHub's own line that hides the token in the log names it.
        self.assertTrue(text.startswith("::add-mask::short-lived\n"), text)
        for secret in ("PRIVATE KEY", "short-lived"):
            self.assertNotIn(secret, text.partition("\n")[2])

    def test_the_signature_is_right(self):
        *_, asked, _ = self.run_record()
        head, body, signature = asked[0][3].removeprefix("Bearer ").split(".")
        folder = Path(self.folder.name)
        (folder / "public.pem").write_text(self.public)
        import base64
        (folder / "signature").write_bytes(base64.urlsafe_b64decode(signature + "=="))
        done = subprocess.run(["openssl", "dgst", "-sha256", "-verify", folder / "public.pem", "-signature", folder / "signature"],
                              input=f"{head}.{body}".encode(), capture_output=True, check=False)
        self.assertIn(b"Verified OK", done.stdout)
        self.assertEqual(json.loads(base64.urlsafe_b64decode(body + "=="))["iss"], "7")

    def test_back_sends_no_images(self):
        code, _, asked, _ = self.run_record(action="back")
        self.assertEqual(code, 0)
        self.assertEqual(asked[1][2]["inputs"], {"action": "back", "app": "hook", "failed_commit": C1})

    def test_failures(self):
        for more, words in (({"conclusion": "failure"}, "refused"), ({"files": ["something"]}, "no answer"),
                            ({"given": '{"renderer":"x"}'}, "--images"), ({"aws": 1}, "can't be read")):
            code, text, _, output = self.run_record(**more)
            self.assertEqual((code, output), (1, ""), more)
            self.assertIn(words, text)


class Images(unittest.TestCase):
    def project(self, text, files=("Dockerfile", "renderer/Dockerfile")):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        for file in files:
            path = Path(folder.name, file)
            path.parent.mkdir(exist_ok=True, parents=True)
            path.write_text("FROM scratch\n")
        Path(folder.name, "pod.yaml").write_text(text)
        return images.read(Path(folder.name, "pod.yaml"), folder.name)

    def test_one_and_two_images(self):
        app, one = self.project("name: hook\nworkers: [{name: worker}]")
        self.assertEqual((app, one), ("hook", {"server": "Dockerfile"}))
        app, two = self.project("name: present\nworkers: [{name: renderer, dockerfile: renderer/Dockerfile}]")
        self.assertEqual(two, {"server": "Dockerfile", "renderer": "renderer/Dockerfile"})
        self.assertEqual([images.repository(app, n) for n in two], ["silicon/present", "silicon/present-renderer"])
        targets = images.plan(app, two, "a" * 40)["target"]
        self.assertEqual({t["args"]["GIT_COMMIT_SHA"] for t in targets.values()}, {"a" * 40})
        self.assertEqual({t["context"] for t in targets.values()}, {"."})
        self.assertEqual({p for t in targets.values() for p in t["platforms"]}, {"linux/arm64"})

    def test_refused(self):
        for text in ("name: 'a; rm -rf /'", "", "name: " + "a" * 31, "name: hook\nworkers: [{name: x, dockerfile: ../../etc/passwd}]",
                     "name: hook\nworkers: [{name: server, dockerfile: renderer/Dockerfile}]", "name: hook\nworkers: [{name: x, dockerfile: missing/Dockerfile}]"):
            with self.assertRaises(images.Stop, msg=text):
                self.project(text)

    def test_push_again_keeps_what_is_there(self):
        """The first try pushed the server's image and died. The second one pushes only the missing image."""
        there, pushed = {"silicon/present": D1}, []

        def run(command, **_):
            if command[:2] == ["docker", "push"]:
                pushed.append(command[-1])
                there["silicon/present-renderer"] = D2
            if command[:3] == ["aws", "ecr", "describe-images"]:
                digest = there.get(command[4])
                self.assertEqual(command[6], f"imageTag={C1}")
                return subprocess.CompletedProcess(command, 0 if digest else 254, json.dumps({"imageDetails": [{"imageDigest": digest}]}),
                                                   "" if digest else "ImageNotFoundException")
            return subprocess.CompletedProcess(command, 0, "password", "")
        with mock.patch.object(images, "run", run):
            code, _ = quiet(lambda: self.assertEqual(images.push("present", ["server", "renderer"], C1, "registry"), {"server": D1, "renderer": D2}))
        self.assertIsNone(code)
        self.assertEqual(pushed, [f"registry/silicon/present-renderer:{C1}"])

    def test_promote_copies_each_tested_image_to_the_production_commit(self):
        tags = {("silicon/present", C1): D1, ("silicon/present-renderer", C1): D2}
        calls = []

        def run(command, **_):
            calls.append(command)
            if command[:3] == ["aws", "ecr", "describe-images"]:
                repo, tag = command[4], command[6].split("=", 1)[1]
                digest = tags.get((repo, tag))
                return subprocess.CompletedProcess(command, 0 if digest else 254,
                                                   json.dumps({"imageDetails": [{"imageDigest": digest}]}) if digest else "",
                                                   "" if digest else "ImageNotFoundException")
            if command[:3] == ["aws", "ecr", "batch-get-image"]:
                return subprocess.CompletedProcess(command, 0, '{"manifest":"image"}', "")
            if command[:3] == ["aws", "ecr", "put-image"]:
                repo, tag = command[4], command[6]
                tags[(repo, tag)] = D1 if repo == "silicon/present" else D2
                return subprocess.CompletedProcess(command, 0, "", "")
            raise AssertionError(command)

        with mock.patch.object(images, "run", run):
            self.assertEqual(images.promote("present", ["server", "renderer"], C1, C2), {"server": D1, "renderer": D2})
        self.assertEqual([c[2] for c in calls if c[:3] == ["aws", "ecr", "put-image"]], ["put-image", "put-image"])


class Gate(unittest.TestCase):
    """test.sh is the only thing between a mistake and production, so it must end red whenever the tests didn't all run and pass."""

    def gate(self, *workers, **files):
        with tempfile.TemporaryDirectory() as folder:
            Path(folder, "deploy/pods").mkdir(parents=True)
            for name, text in files.items():
                Path(folder, f"deploy/pods/{name.replace('_', '-')}.sh").write_text(text)
            done = subprocess.run(["bash", str(ROOT / "deploys/test.sh"), "app:test", *workers], cwd=folder, capture_output=True, text=True, timeout=30, check=False,
                                  env={"PATH": os.environ["PATH"], "ACTIONS_ID_TOKEN_REQUEST_TOKEN": "secret", "ACTIONS_ID_TOKEN_REQUEST_URL": "secret"})
            return done.returncode, done.stdout + done.stderr

    def test_no_file_is_red(self):
        code, text = self.gate()
        self.assertNotEqual(code, 0)
        self.assertIn("deploy/pods/test.sh is missing", text)

    def test_only_two_copies_is_red(self):
        code, text = self.gate(two_copies="exit 0")
        self.assertNotEqual(code, 0)
        self.assertIn("deploy/pods/test.sh is missing", text)
        self.assertIn("two-copies.sh", text)

    def test_a_failing_test_is_red(self):
        self.assertEqual(self.gate(test="echo one test failed; exit 1")[0], 1)
        self.assertEqual(abs(self.gate(test="kill -9 $$")[0]) % 128, 9)

    def test_a_good_test_is_green_gets_the_image_and_no_sign_in(self):
        code, text = self.gate(test='echo "image $1"; env | grep -c ACTIONS_ID && exit 9; exit 0')
        self.assertEqual(code, 0, text)
        self.assertIn("image app:test", text)

    def test_images_of_workers_have_names(self):
        self.assertIn("got write:converter", self.gate("CONVERTER_IMAGE=write:converter", test='echo "got $CONVERTER_IMAGE"')[1])


class Guide(unittest.TestCase):
    def test_the_project_file_in_the_guide_is_the_example(self):
        example = (ROOT / "deploys/backend.example.yml").read_text(encoding="utf-8")
        shown = (ROOT / "DEPLOYS.md").read_text(encoding="utf-8").split("```yaml\n")[1].split("```")[0]
        self.assertEqual(example[example.index("name: Backend"):], shown)


class Time:
    """A clock that jumps instead of waiting."""

    def __init__(self):
        self.now = 1_000_000.0

    def sleep(self, seconds):
        self.now += seconds


def pod(uid, restarts, created, kind="ReplicaSet"):
    moment = watch.datetime.datetime.fromtimestamp(created, watch.datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    return {"metadata": {"uid": uid, "creationTimestamp": moment, "ownerReferences": [{"kind": kind}]},
            "status": {"containerStatuses": [{"restartCount": restarts}]}}


class Watch(unittest.TestCase):
    def run_watch(self, pods=None, ready=None, numbers=None, door=None):
        """pods, ready and numbers get the seconds since the watch began. Returns the reason and after how many seconds."""
        time, start = Time(), 1_000_000.0
        looks = watch.Pods.__new__(watch.Pods)
        looks.prepare()
        looks.restarts = lambda: looks.count((pods or (lambda _: []))(time.now - start), time.now)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            reason = watch.watch(900, looks, lambda: (ready or (lambda _: True))(time.now - start),
                                 lambda a, b: (numbers or (lambda *_: (0, 0)))(a - start, b - start), lambda: (door or (lambda _: None))(time.now - start),
                                 lambda: time.now, time.sleep, 15)
        return reason, time.now - start, out.getvalue()

    def test_all_well(self):
        reason, after, text = self.run_watch(lambda _: [pod("a", 1, 999_990)], numbers=lambda a, b: (1000, 9))
        self.assertEqual((reason, after), (None, 900))
        self.assertIn("all is well", text)

    def test_two_restarts_of_all_copies_together(self):
        """One restart each of the server and a worker. The first pod is gone when the second one restarts."""
        def pods(t):
            return [pod("server", 1 if t >= 30 else 0, 999_990)] if t < 60 else [pod("worker", 1, 999_990)]
        self.assertEqual(self.run_watch(pods)[:2], ("crash", 60))

    def test_old_restarts_and_timed_jobs_dont_count(self):
        """After going back the pods can be old, with restarts from last week."""
        self.assertIsNone(self.run_watch(lambda _: [pod("old", 7, 500_000), pod("job", 9, 999_990, "Job")])[0])
        self.assertEqual(self.run_watch(lambda t: [pod("old", 7 if t < 100 else 9, 500_000)])[0], "crash")

    def test_not_ready_six_times_in_a_row(self):
        self.assertEqual(self.run_watch(ready=lambda t: t < 100)[:2], ("ready", 105 + 5 * 15))
        self.assertIsNone(self.run_watch(ready=lambda t: t % 90 == 0)[0], "five in a row are not enough")

    def test_the_door(self):
        """Through the load balancer: 6 wrong answers in a row, or one that lets anybody in. No connection is no sign."""
        self.assertEqual(self.run_watch(door=lambda t: ("/me answered 404", False))[:2], ("door", 5 * 15))
        self.assertEqual(self.run_watch(door=lambda t: ("/me answered 200", True))[:2], ("door", 0))
        self.assertIsNone(self.run_watch(door=lambda t: ("/readyz answered 503", False) if t < 60 else None)[0])
        asked = []
        self.run_watch(door=lambda t: asked.append(t))
        self.assertEqual(asked, [0], "right once is enough")

        def closed(_):
            raise OSError("no connection")
        reason, _, text = self.run_watch(door=closed)
        self.assertIsNone(reason)
        self.assertEqual(text.count("the load balancer can't be read"), 1)

    def test_the_door_with_a_real_connection(self):
        class App(BaseHTTPRequestHandler):
            codes = {"/readyz": 200, "/me": 401, "/open": 200}

            def do_GET(self):  # noqa: N802
                self.send_response(self.codes.get(self.path, 404) if self.headers["Host"] == "app.example.com" else 400)
                self.end_headers()

            def log_message(self, *_):
                pass
        with tempfile.TemporaryDirectory() as folder:
            cert, key = f"{folder}/cert.pem", f"{folder}/key.pem"
            subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "2", "-keyout", key, "-out", cert, "-subj", "/CN=app.example.com",
                            "-addext", "subjectAltName=DNS:app.example.com"], check=True, capture_output=True, timeout=60)
            server, inside = ThreadingHTTPServer(("127.0.0.1", 0), App), ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            inside.load_cert_chain(cert, key)
            server.socket = inside.wrap_socket(server.socket, server_side=True)
            threading.Thread(target=server.serve_forever, daemon=True).start()
            self.addCleanup(server.server_close)
            self.addCleanup(server.shutdown)

            class Cluster:
                found = [{"status": {"loadBalancer": {"ingress": [{"hostname": "127.0.0.1"}]}}}]

                def list(self, *_):
                    return self.found

            def door(path, host="app.example.com"):
                return watch.Door(Cluster(), host, path, server.server_port, ssl.create_default_context(cafile=cert)).problem()
            self.assertIsNone(door("/me"))
            self.assertIsNone(door(""), "without signed_in_path only /readyz counts")
            self.assertEqual(door("/gone"), ("/gone answered 404 without a sign-in, not 401", False))
            self.assertEqual(door("/open")[1], True)
            with self.assertRaises(ssl.SSLError):
                door("/me", "another.example.com")
            Cluster.found = [{"status": {"loadBalancer": {}}}]
            with self.assertRaises(LookupError):
                door("/me")

    def test_errors(self):
        def numbers(before, now):
            return lambda a, b: before if a == -3600 else now
        for before, now, reason in (((1000, 0), (100, 50), "errors"), ((0, 0), (100, 10), "errors"),
                                    ((1000, 0), (100, 9), None),              # fewer than 10
                                    ((1000, 0), (1000, 50), None),            # not more than 5 %
                                    ((1000, 100), (100, 30), None),           # not more than 3 times as before
                                    ((1000, 100), (100, 31), "errors")):
            self.assertEqual(self.run_watch(numbers=numbers(before, now))[0], reason, (before, now))

    def test_the_window_never_reaches_into_the_time_before_the_release(self):
        asked = []
        self.run_watch(lambda _: [pod("a", 0, 999_940)], numbers=lambda a, b: asked.append((a, b)) or (0, 0))
        self.assertEqual(asked[0], (-3660, -60))
        self.assertEqual(min(a for a, _ in asked[1:]), -60)
        self.assertLessEqual(max(b - a for a, b in asked[1:]), 300)

    def test_numbers_that_cant_be_read_are_said_once_and_the_rest_still_counts(self):
        def broken(*_):
            raise LookupError("no numbers yet")
        reason, _, text = self.run_watch(ready=lambda t: t < 600, numbers=broken)
        self.assertEqual(reason, "ready")
        self.assertEqual(text.count("can't be read"), 1)

    def test_the_signature_for_aws(self):
        """The expected value was worked out once with botocore, AWS's own library, for the same request."""
        keys = {"AccessKeyId": "AKIDEXAMPLE", "SecretAccessKey": "not-a-real-key", "Token": "t"}
        moment = watch.datetime.datetime(2026, 1, 2, 3, 4, 5, tzinfo=watch.datetime.timezone.utc)
        address, headers = watch.signed("monitoring", "eu-west-1", "X.List", b"{}", keys, moment)
        self.assertEqual(address, "https://monitoring.eu-west-1.amazonaws.com/")
        self.assertEqual(headers["authorization"].rpartition("Signature=")[2], "c7d16503e3a31eeb62acf27b8be2c715c045ccade3934aebe3a812bba21eebe2")

    def test_finds_only_this_apps_target_group(self):
        with mock.patch.dict(os.environ, {"AWS_REGION": "eu-west-1"}):
            source = watch.FromCloudWatch("spacestation")
        for name, right in (("targetgroup/k8s-spacesta-spacesta-0a1b2c3d4e/00ff", True), ("targetgroup/k8s-spacesta-other-0a1b2c3d4e/00ff", False),
                            ("targetgroup/k8s-hook-hook-0a1b2c3d4e/00ff", False)):
            self.assertEqual(bool(source.name.match(name)), right, name)

    def test_adds_up_what_cloudwatch_answers(self):
        with mock.patch.dict(os.environ, {"AWS_REGION": "eu-west-1"}):
            source = watch.FromCloudWatch("hook")
        dims = [{"Name": "TargetGroup", "Value": "targetgroup/k8s-hook-hook-0a1b2c3d4e/00ff"}, {"Name": "LoadBalancer", "Value": "app/x/1"}]
        answers = {"ListMetrics": {"Metrics": [{"Dimensions": dims}, {"Dimensions": dims[:1]}]},
                   "GetMetricData": {"MetricDataResults": [{"Id": "r0", "Values": [10.0, 20.0]}, {"Id": "e0", "Values": [3.0]}]}}
        source.ask = lambda action, _question: answers[action]
        self.assertEqual(source.numbers(0, 300), (30, 3))


if __name__ == "__main__":
    unittest.main()
