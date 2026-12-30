import base64, hashlib, secrets, threading, time
from concurrent.futures import ThreadPoolExecutor
from st import base
from st.check import test
from st.net import Http, Ws, until
from st.people import address

APP = "extend"
PNG = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg==")
at = lambda copy, scheme="http": copy and f"{scheme}://{copy}:8080"


class Phone(Ws):
    """A made-up phone with the Extend app (docs/device-protocol.md). It answers pings and runs commands."""

    def __init__(self, credential, copy=None, uploads=None):
        self.who, self.uploads, self.ran = {"Authorization": "Extend-Device " + credential}, uploads, []
        super().__init__(APP, "/api/v1/device/connect", headers=self.who, base_url=at(copy, "ws"))
        self.send({"type": "hello", "app_version": "1.1.0", "os": "android", "os_version": "15", "model": "Made-up", "engine_version": None, "features": ["setup_retry"], "missing": [],
                   "capabilities": ["screen.read", "screen.capture", "input.touch", "input.text", "nav.system", "apps.launch", "apps.list", "takeover"], "setup": {"state": "complete", "steps": []}})

    def _add(self, e):
        super()._add(e)
        if e.get("type") == "ping":
            self.send({"type": "pong", "nonce": e["nonce"]})
        if e.get("type") == "command":
            self.ran.append(e["args"])
            threading.Thread(target=self.run, args=(e,), daemon=True).start()

    def run(self, c):
        out = {"type": "result", "id": c["id"], "ok": True, "output": {"args": c["args"]}, "text": " ".join(["ran", c["command"], *c["args"]]), "error": None, "files": []}
        if c["command"] == "wait":
            time.sleep(int(c["args"][0]) / 1000)
        if c["command"] == "screenshot":
            up = c["upload_ids"][0]
            Http(APP, base_url=at(self.uploads), headers=self.who).request("PUT", f"/api/v1/device/artifacts/{up}", content=PNG, expect=201,
                headers={"Content-Type": "image/png", "X-Content-SHA256": hashlib.sha256(PNG).hexdigest(), "X-File-Name": "shot.png"})
            out["files"] = [{"upload_id": up, "name": "shot.png", "content_type": "image/png", "kind": "screenshot", "size_bytes": len(PNG)}]
        self.send(out)

    def saw(self, kind):
        return self.wait(lambda e: e.get("type") == kind, 10, f"the frame {kind} at the phone")


def new_phone(owner, *silicons, copies=(None, None), **more):
    """(device_id, credential). The app shows its code at one copy, the owner types it in at the other."""
    app = Http(APP, base_url=at(copies[0]), ip=address())
    e = app.post("/api/v1/enrollments", {"type": "enrollment", "data": {"os": "android", "os_version": "15", "model": "Made-up", "app_version": "1.1.0"}}, expect=201)["data"]
    s = Ws(APP, f"/api/v1/enrollments/{e['enrollment_id']}/connect", headers={"Authorization": "Extend-Enrollment " + e["enrollment_secret"]}, base_url=at(copies[0], "ws"))
    s.wait(lambda m: m.get("type") == "code", 10, "the code")
    pair = {"pairing_code": e["pairing_code"], "name": "Phone " + secrets.token_hex(2)} | ({"silicon_ids": [x.id for x in silicons]} if silicons else {}) | more
    Http(APP, base_url=at(copies[1]), bearer=owner.token(APP), ip=owner.ip).post("/api/v2/pairings", {"type": "pairing", "data": pair}, expect=201, key=True)
    p = s.wait(lambda m: m.get("type") == "paired", 10, "the news that it is paired")
    s.close()
    return p["device_id"], p["device_credential"]


def ready(w, owner, device):
    for c in w.copies(APP):
        until(f"{device} is ready at {c}", lambda: (lambda d: d["online"] and d["state"] == "ready")(w.direct(c, bearer=owner.token(APP)).get(f"/api/v2/devices/{device}")["data"]), 15)


def start(http, device, expect=201):
    return http.request("POST", "/api/v2/sessions", {"type": "session", "data": {"device_id": device}}, headers={"Idempotency-Key": secrets.token_hex(12)}, expect=expect)


def run(http, session, command, *args, expect=200):
    return http.request("POST", f"/api/v2/sessions/{session}/commands", {"type": "command", "data": {"command": command, "args": list(args)}}, expect=expect).json().get("data")


