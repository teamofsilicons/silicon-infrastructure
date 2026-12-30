import io, re, secrets, time, uuid, zipfile
from concurrent.futures import ThreadPoolExecutor
from st import base
from st.check import test
from st.net import private, until


def new(http, title="Quarter"):
    """A new sheet with one tab. Returns its path and its id."""
    s = http.post("/v1/sheets", {"title": f"{title} {secrets.token_hex(3)}"}, expect=201)
    return f"/v1/sheets/{s['id']}", s["id"]


def put(http, sheet, at, *rows, version=0):
    return http.post(f"{sheet}/edits", {"base_version": version, "edits": [{"type": "set", "tab": 1, "at": at, "rows": [list(r) for r in rows]}]})


def values(http, sheet, area):
    return http.get(f"{sheet}/tabs/1/cells", params={"range": area, "format": "values"})["values"]


def share(http, sheet, person, role="editor"):
    return http.post(f"{sheet}/sharing", {"invite": [person.id], "role": role, "notify": True})


def lets_calc_ting(person):
    assert person.app("calc").post("/v1/me/notifications", {})["enabled"] is True


def tings(ws, kind, sheet_id):
    return [t for m in ws.events if m.get("op") == "tings" for t in m["tings"] if t["type"] == "calc." + kind and t["data"].get("sheet", {}).get("id") == sheet_id]


@test("Two people change one sheet at two copies at once. Both see it live, nothing is lost, and the sheet goes out as Excel and in again", main=True, needs=["accounts", "ting", "contacts", "organizations"])
def main_path(w):
    ada, ben = w.carbon("ada"), w.carbon("ben")
    one, two = w.copies("calc")[0], w.copies("calc")[-1]
    a, b = w.direct(one, bearer=ada.token("calc")), w.direct(two, bearer=ben.token("calc"))
    lets_calc_ting(ben)
    his = base.module("tests", "ting").listen(w, ben)

    sheet, id_ = new(a)
    put(a, sheet, "A1", ["10", "32", "=A1+B1"])
    b.request("GET", sheet, expect=[403, 404])
    share(a, sheet, ben)
    his.wait(lambda _: tings(his, "sheetShared", id_), 20, "the ting that a sheet was shared")
    assert tings(his, "sheetShared", id_)[0]["from"] == ada.uuid, tings(his, "sheetShared", id_)
    assert values(b, sheet, "A1:C1") == [[10, 32, 42]]

    # Each sees at their copy what the other changes at the other one.
    views = a.sse(f"{sheet}/events"), b.sse(f"{sheet}/events")
    for v in views:
        v.wait(lambda e: e["event"] == "presence", 10, "the start of the live view")
    for view, http, by, cell in (views[1], a, ada, "A1"), (views[0], b, ben, "B1"):
        t = time.time()
        version = put(http, sheet, cell, ["100"])["version"]
        e = view.wait(lambda e: e["event"] == "change" and e["data"]["version"] == version, 10, f"the change by {by.id}")
        assert e["data"]["by"]["uuid"] == by.uuid and time.time() - t < 2, (time.time() - t, e)
    assert values(a, sheet, "A1:C1") == values(b, sheet, "A1:C1") == [[100, 100, 200]]

    # 40 changes at the same moment, half at each copy: all are there, each is a version of its own, and both live views show all of them.
    with ThreadPoolExecutor(8) as pool:
        made = list(pool.map(lambda n: put(a if n % 2 else b, sheet, f"A{n + 2}", [str(n)])["version"], range(40)))
    assert len(set(made)) == 40, sorted(made)
    put(a, sheet, "D1", ["=SUM(A2:A41)"])
    for http in (a, b):
        assert values(http, sheet, "A2:A41") == [[n] for n in range(40)] and values(http, sheet, "D1") == [[780]]
    for v in views:
        until("the live view shows all 40", lambda: set(made) <= {e["data"]["version"] for e in v.events if e["event"] == "change"}, 10)
        v.close()

    # Out as Excel at one copy, in again at the other.
    file = b.request("GET", f"{sheet}/download", params={"format": "xlsx"}, expect=200).content
    text = zipfile.ZipFile(io.BytesIO(file)).read("xl/worksheets/sheet1.xml").decode()
    assert re.search(r"SUM\(A2:A41\)", text) and ">780<" in text, text[:600]
    again = a.request("POST", "/v1/sheets/import", params={"filename": "quarter.xlsx"}, content=file, headers={"Content-Type": "application/octet-stream"}, expect=201).json()
    assert values(w.direct(two, bearer=ada.token("calc")), f"/v1/sheets/{again['id']}", "A1:D1") == [[100, 100, 200, 780]]
    n = len(tings(his, "sheetShared", id_)); his.close()
    assert n == 1, f"{n} tings that the sheet was shared"


@test("access 41: Who loses access to a sheet sees nothing more, also in a live view that is open at the other copy", needs=["accounts", "ting"])
def access(w):
    ada, ben = w.carbon("ada"), w.carbon("ben")
    one, two = w.copies("calc")[0], w.copies("calc")[-1]
    a, b = w.direct(one, bearer=ada.token("calc")), w.direct(two, bearer=ben.token("calc"))
    sheet, _ = new(a, "Salaries")
    share(a, sheet, ben, "viewer")
    b.request("POST", f"{sheet}/edits", {"base_version": 0, "edits": [{"type": "set", "tab": 1, "at": "A1", "rows": [["1"]]}]}, expect=[403, 404])  # he may only look
    view = b.sse(f"{sheet}/events")
    view.wait(lambda e: e["event"] == "presence", 10, "the start of the live view")
    a.delete(f"{sheet}/sharing/{ben.uuid}")
    b.request("GET", sheet, expect=[403, 404])
    secret = "secret-" + secrets.token_hex(4)
    put(a, sheet, "A1", [secret])
    view.wait_closed(30)
    assert secret not in str(view.events), "the live view still showed a change made after the access ended"


