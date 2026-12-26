import secrets
from st.check import test
from st.net import Http, Ws, until


def send(w, app, to, kind, data, key=None):
    """Sends a ting the way one of our backends does it."""
    token = w.app_token(app, "ting", ["tings.send"])
    return Http("ting", bearer=token).post("/v1/tings", {"type": kind, "for": to, "key": key or secrets.token_hex(8), "data": data, "metadata": {}})


def listen(w, person, copy=None):
    s = Ws("ting", "/v1/ws?protocol=v1", base_url=f"http://{copy}:8080".replace("http", "ws") if copy else None)
    s.wait(lambda m: m.get("op") == "ready", 10, "Ting's greeting")
    s.send({"op": "register", "request_id": "r1", "session_token": person.token("ting")})
    s.wait(lambda m: m.get("op") == "registered", 10, "the answer to register")
    return s


def allow(w, app, person):
    """The person lets an app notify them. The app asks with a proof for exactly this person."""
    t = w.app_http(app).post("/v1/oauth/token", None, data={"grant_type": "urn:silicon:params:oauth:grant-type:slt", "slt": person.slt(app)})["access_token"]
    proof = w.app_http(app).post("/v1/proofs/user-verification", {"subject_token": t, "receiving_app": "ting", "scopes": ["subscriptions.register"]}, key=True)["proof_token"]
    return Http("ting", bearer=proof).post("/v1/subscriptions", {"app_id": app, "for": person.id})


def add_type(w, app, kind):
    token = w.app_token(app, "ting", ["types.manage"])
    Http("ting", bearer=token).post(f"/v1/apps/{app}/types", {"type": kind, "description": "made by the system test", "schema": {"type": "object"}})


@test("A ting is sent and received live, and stays in the inbox", main=True)
def live(w):
    scout = w.silicon("scout")
    add_type(w, "hook", "hook.systemTest")
    allow(w, "hook", scout)
    s = listen(w, scout)
    text = "hello " + secrets.token_hex(4)
    r = send(w, "hook", scout.id, "hook.systemTest", {"text": text})
    s.wait(lambda m: m.get("op") == "tings" and any(t["data"].get("text") == text for t in m["tings"]), 10, "the ting")
    s.close()
    box = scout.app("ting").get("/v1/inbox")
    assert any(t["id"] == r["id"] for t in box["items"]), box


@test("Tings reach somebody who listens at the other copy, in order and once")
def across(w):
    scout = w.silicon("scout")
    copies = w.copies("ting")
    listeners = [listen(w, scout, c) for c in copies]
    run = secrets.token_hex(4)
    for i in range(20):
        send(w, "hook", scout.id, "hook.systemTest", {"run": run, "n": i})
    for c, s in zip(copies, listeners):
        def got():
            return [t["data"]["n"] for m in s.events if m.get("op") == "tings" for t in m["tings"] if t["data"].get("run") == run]
        until(f"20 tings at {c}", lambda: len(got()) >= 20, 15)
        assert got() == list(range(20)), f"{c} got them in this order: {got()}"
        s.close()


@test("The same ting sent twice counts once")
def once(w):
    scout, key, text = w.silicon("scout"), secrets.token_hex(8), secrets.token_hex(4)
    a = send(w, "hook", scout.id, "hook.systemTest", {"text": text}, key)
    b = send(w, "hook", scout.id, "hook.systemTest", {"text": text}, key)
    assert a["id"] == b["id"], (a, b)
    assert sum(t["id"] == a["id"] for t in scout.app("ting").get("/v1/inbox")["items"]) == 1


@test("access 23: An app that nobody allowed can't send, and nobody reads another inbox")
def refused(w):
    ben = w.carbon("ben")
    token = w.app_token("remind", "ting", ["tings.send"])
    Http("ting", bearer=token).request("POST", "/v1/tings", {"type": "hook.systemTest", "for": ben.id, "key": secrets.token_hex(8), "data": {}, "metadata": {}}, expect=[400, 403, 404, 409, 422])
    Http("ting").request("GET", "/v1/inbox", expect=401)
