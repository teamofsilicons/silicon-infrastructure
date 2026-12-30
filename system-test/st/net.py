"""HTTP, WebSocket and SSE the way a program outside does it: through the local door, with real addresses and HTTPS."""
import contextlib, json, ssl, threading, time, traceback, uuid
import httpx, websockets.sync.client
from . import base
from .mask import mask

TLS = ssl.create_default_context(cafile=base.CA)
trail = threading.local()  # the exchanges of the running test, for the report


def note(line):
    if not hasattr(trail, "items"):
        trail.items = []
    trail.items.append(mask(line))  # before anybody shortens it: the rest of a token doesn't look like one


def short(x, n=700):
    s = x if isinstance(x, str) else json.dumps(x, ensure_ascii=False)
    return s if len(s) <= n else s[:n] + " ..."


class Unexpected(AssertionError):
    pass


class Access:
    """Checks that something is refused or stays hidden. They are counted on their own, and the end of the log names those that failed."""

    def __init__(self):
        self.ok, self.bad, self.lock = 0, [], threading.Lock()

    def note(self, wrong=None):
        with self.lock:
            if wrong:
                self.bad.append(f"{getattr(trail, 'title', '')}: {wrong}"); trail.open = True
            else:
                self.ok += 1


access = Access()


@contextlib.contextmanager
def private():
    """with private(): assert the_secret not in what_a_stranger_sees"""
    try:
        yield
    except AssertionError as e:
        if isinstance(e, Unexpected) and " answered 5" in str(e):
            raise  # broken, not open
        access.note(str(e) or traceback.format_exc().strip().splitlines()[-2].strip())
    else:
        access.note()


class Broken(Unexpected):
    """Something that is allowed did not work. That is no open door, so it doesn't count as a failed access check."""


@contextlib.contextmanager
def allowed():
    """with allowed(): assert the_owner_sees_it"""
    try:
        yield
    except AssertionError as e:
        raise Broken(f"something that is allowed did not work: {e or traceback.format_exc().strip().splitlines()[-2].strip()}") from e


class Http:
    """h = Http("hook", bearer=token); h.post("/v1/things", {"a": 1}, expect=201) -> parsed JSON (or text)."""

    def __init__(self, app=None, base_url=None, bearer=None, basic=None, headers=None, ip=None, timeout=40):
        h = {"User-Agent": "silicon-system-test"} | (headers or {})
        if bearer:
            h["Authorization"] = "Bearer " + bearer
        if ip:
            h["X-Forwarded-For"] = ip
        self.base = base_url or base.url(app)
        self.c = httpx.Client(base_url=self.base, headers=h, auth=basic, verify=TLS, timeout=timeout, follow_redirects=False)

    def request(self, method, path, json_=None, *, expect=None, **kw):
        """The raw response. expect: a status, a list of them, or None for any."""
        if json_ is not None:
            kw["json"] = json_
        t = time.time()
        try:
            r = self.c.request(method, path, **kw)
        except httpx.HTTPError as e:
            note(f"{method} {self.base}{path} -> no answer: {type(e).__name__} {e}")
            raise
        sent = short(json_) if json_ is not None else (short(str(kw["data"])) if "data" in kw else "")
        line = f"{method} {r.request.url} {sent} -> {r.status_code} ({int((time.time() - t) * 1000)} ms) {short(r.text) if 'octet' not in r.headers.get('content-type', '') else ''}"
        ok = [expect] if isinstance(expect, int) else expect
        if ok and min(ok) >= 400 and (r.status_code in ok or r.status_code < 400):  # it must be refused
            access.note(None if r.status_code in ok else f"{method} {r.request.url} answered {r.status_code}, expected {ok}: {short(r.text, 400)}")
            return r  # and not in the trail, which is public when the test fails later
        note(line)
        if ok and r.status_code not in ok:
            raise Unexpected(f"{method} {r.request.url} answered {r.status_code}, expected {' or '.join(map(str, ok))}: {short(r.text, 400)}")
        return r

    def _call(self, method, path, json_=None, expect=(200, 201, 202, 204), key=False, **kw):
        if key:  # one stable key for one action
            kw.setdefault("headers", {})["Idempotency-Key"] = key if isinstance(key, str) else str(uuid.uuid4())
        r = self.request(method, path, json_, expect=expect, **kw)
        if not r.content:
            return None
        return r.json() if "json" in r.headers.get("content-type", "") else r.text

    def get(self, path, **kw):
        return self._call("GET", path, **kw)

    def post(self, path, json_=None, **kw):
        return self._call("POST", path, json_, **kw)

    def put(self, path, json_=None, **kw):
        return self._call("PUT", path, json_, **kw)

    def patch(self, path, json_=None, **kw):
        return self._call("PATCH", path, json_, **kw)

    def delete(self, path, json_=None, **kw):
        return self._call("DELETE", path, json_, **kw)

    def sse(self, path, **kw):
        return Sse(self, path, **kw)