@test("A phone is paired and stays connected to one copy. Commands from both copies reach it once and in order, and its answers come back", main=True)
def phone(w):
    ada, scout = w.carbon("ada"), w.silicon("scout")
    one, two = (w.copies(APP) * 2)[:2]
    device, credential = new_phone(ada, scout, copies=(one, two))
    p = Phone(credential, one)
    ready(w, ada, device)
    here, there = (w.direct(c, bearer=scout.token(APP)) for c in (one, two))
    s = start(there, device).json()["data"]["session_id"]
    assert p.saw("session_started")["silicon_id"] == scout.id
    for i in range(30):
        r = run(there if i % 3 else here, s, "snapshot", "-d", str(i + 1))
        assert r["ok"] and r["text"] == f"ran snapshot -d {i + 1}", r
    assert p.ran == [["-d", str(i + 1)] for i in range(30)], p.ran
    n = len(p.events)
    until("the phone is asked twice whether it is still there", lambda: sum(e["type"] == "ping" for e in p.events[n:]) >= 2, 40)
    assert p.closed is None and run(there, s, "snapshot")["ok"]
    here.post(f"/api/v2/sessions/{s}/end")
    p.saw("session_ended")
    run(there, s, "snapshot", expect=[404, 409])
    log = ada.app(APP).get(f"/api/v2/devices/{device}/activity", params={"limit": 100})["data"]["items"]
    assert sum(x.get("command") == "snapshot" for x in log) >= 31, log[:3]
    p.close()


@test("access 39: A screenshot goes to Briefcase. Who made it and the phone's owner get it at both copies, others don't", needs=["briefcase"])
def screenshot(w):
    ada, scout, ben = w.carbon("ada"), w.silicon("scout"), w.carbon("ben")
    one, two = (w.copies(APP) * 2)[:2]
    device, credential = new_phone(ada, scout)
    p = Phone(credential, one, uploads=two)  # the file arrives at another copy than the phone's answer
    ready(w, ada, device)
    http = w.direct(one, bearer=scout.token(APP))
    r = run(http, start(http, device).json()["data"]["session_id"], "screenshot")
    assert r["ok"] and len(r["files"]) == 1 and not r["warnings"], r
    f = r["files"][0]
    for who in (scout, ada):
        for c in (one, two):
            got = w.direct(c, bearer=who.token(APP)).request("GET", f"/api/v2/files/{f['file_id']}/content", expect=200)
            assert got.content == PNG, f"{who.id} got {len(got.content)} other bytes at {c}"
    ben.app(APP).request("GET", f"/api/v2/files/{f['file_id']}/content", expect=[403, 404])
    got = scout.app("briefcase").request("GET", f"/api/v1/entries/{f['file_id']}/content")
    assert got.status_code in (200, 302, 303, 307), got.text[:300]
    p.close()


@test("access 40: Two Silicons start at the same moment at two copies: one gets the phone. Losing access stops a running command at once")
def one_at_a_time(w):
    ada, pair = w.carbon("ada"), (w.silicon("scout"), w.silicon("helper"))
    copies = (w.copies(APP) * 2)[:2]
    device, credential = new_phone(ada, *pair)
    p = Phone(credential, copies[0])
    ready(w, ada, device)
    w.silicon("rover").app(APP).request("GET", f"/api/v2/devices/{device}", expect=404)
    http = [w.direct(c, bearer=x.token(APP)) for c, x in zip(copies, pair)]
    with ThreadPoolExecutor(3) as pool:
        got = list(pool.map(lambda h: start(h, device, expect=[201, 409]), http))
        assert sorted(r.status_code for r in got) == [201, 409], [r.text[:200] for r in got]
        i = 0 if got[0].status_code == 201 else 1
        s = got[i].json()["data"]["session_id"]
        slow = pool.submit(http[i].request, "POST", f"/api/v2/sessions/{s}/commands", {"type": "command", "data": {"command": "wait", "args": ["15000"]}})
        p.saw("command")
        t = time.time()
        w.direct(copies[1 - i], bearer=ada.token(APP)).delete(f"/api/v2/devices/{device}/access/{pair[i].id}")
        r = slow.result(20)
    assert r.status_code == 409 and "session_ended" in r.text and time.time() - t < 5, f"after {time.time() - t:.1f} s: {r.status_code} {r.text[:300]}"
    p.saw("session_ended")
    start(http[i], device, expect=[403, 404])
    start(http[1 - i], device)  # now it is free for the other one
    p.close()


