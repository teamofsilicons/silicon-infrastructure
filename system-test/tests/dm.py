import secrets, time, urllib.parse
from concurrent.futures import ThreadPoolExecutor
from st import base
from st.check import test
from st.net import allowed, private, until

API = "/api/v1"


def ask(client, method, path, kind=None, data=None, expect=(200, 201, 202), key=None):
    """DM wraps every request and answer in {"type", "data"}."""
    r = client.request(method, API + path, {"type": kind, "data": data} if kind else None, headers={"Idempotency-Key": key or secrets.token_hex(12)}, expect=expect)
    body = r.json() if r.content else {}
    return body.get("data", body)


def write(client, to, text, **kw):
    return ask(client, "POST", "/messages", "message.create", {"recipient_id": to.id, "message": text}, **kw)


def feed(client, cursor=None, wait=0):
    """What changed for this person since the cursor: (events, new cursor). With wait it answers as soon as something happens."""
    events = []
    while True:
        page = ask(client, "GET", f"/sync?include=conversations&wait={wait}" + (f"&cursor={urllib.parse.quote(cursor)}" if cursor else ""))
        events, cursor = events + page["events"], page["cursor"]
        if not page["has_more"]:
            return events, cursor


def permission(person):
    """What Ting knows about DM writing to this person: {"id", "active"}, or None."""
    return next((s for s in person.app("ting").get("/v1/subscriptions")["items"] if s["app_id"] == "dm"), None)


def lets_dm_ting(person):
    ask(person.app("dm"), "GET", "/me")  # DM registers a person with Ting in the background, at the first request
    return until("DM may write to the person in Ting", lambda: (p := permission(person)) and p["active"] and p, 30)


def about(ws, message, event="message.created"):
    return [t for m in ws.events if isinstance(m, dict) for t in m.get("tings", []) if t["type"] == "dm.syncChanged"
            and (t["data"]["conversation_id"], t["data"]["message_id"], t["data"]["event"]) == (message["conversation_id"], message["message-id"], event)]


@test("A message reaches the other person at once, although they wait at another copy, and Ting announces it", main=True, needs=["accounts", "ting"])
def message(w):
    ada, ben, listen = w.carbon("ada"), w.carbon("ben"), base.module("tests", "ting").listen
    a, b = ada.app("dm"), ben.app("dm")
    lets_dm_ting(ada); lets_dm_ting(ben)
    hers, his, text = listen(w, ada), listen(w, ben), "The bread is ready 🥖 " + secrets.token_hex(3)
    one, two = (w.copies("dm") * 2)[:2]
    waits = w.direct(two, bearer=ben.token("dm"))
    _, cursor = feed(waits)

    def hears():
        c, end = cursor, time.time() + 15
        while time.time() < end:
            events, c = feed(waits, c, wait=10)
            if any(e["type"] == "message" for e in events):
                return next(e for e in events if e["type"] == "message"), time.time()
        return None, None
    with ThreadPoolExecutor(1) as pool:
        waiting = pool.submit(hears)
        time.sleep(1)
        sent = write(w.direct(one, bearer=ada.token("dm")), ben, text)
        t = time.time()
        event, at = waiting.result(30)
    assert event, "the waiting copy never said that a message came"
    assert (event["conversation_id"], event["message_id"]) == (sent["conversation_id"], sent["message-id"]), (event, sent)
    path = f"/conversations/{sent['conversation_id']}"
    got = ask(b, "GET", f"{path}/messages/{sent['message-id']}")
    assert got["message"] == text and got["sender"]["uuid"] == ada.uuid, got

    his.wait(lambda _: about(his, sent), 20, "the ting about the message")
    with private():
        assert text not in str(about(his, sent)), "the text of a message must stay in DM"
    ask(b, "POST", f"{path}/receipts", "receipts.read", {"up_to": sent["message-id"]})
    hers.wait(lambda _: about(hers, sent, "message.read"), 20, "the ting that it was read")
    assert ask(a, "GET", f"{path}/messages/{sent['message-id']}")["read_at"], "the sender does not see that it was read"
    time.sleep(3)  # servers and workers send from the same queue
    n = len(about(his, sent)), len(about(hers, sent, "message.read"))
    his.close(); hers.close()
    assert n == (1, 1), f"tings about the new message and about reading it: {n}, expected one each"
    assert at - t < 2, f"the waiting copy heard of it only after {at - t:.1f} s"


@test("The same message sent to both copies at once is one message and one ting", needs=["accounts", "ting"])
def once(w):
    ada, scout = w.carbon("ada"), w.silicon("scout")
    lets_dm_ting(scout)
    ws, key, text = base.module("tests", "ting").listen(w, scout), secrets.token_hex(12), "Only once " + secrets.token_hex(3)
    clients = [w.direct(c, bearer=ada.token("dm")) for c in w.copies("dm")] * 3
    with ThreadPoolExecutor(len(clients)) as pool:
        sent = list(pool.map(lambda c: write(c, scout, text, key=key), clients))
    assert len({m["message-id"] for m in sent}) == 1, sent
    ws.wait(lambda _: about(ws, sent[0]), 20, "the ting about the message")
    time.sleep(3)
    n = len(about(ws, sent[0])); ws.close()
    found = [m for m in ask(scout.app("dm"), "GET", f"/conversations/{sent[0]['conversation_id']}/messages")["items"] if m["message"] == text]
    assert (len(found), n) == (1, 1), f"{len(found)} messages and {n} tings"


