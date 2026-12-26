import json, secrets
from concurrent.futures import ThreadPoolExecutor
import httpx
from st.check import test
from st.net import TLS, outside, outside_now, until

APP, API = "browser", "/api/v1"


def new_profile(owner, *others):
    return owner.app(APP).post(f"{API}/profiles", {"name": "Shop " + secrets.token_hex(2), "location": "US", "access": [x.id for x in others]}, expect=[200, 201], key=True)["data"]


def session(**more):
    return {"name": "Buy a lamp", "description": "Find a lamp and put it in the basket", "ttl": "15m"} | more


def asked(since, method, path=""):
    """What Browser asked the machines that run the browsers."""
    return [x for x in outside("api.browser-use.com", since) if x["method"] == method and x["path"].startswith("/api/v3/browsers" + path)]


def at(w, who):
    return [w.direct(c, bearer=who.token(APP), ip=who.ip) for c in w.copies(APP)]


def watched(http, session):
    """The recording's link, as soon as there is one."""
    ready = lambda: (lambda r: r["status"] == "available" and r)(http.get(f"{API}/recordings/{session}")["data"])
    return until("the recording can be watched", ready, 90, 2)["briefcase_link"]


@test("A browser is started at one copy and ended at the other. Its record is the same at both, and its recording can be watched", main=True)
def browse(w):
    ada, scout, eve = w.carbon("ada"), w.silicon("scout"), w.carbon("eve")
    profile, since = new_profile(ada, scout), outside_now()
    one, two = at(w, scout)
    # The same request reaches both copies: one browser.
    ask, key = session(profile_id=profile["id"]), secrets.token_hex(12)
    s = one.post(f"{API}/sessions", ask, expect=[200, 201], key=key)["data"]
    again = two.post(f"{API}/sessions", ask, expect=[200, 201], key=key)["data"]
    assert s["status"] == "active" and again["id"] == s["id"], (s, again)
    started = asked(since, "POST")
    assert len(started) == 1, f"{len(started)} browsers were started"
    sent = json.loads(started[0]["body"])
    assert sent["metadata"]["sb_session_id"] == s["id"] and sent["enableRecording"], sent
    # Ada may use the profile too, but a profile runs one browser at a time.
    busy = at(w, ada)[1].request("POST", f"{API}/sessions", session(profile_id=profile["id"]), expect=409).json()
    assert busy["error"]["code"] == "profile_busy", busy
    # Scout gets the browser's address at the other copy. Ada watches live.
    provider = two.get(f"{API}/sessions/{s['id']}/connection")["data"]["cdp_url"].rsplit("/", 1)[1]
    live = at(w, ada)[0].post(f"{API}/sessions/{s['id']}/live")["data"]["url"]
    seen = at(w, ada)[1].post(f"{API}/sessions/{s['id']}/live/redeem", {"grant": live.split("#grant=")[1]})["data"]["url"]
    assert seen == f"https://live.example.test/#{provider}", seen
    for h in at(w, eve):
        for path in (f"sessions/{s['id']}", f"sessions/{s['id']}/connection", f"recordings/{s['id']}", f"profiles/{profile['id']}"):
            h.get(f"{API}/{path}", expect=404)
        h.post(f"{API}/sessions/{s['id']}/end", {"note": "not mine"}, expect=404)
    two.post(f"{API}/sessions/{s['id']}/end", {"note": "The lamp is in the basket"})
    assert [json.loads(x["body"]) for x in asked(since, "PATCH", "/" + provider)] == [{"action": "stop"}], asked(since, "PATCH")
    # The record at both copies, for both people.
    records = [h.get(f"{API}/sessions/{s['id']}")["data"] for who in (scout, ada) for h in at(w, who)]
    assert all(r == records[0] for r in records), records
    assert records[0]["status"] == "ended" and records[0]["end_note"] == "The lamp is in the basket" and len(records[0]["participant_ids"]) == 2, records[0]
    assert one.get(f"{API}/usage/{s['id']}")["data"]["cost"]["total"]["micros"] == 27000, "the browser cost 0.006 and its connection 0.021 dollars"
    # The recording is compressed by a function, stored in our own bucket, and watched with a link that works for an hour.
    for who in (scout, ada):
        for h in at(w, who):
            link = watched(h, s["id"])
            video = httpx.get(link, verify=TLS, timeout=30)
            assert video.status_code == 200 and video.text == f"a made-up video from https://videos.example.test/{provider}.mp4", (link.split("?")[0], video.status_code, video.text[:200])
    made = [x for x in outside("lambda.us-east-1.amazonaws.com", since) if s["id"] in x["body"]]
    assert len(made) == 1, f"the video was compressed {len(made)} times"


