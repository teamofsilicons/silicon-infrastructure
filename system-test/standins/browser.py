"""Stands in for the machines that run the browsers (Browser Use), for search (TinyFish), and for the Lambda function that compresses a recording.
No browser runs. Nobody can connect to the CDP address, so tests start browsers in the US or incognito: only other places need Browser itself to connect.
Browser's own model of these services is deploy/pods/stand-ins.py in its repo."""
import datetime, json, re, threading, urllib.parse, uuid
import httpx

lock, profiles, browsers = threading.RLock(), {}, {}


def js(value, status=200):
    return status, {"Content-Type": "application/json"}, json.dumps(value).encode()


def stamp(minutes=0):
    return (datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(minutes=minutes)).strftime("%Y-%m-%dT%H:%M:%SZ")


def page(items, q):
    size, n = int(q.get("pageSize", 20)), int(q.get("pageNumber", 1))
    return js({"items": items[(n - 1) * size:n * size], "totalItems": len(items), "pageNumber": n, "pageSize": size})


def browser_use(r):
    u = urllib.parse.urlsplit(r["path"])
    q, b, new = dict(urllib.parse.parse_qsl(u.query)), json.loads(r["body"] or "{}"), str(uuid.uuid4())
    if r["headers"].get("x-browser-use-api-key") != "made-up":
        return js({"detail": "wrong key"}, 401)
    kind, _, one = u.path.removeprefix("/api/v3/").partition("/")
    with lock:
        if u.path == "/api/v3/billing/account":
            return js({"concurrentSessionLimit": 250, "rateLimit": 60})
        if kind == "profiles" and not one:
            if r["method"] == "GET":
                return page([p for p in profiles.values() if q.get("query", "") in ("", p["userId"])], q)
            profiles[new] = {"id": new, "userId": b["userId"], "name": b["name"], "createdAt": stamp(), "updatedAt": stamp(), "lastUsedAt": None, "cookieDomains": None}
            return js(profiles[new], 201)
        if kind == "profiles" and one in profiles:
            profiles[one] |= {k: v for k, v in b.items() if k in ("name", "userId")}
            return js(profiles[one])
        if kind == "browsers" and not one:
            if r["method"] == "GET":
                k, _, v = q.get("metadata", "").partition("=")
                return page([x for x in browsers.values() if x["metadata"].get(k) == v], q)
            if b.get("profileId") and b["profileId"] not in profiles:
                return js({"detail": "no such profile"}, 404)
            browsers[new] = {"id": new, "status": "active", "startedAt": stamp(), "timeoutAt": stamp(b["timeout"]), "finishedAt": None, "liveUrl": f"https://live.example.test/#{new}",
                             "cdpUrl": f"wss://cdp.example.test/{new}", "proxyUsedMb": "0", "proxyCost": "0", "browserCost": "0.001", "recordingUrl": None, "metadata": b.get("metadata", {})}
            return js(browsers[new], 201)
        if kind == "browsers" and one in browsers:
            x = browsers[one]
            if b.get("action") == "stop" and x["status"] == "active":
                x |= {"status": "stopped", "finishedAt": stamp(), "browserCost": "0.006", "proxyCost": "0.021", "proxyUsedMb": "4.2",
                      "recordingUrl": f"https://videos.example.test/{one}.mp4", "recordingAvailable": True}
            return js(x)
    return js({"detail": "not found"}, 404)


def search(r):
    q = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(r["path"]).query))
    return js({"query": q["query"], "page": 0, "results": [
        {"position": 1, "title": f"About {q['query']}", "site_name": "example", "url": "https://example.com/1", "snippet": "A made-up result.", "date": "2026-12-01T00:00:00Z"}]})


def fetch(r):
    return js({"results": [{"url": x, "text": "# A made-up page", "links": [], "image_links": []} for x in json.loads(r["body"])["urls"]], "errors": []})


def compressor(r):
    """The function takes the video from Browser Use and stores it twice. Here the video is a line of text that names its source."""
    if not re.fullmatch(r"/2015-03-31/functions/sst-browser-compressor/invocations", r["path"]):
        return None
    b = json.loads(r["body"])
    for key in (b["ready_key"], b["archive_key"]):
        httpx.put(f"http://sst-s3:9090/{b['bucket']}/{key}", content=f"a made-up video from {b['source']}".encode(), headers={"Content-Type": "video/mp4"}).raise_for_status()
    return js({"source_bytes": 900000, "compressed": True, "seconds": 0.1})


HOSTS = {"api.browser-use.com": browser_use, "api.search.tinyfish.ai": search, "api.fetch.tinyfish.ai": fetch, "lambda.us-east-1.amazonaws.com": compressor}
