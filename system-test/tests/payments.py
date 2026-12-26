import hashlib, hmac, json, secrets, threading, time
from st import base
from st.check import test
from st.net import Http, outside, outside_now, until

RAZORPAY = lambda: Http(base_url="https://api.razorpay.com")  # noqa: E731, the stand-in


def razorpay_says(event, payment, client, event_id=None, secret=None, expect=200):
    """Razorpay's own message about a payment, signed like the real one."""
    raw = json.dumps({"entity": "event", "event": event, "contains": ["payment"], "payload": {"payment": {"entity": payment}}, "created_at": int(time.time())}).encode()
    sig = hmac.new((secret or base.secret("payments:razorpay-webhook")).encode(), raw, hashlib.sha256).hexdigest()
    return client.request("POST", "/v1/razorpay/webhook", content=raw, expect=expect, headers={
        "Content-Type": "application/json", "X-Razorpay-Signature": sig, "x-razorpay-event-id": event_id or "evt_" + secrets.token_hex(7)}).json()


def wants_tings(w, person):
    """The person allows Payments to write to them in Ting."""
    a = w.app_http("payments")
    t = a.post("/v1/oauth/token", data={"grant_type": "urn:silicon:params:oauth:grant-type:slt", "slt": person.slt("payments")})["access_token"]
    proof = a.post("/v1/proofs/user-verification", {"subject_token": t, "receiving_app": "ting", "scopes": ["subscriptions.register"]}, key=True)["proof_token"]
    Http("ting", bearer=proof).post("/v1/subscriptions", {"app_id": "silicon-payments", "for": person.id})


def shop(w, app):
    """The server of one of our apps, which sells something."""
    return Http("payments", headers={"Authorization": "Proof " + w.app_token(app, "payments", ["payments.sell"])})


@test("Money is added: Razorpay's message comes twice and counts once", main=True, needs=["accounts", "organizations", "ting"])
def add_money(w):
    ada = w.carbon("ada")
    hers, copies = ada.app("payments"), [w.direct(c) for c in w.copies("payments")]
    wants_tings(w, ada)
    before, live = hers.get("/v1/balance")["total_cents"], base.module("tests", "ting").listen(w, ada)
    t = hers.post("/v1/topups", {"cents": 1000, "country": "IN"}, key=True)
    top, rzp = t["topup"]["id"], t["razorpay"]
    assert t["paid"] is False and (rzp["amount"], rzp["currency"]) == (106200, "INR"), f"10 dollars at 90 rupees and 18% tax are 1062.00 rupees: {rzp}"
    assert hers.get("/v1/balance")["total_cents"] == before, "money was there before anybody paid"

    # Ada pays on Razorpay's page. Its message reaches both copies at the same moment, and then once more.
    paid = RAZORPAY().post("/_test/pay", {"order_id": rzp["order_id"], "status": "authorized"})
    said, event = [], "evt_" + secrets.token_hex(7)
    both = [threading.Thread(target=lambda c=c: said.append(razorpay_says("payment.authorized", paid, c, event))) for c in copies]
    [x.start() for x in both]; [x.join() for x in both]
    assert len(said) == len(copies) and all(s.get("handled") for s in said), said
    razorpay_says("payment.authorized", paid, Http("payments"), event)
    razorpay_says("payment.captured", paid | {"status": "captured"}, Http("payments"))  # another message about the same payment
    r = hers.post(f"/v1/topups/{top}/check", {}, key=True)
    assert r["paid"] is True and r["topup"]["status"] == "paid", r
    assert hers.get("/v1/balance")["total_cents"] == before + 1000, "the payment was not counted exactly once"
    booked = [e for e in hers.get("/v1/history")["items"] if e["ref"] == top]
    assert [e["cents"] for e in booked] == [1000], booked

    def about(m):
        return [x for x in m.get("tings", []) if x["type"] == "silicon-payments.moneyAdded" and x["data"].get("topup_id", top) == top]
    live.wait(lambda m: isinstance(m, dict) and about(m), 60, "the ting that money was added")
    time.sleep(3)
    n = sum(len(about(m)) for m in live.events if isinstance(m, dict))
    live.close()
    assert n == 1, f"Ada was told {n} times"


@test("access 17: A message that Razorpay did not sign, and a payment that failed, add nothing")
def nothing_added(w):
    hers = w.carbon("gia").app("payments")  # nobody else's test spends or adds money here meanwhile
    before = hers.get("/v1/balance")["total_cents"]
    order = hers.post("/v1/topups", {"cents": 2000, "country": "IN"}, key=True)["razorpay"]["order_id"]
    made_up = {"id": "pay_madeup", "order_id": order, "amount": 212400, "currency": "INR", "status": "captured"}
    razorpay_says("payment.captured", made_up, Http("payments"), secret="somebody-else", expect=400)
    failed = RAZORPAY().post("/_test/pay", {"order_id": order, "status": "failed"})
    razorpay_says("payment.failed", failed, Http("payments"))
    assert hers.get("/v1/balance")["total_cents"] == before