@test("Two people start a browser with the same profile at the same moment, at two copies: one browser starts. Who loses the profile loses its browser at both copies")
def one_browser(w):
    ada, scout = w.carbon("ada"), w.silicon("scout")
    profile, since = new_profile(ada, scout), outside_now()
    with ThreadPoolExecutor(6) as pool:
        got = list(pool.map(lambda h: h.request("POST", f"{API}/sessions", session(profile_id=profile["id"]), expect=[200, 201, 409]), [at(w, scout)[0], at(w, ada)[1]] * 3))
    won = [r.json()["data"]["id"] for r in got if r.status_code < 300]
    assert len(won) == 1 and len(asked(since, "POST")) == 1, f"{len(won)} got a browser and {len(asked(since, 'POST'))} were started"
    for h in at(w, scout):
        h.get(f"{API}/sessions/{won[0]}/connection", expect=200)
    at(w, ada)[0].patch(f"{API}/profiles/{profile['id']}", {"access": []})
    for h in at(w, scout):
        h.get(f"{API}/sessions/{won[0]}/connection", expect=404)
        h.get(f"{API}/profiles/{profile['id']}", expect=404)
    at(w, ada)[1].post(f"{API}/sessions/{won[0]}/end", {"note": "done"})


@test("Whoever gets the live link can watch, at either copy. A changed link opens nothing, and after the end nobody gets in")
def live_link(w):
    scout, eve = w.silicon("scout"), w.carbon("eve")
    one, two = at(w, scout)
    s = one.post(f"{API}/sessions", session(incognito=True), expect=[200, 201], key=True)["data"]["id"]
    grant = one.post(f"{API}/sessions/{s}/live")["data"]["url"].split("#grant=")[1]
    for h in at(w, eve):
        h.get(f"{API}/sessions/{s}", expect=404)
        h.post(f"{API}/sessions/{s}/live/redeem", {"grant": grant[:-6] + "AAAAAA"}, expect=400)
    assert at(w, eve)[1].post(f"{API}/sessions/{s}/live/redeem", {"grant": grant})["data"]["url"].startswith("https://live.example.test/")
    assert all({eve.id, eve.uuid} & set(h.get(f"{API}/sessions/{s}")["data"]["participant_ids"]) for h in at(w, eve)), "Eve watched and is not in the record"
    two.post(f"{API}/sessions/{s}/end", {"note": "done"})
    for h in at(w, w.carbon("ben")):
        h.post(f"{API}/sessions/{s}/live/redeem", {"grant": grant}, expect=[400, 404, 409])


@test("The copy that started a browser is killed: the browser goes on, ends at the other copy, and its recording is kept", last=True)
def killed(w):
    from st import stack
    scout, since = w.silicon("scout"), outside_now()
    copies, (one, two) = w.copies(APP), at(w, scout)
    s = one.post(f"{API}/sessions", session(incognito=True), expect=[200, 201], key=True)["data"]["id"]
    try:
        stack.get(copies[0]).kill()
        provider = two.get(f"{API}/sessions/{s}/connection")["data"]["cdp_url"].rsplit("/", 1)[1]
        assert two.get(f"{API}/sessions/{s}")["data"]["status"] == "active"
        two.post(f"{API}/sessions/{s}/end", {"note": "done"})
        assert len(asked(since, "PATCH", "/" + provider)) == 1, "the machine that runs the browser was not told to stop it once"
        assert provider in httpx.get(watched(two, s), verify=TLS, timeout=30).text
    finally:
        stack.get(copies[0]).start()
        stack.ready(copies[0], 60)
    assert one.get(f"{API}/sessions/{s}")["data"]["end_note"] == "done"
