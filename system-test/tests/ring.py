import base64, hashlib, hmac, json, secrets, socket, time
from concurrent.futures import ThreadPoolExecutor
from st import base, stack
from st.check import test
from st.net import Http, Ws, outside, outside_now, until

APP, FINAL = "ring", ("end_reason", "answered_at", "ended_at", "created_by", "participants", "invitations")


def ends(w):
    """The first and the last copy. For now production runs only one, then both are the same."""
    c = w.copies(APP)
    return c[0], c[-1]


def at(w, who, copy):
    return w.direct(copy, bearer=who.token(APP), ip=who.ip)


def live(token, copy):
    s = Ws(APP, "/v1/ws", bearer=token, base_url=f"ws://{copy}:8080")
    s.wait(lambda m: m.get("type") == "ready", 10, "Ring's greeting")
    return s


def news(s, kind, ring, fits=lambda d: True):
    """{"type": kind, "at": ..., "data": {...}} about one call"""
    def about(m):
        d = m.get("data") or {}
        return m.get("type") == kind and ring in (d.get("ringid"), (d.get("call") or {}).get("ringid")) and fits(d)
    return s.wait(about, 10, kind)


@test("A call rings on a phone at the other copy, also when it is locked, is answered and ends. A Silicon is told in Ting. The record is the same at both copies", main=True, needs=["ting"])
def call(w):
    ada, ben, scout, eve = w.carbon("ada"), w.carbon("ben"), w.silicon("scout"), w.carbon("eve")
    (one, two), phone, since = ends(w), secrets.token_hex(32), outside_now()
    at(w, ben, one).put("/v1/devices/current", {"platform": "ios", "app_version": "1.3.0", "push": [{"kind": "apns_voip", "token": phone, "environment": "production"}]})
    # Ring asks Ting in the background, when a Silicon signs in.
    until("Ring may tell Scout things in Ting", lambda: (lambda t: t["enabled"] and t["subscription_id"])(at(w, scout, two).get("/v1/notifications")["ting"]), 30)
    inbox, hers, his = base.module("tests", "ting").listen(w, scout), live(ada.token(APP), one), live(ben.token(APP), two)

    made = at(w, ada, one).post("/v1/calls", {"to": ben.id}, expect=201, key=True)
    ring, grant = made["call"]["ringid"], made["media"]
    assert made["call"]["state"] == "ringing" and grant["token"] and grant["room"], made
    news(his, "call.incoming", ring)
    push = until("Apple is asked to wake Ben's phone", lambda: [x for x in outside("api.push.apple.com", since) if x["path"] == "/3/device/" + phone], 15)
    assert len(push) == 1 and ring in push[0]["body"] and push[0]["headers"]["apns-push-type"] == "voip", push

    answered = at(w, ben, two).post(f"/v1/calls/{ring}/accept", {})
    assert answered["call"]["state"] == "active" and answered["media"]["room"] == grant["room"] and answered["media"]["identity"] != grant["identity"], answered
    news(hers, "call.updated", ring, lambda m: m["call"]["state"] == "active")

    at(w, ada, two).post(f"/v1/calls/{ring}/invite", {"to": scout.id}, expect=[200, 201], key=True)
    told = lambda m: [t for t in m.get("tings", []) if t["type"] == "ring.callIncoming" and t["data"]["ringid"] == ring]
    ting = told(inbox.wait(told, 20, "the ting about the call"))[0]
    assert ting["data"]["from"]["uuid"] == ada.uuid and {p["uuid"] for p in ting["data"]["participants"]} == {ada.uuid, ben.uuid}, ting
    at(w, scout, one).post(f"/v1/calls/{ring}/decline", {"reason": "I am reading"})
    news(hers, "call.updated", ring, lambda m: any(i["reason"] == "I am reading" for i in m["call"]["invitations"]))

    for c in (one, two):
        x = at(w, eve, c)
        for method, path in (("GET", ""), ("POST", "/accept"), ("POST", "/media"), ("POST", "/leave"), ("GET", "/transcript"), ("GET", "/recording")):
            x.request(method, f"/v1/calls/{ring}{path}", {} if method == "POST" else None, expect=[403, 404])

    at(w, ben, one).post(f"/v1/calls/{ring}/leave", {})  # one person alone is no call
    news(hers, "call.ended", ring); news(his, "call.ended", ring)
    records = [at(w, who, c).get(f"/v1/calls/{ring}") for who in (ada, ben) for c in (one, two)]
    assert all({k: r[k] for k in FINAL} == {k: records[0][k] for k in FINAL} for r in records), records
    r = records[0]
    assert (r["state"], r["end_reason"], r["direction"], records[2]["direction"]) == ("ended", "completed", "outgoing", "incoming"), r
    assert [(i["to"]["uuid"], i["state"]) for i in r["invitations"]] == [(ben.uuid, "accepted"), (scout.uuid, "declined")], r["invitations"]
    for c in (one, two):
        lines = at(w, ada, c).get(f"/v1/calls/{ring}/transcript")["items"]
        kinds = [x["kind"] for x in lines if x["kind"] != "note"]
        assert kinds[0] == "call_started" and kinds[-1] == "call_ended" and [k for k in kinds if k in ("answered", "invited", "declined", "left")] == ["answered", "invited", "declined", "left"], kinds
        assert [x["seq"] for x in lines] == list(range(lines[0]["seq"], lines[0]["seq"] + len(lines))), lines
    assert len([t for m in inbox.events for t in told(m)]) == 1, "Scout was told more than once"
    for s in (inbox, hers, his):
        s.close()


