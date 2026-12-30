import base64, hashlib, secrets, struct, threading, urllib.parse, zlib
from st.check import test
from st.net import Http

SITE = "https://tool.example.com"


def png():
    """A picture of one pixel, with a color of its own."""
    def part(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
    return b"\x89PNG\r\n\x1a\n" + part(b"IHDR", struct.pack(">IIBBBBB", 1, 1, 8, 2, 0, 0, 0)) + part(b"IDAT", zlib.compress(b"\0" + secrets.token_bytes(3))) + part(b"IEND", b"")


def change(http, i, path="", method="PATCH", **fields):
    now = http.get(f"/v1/interfaces/{i}")["interface"]["revision"]
    return http._call(method, f"/v1/interfaces/{i}{path}", {"revision": now, **fields}, key=True)


def sign_in_through(person, i, secret, apps=None):
    """What a browser and the interface's own server do when somebody signs in through an interface."""
    verifier, state = secrets.token_urlsafe(48), secrets.token_urlsafe(12)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    flow = person.accounts.post("/v1/interface-auth/flows", {"interface_id": i, "redirect_uri": SITE + "/callback", "state": state, "code_challenge": challenge, "code_challenge_method": "S256"})
    assert flow["consent_required"] is True, "an interface that nobody checked must ask the person"
    back = person.accounts.post(f"/v1/interface-auth/flows/{flow['flow_id']}/decision", {"approve": True})["redirect_to"]
    q = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(back).query))
    assert back.startswith(SITE + "/callback?") and q["state"] == state, back
    server = Http("accounts", ip="198.51.100.1")
    asked = {"interface_id": i, "grant_type": "authorization_code", "code": q["code"], "redirect_uri": SITE + "/callback", "code_verifier": verifier}
    server.request("POST", "/v1/interface-auth/token", asked | {"client_secret": "sif_secret_wrong"}, expect=401, headers={"Idempotency-Key": secrets.token_hex(8)})
    return flow, server.post("/v1/interface-auth/token", asked | {"client_secret": secret}, key=True)


@test("An interface is created, gets a logo, is published, and a person signs in through it", main=True, needs=["accounts", "organizations"])
def main_path(w):
    ada, ben, i = w.carbon("ada"), w.carbon("ben"), "tool-" + secrets.token_hex(4)
    hers, copies = ada.app("interfaces"), [w.direct(c, bearer=ada.token("interfaces")) for c in w.copies("interfaces")]
    made = hers.post("/v1/interfaces", {"interface_id": i, "name": f"Tool {i}", "app_ids": ["silicon-contacts"]}, key=True)
    secret = made["interface_secret"]
    assert made["interface"]["creators"][0]["uuid"] == ada.uuid and made["interface"]["published"] is False, made

    # The logo goes in at one copy and comes out at every copy, for Ada only as long as nothing is published.
    logo = png()
    up = copies[0].request("POST", f"/v1/interfaces/{i}/uploads?category=image", content=logo, expect=200, headers={"Content-Type": "image/png", "X-Filename": "logo.png", "Idempotency-Key": secrets.token_hex(8)}).json()["upload"]
    where = urllib.parse.urlsplit(up["url"])
    assert f"{where.scheme}://{where.netloc}" == "https://backend.interfaces.teamofsilicons.com" and up["sha256"] == hashlib.sha256(logo).hexdigest(), up
    assert all(c.request("GET", where.path, expect=200).content == logo for c in copies), "a copy gives another logo"
    Http("interfaces").request("GET", where.path, expect=[401, 403, 404])
    change(hers, i, description="Made by the system test", logo_url=up["url"], platforms=["web"], website_url=SITE, redirect_uris=[SITE + "/callback"], allowed_origins=[SITE])
    change(hers, i, "/publish", "POST")
    found = [x for x in Http("interfaces", ip=ben.ip).get(f"/v1/interfaces?q={i}")["interfaces"] if x["interface_id"] == i]
    assert found and found[0]["logo_url"] == up["url"] and Http("interfaces").request("GET", where.path, expect=200).content == logo

    # Accounts knows it too, and shows it on the sign-in page.
    shown = Http("accounts", ip=ben.ip).get(f"/v1/interface-auth/{i}/info")
    assert (shown["name"], shown["logo_url"]) == (f"Tool {i}", up["url"]), shown
    flow, signed = sign_in_through(ben, i, secret)
    assert [a["app_id"] for a in flow["apps"]] == ["silicon-contacts"] and signed["account"]["uuid"] == ben.uuid, signed
    # The interface got a token for Contacts, in Ben's name. Our services take it like one of Contacts itself.
    contacts = signed["apps"]["silicon-contacts"]["access_token"]
    Http("organizations", bearer=contacts).get("/v1/integrations/silicon-contacts/me")
    Http("interfaces", bearer=contacts).request("GET", "/v1/me", expect=401)  # and it opens nothing else

    def active():
        return Http("accounts", ip="198.51.100.1").post("/v1/interface-auth/introspect", {"interface_id": i, "client_secret": secret, "refresh_token": signed["refresh_token"]})["active"]
    assert active() is True
    hers.delete(f"/v1/interfaces/{i}", {"interface_id": i, "revision": hers.get(f"/v1/interfaces/{i}")["interface"]["revision"]}, key=True)
    assert active() is False, "the interface is deleted, and Ben's sign-in through it still works"
    Http("organizations", bearer=contacts).request("GET", "/v1/integrations/silicon-contacts/me", expect=[401, 403])


