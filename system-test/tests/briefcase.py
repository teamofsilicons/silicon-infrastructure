import hashlib, os, secrets, uuid
from st.check import test
from st.net import TLS, Http, allowed, until

API = "/api/v1"


def store(person, name, data, http=None, **fields):
    """Uploads a file into the person's drive. A name that is there already gets a new version."""
    data = data if isinstance(data, bytes) else data.encode()
    kind = "text/markdown" if name.endswith(".md") else "application/octet-stream"
    return (http or person.app("briefcase")).post(f"{API}/uploads", data=fields, files={"file": (name, data, kind)}, expect=201, key=True)


def read(http, entry, expect=200, **headers):
    r = http.request("GET", f"{API}/entries/{entry['id']}/content", expect=expect, headers=headers)
    return r.content if r.status_code < 300 else None


def acting(w, app, person, scope):
    """An app that acts for the person. Accounts gives it a proof for one thing (docs/obo.md of Briefcase)."""
    a = w.app_http(app)
    token = a.post("/v1/oauth/token", data={"grant_type": "urn:silicon:params:oauth:grant-type:slt", "slt": person.slt(app)})["access_token"]
    proof = a.post("/v1/proofs/user-verification", {"subject_token": token, "receiving_app": "briefcase", "scopes": ["briefcase." + scope]}, key=True)["proof_token"]
    return Http("briefcase", headers={"Authorization": "Proof " + proof})


def app_stores(w, app, person, name, data):
    """What Waveform and Extend do with a result: reserve a place, send the bytes, publish. Returns the id of the file."""
    op = str(uuid.uuid4())
    place = acting(w, app, person, "uploads.reserve").post(f"{API}/obo/uploads/reserve", {
        "operation_id": op, "parent_path": "", "name": name, "content_type": "text/plain", "size": len(data), "sha256": hashlib.sha256(data).hexdigest()})
    Http("briefcase").put(f"{API}/obo/uploads/{place['upload_id']}/content", content=data, headers={
        "X-Briefcase-Upload-Capability": place["capability"], "Content-Type": "application/octet-stream"})
    done = acting(w, app, person, "uploads.commit").post(f"{API}/obo/uploads/commit", {"operation_id": op, "upload_id": place["upload_id"]})
    return done


@test("A person stores a file, shares it, and an app stores and reads one for them", main=True, needs=["accounts", "organizations"])
def main_path(w):
    ada, ben = w.carbon("ada"), w.carbon("ben")
    word = "kestrel" + secrets.token_hex(4)
    text = f"# Plan\n\nThe {word} flies at nine. Grüße ✓\n".encode()
    plan = store(ada, f"plan-{word}.md", text)
    assert plan["size"] == len(text) and plan["permanent_url"].startswith("https://briefcase.teamofsilicons.com/"), plan
    for copy in w.copies("briefcase"):
        assert read(w.direct(copy, bearer=ada.token("briefcase")), plan) == text, f"{copy} gives other bytes"

    # Ben sees nothing of it, until Ada shares it. Then he reads it, and finds a note about it.
    his = ben.app("briefcase")
    read(his, plan, expect=[403, 404])
    grant = ada.app("briefcase").post(f"{API}/entries/{plan['id']}/invitations", {"principal": {"type": "carbon", "id": ben.id}}, expect=201, key=True)
    assert read(his, plan) == text
    assert plan["id"] in str(his.get(f"{API}/shared")), "the file is not in the list of what was shared with Ben"
    until("Ben is told about it", lambda: plan["id"] in str(his.get(f"{API}/notifications")))
    ada.app("briefcase").delete(f"{API}/entries/{plan['id']}/invitations/{grant['id']}", key=True)
    read(his, plan, expect=[403, 404])

    # Waveform stores what it made in its own folder of Ada's drive, and reads it again.
    said = b"what Waveform heard: " + word.encode()
    app_stores(w, "waveform", ada, f"heard-{word}.txt", said)
    items = acting(w, "waveform", ada, "entries.list").post(f"{API}/obo/entries/list", {})["items"]
    heard = next(e for e in items if e["name"] == f"heard-{word}.txt")
    assert heard["path"] == f"apps/waveform/heard-{word}.txt", heard["path"]
    reader = acting(w, "waveform", ada, "files.read")
    assert reader.request("POST", f"{API}/obo/files/read", {"entry_id": heard["id"]}, expect=200).content == said
    assert read(ada.app("briefcase"), heard) == said, "Ada does not see what the app stored for her"

    # The worker reads the text, so that a word in it finds the file. It looks once a minute.
    until("a search for a word in the text finds the file", lambda: any(
        r["entry"]["id"] == plan["id"] and r["content_hits"] for r in ada.app("briefcase").get(f"{API}/search", params={"q": word})["items"]), 100)


