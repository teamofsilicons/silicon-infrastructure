"""move/fetch.py against a small storage that breaks on purpose: python3 -m unittest discover -s tests/move"""
import hashlib
import http.server
import io
import os
import re
import subprocess
import sys
import tarfile
import tempfile
import threading
import unittest
from pathlib import Path

PROGRAM = (Path(__file__).parents[2] / "move/fetch.py").read_text()


def tar(files):
    out = io.BytesIO()
    with tarfile.open(fileobj=out, mode="w") as t:
        for name, data in files.items():
            one = tarfile.TarInfo(name)
            one.size = len(data)
            t.addfile(one, io.BytesIO(data))
    return out.getvalue()


class Storage(http.server.BaseHTTPRequestHandler):
    """Like S3: it goes on in the middle when asked. `cuts`: after so many bytes it hangs up, once for each number."""
    data, cuts, answers, asked = b"", [], [], []

    def log_message(self, *_):
        pass

    def do_GET(self):  # noqa: N802
        begin = int(re.match(r"bytes=(\d+)-", self.headers["Range"])[1])
        Storage.asked.append(begin)
        if self.answers:
            self.send_response(self.answers.pop(0))
            self.send_header("Content-Length", "0")
            return self.end_headers()
        rest = self.data[begin:]
        self.send_response(206)
        self.send_header("Content-Range", f"bytes {begin}-{len(self.data) - 1}/{len(self.data)}")
        self.send_header("Content-Length", str(len(rest)))
        self.end_headers()
        self.wfile.write(rest[:self.cuts.pop(0)] if self.cuts else rest)


class Fetch(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Storage)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.link = f"http://127.0.0.1:{cls.server.server_port}/file.tar?signature=very-secret"

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def setUp(self):
        self.files = {"a.txt": b"one", "more/b.bin": os.urandom(3_000_000)}
        Storage.data, Storage.cuts, Storage.answers, Storage.asked = tar(self.files), [], [], []
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory()))

    def fetch(self, link=None, wanted=None):
        done = subprocess.run([sys.executable, "-c", PROGRAM, self.folder], input=f"{link or self.link}\n{wanted or hashlib.sha256(Storage.data).hexdigest()}\n",
                              capture_output=True, text=True, check=False, timeout=60, env={**os.environ, "PATIENCE": "0"})
        self.assertNotIn("secret", done.stdout + done.stderr)
        self.assertNotIn("secret", " ".join(map(str, done.args)))
        return done

    def there(self):
        return {str(p.relative_to(self.folder)): p.read_bytes() for p in self.folder.rglob("*") if p.is_file() and ".part" not in p.parts}

    def fails(self, text, **more):
        done = self.fetch(**more)
        self.assertEqual(done.returncode, 1, done.stderr)
        self.assertIn(text, done.stderr)
        self.assertEqual(self.there(), {})

    def test_whole(self):
        done = self.fetch()
        self.assertEqual(done.stdout.split(), [hashlib.sha256(Storage.data).hexdigest(), "2", str(len(Storage.data))], done.stderr)
        self.assertEqual(self.there(), self.files)
        self.assertEqual(os.listdir(self.folder / "more"), ["b.bin"])

    def test_goes_on_where_it_broke(self):
        Storage.cuts = [1_000_000, 700_000, 1]
        self.assertEqual(self.fetch().returncode, 0)
        self.assertEqual(self.there(), self.files)
        self.assertEqual(Storage.asked, [0, 1_000_000, 1_700_000, 1_700_001])

    def test_a_busy_storage_is_asked_again(self):
        Storage.answers = [503, 500]
        self.assertEqual(self.fetch().returncode, 0)

    def test_gives_up(self):
        Storage.answers = [503] * 50
        self.fails("ten tries")

    def test_a_link_that_has_run_out(self):
        Storage.answers = [403]
        self.fails("Has the link run out?")
        self.assertEqual(len(Storage.asked), 1)

    def test_other_bytes(self):
        self.fails("the SHA-256 is another one", wanted="0" * 64)
        self.assertEqual(self.fetch().returncode, 0)             # and the next try starts clean
        self.assertEqual(self.there(), self.files)

    def test_half_a_tar(self):
        Storage.data = Storage.data[:1_000_000]
        self.fails("not a whole tar")

    def test_files_of_a_mac(self):
        Storage.data = tar({"a.txt": b"one", "._a.txt": b"x"})
        self.fails("a Mac put extra files")

    def test_never_over_other_files(self):
        (self.folder / "old").write_text("x")
        done = self.fetch()
        self.assertIn("there are files already", done.stderr)
        self.assertEqual(self.there(), {"old": b"x"})

    def test_wrong_input(self):
        for link in ("not-a-link-but-secret", "http://bad host secret/", "http://127.0.0.1:1/secret"):
            with self.subTest(link):
                self.assertNotEqual(self.fetch(link=link).returncode, 0)


if __name__ == "__main__":
    unittest.main()
