import base64, hashlib, secrets, time
from st import base
from st.check import test
from st.net import Http, until

made = base.module("apps", "apps")


def new_app(person, name="kite", **more):
    app_id = f"{name}-{secrets.token_hex(4)}"
    r = person.app("apps").post("/v1/apps", {"app_id": app_id, "name": name.title(), "organization_id": None} | more, key=True)
    return app_id, r["app_secret"]


def signed_by_us(resolved):
    """Checks the signature the way the command line does: with the public key that Apps shows, over a text with the hash of the package."""
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
    s, keys = resolved["signature"], Http("apps").get("/.well-known/silicon-apps-keys.json")["keys"]
    key = next(k for k in keys if k["key_id"] == s["key_id"] and k["status"] != "revoked")
    m = s["manifest"]
    text = "silicon-apps-release-v1\n" + "".join(f"{n}={m[n]}\n" for n in ("app_id", "target", "version", "channel", "sha256", "size", "release_id")) + "install_script_sha256=none\n"
    Ed25519PublicKey.from_public_bytes(base64.b64decode(key["public_key"])).verify(base64.b64decode(s["signature"]), text.encode())  # raises when it is wrong
    return m


@test("A person makes and publishes an app, somebody else finds, downloads and uses it", main=True, needs=["accounts"])
def main_path(w):
    ada, ben = w.carbon("ada"), w.carbon("ben")
    hers, his = ada.app("apps"), ben.app("apps")
    app_id, secret = new_app(ada)
    his.get(f"/v1/apps/{app_id}", expect=[403, 404])  # a draft is hers alone
    packages = {t: made.package(app_id, t, content=secrets.token_bytes(200_000)) for t in ("linux-x86_64", "macos-aarch64")}
    made.release(hers, app_id, packages)
    made.describe(hers, app_id, "Kite", "https://kite.example.com")
    hers.post(f"/v1/apps/{app_id}/publish", {}, key=True)

    assert app_id in [a["app_id"] for a in his.get("/v1/apps", params={"q": app_id})["items"]], "the search does not find the app"
    for target, data in packages.items():
        found = his.get(f"/v1/apps/{app_id}/resolve", params={"target": target})
        m = signed_by_us(found)
        assert (m["app_id"], m["target"], m["sha256"], m["size"]) == (app_id, target, hashlib.sha256(data).hexdigest(), len(data)), m
        for copy in w.copies("apps"):
            got = w.direct(copy, bearer=ben.token("apps")).request("GET", found["download_path"], expect=200).content
            assert got == data, f"{copy} sends another package"

    # Accounts knows the new app by now: Ben can sign in to it, and only its own secret takes the sign-in.
    form = {"grant_type": "urn:silicon:params:oauth:grant-type:slt"}
    slt = until("Accounts knows the new app", lambda: ben.slt(app_id), 30)
    Http("accounts", basic=(app_id, "sa_app_wrong_" + "x" * 32)).request("POST", "/v1/oauth/token", data=form | {"slt": slt}, expect=401)
    token = Http("accounts", basic=(app_id, secret)).post("/v1/oauth/token", data=form | {"slt": ben.slt(app_id)})["access_token"]
    assert Http("accounts", bearer=token).get("/v1/userinfo")["sub"] == ben.uuid
    his.request("PATCH", f"/v1/apps/{app_id}", {"tagline": "taken over"}, expect=[403, 404], headers={"Idempotency-Key": secrets.token_hex(8)})


@test("access 35: An organization's app is seen by its members only", needs=["organizations"])
def organization(w):
    org = w.org()
    method, path = base.definition("apps")["org_check"](w, org["member"], org)
    assert org["member"].app("apps").request(method, path, expect=200).json()["organization_id"] == org["org_id"]
    w.carbon("ben").app("apps").request(method, path, expect=[403, 404])
    Http("apps").request(method, path, expect=[401, 403, 404])
    # Somebody from outside can't be let in by mistake: Organizations says who belongs to it.
    grant = {"grants": [{"subject": {"type": "account", "id": w.carbon("ben").uuid}, "permissions": ["read"]}]}
    org["owner"].app("apps").request("PUT", path + "/organization-access", grant, expect=[400, 403, 422], headers={"Idempotency-Key": secrets.token_hex(8)})


@test("access 36: Ting lets the owner of an app make a kind of ting, and nobody else", needs=["ting"])
def authors(w):
    kind = lambda: {"type": "hook.made" + secrets.token_hex(4), "description": "made by the system test", "schema": {"type": "object"}}  # noqa: E731
    made.owner().app("ting").post("/v1/apps/hook/types", kind())
    w.carbon("ben").app("ting").request("POST", "/v1/apps/hook/types", kind(), expect=[403, 404])


@test("A change at one copy is seen live at the other, directly and through Ting", needs=["ting"])
def live(w):
    ada, took = w.carbon("ada"), []
    app_id, _ = new_app(ada, "live")
    first, last = w.copies("apps")[0], w.copies("apps")[-1]
    for transport in ("direct", "ting"):
        view = w.direct(last, bearer=ada.token("apps")).sse(f"/v1/apps/{app_id}/events/stream?transport={transport}")
        time.sleep(1)
        t, words = time.time(), "changed " + secrets.token_hex(4)
        w.direct(first, bearer=ada.token("apps")).patch(f"/v1/apps/{app_id}", {"tagline": words}, key=True)
        view.wait(lambda e: e["event"] == "app.details_changed", 10, f"the change ({transport})")
        took.append(f"{transport} {time.time() - t:.1f} s")
        view.close()
    return ", ".join(took)


@test("Two visitors who are not signed in don't use up each other's requests")
def visitors(w):
    def left(ip):
        r = Http("apps", ip=ip).request("GET", "/v1/apps", params={"limit": 1}, expect=200)
        return int(next(v for k, v in r.headers.items() if k.lower() in ("ratelimit-remaining", "x-ratelimit-remaining")))
    a, b = f"13.1.{secrets.randbelow(250)}.7", f"13.2.{secrets.randbelow(250)}.7"
    before = left(a)
    for _ in range(10):
        left(b)
    # The copies may count apart, so that each has seen some of them. One more of the first visitor's own is fine.
    assert left(a) >= before - 2, f"10 requests of one visitor were counted for another: {before} left, then {left(a)}"
