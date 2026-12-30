import secrets, time
from st.check import test
from st.net import Unexpected, until
from st.people import Work


def make_org(w, name, owner):
    """An organization with an owner and one more member who was invited and accepted."""
    org_id = f"{name}-{secrets.token_hex(3)}"
    o = owner.app("organizations")
    made = o.post("/v1/orgs", {"org_id": org_id, "name": name.title(), "handle": "founder"}, key=True)
    boss = Work(owner, made["work_account"])
    org = {"org_id": org_id, "owner": boss, "name": name.title()}
    org["member"] = invite(w, org, w.carbon("cleo"), "cleo")
    return org


def act(org, action, by=None, **fields):
    return (by or org["owner"]).app("organizations").post(f"/v1/orgs/{org['org_id']}/actions", {"action": action, **fields}, key=True)


def invite(w, org, person, handle):
    i = act(org, "invite", target=person.email, handle=handle)
    p = person.app("organizations")
    invites = until("the invitation is there", lambda: [x for x in p.get("/v1/me")["invites"] if x["org_id"] == org["org_id"]])
    r = p.post(f"/v1/invites/{invites[0]['id']}/accept", {}, key=True)
    return Work(person, r["work_account"])


@test("A person creates an organization, invites somebody, who accepts and sees it", main=True)
def org(w):
    o = w.org()
    seen = o["member"].app("organizations").get(f"/v1/orgs/{o['org_id']}")
    assert {o["owner"].uuid, o["member"].uuid} <= {m["uuid"] for m in seen["members"]}, seen["members"]


@test("access 16: Somebody from outside can't see the organization")
def outsider(w):
    w.carbon("ben").app("organizations").request("GET", f"/v1/orgs/{w.org()['org_id']}", expect=[403, 404])


@test("A change at one copy reaches a live view at the other", needs=["ting"])
def live(w):
    o = w.org()
    token = o["owner"].token("organizations")  # a simple member does not see teams of others
    views = [w.direct(c, bearer=token).sse(f"/v1/orgs/{o['org_id']}/events") for c in w.copies("organizations")]
    for v in views:
        v.wait(lambda e: e["event"] == "ready", 15, "the start of the live view")
    took = []
    for turn in range(3):
        t, before = time.time(), [len(v.events) for v in views]
        act(o, "team_create", name="Design " + secrets.token_hex(2), description="made by the test")
        for v, n in zip(views, before):
            until("the live view hears of the new team", lambda: any(e["event"] == "refresh" for e in v.events[n:]), 30)
        took.append(round(time.time() - t, 1))
    [v.close() for v in views]
    assert max(took) < 3, f"the live view hears of a change after {took} s. It has to be about at once"
    return f"after {took} s"


@test("An organization's own Silicon signs in with its own key")
def org_silicon(w):
    from st.net import Http
    o = w.org()
    r = act(o, "silicon_create", handle="helper" + secrets.token_hex(2), display_name="Helper", teams=[])
    a, stk = r.get("account") or r["silicon"], r.get("stk") or r["account"]["stk"]
    Http("accounts", ip="198.51.100.4").post("/v1/silicons/login", {"id": a["id"], "stk": stk})
