"""Taking access away. Every backend that runs has to refuse the person, about as fast as it does today."""
import time
from st import base
from st.check import running, test
from st.net import Http, Unexpected, until
from st.people import Carbon, Work, signed

FAST = 5  # seconds. What the tests below call "at once"


def signed_in(person, apps):
    """{app: (path, token)} for each app that says how to sign in and what to ask."""
    out = {}
    for a in apps:
        d = base.definition(a)
        if d.get("sign_in") and d.get("me"):
            person.app(a).get(d["me"], expect=200)
            out[a] = (d["me"], person.token(a))
    return out


def refused_everywhere(entries, what, seconds=90):
    """Asks every copy of every app until it refuses. Fails with the list of the apps that still let the person in."""
    t0, open_, took, last = time.time(), {(a, c): v for a, v in entries.items() for c in base_copies(a)}, {}, {}
    while open_ and time.time() - t0 < seconds:
        for (a, c), (path, token, *method) in list(open_.items()):
            r = Http(base_url=f"http://{c}:8080", **signed(a, token)).c.request(method[0] if method else "GET", path)
            last[c] = r
            if r.status_code in (401, 403, 404):
                took[a] = max(took.get(a, 0), round(time.time() - t0, 1)); del open_[(a, c)]
        time.sleep(0.5)
    slow = {a: s for a, s in took.items() if s > FAST}
    text = f"{what}: refused after " + ", ".join(f"{a} {s} s" for a, s in sorted(took.items(), key=lambda x: -x[1]))
    if open_ and all(last[c].status_code >= 400 for _, c in open_):  # nobody lets the person in, but the number is wrong
        raise Unexpected(f"{what}: " + "; ".join(f"{c} answered {last[c].status_code}, expected 401 or 403 or 404: {last[c].text[:300]}" for _, c in open_) + f". {text}")
    if open_:
        raise Unexpected(f"{what}, but after {seconds} s these still let the person in: {', '.join(sorted({c for _, c in open_}))}. {text}")
    return text + (f". SLOW: {', '.join(slow)}" if slow else "")


def strict(entries):
    """Some apps say in their docs that a token of a sign-in that ended still reads until it expires (30 minutes), as today. What changes something must be refused all the same."""
    return {a: (base.definition(a)["strict"][1], v[1], base.definition(a)["strict"][0]) if base.definition(a).get("strict") else v for a, v in entries.items()}


def all_refuse(answers):
    """[(who and what, answer)]: 401 or 403 is right. Another refusal is only the wrong number, and nobody got in."""
    bad = [(what, r) for what, r in answers if r.status_code not in (401, 403)]
    let_in = [f"{what}: {r.status_code} {r.text[:120]}" for what, r in bad if r.status_code < 400]
    assert not let_in, "; ".join(let_in)
    if bad:
        raise Unexpected("; ".join(f"{what} answered {r.status_code}, expected 401 or 403: {r.text[:200]}" for what, r in bad))


def base_copies(a):
    from st.stack import copies
    return copies(a)


@test("access 28: A person is removed from the organization: no app shows it any more", needs=["accounts", "organizations", "ting"])
def removed(w):
    from importlib import import_module  # noqa: F401
    orgs = base.module("tests", "organizations")
    org = w.org()
    out = orgs.invite(w, org, Carbon("dora"), "dora")
    entries, cannot = {}, []
    for a in sorted(running() - {"accounts"}):
        d = base.definition(a)
        try:
            d.get("sign_in") and out.app(a)
        except Unexpected as e:  # say it at the end, and still test the others
            cannot.append(f"{a} doesn't take the account of an organization: {str(e)[:260]}")
            continue
        if d.get("sign_in") and d.get("org_check"):
            method, path = d["org_check"](w, out, org)
            out.app(a).request(method, path, expect=[200, 201, 204])
            entries[a] = (path, out.token(a), method)
        elif d.get("sign_in") and d.get("me"):
            out.app(a).get(d["me"], expect=200)
            entries[a] = (d["me"], out.token(a))
    orgs.act(org, "member_remove", member=out.uuid)
    said = refused_everywhere(entries, "removed from the organization")
    assert not cannot, "; ".join(cannot) + ". " + said
    return said


@test("access 29: A person removes an app's access at Accounts: that app refuses, the others go on", needs=["accounts"])
def one_app(w):
    p, apps, said = Carbon("emil"), sorted(running() - {"accounts"}), []
    for a in apps:
        entry = signed_in(p, [a])
        if entry:
            p.accounts.delete(f"/v1/me/apps/{base.app_id(a)}")
            said.append(refused_everywhere(entry, "access removed"))
    return "; ".join(x.removeprefix("access removed: refused after ") for x in said)


@test("access 30: A person signs out of an app: that sign-in ends", needs=["accounts"])
def signed_out(w):
    p = Carbon("hana")
    entries, own = signed_in(p, sorted(running() - {"accounts"})), []
    for a, (_, token) in list(entries.items()):
        if not str(token).startswith("eyJ"):  # the app has a sign-in of its own, which only the app can end
            own.append(a); del entries[a]
            continue
        r = Http("accounts", basic=(base.app_id(a), base.app_secret(a))).request("POST", "/v1/oauth/revoke", data={"token": token}, expect=200)
        assert r.json()["revoked"] is True, r.text
    return refused_everywhere(strict(entries), "signed out") + (f". Not tested here, they keep their own sign-in: {', '.join(own)}" if own else "")


@test("access 31: An account is closed: every sign-in of it ends", needs=["accounts"])
def closed(w):
    p = Carbon("fay")
    entries = signed_in(p, sorted(running() - {"accounts"}))
    entries["accounts"] = ("/v1/me", p.bearer())
    p.accounts.delete("/v1/me", {"confirm": p.id})
    return refused_everywhere(strict(entries), "account closed")


@test("access 32: A Silicon gets a new key: old sign-ins end", needs=["accounts"])
def new_key(w):
    from st.people import Silicon
    p = Silicon("gil", w.carbon("ada"))
    entries = signed_in(p, sorted(running() - {"accounts"}))
    entries["accounts"] = ("/v1/me", p.accounts.c.headers["Authorization"][7:])
    w.carbon("ada").accounts.post(f"/v1/me/silicons/{p.uuid}/stk", {}, key=True)
    Http("accounts", ip=p.ip).request("POST", "/v1/silicons/login", {"id": p.id, "stk": p.stk}, expect=401)
    return refused_everywhere(entries, "new key")


@test("access 33: No backend answers without a sign-in, or with a made-up one")
def nobody(w):
    answers = []
    for a in sorted(running()):
        path = base.definition(a).get("me") or "/v1/me"
        for h in ({}, {"Authorization": "Bearer nonsense"}, {"Authorization": "Bearer eyJhbGciOiJub25lIn0.eyJzdWIiOiJ4In0."}):
            answers.append((f"{a} GET {path} with {h or 'no sign-in'}", Http(a).c.get(path, headers=h)))
    all_refuse(answers)


@test("access 34: A sign-in for one app is refused by all others")
def other_app(w):
    p, answers = w.carbon("ada"), []
    apps = [a for a in sorted(running() - {"accounts"}) if base.definition(a).get("sign_in") and base.definition(a).get("me")]
    tokens = {a: p.token(a) for a in apps}
    for a in apps:
        for b in apps:
            if a != b:
                answers.append((f"{b} with the sign-in for {a}", Http(b, **signed(b, tokens[a])).c.get(base.definition(b)["me"])))
    all_refuse(answers)
    return f"{len(apps)} apps"