@test("A Silicon asks for a phone that another one uses, and that one hears of it in Ting", needs=["ting"])
def asks(w):
    ada, scout, helper = w.carbon("ada"), w.silicon("scout"), w.silicon("helper")
    device, credential = new_phone(ada, scout, helper)
    p = Phone(credential)
    ready(w, ada, device)
    start(scout.app(APP), device)
    ws = base.module("tests", "ting").listen(w, scout)
    reason = "Two minutes please " + secrets.token_hex(3)
    ask = helper.app(APP).post(f"/api/v2/devices/{device}/requests", {"type": "request", "data": {"reason": reason}}, expect=201, key=True)["data"]

    def taken():
        r = next(r for r in helper.app(APP).get("/api/v2/requests")["data"]["items"] if r["request_id"] == ask["request_id"])
        assert r["delivery"] == "delivered", r.get("last_error")
        return True
    until("Ting takes the request", taken, 40, 2)
    ws.wait(lambda m: m.get("op") == "tings" and any(reason in str(t["data"]) for t in m["tings"]), 10, "the ting")
    ws.close(); p.close()


@test("A Silicon asks for a phone to be woken: its Carbon hears of it in Ting, and the Silicon hears both answers", needs=["ting"])
def wake(w):
    ada, scout = w.carbon("ada"), w.silicon("scout")
    # A phone for each answer: whoever was declined may ask again for the same phone only after five minutes.
    phones = {"woken": new_phone(ada, scout), "declined": new_phone(ada, scout)}
    until("Extend may notify ada", lambda: ada.app(APP).get("/api/v2/ting-registration")["data"]["status"] == "on", 20)
    hears = {x: base.module("tests", "ting").listen(w, x) for x in (ada, scout)}

    def hear(who, kind, wake_id):
        about = lambda m: isinstance(m, dict) and any(t["type"] == kind and t["data"]["wake_id"] == wake_id for t in m.get("tings", []))
        hears[who].wait(about, 40, f"the ting {kind}")

    for (answer, (device, credential)), kind in zip(phones.items(), ("extend.deviceWoken", "extend.deviceWakeDeclined")):
        p = Phone(credential)
        ready(w, ada, device)
        ask = scout.app(APP).post(f"/api/v2/devices/{device}/wake-requests", {"type": "wake_request", "data": {"reason": "An OTP please " + secrets.token_hex(3)}}, expect=201, key=True)["data"]
        hear(ada, "extend.deviceWakeRequested", ask["wake_id"])
        ada.app(APP).post(f"/api/v2/devices/{device}/wake-requests/answer", {"type": "wake_answer", "data": {"answer": answer}}, key=True)
        hear(scout, kind, ask["wake_id"])
        p.close()
    [h.close() for h in hears.values()]


@test("The copy that holds the phone is stopped during a command: the answer still comes, and the session goes on at the other copy", last=True)
def copy_stops(w):
    from st import stack
    ada, scout = w.carbon("ada"), w.silicon("scout")
    one, two = (w.copies(APP) * 2)[:2]
    device, credential = new_phone(ada, scout)
    p = Phone(credential, one)
    ready(w, ada, device)
    there = w.direct(two, bearer=scout.token(APP))
    s = start(there, device).json()["data"]["session_id"]
    try:
        with ThreadPoolExecutor(1) as pool:
            slow = pool.submit(run, there, s, "wait", "6000")
            p.saw("command")
            stack.get(one).stop(timeout=90)
            assert slow.result(60)["ok"]
        code = stack.get(one).attrs["State"]["ExitCode"]
        assert code == 0, f"{one} was asked to stop and ended with {code}"
        why = p.wait_closed(5)
        assert "4401" not in why and "4409" not in why, f"the phone was told {why}, and forgets its pairing"
        if one == two:  # production runs one copy for now, so the same one comes back
            stack.get(one).start(); stack.ready(one, 60)
        p = Phone(credential, two)  # as the app does
        until("the phone is back", lambda: w.direct(two, bearer=ada.token(APP)).get(f"/api/v2/devices/{device}")["data"]["online"], 20)
        assert run(there, s, "snapshot", "-i")["text"] == "ran snapshot -i"
    finally:
        stack.get(one).start()
        stack.ready(one, 60)
    p.close()


def box(who):
    """Everything in this person's inbox: [(kind, data as text)]"""
    return [(t["type"], str(t["data"])) for t in base.module("tests", "trouble").everything(who)]