@test("A comment goes to the owner through Ting once, and not at all while they have switched Calc off there", needs=["accounts", "ting"])
def comments(w):
    ada, scout = w.carbon("ada"), w.silicon("scout")
    lets_calc_ting(ada)
    hers = base.module("tests", "ting").listen(w, ada)
    sheet, id_ = new(ada.app("calc"), "Plan")
    share(ada.app("calc"), sheet, scout, "commenter")
    copies = [w.direct(c, bearer=scout.token("calc")) for c in w.copies("calc")]

    def comment(n):
        return copies[n % len(copies)].post(f"{sheet}/comments", {"tab": 1, "range": "A1", "body": f"Remark {n}"}, expect=201)
    for n in range(6):
        comment(n)
    hers.wait(lambda _: len(tings(hers, "commentCreated", id_)) >= 6, 20, "six tings about six comments")

    # She switches Calc off, in Ting itself. Calc must see that and must not switch it on again.
    ting = ada.app("ting")
    mine = next(g for g in ting.get("/v1/subscriptions")["items"] if g["app_id"] == "calc")
    ting.delete(f"/v1/subscriptions/{mine['id']}")
    assert ada.app("calc").get("/v1/me/notifications")["enabled"] is False
    comment(6)
    time.sleep(8)
    assert len(tings(hers, "commentCreated", id_)) == 6, "a ting came though she had switched Calc off"
    assert ada.app("calc").get("/v1/me/notifications")["enabled"] is False, "Calc switched itself on again"

    # She allows it again, which works only in Ting: she gets what comes from now on, and not what was said while it was off.
    ting.put(f"/v1/subscriptions/{mine['id']}", {"active": True})
    assert ada.app("calc").get("/v1/me/notifications")["enabled"] is True
    comment(7)
    hers.wait(lambda _: "Remark 7" in str(tings(hers, "commentCreated", id_)), 20, "the ting about the newest comment")
    time.sleep(20)
    late = "Remark 6" in str(tings(hers, "commentCreated", id_)); hers.close()
    assert not late, "the comment from the time when it was switched off came as a ting afterwards"


@test("A file that is imported at one copy is announced in a live view at the other, through Ting", needs=["accounts", "ting"])
def imports(w):
    ada = w.carbon("ada")
    a, b = (w.direct(c, bearer=ada.token("calc")) for c in (w.copies("calc")[0], w.copies("calc")[-1]))
    view = b.sse("/v1/imports/events")
    view.wait(lambda e: e["event"] == "ready", 20, "the start of the import view")
    job, data = str(uuid.uuid4()), b"name,amount\nada,12\nben,30\n"
    a.put(f"/v1/imports/{job}", {"filename": "amounts.csv", "size": len(data)})
    a.post(f"/v1/imports/{job}/chunks/0", content=data, headers={"Content-Type": "application/octet-stream"})
    a.post(f"/v1/imports/{job}/start", {})
    view.wait(lambda e: e["event"] == "import" and e["data"]["import_id"] == job, 30, "the news that the import is finished")
    view.close()
    done = b.get(f"/v1/imports/{job}")
    assert done["state"] == "completed", done
    assert values(b, f"/v1/sheets/{done['result']['sheet']}", "A1:B3") == [["name", "amount"], ["ada", 12], ["ben", 30]]


@test("A contact saved in Calc is in Contacts, and Calc suggests it by its saved name to its owner only", needs=["accounts", "contacts"])
def contacts(w):
    ada, ben, nova = w.carbon("ada"), w.carbon("ben"), w.carbon("ada").silicon("nova")
    name = "Research " + secrets.token_hex(3)
    ada.app("calc").post("/v1/contacts", {"id": nova.id, "name": name, "trust": 2})
    assert name in str(ada.app("contacts").get(f"/v1/contacts/{nova.uuid}"))
    assert nova.uuid in [p["uuid"] for p in ada.app("calc").get("/v1/people", params={"q": name})["items"]]
    with private():
        assert name not in str(ben.app("calc").get("/v1/people", params={"q": name}))


@test("A sheet goes out as an old Excel, an OpenDocument and a PDF file, and the first two come in again", needs=["accounts"])
def other_files(w):
    http = w.carbon("ada").app("calc")
    sheet, _ = new(http)
    put(http, sheet, "A1", ["7", "35", "=A1+B1"])
    raw, slow = {"Content-Type": "application/octet-stream"}, {"timeout": 130}
    for kind, start in (("xls", b"\xd0\xcf\x11\xe0"), ("ods", b"PK"), ("pdf", b"%PDF")):  # LibreOffice does this, shut in with Landlock
        file = http.request("GET", f"{sheet}/download", params={"format": kind}, expect=200, **slow).content
        assert file.startswith(start), f"{kind}: {file[:40]}"
        if kind != "pdf":
            again = http.request("POST", "/v1/sheets/import", params={"filename": f"seven.{kind}"}, content=file, headers=raw, expect=201, **slow).json()
            got = values(http, f"/v1/sheets/{again['id']}", "A1:C1")
            assert got == [[7, 35, 42]], f"{kind} came back as {got}"