@test("An invited creator may work on an interface, and two answers at once count once", needs=["accounts"])
def invited(w):
    ada, ben, eve, i = w.carbon("ada"), w.carbon("ben"), w.carbon("eve"), "team-" + secrets.token_hex(4)
    hers, his = ada.app("interfaces"), ben.app("interfaces")
    hers.post("/v1/interfaces", {"interface_id": i, "name": "Together", "app_ids": ["silicon-contacts"]}, key=True)
    his.request("GET", f"/v1/interfaces/{i}", expect=[403, 404])
    invite = hers.post(f"/v1/interfaces/{i}/invites", {"target": ben.id}, key=True)["invite"]["id"]
    assert invite in [x["id"] for x in his.get("/v1/me")["invites"]]
    eve.app("interfaces").request("POST", f"/v1/invites/{invite}/accept", {}, expect=[403, 404], headers={"Idempotency-Key": secrets.token_hex(8)})
    yes = [threading.Thread(target=lambda c=c: w.direct(c, bearer=ben.token("interfaces")).request("POST", f"/v1/invites/{invite}/accept", {}, headers={"Idempotency-Key": secrets.token_hex(8)})) for c in w.copies("interfaces")]
    [t.start() for t in yes]; [t.join() for t in yes]
    assert [c["uuid"] for c in his.get(f"/v1/interfaces/{i}")["interface"]["creators"]] == [ada.uuid, ben.uuid]
    change(his, i, description="Written by Ben")
    assert hers.get(f"/v1/interfaces/{i}")["interface"]["description"] == "Written by Ben"


@test("access 15: With a new secret, sign-ins through an interface end and the old secret is refused", needs=["accounts"])
def new_secret(w):
    ada, i = w.carbon("ada"), "keys-" + secrets.token_hex(4)
    hers = ada.app("interfaces")
    old = hers.post("/v1/interfaces", {"interface_id": i, "name": "Keys", "app_ids": ["silicon-contacts"]}, key=True)["interface_secret"]
    change(hers, i, description="Made by the system test", platforms=["web"], website_url=SITE, redirect_uris=[SITE + "/callback"], allowed_origins=[SITE])
    _, signed = sign_in_through(ada, i, old)  # its creator may sign in before it is published
    ask = lambda secret, expect: Http("accounts", ip="198.51.100.2").request("POST", "/v1/interface-auth/introspect", {"interface_id": i, "client_secret": secret, "refresh_token": signed["refresh_token"]}, expect=expect)
    assert ask(old, 200).json()["active"] is True
    new = change(hers, i, "/rotate-secret", "POST")["interface_secret"]
    assert new != old and ask(new, 200).json()["active"] is False
    ask(old, 401)