@test("Two phones of one person answer at the same moment, at two copies: one gets the call. A phone that is taken off the account is out at both copies at once")
def two_phones(w):
    ada, ben, (one, two) = w.carbon("ada"), w.carbon("ben"), ends(w)
    phones = [ben.token(APP), base.definition(APP)["sign_in"](ben)]
    sockets = [live(phones[0], one), live(phones[1], two)]
    ring = at(w, ada, one).post("/v1/calls", {"to": ben.id}, expect=201, key=True)["call"]["ringid"]
    for s in sockets:
        news(s, "call.incoming", ring)
    with ThreadPoolExecutor(2) as pool:
        got = list(pool.map(lambda x: w.direct(x[0], bearer=x[1]).request("POST", f"/v1/calls/{ring}/accept", {}, expect=[200, 404, 409]), zip((one, two), phones)))
    assert sorted(r.status_code for r in got)[0] == 200 and sum(r.status_code == 200 for r in got) == 1, [r.text[:200] for r in got]
    news(sockets[0 if got[1].status_code == 200 else 1], "call.ringing_stopped", ring)
    device = w.direct(two, bearer=phones[1]).get("/v1/me")["device"]["device_id"]
    at(w, ben, one).delete(f"/v1/devices/{device}", expect=204)
    why = sockets[1].wait_closed(10)
    assert "4401" in why, f"the phone was told {why}, and will come back instead of signing out"
    for c in (one, two):
        w.direct(c, bearer=phones[1]).get("/v1/me", expect=401)
        w.direct(c, bearer=phones[0]).get("/v1/me", expect=200)
    at(w, ada, two).request("POST", f"/v1/calls/{ring}/leave", {})
    sockets[0].close()


