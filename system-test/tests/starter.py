import secrets, threading
from st import base
from st.check import test
from st.net import Http, private

API = "/api/v1"


def at(person, copy=None):
    """Starter, signed in as this person, through the door or at one copy."""
    return person.app("starter", base_url=copy and f"http://{copy}:8080")


@test("A small repository is published, lies in Briefcase, and anybody can fetch it", main=True, needs=["accounts", "briefcase"])
def published(w):
    ada, eve = w.carbon("ada"), w.carbon("eve")
    app, copies, tag = base.module("apps", "starter"), w.copies("starter"), secrets.token_hex(3)
    one, two, anybody = at(ada, copies[0]), at(ada, copies[-1]), Http("starter")
    name = "s.garden-" + tag
    commit, packed = app.bundle({"README.md": f"# Garden {tag} 🌱\n", "silicon.yaml": app.YAML})
    one.post(f"{API}/starters", {"id": name, "name": "Garden", "description": "A small one", "yaml": app.YAML}, expect=201)
    at(eve).request("POST", f"{API}/starters/{name}/push", {"commit": commit, "bundle_base64": packed, "yaml": app.YAML}, expect=403)
    one.post(f"{API}/starters/{name}/push", {"commit": commit, "bundle_base64": packed, "yaml": app.YAML})
    assert "README.md" in str(two.get(f"{API}/starters/{name}/files")), "the other copy does not see the files"

    # The same order at both copies at once, as after a lost answer, is one release.
    order, key, answers = {"selector": "latest", "version": "1.0", "notes": "First"}, "release-" + secrets.token_hex(8), []
    both = [threading.Thread(target=lambda h=h: answers.append(h.request("POST", f"{API}/starters/{name}/publish", order, headers={"Idempotency-Key": key}))) for h in (one, two)]
    [t.start() for t in both]; [t.join() for t in both]
    first = one.post(f"{API}/starters/{name}/publish", order, key=key)
    assert first["version"] == "1.0" and first["commit"] == commit, first
    assert all(a.status_code != 200 or a.json() == first for a in answers), [a.text for a in answers]
    assert len(anybody.get(f"{API}/starters/{name}/versions")) == 1

    got = Http(base_url=two.base).get(f"{API}/starters/{name}/archive?ref=1.0")
    assert got["commit"] == commit and got["bundle_base64"] == packed, "other bytes came back"
    path = f"apps/starter/starters/{ada.uuid}/{name}/1.0"
    files = ada.app("briefcase").get("/api/v1/entries", params={"path": path})["items"]
    assert [f["name"] for f in files] == ["starter.git.bundle"], files
    link = Http("briefcase").get(f"/api/v1/public/{ada.uuid}/{path}/starter.git.bundle")
    assert link["id"] == files[0]["id"], link


@test("A Silicon publishes a block. A private one is only for its owner", needs=["accounts", "briefcase"])
def blocks(w):
    ada, scout, tag = w.carbon("ada"), w.silicon("scout"), secrets.token_hex(3)
    its, text = at(scout), f"# Be kind {tag}"
    for name, visibility in (("g.kind-" + tag, "public"), ("g.secret-" + tag, "private")):
        its.post(f"{API}/blocks", {"id": name, "description": "How to be", "text": text, "visibility": visibility}, expect=201, key=True)
        for copy in w.copies("starter"):
            assert text in at(scout, copy).request("GET", f"{API}/blocks/{name}/content", expect=200).text
            for other in (at(ada, copy), Http(base_url=f"http://{copy}:8080")):
                other.request("GET", f"{API}/blocks/{name}/content", expect=200 if visibility == "public" else 404)
                listed = name in other.request("GET", f"{API}/blocks", expect=200).text
                if visibility == "public":
                    assert listed, f"{name} is not in the list"
                else:
                    with private():
                        assert not listed


@test("access 20: Signing out at one copy counts at the other", needs=["accounts"])
def sign_out(w):
    ada, me = w.carbon("ada"), base.definition("starter")["me"]
    ada.forget("starter")
    one, two = (at(ada, c) for c in (w.copies("starter")[0], w.copies("starter")[-1]))
    two.request("GET", me, expect=200)
    one.post("/auth/logout", {})
    two.request("GET", me, expect=401)
    ada.forget("starter")