@test("The copy that does the timed work goes away while all four kinds of ting wait: the other copy sends them, each once", needs=["ting"], last=True)
def timed_work(w):
    from st import stack
    from st.people import Carbon, Silicon
    db, lasts = base.app_id(APP).replace("-", "_"), []

    def ask(query, *values):
        with stack.pg(db) as c:
            r = c.execute(query, values).fetchone()
        return r and r[0]
    holder = lambda: ask("select copy_id from extend_global.leases where name = 'timed-work' and expires_at > now()")

    for how in ("stopped", "killed"):
        # New people each time: Extend sends a Carbon at most six tings about waking in an hour.
        ada = Carbon("tara"); scout, helper = Silicon("sam", ada), Silicon("hugo", ada)
        phones = {x: new_phone(ada, scout, helper) for x in ("used", "woken", "declined", "asleep")}
        names = (w.copies(APP) * 2)[:2]
        first = Phone(phones["used"][1], names[0]); ready(w, ada, phones["used"][0])
        here = until("the database knows the phone", lambda: ask("select copy_id from extend_global.connections where device_id = %s", phones["used"][0]), 10)
        had = until("a copy does the timed work", holder, 45)
        one, two = names if had == here else names[::-1]
        first.close()
        live = [Phone(credential, two) for _, credential in phones.values()]
        [ready(w, ada, device) for device, _ in phones.values()]
        at_two = lambda who: w.direct(two, bearer=who.token(APP))

        def wake_up(x):
            return at_two(scout).post(f"/api/v2/devices/{phones[x][0]}/wake-requests", {"type": "wake_request", "data": {"reason": "An OTP please " + secrets.token_hex(3)}}, expect=201, key=True)["data"]["wake_id"]
        until("Extend may notify the Carbon", lambda: at_two(ada).get("/api/v2/ting-registration")["data"]["status"] == "on", 20)
        start(at_two(scout), phones["used"][0])
        asked = {x: wake_up(x) for x in ("woken", "declined")}
        until("the Carbon hears of both", lambda: all(any(k == "extend.deviceWakeRequested" and i in d for k, d in box(ada)) for i in asked.values()), 40, 2)
        until("Extend may write to the Silicon", lambda: any(s["app_id"] == base.app_id(APP) and s["active"] for s in scout.app("ting").get("/v1/subscriptions")["items"]), 30)

        # Ting is away. Every first try fails now, and only the copy with the timed work tries again.
        tings, reason = stack.copies("ting"), "Two minutes please " + secrets.token_hex(3)
        try:
            for n in tings:
                stack.get(n).stop(timeout=35)
            r = at_two(helper).post(f"/api/v2/devices/{phones['used'][0]}/requests", {"type": "request", "data": {"reason": reason}}, expect=201, key=True)["data"]
            for x in asked:
                at_two(ada).post(f"/api/v2/devices/{phones[x][0]}/wake-requests/answer", {"type": "wake_answer", "data": {"answer": x}}, key=True)
            want = [(scout, "extend.deviceRequested", reason), (ada, "extend.deviceWakeRequested", wake_up("asleep")),
                    (scout, "extend.deviceWoken", asked["woken"]), (scout, "extend.deviceWakeDeclined", asked["declined"])]
            state = next(x["delivery"] for x in at_two(helper).get("/api/v2/requests")["data"]["items"] if x["request_id"] == r["request_id"])
            assert state == "pending", f"Ting was away, and still the request is {state}"
            assert holder() == had, "the timed work moved before the test took its copy away"
            c = stack.get(one)
            c.kill() if how == "killed" else c.stop(timeout=90)
            gone = time.time()
            c.reload()
            assert how == "killed" or c.attrs["State"]["ExitCode"] == 0, f"{one} was asked to stop and ended with {c.attrs['State']['ExitCode']}"
        finally:
            for n in tings:
                stack.start_again(n)
            if one == two:  # production runs one copy for now, so the same one comes back
                stack.start_again(one, 60)
        there = lambda: [sum(k == kind and what in d for k, d in box(who)) for who, kind, what in want]
        missing = lambda: [kind for n, (_, kind, _) in zip(there(), want) if not n]
        try:
            try:
                until("all four tings", lambda: not missing(), 150, 3)
            except AssertionError:
                raise AssertionError(f"{one} was {how}, and 150 s after Ting was back these have not come: {', '.join(missing())}") from None
            lasts.append(f"{how}: all four after {time.time() - gone:.0f} s")
            assert holder() not in (None, had), "nobody else took over the timed work"
        finally:
            if one != two:
                stack.start_again(one, 60)
        time.sleep(5)
        assert there() == [1, 1, 1, 1], f"{one} was {how}: the four tings came {there()} times"
        [p.close() for p in live]
    return "; ".join(lasts)