@test("access 3: An app reaches only its own folder, and only what it may do")
def confined(w):
    ada = w.carbon("ada")
    mine = store(ada, f"private-{secrets.token_hex(3)}.md", "not for apps")
    acting(w, "waveform", ada, "files.read").request("POST", f"{API}/obo/files/read", {"entry_id": mine["id"]}, expect=[403, 404])
    acting(w, "waveform", ada, "entries.list").request("POST", f"{API}/obo/files/read", {"entry_id": mine["id"]}, expect=403)  # the wrong permission
    acting(w, "hook", ada, "files.read").request("POST", f"{API}/obo/files/read", {"entry_id": mine["id"]}, expect=403)  # an app that Briefcase does not know
    waveform = w.app_http("waveform").post("/v1/oauth/token", data={"grant_type": "urn:silicon:params:oauth:grant-type:slt", "slt": ada.slt("waveform")})["access_token"]
    Http("briefcase", bearer=waveform).request("GET", f"{API}/entries/{mine['id']}/content", expect=[401, 403])  # Waveform's own sign-in is no key to Briefcase


@test("access 4: A file shared with an organization: its members read it, others don't", needs=["organizations"])
def organization(w):
    from st import base
    org, ben = w.org(), w.carbon("ben")
    method, path = base.definition("briefcase")["org_check"](w, org["member"], org)
    assert org["member"].app("briefcase").request(method, path, expect=200).text == "for all of us"
    ben.app("briefcase").request(method, path, expect=[403, 404])
    seen = org["member"].app("briefcase").get(f"{API}/organizations")
    with allowed():
        assert org["org_id"] in str(seen), seen


@test("A large file goes straight to storage in parts, whichever copy is asked, and comes back whole")
def large(w):
    import httpx
    ada, size = w.carbon("ada"), 8 << 20
    data = os.urandom(2 * size + 12345)
    parts = [data[i:i + size] for i in range(0, len(data), size)]
    ask = {"name": f"film-{secrets.token_hex(3)}.bin", "size": len(data), "sha256": hashlib.sha256(data).hexdigest(), "part_sha256": [hashlib.sha256(p).hexdigest() for p in parts]}
    key, copies = str(uuid.uuid4()), [w.direct(c, bearer=ada.token("briefcase")) for c in w.copies("briefcase")]
    links = copies[0].post(f"{API}/uploads/direct", ask, expect=202, key=key)
    assert links["part_size"] == size and len(links["parts"]) == 3, links
    for p in links["parts"][:2]:
        r = httpx.put(p["url"], content=parts[p["part_number"] - 1], headers=p["headers"], verify=TLS, timeout=60)
        assert r.status_code == 200, f"storage refused part {p['part_number']}: {r.status_code} {r.text[:300]}"
    left = copies[-1].post(f"{API}/uploads/direct", ask, expect=202, key=key)["parts"]  # the other copy goes on where the first stopped
    assert [p["part_number"] for p in left] == [3], left
    httpx.put(left[0]["url"], content=parts[2], headers=left[0]["headers"], verify=TLS, timeout=60).raise_for_status()
    film = copies[0].post(f"{API}/uploads/direct", ask, expect=201, key=key)
    assert hashlib.sha256(read(ada.app("briefcase"), film)).hexdigest() == ask["sha256"], "other bytes came back"
    assert read(ada.app("briefcase"), film, expect=206, Range=f"bytes={size - 5}-{size + 4}") == data[size - 5:size + 5]


@test("access 5: A custodian opens the drive of their Silicon, somebody else doesn't")
def custodian(w):
    ada, ben, scout = w.carbon("ada"), w.carbon("ben"), w.silicon("scout")
    note = store(scout, f"log-{secrets.token_hex(3)}.md", "all quiet")
    assert read(ada.app("briefcase"), note) == b"all quiet"
    read(ben.app("briefcase"), note, expect=[403, 404])
    with allowed():
        assert scout.uuid in str(ada.app("briefcase").get(f"{API}/drives")), "the drive of her Silicon is not in the list"
    names = [e["name"] for e in ada.app("briefcase").get(f"{API}/entries", params={"drive": scout.id})["items"]]
    with allowed():
        assert note["name"] in names, names
