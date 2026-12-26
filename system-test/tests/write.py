import base64, json, re, secrets, threading
from st import base
from st.check import test
from st.net import Http, Ws, outside, outside_now, until

PNG = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg==")


def var(n):
    out = b""
    while n > 127:
        out, n = out + bytes([n & 127 | 128]), n >> 7
    return out + bytes([n])


buf = lambda b: var(len(b)) + (b if isinstance(b, bytes) else b.encode())


class Editor(Ws):
    """A made-up web editor. A doc is a Yjs document (crates/write-doc/src/ydoc.rs), and the live connection speaks y-websocket: 0 = the text, 1 = who is here, 100 = events as JSON.
    Every letter has a number of its writer, (client, clock), and each new text says after which letter it comes."""

    def __init__(self, asks, joins, doc):
        t = asks.post(f"/v1/docs/{doc}/live", {})
        self.me, self.clock, self.role = secrets.randbits(31), 0, t["role"]
        super().__init__("write", f"/v1/live/{doc}?ticket={t['ticket']}", base_url=joins.base.replace("http", "ws"))
        self.send(b"\0\0" + buf(b"\0"))  # everything there is, please

    def _run(self, items):
        try:
            for m in self.c:
                if m[0] == 100:
                    self._add({"kind": "event"} | json.loads(m[m.index(b"{"):]))
                else:
                    self._add({"kind": ["text", "people"][m[0]], "text": m.decode("latin-1")})
            self._end(f"closed {self.c.protocol.close_code} {self.c.protocol.close_reason}")
        except Exception as x:  # noqa: BLE001
            self._end(f"{type(x).__name__} {x}")

    def sees(self, word, seconds=15):
        self.wait(lambda e: e["kind"] == "text" and word in e["text"], seconds, f"the text {word} in a live view")

    def _change(self, parts, letters):
        self.send(b"\0\2" + buf(var(1) + var(len(parts)) + var(self.me) + var(self.clock) + b"".join(parts) + var(0)))
        self.clock += letters

    def paragraph(self, text):
        """A new paragraph with a text. Gives the place after its last letter."""
        me, p = var(self.me), self.clock
        self._change([b"\x07" + var(1) + buf("default") + var(3) + buf("paragraph"), b"\x07" + var(0) + me + var(p) + var(6), b"\x04" + var(0) + me + var(p + 1) + buf(text)], 2 + len(text))
        return self.me, self.clock - 1

    def type(self, after, text):
        self._change([b"\x84" + var(after[0]) + var(after[1]) + buf(text)], len(text))
        return self.me, self.clock - 1


def markdown(http, doc):
    return http.get(f"/v1/docs/{doc}/markdown")["markdown"]


@test("Two people write in one paragraph live, each at another copy, and it is stored", main=True, needs=["accounts", "organizations", "ting"])
def together(w):
    ada, ben, scout = w.carbon("ada"), w.carbon("ben"), w.silicon("scout")
    copies, tag = w.copies("write"), secrets.token_hex(3)
    one, two = w.direct(copies[0], bearer=ada.token("write")), w.direct(copies[-1], bearer=ben.token("write"))
    two.get("/v1/me")  # Ben was here once, so Write may write to him in Ting
    doc = one.post("/v1/docs", {"title": "Plan " + tag, "markdown": "# Plan\n\nGoal:\n"})["id"]
    two.request("GET", f"/v1/docs/{doc}", expect=404)
    two.request("POST", f"/v1/docs/{doc}/live", {}, expect=404)
    bell = base.module("tests", "ting").listen(w, ben)
    share = one.post(f"/v1/docs/{doc}/sharing", {"to": ben.id, "role": "editor"})["id"]
    one.post(f"/v1/docs/{doc}/sharing", {"to": scout.id, "role": "editor"})
    bell.wait(lambda m: isinstance(m, dict) and any(t["type"] == "write.docShared" and doc in json.dumps(t["data"]) for t in m.get("tings", [])), 60, "the ting that the doc was shared")
    bell.close()

    # Each asks for the ticket at one copy and joins at the other.
    a = Editor(w.direct(copies[-1], bearer=ada.token("write")), one, doc)
    b = Editor(w.direct(copies[0], bearer=ben.token("write")), two, doc)
    for e in (a, b):
        e.sees("Goal:")
    begin = a.paragraph("start" + tag)
    b.sees("start" + tag)
    words = {e: [f"{who}{n}x{tag}" for n in range(10)] for e, who in ((a, "ada"), (b, "ben"))}

    def write(e):
        at = begin
        for word in words[e]:
            at = e.type(at, word)
    both = [threading.Thread(target=write, args=(e,)) for e in (a, b)]
    [t.start() for t in both]; [t.join() for t in both]
    for word in words[a]:
        b.sees(word)
    for word in words[b]:
        a.sees(word)

    # A Silicon changes the same doc through the API while both have it open.
    scout.app("write").post(f"/v1/docs/{doc}/edits", {"edits": [{"old": "Goal:", "new": f"Goal: scout{tag}"}]})
    a.sees("scout" + tag); b.sees("scout" + tag)
    refused = [e for x in (a, b) for e in x.events if e.get("type") == "rejected"]
    assert not refused, refused
    kept = [markdown(http, doc) for http in (one, two)]
    assert kept[0] == kept[1], f"the two copies give different docs: {kept}"
    lines = [line for line in kept[0].splitlines() if "start" + tag in line]
    assert len(lines) == 1 and all("".join(words[e]) in lines[0] for e in (a, b)) and f"Goal: scout{tag}" in kept[0], kept[0]

    # Ben may no longer: his live view ends at the other copy too.
    one.delete(f"/v1/docs/{doc}/sharing/{share}")
    assert "4403" in b.wait_closed(20)
    two.request("GET", f"/v1/docs/{doc}/markdown", expect=404)
    a.close()


