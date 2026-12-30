import html, json, re, secrets, threading, urllib.parse
from st import base
from st.check import test
from st.net import Http, private, until

API = "/api/v1"


def sign_in_there(person, name):
    """A person's browser: Connect's page, the outside service, and back. The door sends each step to another copy."""
    page = person.app("connect").post(f"{API}/connections/{name}/account/authorize", {})["data"]["authorization_url"]
    here = base.url("connect")
    assert page.startswith(here + "/oauth/start?"), page
    browser = Http("connect", ip=person.ip)
    text = browser.request("GET", page.removeprefix(here), expect=200).text
    there = html.unescape(re.search(r"<a href='([^']+)'", text)[1])
    assert there.startswith("https://tools.example.com/oauth/authorize?"), there
    back = Http(base_url="https://tools.example.com").request("GET", there.removeprefix("https://tools.example.com"), expect=302).headers["location"]
    assert back.startswith(here + "/oauth/callback?"), back
    Http("connect", ip=person.ip).request("GET", back.removeprefix(here), expect=range(400, 500))  # another browser can't finish it
    browser.request("GET", back.removeprefix(here), expect=200)


def call(http, connection, tool, key=None, expect=200, **arguments):
    body = {"method": "tools/call", "params": {"name": tool, "arguments": arguments}} | ({"idempotency_key": key} if key else {})
    return http.request("POST", f"{API}/connections/{connection}/mcp", body, expect=expect).json()


@test("A sign-in to an outside service is stored, renewed once, and a Silicon uses it without seeing it", main=True, needs=["accounts", "organizations", "ting"])
def outside_service(w):
    ada, scout, ben = w.carbon("ada"), w.silicon("scout"), w.carbon("ben")
    hers, service = ada.app("connect"), Http(base_url="https://tools.example.com")
    name, word = "tools-" + secrets.token_hex(3), "note " + secrets.token_hex(6)
    c = hers.post(f"{API}/connections", {"name": name, "transport": "http", "url": "https://tools.example.com/mcp", "auth_mode": "shared"})["data"]["id"]
    call(hers, c, "whoami", expect=401)  # nobody signed in there yet
    sign_in_there(ada, c)

    # The first token is about to end. Both copies get a call at the same moment, and the renewal token works only once.
    before, results = service.get("/_test/stats"), []
    copies = [w.direct(x, bearer=ada.token("connect")) for x in w.copies("connect")]
    both = [threading.Thread(target=lambda h=h: results.append(call(h, c, "whoami", expect=None))) for h in copies]
    [t.start() for t in both]; [t.join() for t in both]
    assert len(results) == len(copies) and all(r["data"]["result"]["structuredContent"]["account"] == "ada-at-tools" for r in results), results
    after = service.get("/_test/stats")
    assert after["renewed"] == before["renewed"] + 1 and after["refused"] == before["refused"], f"the sign-in was renewed {after['renewed'] - before['renewed']} times"

    # The same order at both copies is done once.
    key = secrets.token_hex(8)
    assert len({call(h, c, "write", key=key, text=word)["data"]["call_id"] for h in copies}) == 1
    assert service.get("/_test/stats")["notes"].count(word) == 1, "the same order was carried out more than once"

    # Scout may only ask who it is there. Ben may nothing.
    its = scout.app("connect")
    its.post(f"{API}/notifications/subscription", {})
    call(its, c, "whoami", expect=[403, 404])
    bell = base.module("tests", "ting").listen(w, scout)
    hers.post(f"{API}/connections/{c}/access", {"account": scout.id, "tools": ["whoami"]})
    bell.wait(lambda m: isinstance(m, dict) and any(t["type"] == "silicon-connect.connectionShared" and c in json.dumps(t["data"]) for t in m.get("tings", [])), 60, "the ting that the connection was shared")
    bell.close()
    assert call(its, c, "whoami")["data"]["result"]["structuredContent"]["account"] == "ada-at-tools"
    call(its, c, "write", expect=403, text="not allowed")
    seen = its.request("GET", f"{API}/connections/{c}", expect=200).text + its.request("GET", f"{API}/connections/{c}/account", expect=None).text
    with private():
        assert "access-" not in seen and "renew-" not in seen, "the stored sign-in is visible"
    ben.app("connect").request("GET", f"{API}/connections/{c}", expect=[403, 404])
    hers.delete(f"{API}/connections/{c}/access/{scout.uuid}")
    call(its, c, "whoami", expect=[403, 404])


@test("A program on somebody's own computer waits at one copy and gets the work that the other copy took")
def own_computer(w):
    ada, ben, tag = w.carbon("ada"), w.carbon("ben"), secrets.token_hex(3)
    copies, hers = w.copies("connect"), ada.app("connect")
    made = hers.post(f"{API}/hosts", {"name": "laptop-" + tag})["data"]
    host, computer = made["host"]["id"], w.direct(copies[0], bearer=made["host_token"])
    c = hers.post(f"{API}/connections", {"name": "local-" + tag, "transport": "stdio", "host_id": host, "command": "/bin/true", "args": [], "auth_mode": "none"})["data"]["id"]
    done, stop = [], threading.Event()

    def work():
        while not stop.is_set():
            for job in computer.post(f"{API}/hosts/{host}/poll", {"registered_connections": [c], "capabilities": {}})["data"]["jobs"]:
                done.append(job)
                computer.post(f"{API}/hosts/{host}/jobs/{job['id']}/result", {"result": {"content": [{"type": "text", "text": "printed " + tag}]}, "error": None})
    t = threading.Thread(target=work, daemon=True); t.start()
    try:
        until("the computer is there", lambda: hers.get(f"{API}/hosts/{host}")["data"]["online"])
        answer = call(w.direct(copies[-1], bearer=ada.token("connect")), c, "print")
        assert "printed " + tag in json.dumps(answer) and len(done) == 1 and done[0]["actor"]["uuid"] == ada.uuid, (answer, done)
    finally:
        stop.set()
    with private():
        assert "/bin/true" not in json.dumps(done), "the work names the program"
    his = ben.app("connect")
    his.request("GET", f"{API}/hosts/{host}", expect=[403, 404])
    his.request("POST", f"{API}/hosts/{host}/poll", {"registered_connections": [c], "capabilities": {}}, expect=[401, 403, 404])
    hers.delete(f"{API}/hosts/{host}")
    computer.request("POST", f"{API}/hosts/{host}/poll", {"registered_connections": [], "capabilities": {}}, expect=[401, 403, 404])


@test("access 9: What an organization connects, its members may use as it allows, and strangers can't see", needs=["organizations"])
def organization(w):
    org, ben = w.org(), w.carbon("ben")
    method, path = base.definition("connect")["org_check"](w, org["member"], org)
    member, boss = org["member"].app("connect"), org["owner"].app("connect")
    member.request(method, path, expect=200)
    ben.app("connect").request(method, path, expect=[403, 404])
    everybody = next(f"{t['type']}:{t['id']}" for t in boss.get(f"{API}/organizations")["data"]["share_targets"] if t["type"] == "organization" and t["org_id"] == org["org_id"])
    member.request("POST", f"{API}/connections", {"name": "mine-" + secrets.token_hex(3), "transport": "http", "url": "https://tools.example.com/mcp", "auth_mode": "none", "owner": everybody}, expect=403)