@test("One process of DM loses Ting: the others send the tings at once, and each once", needs=["accounts", "ting"])
def cut_off(w):
    from st import stack
    ada, scout = w.carbon("ada"), w.silicon("scout")
    lets_dm_ting(scout)
    # Server and worker take tings from the same queue. This helper is the worker's only way to Ting.
    worker = sorted(c.name for c in stack.mine("dm") if c.labels.get("part") == "worker")[0]
    way, ws, waits, sent = stack.get(worker + "-side"), base.module("tests", "ting").listen(w, scout), [], []
    way.stop(timeout=1)
    try:
        time.sleep(2)
        for i in range(8):
            t = time.time()
            sent.append(write(ada.app("dm"), scout, f"Number {i} {secrets.token_hex(3)}"))
            ws.wait(lambda _: about(ws, sent[-1]), 60, f"ting {i}, while {worker} can't reach Ting,"); waits.append(time.time() - t)
    finally:
        way.start()
    time.sleep(3)
    n = [len(about(ws, m)) for m in sent]; ws.close()
    assert n == [1] * 8, f"the tings came {n} times"
    assert max(waits) < 5, f"{worker} couldn't reach Ting, and that held up the others: seconds until each ting {[round(x, 1) for x in waits]}"
    return f"the slowest ting took {max(waits):.1f} s"


@test("access 37: Who lets only their contacts write hears from a stranger only after saving them in Contacts", needs=["accounts", "contacts"])
def contacts_only(w):
    ben, dan = w.carbon("ben"), w.carbon("dan")
    ask(ben.app("dm"), "PUT", "/direct-settings", "direct_settings", {"contacts_only": True})
    try:
        no = write(dan.app("dm"), ben, "Hello?", expect=409)
        assert no["error"]["code"] == "chat_request_pending", no
        assert "Hello?" not in str(ask(ben.app("dm"), "GET", "/conversations")), "a refused message is shown"
        assert dan.uuid in str(ask(ben.app("dm"), "GET", "/chat-requests")), "the request is not shown"
        ben.app("contacts").post("/v1/contacts", {"id": dan.id, "name": "Dan", "trust": 1})
        write(dan.app("dm"), ben, "Hello!")
        ben.app("contacts").delete(f"/v1/contacts/{dan.uuid}")
        write(dan.app("dm"), ben, "Still there?", expect=409)
    finally:
        ask(ben.app("dm"), "PUT", "/direct-settings", "direct_settings", {"contacts_only": False})


@test("access 38: A custodian reads along with their Silicon. After giving it away in Accounts they can't, and the new one can", needs=["accounts"])
def custodian(w):
    ada, ben, cleo = w.carbon("ada"), w.carbon("ben"), w.carbon("cleo")
    nova = ada.silicon("nova")
    sent = write(nova.app("dm"), cleo, "Between Nova and Cleo")
    path = f"/conversations/{sent['conversation_id']}/messages"
    asks = lambda who, expect: ask(who.app("dm"), "GET", path, expect=expect)
    assert "Between Nova and Cleo" in str(asks(ada, 200))
    asks(ben, [403, 404])
    ask(ada.app("dm"), "POST", path, "message.create", {"message": "I am Nova"}, expect=403)
    ada.accounts.post(f"/v1/me/silicons/{nova.uuid}/transfer", {"to": ben.id}, key=True)
    with allowed():
        request = until("the request to take over Nova", lambda: [r for r in ben.accounts.get("/v1/me/custodian-requests")["items"] if r["silicon"]["uuid"] == nova.uuid], 10)[0]
    ben.accounts.post(f"/v1/me/custodian-requests/{request['id']}/accept", key=True)
    until("the old custodian is refused", lambda: ada.app("dm").request("GET", API + path).status_code in (403, 404), 20)
    with allowed():
        assert "Between Nova and Cleo" in str(asks(ben, 200))


@test("Who switches DM off in Ting stays without its tings", needs=["accounts", "ting"])
def stays_off(w):
    ada, rover = w.carbon("ada"), w.silicon("rover")
    p = lets_dm_ting(rover)
    rover.app("ting").delete(f"/v1/subscriptions/{p['id']}")
    assert not permission(rover)["active"], "Ting did not switch it off"
    ws = base.module("tests", "ting").listen(w, rover)
    sent = write(ada.app("dm"), rover, "Rover should read this in DM only")
    end = time.time() + 30  # DM tries again after 1, 2, 4 ... seconds
    while time.time() < end and not permission(rover)["active"]:
        time.sleep(1)
    on, late = permission(rover)["active"], about(ws, sent)
    ws.close()
    assert not on and not late, "Ting refused DM's ting, DM then registered the Silicon again by itself, and that switched its tings on again, though the Silicon had switched them off"
    ask(rover.app("dm"), "GET", f"/conversations/{sent['conversation_id']}/messages/{sent['message-id']}")
