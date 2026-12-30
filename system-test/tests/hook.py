import base64, hashlib, hmac, json, time, uuid
from st import base
from st.check import test
from st.net import Http, allowed, private, until

API = "/api/v3"


def new_hook(silicon, name="stripe"):
    return silicon.app("hook").post(f"{API}/silicons/{silicon.uuid}/hooks", {"name": name}, expect=201, key=True)


def provider_sends(hook, body, secret=None, url=None):
    """What Stripe or GitHub would do: a signed POST from an address of its own (Standard Webhooks)."""
    raw, id_, at = json.dumps(body).encode(), "msg_" + uuid.uuid4().hex, str(int(time.time()))
    mac = hmac.new((secret or hook["signing_secret"]).encode(), f"{id_}.{at}.".encode() + raw, hashlib.sha256).digest()
    r = Http("hook", ip="198.51.100.77").post(url or hook["endpoint_url"], content=raw, expect=200, headers={
        "Content-Type": "application/json", "webhook-id": id_, "webhook-timestamp": at, "webhook-signature": "v1," + base64.b64encode(mac).decode()})
    assert r["status"] == "webhook.ok", r


def events(client, silicon, hook, kind="events"):
    return client.get(f"{API}/silicons/{silicon.uuid}/hooks/{hook['id']}/{kind}")["items"]


@test("A webhook arrives, and the Silicon and its custodian hear of it through Ting", main=True, needs=["accounts", "ting"])
def webhook(w):
    ada, scout = w.carbon("ada"), w.silicon("scout")
    mine, hers = scout.app("hook"), ada.app("hook")
    assert mine.get(f"{API}/delivery") == {"enabled": True, "transport": "ting"}
    # The Silicon lets Hook write to it, and says in Ting that these must always arrive. Its custodian wants copies.
    sub = mine.post(f"{API}/delivery/recipient")
    scout.app("ting").put(f"/v1/subscriptions/{sub['ting_subscription_id']}/required-delivery", {"enabled": True})
    assert hers.post(f"{API}/silicons/{scout.uuid}/delivery/subscription")["receiving"] is True
    listen = base.module("tests", "ting").listen
    live = {"scout": listen(w, scout), "ada": listen(w, ada)}

    hook = new_hook(scout)
    assert hook["endpoint_url"].startswith("https://backend.hook.teamofsilicons.com/silicon/"), hook["endpoint_url"]
    paid = {"type": "invoice.paid", "amount": 4200, "note": "für Ada ✓"}
    provider_sends(hook, paid)

    def about_it(m):
        return [t for t in m.get("tings", []) if t["type"] == "hook.webhookReceived" and t["data"]["data"]["metadata"]["hook_id"] == hook["id"]]
    ref = None
    for who, ws in live.items():
        ting = about_it(ws.wait(lambda m: isinstance(m, dict) and about_it(m), 20, f"the ting for {who}"))[0]
        d = ting["data"]["data"]
        assert d["sender"] == "stripe" and d["metadata"]["silicon"]["uuid"] == scout.uuid, d
        with private():
            assert "4200" not in json.dumps(ting), "the content of the webhook must stay in Hook"
        ref = d["metadata"]
    # Both open the event at Hook, each with their own sign-in, and see exactly what the sender sent.
    for client in (mine, hers):
        e = client.get(f"{API}/silicons/{scout.uuid}/events/{ref['id']}")
        assert json.loads(e["request"]["body"]) == paid and e["request"]["method"] == "POST", e
        assert e["request"]["remote_ip"] == "198.51.100.77", f"Hook saw the wrong sender: {e['request']['remote_ip']}"
    until("Hook knows that Ting has it", lambda: mine.get(f"{API}/silicons/{scout.uuid}/events/{ref['id']}/publication")["state"] == "accepted_by_ting")
    time.sleep(3)  # two copies of Hook send from the same queue
    for who, ws in live.items():
        n = sum(len(about_it(m)) for m in ws.events if isinstance(m, dict))
        assert n == 1, f"{who} got the same webhook {n} times"
        ws.close()


@test("access 13: A forged webhook is kept away from the Silicon")
def forged(w):
    scout = w.silicon("scout")
    hook = new_hook(scout, "github")
    provider_sends(hook, {"forged": True}, secret="v1.somebody-else")
    blocked = until("the request is in the blocked list", lambda: events(scout.app("hook"), scout, hook, "blocked-requests"))
    with private():
        assert events(scout.app("hook"), scout, hook) == []
    with allowed():
        assert [b["reason_code"] for b in blocked] == ["signature_mismatch"], blocked


@test("access 14: Only who has access sees a Silicon's hooks")
def access(w):
    ada, ben, scout = w.carbon("ada"), w.carbon("ben"), w.silicon("scout")
    path = f"{API}/silicons/{scout.uuid}/hooks"
    hook = new_hook(scout, "shop")
    ben.app("hook").get(path, expect=[403, 404])
    ada.app("hook").put(f"{API}/silicons/{scout.uuid}/access/{ben.id}", {"level": "view"})
    assert hook["id"] in [h["id"] for h in ben.app("hook").get(path)["items"]]
    ben.app("hook").post(path, {"name": "not allowed"}, expect=403, key=True)
    ada.app("hook").delete(f"{API}/silicons/{scout.uuid}/access/{ben.uuid}")
    ben.app("hook").get(path, expect=[403, 404])
    Http("hook").get(path, expect=401)


@test("A Silicon changes its id: Hook hears it from Accounts, and the old webhook address goes on working")
def new_id(w):
    ada, drifter = w.carbon("ada"), w.silicon("drifter")
    hook, old = new_hook(drifter, "mailer"), drifter.id
    drifter.id = old + "-2"
    ada.accounts.post(f"/v1/me/silicons/{drifter.uuid}/id", {"id": drifter.id}, key=True)

    def known_as():
        return next(s["silicon"]["id"] for s in ada.app("hook").get(f"{API}/silicons")["items"] if s["silicon"]["uuid"] == drifter.uuid)
    until("Hook knows the new id", lambda: known_as() == drifter.id, 30)
    provider_sends(hook, {"via": "the address with the old id"})
    provider_sends(hook, {"via": "the address with the new id"}, url=hook["endpoint_url"].replace(old, drifter.id))
    assert len(until("both arrived", lambda: (lambda x: x if len(x) == 2 else None)(events(drifter.app("hook"), drifter, hook)))) == 2
