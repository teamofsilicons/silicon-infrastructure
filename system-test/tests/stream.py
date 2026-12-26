import os, secrets, socket, struct, uuid
from st import base
from st.check import test
from st.net import Ws, private, until

APP = "stream"


def ends(w):
    """The first and the last copy. For now production runs only one, then both are the same."""
    c = w.copies(APP)
    return c[0], c[-1]


def new_room(owner, *people, **more):
    """A room into which only these people may go."""
    return owner.app(APP).post("/v1/rooms", {"name": "room " + secrets.token_hex(3), "join": {"mode": "only", "accounts": [p.uuid for p in people]}, "send": {"mode": "everyone"}} | more, expect=201)["id"]


def enter(person, room, copy=None):
    s = Ws(APP, f"/v1/rooms/{room}/ws", base_url=copy and f"ws://{copy}:8080")
    s.send({"t": "hello", "room": room, "token": person.token(APP), "receive": True, "client": "system-test"})
    m = s.wait(lambda m: m.get("t") in ("welcome", "kicked"), 20, "the welcome")
    assert m["t"] == "welcome", m
    return s


def enter_again(person, room, copy):
    """For until(): a refused connection counts as "not yet"."""
    from websockets.exceptions import WebSocketException
    try:
        return enter(person, room, copy)
    except (WebSocketException, OSError) as e:
        raise AssertionError(f"{type(e).__name__} {e}") from e


def open_track(s, name="chat"):
    s.send({"t": "open_track", "req": 1, "name": name, "mode": "reliable", "content_type": "text/plain"})
    return s.wait(lambda m: m.get("req") == 1, 10, "the answer to open_track")["track"]["id"]


def frame(track, text):
    return struct.pack(">BII", 2, track, 0) + text.encode()


def heard(s):
    """[(track, text)] of all frames so far. Texts must be short: st/net.py keeps the first 40 bytes."""
    raw = [bytes.fromhex(e["raw"]) for e in list(s.events) if "raw" in e]
    return [(struct.unpack(">BII", r[:9])[1], r[9:].decode()) for r in raw]


@test("A room is opened, one person sends, and listeners at both copies get everything once and in order", main=True)
def room(w):
    ada, scout, ben = w.carbon("ada"), w.silicon("scout"), w.carbon("ben")
    one, two = ends(w)
    r = w.direct(two, bearer=ada.token(APP)).post("/v1/rooms", {"name": "Standup", "join": {"mode": "only", "accounts": [scout.id, ben.id]}, "send": {"mode": "everyone"}}, expect=201)["id"]
    first, second, sender = enter(scout, r, one), enter(ben, r, two), enter(ada, r, two)
    first.wait(lambda m: m.get("t") == "member_joined" and m["member"]["uuid"] == ada.uuid, 10, "ada's arrival at the other copy")
    track = open_track(sender)
    want = [(track, f"{i} hello") for i in range(200)]
    for _, text in want:
        sender.send(frame(track, text))
    for name, s in ((one, first), (two, second)):
        until(f"200 frames at {name}", lambda: len(heard(s)) >= 200, 20)
        assert heard(s) == want, f"{name} got them wrong: {heard(s)[:10]} ..."
    text = "over HTTP " + secrets.token_hex(3)
    for c in (one, two):  # one shot, without a connection, at either copy
        got = w.direct(c, bearer=scout.token(APP)).post(f"/v1/rooms/{r}/send", params={"track": "note"}, content=text.encode(), headers={"Content-Type": "text/plain"}, expect=202)
        assert got["delivered_to"] == 3, got
    for s in (first, second, sender):
        until("both notes", lambda: [t for _, t in heard(s)].count(text) == 2, 10)
    live = ada.app(APP).get(f"/v1/rooms/{r}")
    assert {ada.uuid, scout.uuid, ben.uuid} <= {m["uuid"] for m in live["live"]["members"]}, live
    sender.send({"t": "leave"})
    first.wait(lambda m: m.get("t") == "track_closed" and m["track"] == track, 10, "the end of the track at the other copy")
    first.close(); second.close()


@test("access 21: Who may not go into a room does not even learn that it exists, and who loses it is out at once at the other copy")
def not_yours(w):
    ada, scout, ben = w.carbon("ada"), w.silicon("scout"), w.carbon("ben")
    one, two = ends(w)
    r = new_room(ada, scout)
    for c in (one, two):
        w.direct(c, bearer=ben.token(APP)).request("GET", f"/v1/rooms/{r}", expect=404)
        w.direct(c, bearer=ben.token(APP)).request("POST", f"/v1/rooms/{r}/send", params={"track": "x"}, content=b"x", expect=404)
        s = Ws(APP, f"/v1/rooms/{r}/ws", base_url=f"ws://{c}:8080")
        s.send({"t": "hello", "room": r, "token": ben.token(APP)})
        assert s.wait(lambda m: "t" in m, 10)["reason"] == "not_found"
    w.direct(one, bearer=scout.token(APP)).request("PATCH", f"/v1/rooms/{r}", {"join": {"mode": "everyone"}}, expect=403)
    here, there = enter(scout, r, one), enter(scout, r, two)
    w.direct(two, bearer=ada.token(APP)).patch(f"/v1/rooms/{r}", {"join": {"mode": "only", "accounts": []}})
    for s in (here, there):
        assert s.wait(lambda m: m.get("t") == "kicked", 5, "the end of the session")["reason"] == "access_removed"
        s.wait_closed(5)
    for c in (one, two):
        w.direct(c, bearer=scout.token(APP)).request("GET", f"/v1/rooms/{r}", expect=404)


