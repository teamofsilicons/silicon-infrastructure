import json, os, secrets, threading
from st import base
from st.check import test
from st.net import Http, private


@test("Two people edit one presentation live, each at another copy", main=True, needs=["accounts", "organizations", "ting"])
def together(w):
    ada, ben = w.carbon("ada"), w.carbon("ben")
    copies, tag, edits = w.copies("present"), secrets.token_hex(3), 10
    one, two = w.direct(copies[0], bearer=ada.token("present")), w.direct(copies[-1], bearer=ben.token("present"))
    assert two.get("/v1/me")  # Ben was here once, so Present may write to him in Ting
    deck = one.post("/v1/decks", {"title": "Plans 🙂 " + tag})["id"]
    two.request("GET", f"/v1/decks/{deck}", expect=[403, 404])
    bell = base.module("tests", "ting").listen(w, ben)
    one.post(f"/v1/decks/{deck}/access", {"to": ben.id, "role": "editor"})
    bell.wait(lambda m: isinstance(m, dict) and any(t["type"] == "present.deckShared" and deck in json.dumps(t["data"]) for t in m.get("tings", [])), 60, "the ting that the presentation was shared")
    bell.close()

    one.post(f"/v1/decks/{deck}/edits", {"ops": [{"op": "add_slide", "slide": {"id": "s_" + tag, "notes": ""}}]})
    start = two.get(f"/v1/decks/{deck}")["version"]
    a, b = one.sse(f"/v1/decks/{deck}/live?session=ada-{tag}"), two.sse(f"/v1/decks/{deck}/live?session=ben-{tag}")
    for s in (a, b):
        s.wait(lambda e: e["event"] == "sync", 10, "the whole presentation at the start")

    # Both work on the same slide at the same time: Ada on the notes, Ben on texts.
    wrong = []

    def work(http, change):
        try:
            for n in range(edits):
                http.post(f"/v1/decks/{deck}/edits", {"ops": [change(n)]})
        except Exception as e:
            wrong.append(e)
    both = [threading.Thread(target=work, args=x) for x in (
        (one, lambda n: {"op": "update_slide", "slide": "s_" + tag, "set": {"notes": f"Ada {n} 🙂"}}),
        (two, lambda n: {"op": "add_element", "slide": "s_" + tag, "element": {"id": f"e_{tag}{n}", "kind": "text", "text": {"paragraphs": [{"runs": [{"text": f"Ben {n}"}]}]}}}))]
    [t.start() for t in both]; [t.join() for t in both]
    assert not wrong, wrong[0]
    for who, s in (("Ada", a), ("Ben", b)):
        s.wait(lambda e: e["event"] == "update" and e["data"]["version"] == start + 2 * edits, 15, f"the last change at {who}'s copy")
        seen = [e["data"]["version"] for e in s.events if e["event"] == "update"]
        assert seen == list(range(start + 1, start + 2 * edits + 1)), f"{who} did not see every change once and in order: {seen}"
    kept = [http.get(f"/v1/decks/{deck}/content") for http in (one, two)]
    assert kept[0] == kept[1], "the two copies give different presentations"
    slide = next(s for s in kept[0]["slides"] if s["id"] == "s_" + tag)
    assert f"Ada {edits - 1} 🙂" in json.dumps(slide["notes"], ensure_ascii=False) and all(f"Ben {n}" in json.dumps(slide) for n in range(edits)), slide

    # A picture goes in at one copy and comes out at the other.
    picture = os.urandom(200_000)
    asset = one.request("POST", f"/v1/decks/{deck}/assets", content=picture, expect=201, headers={"Content-Type": "image/png", "X-Filename": "plan.png"}).json()["id"]
    assert two.request("GET", f"/v1/assets/{asset}", expect=200).content == picture

    # Ben may no longer: his live view ends at the other copy too.
    one.delete(f"/v1/decks/{deck}/access/{ben.uuid}")
    b.wait(lambda e: e["event"] == "deck" and e["data"].get("role", "") is None, 15, "the end of Ben's access")
    two.request("GET", f"/v1/decks/{deck}", expect=[403, 404])
    two.request("GET", f"/v1/assets/{asset}", expect=[403, 404])
    a.close(); b.close()