@test("A Silicon buys from an app with the budget its custodian gave it, and the app is told", needs=["accounts", "organizations"])
def silicon_buys(w):
    ada, scout = w.carbon("ada"), w.silicon("scout")
    hers, its, hook = ada.app("payments"), scout.app("payments"), shop(w, "hook")
    secret, since = hook.put("/v1/apps/hook/webhook", {"url": "https://receiver.example.com/payments", "mode": "test", "rotate": True}, key=True)["secret"], outside_now()
    assert hers.post("/v1/topups", {"cents": 5000, "country": "US", "mode": "test"}, key=True)["paid"] is True
    w.carbon("ben").app("payments").request("PUT", f"/v1/budgets/{scout.id}", {"cents": 100, "mode": "test"}, expect=[403, 404], headers={"Idempotency-Key": secrets.token_hex(8)})
    hers.put(f"/v1/budgets/{scout.id}", {"cents": 2000, "approval_above_cents": 500, "mode": "test"}, key=True)

    def checkout(cents):
        return hook.post("/v1/apps/hook/checkouts", {"name": f"{cents} credits", "cents": cents, "mode": "test"}, key=True)["checkout"]["id"]
    before, small, key = its.get("/v1/balance?mode=test")["budget_left_cents"], checkout(400), secrets.token_hex(8)
    copies = [w.direct(c, bearer=scout.token("payments")) for c in w.copies("payments")]
    first = copies[0].post(f"/v1/checkouts/{small}/pay", {}, expect=200, key=key)
    again = copies[-1].post(f"/v1/checkouts/{small}/pay", {}, expect=200, key=key)  # the answer got lost, so the Silicon asks again, and reaches the other copy
    assert first["paid"] is True and again["payment"]["id"] == first["payment"]["id"], again
    # Too much for the Silicon alone: Ada decides.
    large = checkout(900)
    ask = its.post(f"/v1/checkouts/{large}/pay", {}, expect=202, key=True)["request"]
    hers.post(f"/v1/requests/{ask['id']}/answer", {"answer": "approve"}, key=True)
    assert its.get("/v1/balance?mode=test")["budget_left_cents"] == before - 1300

    sold = {p["id"]: p for p in hook.get("/v1/apps/hook/payments?mode=test")["items"] if p["checkout_id"] in (small, large)}
    assert sorted(p["cents"] for p in sold.values()) == [400, 900] and {p["buyer"] for p in sold.values()} == {scout.uuid}, sold
    shop(w, "remind").request("GET", "/v1/apps/hook/payments?mode=test", expect=[401, 403])  # another app sees nothing of it

    def told():
        out = {}
        for r in outside("receiver.example.com", since):
            if r["path"] != "/payments":  # Commit and Remind send their messages to the same made-up server
                continue
            h = r["headers"]
            sig = hmac.new(secret.encode(), f"{h['x-payments-timestamp']}.{r['body']}".encode(), hashlib.sha256).hexdigest()
            assert h["x-payments-signature"] == "v1=" + sig, "the message to the app has a wrong signature"
            b = json.loads(r["body"])
            if b["type"] == "payment.paid" and b["data"]["payment"]["id"] in sold:
                out.setdefault(b["data"]["payment"]["id"], set()).add(h.get("x-payments-event-id") or b["event_id"])
        return out if len(out) == 2 else None
    assert all(len(events) == 1 for events in until("Hook's server is told about both payments", told, 60).values())


@test("The money of an organization: owners manage it, members spend what they were given", needs=["organizations"])
def organization(w):
    org = w.org()
    boss, member = org["owner"].app("payments"), org["member"].app("payments")
    assert boss.get("/v1/me")["org"] == {"org_id": org["org_id"], "name": org["name"], "admin": True}
    boss.post("/v1/topups", {"cents": 3000, "country": "US", "mode": "test"}, key=True)
    boss.put(f"/v1/budgets/{org['member'].uuid}", {"cents": 700, "mode": "test"}, key=True)
    seen = member.get("/v1/balance?mode=test")
    assert seen["view"] == "budget" and seen["budget_left_cents"] == 700 and seen["pays_from"]["org_id"] == org["org_id"], seen
    member.request("PUT", f"/v1/budgets/{org['member'].uuid}", {"cents": 99_000, "mode": "test"}, expect=403, headers={"Idempotency-Key": secrets.token_hex(8)})
    assert org["member"].uuid in [m["uuid"] for m in boss.get("/v1/org/members")["items"]]


@test("access 18: Only the authors of an app see what it sold. Payments asks Apps who they are", needs=["apps"])
def authors(w):
    owner = base.module("apps", "apps").owner().app("payments")
    assert "hook" in [a["app_id"] for a in owner.get("/v1/apps")["items"]]
    owner.get("/v1/apps/hook/payments?mode=test")
    w.carbon("ben").app("payments").request("GET", "/v1/apps/hook/payments?mode=test", expect=[403, 404])