class _Live:
    """Collects events in the background. wait(lambda e: ..., 10) returns the first that fits, also one that came before."""

    def __init__(self):
        self.events, self.closed, self.cv = [], None, threading.Condition()

    def _add(self, e):
        note(f"  live <- {short(e, 300)}")
        with self.cv:
            self.events.append(e); self.cv.notify_all()

    def _end(self, why):
        with self.cv:
            self.closed = str(why); self.cv.notify_all()

    def wait(self, fits=lambda e: True, seconds=10, what="a live event"):
        end, i = time.time() + seconds, 0
        with self.cv:
            while True:
                while i < len(self.events):
                    e = self.events[i]; i += 1
                    if fits(e):
                        return e
                left = end - time.time()
                if left <= 0 or self.closed is not None:
                    raise Unexpected(f"{what} did not arrive in {seconds} s" + (f" (connection closed: {self.closed})" if self.closed else "") + f"; got {short(self.events, 400)}")
                self.cv.wait(left)

    def wait_closed(self, seconds=30):
        end = time.time() + seconds
        with self.cv:
            while self.closed is None:
                if time.time() >= end:
                    raise Unexpected(f"the live connection was still open after {seconds} s")
                self.cv.wait(end - time.time())
        return self.closed


class Sse(_Live):
    """Events are {"event", "data" (parsed when JSON), "id"}."""

    def __init__(self, http, path, headers=None, **kw):
        super().__init__()
        self.http, self.path, self.stop = http, path, False
        self.opened = threading.Event(); self.status = None
        self.kw = {"headers": {"Accept": "text/event-stream"} | (headers or {}), "timeout": httpx.Timeout(20, read=90)} | kw
        self.t = threading.Thread(target=self._run, args=(getattr(trail, "items", None),), daemon=True); self.t.start()
        self.opened.wait(20)
        if self.status != 200:
            raise Unexpected(f"GET {http.base}{path} (live) answered {self.status}: {self.closed}")

    def _run(self, items):
        if items is not None:
            trail.items = items
        try:
            with self.http.c.stream("GET", self.path, **self.kw) as r:
                self.status = r.status_code
                if r.status_code != 200:
                    r.read(); return self._end(short(r.text))
                self.r = r; self.opened.set()
                e = {}
                for line in r.iter_lines():
                    if self.stop:
                        break
                    if not line:
                        if "data" in e or "event" in e:
                            try:
                                e["data"] = json.loads(e.get("data", ""))
                            except ValueError:
                                pass
                            self._add({"event": "message"} | e)
                        e = {}
                    elif not line.startswith(":"):
                        k, _, v = line.partition(":"); v = v.removeprefix(" ")
                        e[k] = e[k] + "\n" + v if k == "data" and k in e else v
            self._end("the server ended it")
        except Exception as x:  # noqa: BLE001 - becomes part of the report
            self._end(f"{type(x).__name__} {x}")
        finally:
            self.opened.set()

    def close(self):
        self.stop = True
        try:
            self.r.close()
        except Exception:  # noqa: BLE001
            pass


class Ws(_Live):
    """ws = Ws("ting", "/v1/ws?protocol=v1"); ws.send({...}); ws.wait(lambda m: m["op"] == "ready")"""

    def __init__(self, app, path, headers=None, bearer=None, subprotocols=None, base_url=None):
        super().__init__()
        h = dict(headers or {}) | ({"Authorization": "Bearer " + bearer} if bearer else {})
        self.url = (base_url or base.url(app)).replace("https://", "wss://") + path
        self.c = websockets.sync.client.connect(self.url, ssl=TLS if self.url.startswith("wss:") else None, additional_headers=h, subprotocols=subprotocols, max_size=32_000_000, open_timeout=20, user_agent_header="silicon-system-test")
        note(f"WS {self.url} -> open")
        threading.Thread(target=self._run, args=(getattr(trail, "items", None),), daemon=True).start()

    def _run(self, items):
        if items is not None:
            trail.items = items
        try:
            for m in self.c:
                if isinstance(m, str):
                    try:
                        m = json.loads(m)
                    except ValueError:
                        pass
                self._add(m if not isinstance(m, bytes) else {"bytes": len(m), "raw": m.hex()[:80]})
            self._end(f"closed {self.c.protocol.close_code} {self.c.protocol.close_reason}")
        except Exception as x:  # noqa: BLE001
            self._end(f"{type(x).__name__} {x}")

    def send(self, m):
        note(f"  live -> {short(m, 300) if not isinstance(m, bytes) else f'{len(m)} bytes'}")
        self.c.send(m if isinstance(m, (str, bytes)) else json.dumps(m))

    def close(self):
        self.c.close()


def until(what, check, seconds=20, every=0.4):
    """Asks again until check() returns something true, and returns it."""
    end, last = time.time() + seconds, None
    while True:
        try:
            last = check()
            if last:
                return last
        except (AssertionError, httpx.HTTPError) as e:
            last = e
        if time.time() > end:
            raise Unexpected(f"{what}: not within {seconds} s (last: {short(str(last), 300)})")
        time.sleep(every)


standin = httpx.Client(base_url="http://sst-standins:9000", timeout=10)


def outside(host, since=0):
    """What a backend sent to a service outside, e.g. outside("api.postmarkapp.com")."""
    return standin.get("/_seen", params={"host": host, "since": since}).json()


def outside_now():
    s = standin.get("/_seen").json()
    return s[-1]["n"] if s else 0


def answer(host, body, path="/", status=200, times=1, headers=None):
    """Says what the stand-in answers to the next request."""
    standin.post("/_answer", json={"host": host, "path": path, "status": status, "times": times, "headers": headers or {"Content-Type": "application/json"}, "body": body})