@test("An invitation arrives in Ting once, also when it is sent again at the other copy", needs=["ting"])
def invitation(w):
    ada, scout = w.carbon("ada"), w.silicon("scout")
    scout.app(APP).post("/v1/notifications/enable")
    ws = base.module("tests", "ting").listen(w, scout)
    r = new_room(ada, scout)
    ask = {"request_id": str(uuid.uuid4()), "recipient": scout.id, "message": "Join us"}
    for c in w.copies(APP):
        w.direct(c, bearer=ada.token(APP)).post(f"/v1/rooms/{r}/invitations", ask)
    mine = lambda box: [t for t in box if t["data"].get("request_id") == ask["request_id"]]
    m = ws.wait(lambda m: m.get("op") == "tings" and mine(m["tings"]), 15, "the ting")
    t = mine(m["tings"])[0]
    assert t["type"] == "silicon-stream.roomInvitation" and t["data"]["room_id"] == r and t["data"]["message"] == "Join us", t
    assert len(mine(scout.app("ting").get("/v1/inbox")["items"])) == 1
    ws.close()
    ada.app(APP).request("POST", f"/v1/rooms/{r}/invitations", ask | {"recipient": w.carbon("ben").id, "request_id": str(uuid.uuid4())}, expect=403)  # may not enter


@test("access 22: A team of an organization may listen but not send. Who leaves the team is out of the room within two minutes", needs=["organizations", "ting"])
def team(w):
    act = base.module("tests", "organizations").act
    org = w.org()
    boss, cleo = org["owner"], org["member"]
    t = act(org, "team_create", name="Listeners " + secrets.token_hex(2))["team"]
    act(org, "team_member_add", team=t, member=cleo.uuid)
    r = boss.app(APP).post("/v1/rooms", {"name": "Review", "organization": {"id": org["org_id"], "teams": {t: "read"}}}, expect=201)["id"]
    one, two = ends(w)
    s, talk = enter(cleo, r, one), enter(boss, r, two)
    assert not next(m for m in s.events if m.get("t") == "welcome")["can_send"]
    talk.send(frame(open_track(talk), "hello team"))
    until("the frame", lambda: [x for _, x in heard(s)] == ["hello team"], 10)
    cleo.app(APP).request("POST", f"/v1/rooms/{r}/send", params={"track": "x"}, content=b"x", expect=403)
    w.carbon("ben").app(APP).request("GET", f"/v1/rooms/{r}", expect=404)
    act(org, "team_member_remove", team=t, member=cleo.uuid)
    for c in (one, two):
        until(f"{c} refuses", lambda: w.direct(c, bearer=cleo.token(APP)).request("GET", f"/v1/rooms/{r}").status_code == 404, 20)
    s.wait_closed(120)  # it asks once a minute
    assert any(m.get("t") == "kicked" for m in s.events), s.events
    talk.close()


@test("Somebody saves a contact in Stream, and finds it by its saved name", needs=["contacts"])
def contacts(w):
    ada, scout = w.carbon("ada"), w.silicon("scout")
    name = "Lighthouse " + secrets.token_hex(3)
    ada.app(APP).post("/v1/contacts", {"id": scout.id, "name": name, "trust": 2})
    assert name in str(ada.app("contacts").get("/v1/contacts"))
    for c in w.copies(APP):
        found = w.direct(c, bearer=ada.token(APP)).get("/v1/people", params={"q": name, "contacts": "true"})["items"]
        assert found and (found[0]["uuid"], found[0]["name"]) == (scout.uuid, name), found
    with private():
        assert name not in str(w.carbon("ben").app(APP).get("/v1/people", params={"q": name, "contacts": "true"})["items"])


@test("QUIC answers at each copy")
def quic(w):
    me, you = os.urandom(8), os.urandom(8)
    # A first packet of a version that nobody speaks. A QUIC server answers with the versions it knows (RFC 9000, 6.1).
    ask = (b"\xc0" + b"\x1a\x2a\x3a\x4a" + bytes([8]) + you + bytes([8]) + me).ljust(1200, b"\0")
    for c in w.copies(APP):
        def answered():
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
                s.settimeout(3)
                s.sendto(ask, (c, 8781))
                try:
                    return s.recv(1500)
                except TimeoutError:
                    return None
        a = until(f"UDP 8781 at {c}", answered, 15)
        assert a[0] & 0x80 and a[1:5] == b"\0\0\0\0" and a[6:14] == me and b"\0\0\0\1" in a[23:], a.hex()


@test("The copy that runs a room dies. The room goes on at the other one, or at a new one if it was alone", last=True)
def home_dies(w):
    from st import stack
    ada, scout = w.carbon("ada"), w.silicon("scout")
    one, two = ends(w)
    r = new_room(ada, scout)
    enter(scout, r, one)  # who comes first decides where the room runs
    s = enter(ada, r, two)

    def back_again():
        stack.get(one).start()  # does nothing when it runs
        stack.ready(one, 60)
    stack.get(one).kill()
    try:
        s.wait_closed(30)
        if one == two:
            back_again()
        s = until("ada is in the room again", lambda: enter_again(ada, r, two), 30)
        until("sending works again", lambda: w.direct(two, bearer=scout.token(APP)).post(f"/v1/rooms/{r}/send", params={"track": "note"}, content=b"still here", expect=202)["delivered_to"] == 1, 20)
        until("the frame", lambda: "still here" in [x for _, x in heard(s)], 10)
    finally:
        back_again()
    back = enter(scout, r, one)  # with two copies, this one now passes on to the other
    back.send(frame(open_track(back), "I am back"))
    until("the frame from the copy that came back", lambda: "I am back" in [x for _, x in heard(s)], 10)
    s.close(); back.close()