@test("A device gets to LiveKit through the backend's address. Every copy takes the token that Ring gave out, and answers on its port for sound")
def sound(w):
    ada, ben = w.carbon("ada"), w.carbon("ben")
    copies = [c.name for c in stack.mine() if c.labels.get("part") == "livekit"]
    assert copies, "no LiveKit runs"
    made = ada.app(APP).post("/v1/calls", {"to": ben.id}, expect=201, key=True)
    token = made["media"]["token"]
    assert made["media"]["url"].rstrip("/") == base.url(APP).replace("https://", "wss://"), made["media"]["url"]
    for livekit in [Http(APP)] + [Http(base_url=f"http://{c}:7880") for c in copies]:
        livekit.get("/rtc/validate", params={"access_token": token}, expect=200)
        livekit.get("/rtc/validate", params={"access_token": token[:-6] + "AAAAAA"}, expect=401)
    device = Ws(APP, f"/rtc?access_token={token}&auto_subscribe=1&protocol=9")
    device.wait(lambda m: "bytes" in m, 15, "LiveKit's greeting")
    device.close()
    for c in copies:
        ask = b"\0\1\0\0\x21\x12\xa4\x42" + secrets.token_bytes(12)  # STUN: "what is my address?"
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.settimeout(5); s.sendto(ask, (c, 3478))
            answer = s.recv(2000)
        assert answer[:2] == b"\1\1" and answer[4:20] == ask[4:20], answer.hex()
    ada.app(APP).post(f"/v1/calls/{made['call']['ringid']}/leave", {})


def connected(copy, ring, identity):
    """LiveKit's signed news that a device sends sound. No sound here, and without this news Ring takes the caller off after 45 s."""
    b64 = lambda b: base64.urlsafe_b64encode(b).decode().rstrip("=")
    body = json.dumps({"event": "participant_joined", "id": "EV_" + secrets.token_hex(8), "createdAt": str(int(time.time())), "room": {"name": ring, "sid": "RM_1"}, "participant": {"identity": identity, "sid": "PA_1"}})
    claims = {"iss": "sst", "nbf": int(time.time()) - 5, "exp": int(time.time()) + 300, "sha256": base64.b64encode(hashlib.sha256(body.encode()).digest()).decode()}
    head = b64(b'{"alg":"HS256","typ":"JWT"}') + "." + b64(json.dumps(claims).encode())
    token = lambda key: head + "." + b64(hmac.new(key.encode(), head.encode(), hashlib.sha256).digest())
    for key, expect in (("wrong", 401), (base.secret("ring:livekit"), 200)):
        Http(base_url=f"http://{copy}:8081").request("POST", "/internal/livekit/webhook", content=body, headers={"Authorization": token(key), "Content-Type": "application/webhook+json"}, expect=expect)


@test("Nobody answers, and the copy where the call started is killed: after a minute it is missed, once. Without a message the call is over", last=True)
def missed(w):
    ada, ben, (one, two) = w.carbon("ada"), w.carbon("ben"), ends(w)
    before = live(ben.token(APP), two)
    made = at(w, ada, one).post("/v1/calls", {"to": ben.id}, expect=201, key=True)
    ring, there = made["call"]["ringid"], at(w, ada, two)
    news(before, "call.incoming", ring)
    connected(two, ring, made["media"]["identity"])
    Http(APP).request("POST", "/internal/livekit/webhook", {}, expect=404)  # not open to the outside

    def back_again():
        stack.get(one).start()  # does nothing when it runs
        stack.ready(one, 60)
    stack.get(one).kill()
    try:
        if one == two:
            back_again()
        his = live(ben.token(APP), two)
        until("the call is missed", lambda: there.get(f"/v1/calls/{ring}")["invitations"][0]["state"] == "missed", 100, 2)
        news(his, "call.ringing_stopped", ring)
        # Ada could leave a message now. Ring's media program goes into the room, finds nobody there and says so.
        r = until("the call is over", lambda: (lambda r: r["state"] == "ended" and r)(there.get(f"/v1/calls/{ring}")), 90, 2)
        assert r["end_reason"] == "missed", r
    finally:
        back_again()
    for c in (one, two):
        kinds = [x["kind"] for x in at(w, ada, c).get(f"/v1/calls/{ring}/transcript")["items"]]
        assert (kinds.count("missed"), kinds.count("call_ended")) == (1, 1), kinds
    before.close(); his.close()
