"""Stands in for every service outside: email, SMS, payments, AI. It answers politely, sends nothing, and remembers what it got.

GET  /_health
GET  /_seen?host=&since=        what arrived: [{n, at, host, method, path, headers, body}]
POST /_answer {host, path, status, headers, body, times}    say what to answer to the next requests (path is a prefix)
standins/<name>.py may add handlers: HOSTS = {"api.openai.com": handler}, handler(request) -> (status, headers, bytes) or None
"""
import json, re, threading, time, urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from . import base

seen, answers, lock = [], [], threading.Lock()


def js(value, status=200):
    return status, {"Content-Type": "application/json"}, json.dumps(value).encode()


def postmark(r):
    if r["path"].startswith("/email/batch"):
        return js([{"ErrorCode": 0, "Message": "OK", "MessageID": f"made-up-{r['n']}-{i}", "To": m.get("To")} for i, m in enumerate(json.loads(r["body"]))])
    return js({"ErrorCode": 0, "Message": "OK", "MessageID": f"made-up-{r['n']}", "SubmittedAt": "2026-12-26T00:00:00Z", "To": ""})


def twilio(r):
    form = dict(urllib.parse.parse_qsl(r["body"]))
    if "VerificationCheck" in r["path"]:
        ok = form.get("Code") == "424242"
        return js({"sid": "VE" + "0" * 32, "status": "approved" if ok else "pending", "valid": ok})
    return js({"sid": "VE" + "0" * 32, "status": "pending", "to": form.get("To"), "valid": False}, 201)


def photo(r):
    png = bytes.fromhex("89504e470d0a1a0a0000000d49484452000000010000000108060000001f15c4890000000d49444154789c6360f8cfc0f01f0005000180dba3b2b40000000049454e44ae426082")
    return 200, {"Content-Type": "image/png"}, png


HOSTS = {"api.postmarkapp.com": postmark, "verify.twilio.com": twilio, "api.twilio.com": twilio, "iris.teamofsilicons.com": photo}
MORE = {}  # from standins/*.py; several files may know the same host


class H(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *a):
        pass

    def reply(self, status, headers, body):
        self.send_response(status)
        for k, v in headers.items():
            self.send_header(k, v)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def handle_any(self):
        u = urllib.parse.urlsplit(self.path)
        n = int(self.headers.get("Content-Length") or 0)
        data = self.rfile.read(n) if n else b""
        if self.headers.get("Transfer-Encoding") == "chunked":
            while size := int(self.rfile.readline().split(b";")[0], 16):
                data += self.rfile.read(size); self.rfile.readline()
            self.rfile.readline()
        q = dict(urllib.parse.parse_qsl(u.query))
        if u.path == "/_health":
            return self.reply(200, {}, b"ok")
        if u.path == "/_seen":
            with lock:
                return self.reply(*js([s for s in seen if s["n"] > int(q.get("since", 0)) and (not q.get("host") or s["host"] == q["host"])]))
        if u.path == "/_answer":
            with lock:
                answers.insert(0, {"times": 1, "status": 200, "headers": {}, "body": ""} | json.loads(data))
            return self.reply(*js({"ok": True}))
        r = {"at": time.time(), "host": (self.headers.get("X-Forwarded-Host") or self.headers.get("Host") or "").split(":")[0], "method": self.command, "path": self.path,
             "headers": {k.lower(): v for k, v in self.headers.items()}, "body": data.decode(errors="replace")}
        with lock:
            r["n"] = len(seen) + 1
            seen.append(r)
            for a in answers:
                if a["host"] == r["host"] and u.path.startswith(a.get("path", "/")) and a["times"] > 0:
                    a["times"] -= 1
                    b = a["body"]
                    return self.reply(a["status"], a["headers"], (b if isinstance(b, str) else json.dumps(b)).encode())
        for f in MORE.get(r["host"], []) + [HOSTS.get(r["host"])]:  # the first that knows the request answers
            if f and (a := f(r)):
                return self.reply(*a)
        self.reply(*js({"stand_in": r["host"]}))

    do_GET = do_POST = do_PUT = do_PATCH = do_DELETE = do_HEAD = do_OPTIONS = handle_any


def serve():
    for p in sorted((base.ROOT / "standins").glob("*.py")):
        for host, f in base.module("standins", p.stem).HOSTS.items():
            MORE.setdefault(host, []).append(f)
    ThreadingHTTPServer(("0.0.0.0", 9000), H).serve_forever()


def code_in(text):
    m = re.search(r"(?<!\d)(\d{6})(?!\d)", text or "")
    return m and m.group(1)
