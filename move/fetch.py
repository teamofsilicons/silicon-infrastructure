"""Fetches one tar over a short-lived link and unpacks it. It runs inside a pod; send-files.sh and pod.sh start it:

    python3 -c "$(cat move/fetch.py)" FOLDER        input: two lines, the link and the SHA-256 of the tar

The link comes only over the input and is never printed. A broken connection goes on at the same byte. The files appear in FOLDER only when every
byte has arrived; until then they are in FOLDER/.part. At the end it prints the SHA-256, the number of files and the number of bytes."""
import hashlib
import http.client
import os
import shutil
import sys
import tarfile
import time
import urllib.error
import urllib.request

MANY = 1 << 20


def stop(why):
    sys.exit(f"STOPPED: {why}")


class Download:
    """Can be read like a file."""

    def __init__(self, link):
        self.link, self.sum, self.at, self.size, self.source, self.tries = link, hashlib.sha256(), 0, None, None, 0

    def open(self):
        self.source = urllib.request.urlopen(urllib.request.Request(self.link, headers={"Range": f"bytes={self.at}-"}), timeout=60)
        if self.source.status == 206:
            self.size = int(self.source.headers["Content-Range"].rpartition("/")[2])
        elif self.at == 0:
            self.size = int(self.source.headers["Content-Length"])
        else:
            stop("the connection broke, and the storage can't go on in the middle. Start again")

    def read(self, most=MANY):
        while self.size is None or self.at < self.size:
            try:
                if self.source is None:
                    self.open()
                data = self.source.read(most)
                if not data:
                    raise ConnectionError("it ended too early")
            except urllib.error.HTTPError as error:
                if error.code < 500:                             # 403: the link has run out, or was never right
                    stop(f"the storage answered {error.code} after {self.at} bytes. Has the link run out?")
                self.again(f"answer {error.code}")
            except (OSError, http.client.HTTPException) as error:
                self.again(type(error).__name__)                 # only the kind: some messages contain the link
            else:
                if (self.at + len(data)) >> 30 > self.at >> 30:
                    print(f"{(self.at + len(data)) >> 30} GB so far", file=sys.stderr, flush=True)
                self.sum.update(data)
                self.at, self.tries = self.at + len(data), 0
                return data
        return b""

    def again(self, why):
        self.source, self.tries = None, self.tries + 1
        if self.tries > 10:
            stop(f"no more bytes after {self.at}, and ten tries didn't help ({why})")
        print(f"the connection broke after {self.at} bytes ({why}), try {self.tries}", file=sys.stderr, flush=True)
        time.sleep(min(2 ** self.tries, 30) * float(os.environ.get("PATIENCE", "1")))


def main(folder, link, wanted):
    if not link.startswith(("https://", "http://")) or len(wanted) != 64:
        stop("the input must be two lines: the link and the SHA-256")
    part = os.path.join(folder, ".part")
    if set(os.listdir(folder)) - {".part"}:
        stop("there are files already")
    shutil.rmtree(part, ignore_errors=True)                      # only what an earlier try of this program left
    os.mkdir(part)
    source, files = Download(link), 0
    try:
        with tarfile.open(fileobj=source, mode="r|", bufsize=MANY) as tar:
            for one in tar:
                if os.path.basename(one.name).startswith("._"):
                    stop("a Mac put extra files into this tar. Make it with: COPYFILE_DISABLE=1 tar ...")
                tar.extract(one, part, filter="data")
                files += one.isfile()
        while source.read():
            pass
    except (tarfile.TarError, EOFError) as error:
        stop(f"this is not a whole tar ({error})")
    if source.sum.hexdigest() != wanted:
        stop(f"the SHA-256 is another one. {source.at} bytes arrived")
    for name in os.listdir(part):
        os.rename(os.path.join(part, name), os.path.join(folder, name))
    os.rmdir(part)
    print(source.sum.hexdigest(), files, source.at)


if __name__ == "__main__":
    main(sys.argv[1], sys.stdin.readline().strip(), sys.stdin.readline().strip().lower())