@test("A page of Present gets a ticket at one copy and opens the live view at the other, once")
def ticket(w):
    ada, tag = w.carbon("ada"), secrets.token_hex(3)
    copies, site = w.copies("present"), {"Origin": base.site("present")}
    one, page = w.direct(copies[0], bearer=ada.token("present")), w.direct(copies[-1], headers=site)
    deck = one.post("/v1/decks", {"title": "Ticket " + tag})["id"]
    live, ask = f"/v1/decks/{deck}/live", lambda: one.post("/v1/tickets", {"method": "GET", "path": f"/v1/decks/{deck}/live"})
    t = ask()
    s = page.sse(f"{live}?ticket={t['ticket']}&session=page-{tag}")
    s.wait(lambda e: e["event"] == "sync", 10, "the whole presentation at the start")
    page.request("GET", f"{live}?ticket={t['ticket']}&session=again-{tag}", expect=401)
    w.direct(copies[-1], headers={"Origin": "https://elsewhere.example.com"}).request("GET", f"{live}?ticket={ask()['ticket']}", expect=403)
    page.request("GET", f"/v1/decks/{deck}?ticket={ask()['ticket']}", expect=403)  # it opens only what it was made for
    s.close()


@test("Who is mentioned in a comment hears of it through Ting, but not somebody who can't see the presentation", needs=["accounts", "ting"])
def mention(w):
    ada, eve, scout = w.carbon("ada"), w.carbon("eve"), w.silicon("scout")
    hers, ting = ada.app("present"), base.module("tests", "ting")
    scout.app("present").get("/v1/me"); eve.app("present").get("/v1/me")
    deck = hers.post("/v1/decks", {"title": "Comments " + secrets.token_hex(3)})["id"]
    hers.post(f"/v1/decks/{deck}/access", {"to": scout.id, "role": "commenter"})
    bells = [ting.listen(w, p) for p in (scout, eve)]
    thread = hers.post(f"/v1/decks/{deck}/threads", {"anchor": {"kind": "deck"}, "body": f"@{scout.id} simpler, please. cc @{eve.id}"})
    assert [p["id"] for p in thread["mentionedWithoutAccess"]] == [eve.id], thread
    about = lambda m: isinstance(m, dict) and any(t["type"] == "present.mentionReceived" and deck in json.dumps(t["data"]) for t in m.get("tings", []))
    bells[0].wait(about, 60, "the ting about the mention")
    with private():
        assert not any(about(m) for m in bells[1].events), "Eve heard of a presentation that she can't see"
    [b.close() for b in bells]
    reply = scout.app("present").post(f"/v1/threads/{thread['id']}/replies", {"body": "Done."})
    assert "Done." in json.dumps(hers.get(f"/v1/decks/{deck}/threads")) and reply


@test("A presentation becomes a PowerPoint file and is opened again, and a slide becomes a picture", needs=["accounts"])
def files(w):
    # Without a picture on the slide: the converter fetches it from Present over HTTPS, and Node trusts only its built-in certificates, not those of the test.
    ada, eve, tag = w.carbon("ada"), w.carbon("eve"), secrets.token_hex(3)
    copies, slow, word = w.copies("present"), {"timeout": 180}, "Harvest" + tag
    one, two = w.direct(copies[0], bearer=ada.token("present")), w.direct(copies[-1], bearer=ada.token("present"))
    deck = one.post("/v1/decks", {"title": "Files"})["id"]
    one.post(f"/v1/decks/{deck}/edits", {"ops": [{"op": "add_slide", "slide": {"id": "s_" + tag, "notes": f"Say {word} 🙂"}}]})
    one.post(f"/v1/decks/{deck}/edits", {"ops": [{"op": "add_element", "slide": "s_" + tag, "element": {"id": "e_" + tag, "kind": "text", "text": {"paragraphs": [{"runs": [{"text": word}]}]}}}]})
    export = f"/v1/decks/{deck}/export"
    powerpoint = two.request("GET", export, params={"format": "pptx"}, expect=200, **slow).content
    assert powerpoint[:2] == b"PK", powerpoint[:40]
    kind = {"Content-Type": "application/vnd.openxmlformats-officedocument.presentationml.presentation", "X-Filename": "harvest.pptx"}
    again = one.request("POST", "/v1/imports", content=powerpoint, headers=kind, expect=201, **slow).json()["id"]
    slides = [s for s in two.get(f"/v1/decks/{again}/content")["slides"] if word in json.dumps(s["elements"])]
    assert len(slides) == 1 and f"Say {word} 🙂" in slides[0]["notes"], f"the text or the notes did not come back: {slides}"
    picture = two.request("GET", f"/v1/decks/{again}/slides/{slides[0]['id']}/render", params={"width": 640}, expect=200, **slow).content
    assert picture[:8] == b"\x89PNG\r\n\x1a\n" and int.from_bytes(picture[16:20], "big") == 640, picture[:40]
    assert one.request("GET", export, params={"format": "pdf"}, expect=200, **slow).content[:5] == b"%PDF-"
    eve.app("present").request("GET", export, params={"format": "pptx"}, expect=[403, 404])
