from st.check import test
from st.net import Http, Unexpected, until


@test("A person signs up with an email code, creates a Silicon, and both sign in", main=True)
def sign_up(w):
    ada, scout = w.carbon("ada"), w.silicon("scout")
    assert ada.me["kind"] == "carbon"
    assert scout.accounts.get("/v1/me")["custodian"]["uuid"] == ada.uuid


@test("A sign-in made at one copy counts at the other")
def both_copies(w):
    token = w.silicon("scout").accounts.c.headers["Authorization"][7:]
    for c in w.copies("accounts"):
        w.direct(c, bearer=token).get("/v1/me", expect=200)


@test("access 1: Signing out ends a sign-in at once, at both copies")
def sign_out(w):
    ben = w.carbon("ben")
    token = ben.bearer()
    for c in w.copies("accounts"):
        w.direct(c, bearer=token).get("/v1/me", expect=200)
    s = Http("accounts", bearer=token, ip=ben.ip)
    sessions = s.get("/v1/me/sessions")
    items = sessions.get("items") or sessions.get("sessions")
    mine = next(x for x in items if x.get("current"))
    s.delete(f"/v1/me/sessions/{mine['id']}")
    for c in w.copies("accounts"):
        w.direct(c, bearer=token).request("GET", "/v1/me", expect=401)


@test("access 2: A wrong code and somebody else's token are refused")
def refused(w):
    h = Http("accounts", ip="198.51.100.9")
    h.request("GET", "/v1/me", expect=401)
    h.request("POST", "/v1/silicons/login", {"id": w.silicon("scout").id, "stk": "stk-000000000000"}, expect=401)
    h.request("POST", "/v1/internal/apps/sync", {"apps": []}, headers={"Authorization": "Bearer wrong"}, expect=401)


@test("Both addresses publish the same keys")
def keys(w):
    a = Http("accounts").get("/.well-known/jwks.json")
    b = Http(base_url="https://accounts.teamofsilicons.com").get("/.well-known/jwks.json")
    assert a == b and a["keys"]
    d = Http("accounts").get("/.well-known/openid-configuration")
    assert d["issuer"] == "https://accounts.teamofsilicons.com", d["issuer"]
    assert d["token_endpoint"].startswith("https://backend.accounts.teamofsilicons.com/"), d["token_endpoint"]