@test("access 27: Who may only read can't write, and a picture is there for those who may see the doc", needs=["accounts", "organizations"])
def readers(w):
    ada, ben, eve = w.carbon("ada"), w.carbon("ben"), w.carbon("eve")
    copies, tag = w.copies("write"), secrets.token_hex(3)
    one, two = w.direct(copies[0], bearer=ada.token("write")), w.direct(copies[-1], bearer=ben.token("write"))
    doc = one.post("/v1/docs", {"title": "Read " + tag, "markdown": "Only to read."})["id"]
    one.post(f"/v1/docs/{doc}/sharing", {"to": ben.id, "role": "viewer"})
    reader = Editor(two, two, doc)
    reader.sees("Only to read.")
    reader.paragraph("forbidden" + tag)
    reader.wait(lambda e: e.get("type") == "rejected", 10, "the refusal")
    reader.close()
    two.request("POST", f"/v1/docs/{doc}/edits", {"edits": [{"old": "Only", "new": "Not only"}]}, expect=403)
    assert all("forbidden" not in markdown(h, doc) and "Not only" not in markdown(h, doc) for h in (one, two))
    picture = one.request("POST", f"/v1/docs/{doc}/assets", files={"file": ("dot.png", PNG, "image/png")}, expect=201).json()["id"]
    assert two.request("GET", f"/v1/assets/{picture}", expect=200).content == PNG
    for stranger in (eve.app("write"), Http("write")):
        stranger.request("GET", f"/v1/assets/{picture}", expect=404)


@test("Somebody who is invited by email gets one email, and the doc after the first sign-in", needs=["accounts"])
def invited(w):
    ada, new = w.carbon("ada"), w.carbon("writer" + secrets.token_hex(3))
    mine, since = ada.app("write"), outside_now()
    doc = mine.post("/v1/docs", {"title": "By email", "markdown": "Welcome."})["id"]
    answers = []
    twice = [threading.Thread(target=lambda c=c: answers.append(w.direct(c, bearer=ada.token("write")).request("POST", f"/v1/docs/{doc}/sharing", {"to": new.email, "role": "editor"}, expect=[200, 201]))) for c in w.copies("write")]
    [t.start() for t in twice]; [t.join() for t in twice]
    mails = lambda: [m for m in outside("api.postmarkapp.com", since) if new.email in m["body"] and doc in m["body"]]
    until("the email with the invitation", mails, 60)
    assert "Welcome." in markdown(new.with_email("write"), doc)
    members = [m for m in mine.get(f"/v1/docs/{doc}/sharing")["members"] if (m["account"] or {}).get("uuid") == new.uuid]
    assert len(members) == 1 and len(mails()) == 1, f"{len(members)} times in the list, {len(mails())} emails"


@test("A doc with a picture becomes a Word file and is opened again, and it becomes a PDF", needs=["accounts"])
def files(w):
    ada, eve, tag = w.carbon("ada"), w.carbon("eve"), secrets.token_hex(3)
    copies, slow = w.copies("write"), {"timeout": 180}  # LibreOffice takes its time, and the converter opens one file at a time
    one, two = w.direct(copies[0], bearer=ada.token("write")), w.direct(copies[-1], bearer=ada.token("write"))
    doc = one.post("/v1/docs", {"title": "Files", "markdown": f"# Harvest {tag}\n\nApples, **pears** and plums 🙂\n\nPicture:"})["id"]
    picture = one.request("POST", f"/v1/docs/{doc}/assets", files={"file": ("dot.png", PNG, "image/png")}, expect=201).json()
    one.post(f"/v1/docs/{doc}/edits", {"edits": [{"old": "Picture:", "new": f"![dot]({picture['url']})"}]})
    word = two.request("GET", f"/v1/docs/{doc}/export", params={"format": "docx"}, expect=200, **slow).content
    assert word[:2] == b"PK", word[:40]
    again = one.request("POST", "/v1/docs/import", files={"file": ("harvest.docx", word)}, expect=201, **slow).json()["id"]
    text = markdown(two, again)
    assert f"# Harvest {tag}" in text and "**pears** and plums 🙂" in text, text
    own = re.search(r"/assets/(a_\w+)", text)
    assert own and own[1] != picture["id"], f"the new doc has no picture of its own: {text}"
    assert two.request("GET", f"/v1/assets/{own[1]}", expect=200).content == PNG
    assert two.request("GET", f"/v1/docs/{again}/export", params={"format": "pdf"}, expect=200, **slow).content[:5] == b"%PDF-"
    eve.app("write").request("GET", f"/v1/docs/{doc}/export", params={"format": "docx"}, expect=404)
    one.request("POST", "/v1/docs/import", files={"file": ("broken.docx", b"PK\x03\x04 word/ and then nothing")}, expect=422, **slow)
