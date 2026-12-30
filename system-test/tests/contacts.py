import secrets, time
from st import base, stack
from st.check import test
from st.net import Http, private, until


def save(person, other, **more):
    return person.app("contacts").post("/v1/contacts", {"id": other.id, "name": other.id, "trust": 1} | more)


def write(person, other, text, key=True, **kw):
    return person.app("contacts").post("/v1/messages", {"to": other.id, "body": text}, key=key, **kw)


def permission(person):
    """What Ting knows about Contacts writing to this person: {"id", "active"}, or None."""
    return next((s for s in person.app("ting").get("/v1/subscriptions")["items"] if s["app_id"] == "silicon-contacts"), None)


def lets_contacts_ting(person):
    """Contacts registers a person with Ting in the background, after the sign-in."""
    person.app("contacts")
    return until("Contacts may write to the person in Ting", lambda: (p := permission(person)) and p["active"] and p, 45)


@test("A person saves a contact, finds it at every copy, writes to it, and the other one hears of it once through Ting", main=True, needs=["accounts", "ting"])
def contact(w):
    ada, scout = w.carbon("ada"), w.silicon("scout")
    lets_contacts_ting(scout)
    name = "Baker " + secrets.token_hex(3)
    made = save(ada, scout, name=name, note="bakes on Fridays", trust=2)
    assert made["uuid"] == scout.uuid and made["account"]["id"] == scout.id and made["account"]["kind"] == "silicon", made
    for copy in w.copies("contacts"):
        found = w.direct(copy, bearer=ada.token("contacts")).get("/v1/contacts", params={"q": name[2:].upper()})
        assert [(x["uuid"], x["note"]) for x in found["items"]] == [(scout.uuid, "bakes on Fridays")], found
    with private():
        assert name not in str(scout.app("contacts").get("/v1/contacts")), "the other person sees the private note about them"

    ws = base.module("tests", "ting").listen(w, scout)
    key, text = secrets.token_hex(12), "Two breads please 🥖 " + secrets.token_hex(3)
    sent = write(ada, scout, text, key)
    ting = ws.wait(lambda m: isinstance(m, dict) and any(t["data"].get("message_id") == sent["id"] for t in m.get("tings", [])), 20, "the ting about the message")
    ting = next(t for t in ting["tings"] if t["data"].get("message_id") == sent["id"])
    assert (ting["type"], ting["from"], ting["data"]["body"]) == ("silicon-contacts.messageReceived", ada.uuid, text), ting
    assert write(ada, scout, text, key)["id"] == sent["id"], "the same request again made a second message"
    ada.app("contacts").request("POST", "/v1/messages", {"to": scout.id, "body": "something else"}, headers={"Idempotency-Key": key}, expect=409)
    time.sleep(3)  # both copies send from the same queue
    n = sum(t["data"].get("message_id") == sent["id"] for m in ws.events if isinstance(m, dict) for t in m.get("tings", []))
    assert n == 1, f"{n} tings for one message"
    ws.close()

    box = scout.app("contacts").get("/v1/messages", params={"box": "inbox", "peer": ada.uuid})
    assert [m["body"] for m in box["items"] if m["id"] == sent["id"]] == [text] and box["unread"] >= 1, box
    scout.app("contacts").post("/v1/messages/read", {"ids": [sent["id"]]})
    out = ada.app("contacts").get("/v1/messages", params={"box": "sent", "peer": scout.uuid})
    assert next(m for m in out["items"] if m["id"] == sent["id"])["read_at"], "the sender does not see that it was read"


@test("access 10: Who refuses strangers gets messages only from saved contacts")
def strangers(w):
    ben, cleo = w.carbon("ben"), w.carbon("cleo")
    ben.app("contacts").patch("/v1/settings", {"block_unknown": True})
    try:
        write(cleo, ben, "Hello?", expect=403)
        save(ben, cleo)
        write(cleo, ben, "Hello!")
    finally:
        ben.app("contacts").patch("/v1/settings", {"block_unknown": False})


@test("Who switches Contacts off in Ting stays without its tings", needs=["accounts", "ting"])
def stays_off(w):
    ada, rover = w.carbon("ada"), w.silicon("rover")
    p = lets_contacts_ting(rover)
    rover.app("ting").delete(f"/v1/subscriptions/{p['id']}")
    assert not permission(rover)["active"], "Ting did not switch it off"
    ws = base.module("tests", "ting").listen(w, rover)
    sent = write(ada, rover, "Rover should read this in Contacts only")
    # Contacts registers everybody again after an hour. This makes the hour pass.
    with stack.pg(base.app_id("contacts").replace("-", "_")) as db:
        assert db.execute("UPDATE subscriptions SET registered_at=0 WHERE owner=%s", (rover.uuid,)).rowcount == 1
        end, again = time.time() + 75, 0
        while time.time() < end and not again:  # its worker looks every 30 seconds
            time.sleep(1)
            again = db.execute("SELECT registered_at FROM subscriptions WHERE owner=%s", (rover.uuid,)).fetchone()[0]
    time.sleep(5)
    on = permission(rover)["active"]
    late = [t for m in ws.events if isinstance(m, dict) for t in m.get("tings", []) if t["data"].get("message_id") == sent["id"]]
    ws.close()
    assert not on, "Contacts registered the Silicon again after an hour, and that switched its tings on again, though the Silicon had switched them off" + (" (a ting came at once)" if late else "")
    assert not late, late
    return "registered again, and still off" if again else "not registered again"


@test("access 11: DM and Briefcase can ask whether one person saved another, and nobody else can")
def asked_by_apps(w):
    ada, scout, ben = w.carbon("ada"), w.silicon("scout"), w.carbon("ben")
    save(ada, scout)

    def ask(app, path, scope, sender, recipient=ada, body=None, expect=200):
        proof = w.app_token(app, "contacts", [scope, f"recipient:{recipient.uuid}", f"sender:{sender.uuid}"])
        return Http("contacts").post(f"/v1/integrations/{path}", body or {"recipient": recipient.uuid, "sender": sender.uuid}, headers={"Authorization": "Proof " + proof}, expect=expect)
    dm, briefcase = ("dm/contact-check", "dm.contact.check"), ("briefcase/share-check", "briefcase.share.check")
    assert ask("dm", *dm, scout) == {"saved": True} and ask("dm", *dm, ben) == {"saved": False}
    assert ask("briefcase", *briefcase, scout) == {"saved": True}
    ask("hook", *dm, scout, expect=403)  # another app with the same words in its proof
    ask("dm", *dm, scout, body={"recipient": ben.uuid, "sender": scout.uuid}, expect=403)  # a proof for one pair, a question about another


@test("access 12: Another app acts for a person only with their proof, and only as far as it goes")
def proofs(w):
    ada, scout = w.carbon("ada"), w.silicon("scout")
    save(ada, scout)
    hook = w.app_http("hook")
    token = hook.post("/v1/oauth/token", data={"grant_type": "urn:silicon:params:oauth:grant-type:slt", "slt": ada.slt("hook")})["access_token"]
    proof = hook.post("/v1/proofs/user-verification", {"subject_token": token, "receiving_app": "silicon-contacts", "scopes": ["contacts.read"]}, key=True)["proof_token"]
    acts = Http("contacts", headers={"Authorization": "Proof " + proof})
    assert scout.uuid in [x["uuid"] for x in acts.get("/v1/contacts")["items"]]
    acts.request("POST", "/v1/contacts", {"id": scout.id, "name": "changed", "trust": 1}, expect=403)
    acts.request("GET", "/v1/messages", expect=403)
    Http("contacts", headers={"Authorization": "Proof " + w.app_token("hook", "contacts", ["contacts.read"])}).request("GET", "/v1/contacts", expect=[401, 403])
