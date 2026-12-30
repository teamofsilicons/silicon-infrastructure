"""Several copies of each backend at work. In the middle of it one copy of each is stopped, as for every new version, and later one is killed, as when a machine dies.
Runs only with SST_COPIES=2 ("copies: 2" in the file start). Backends whose deploy/pod.yaml allows one copy work along, but nobody stops them here."""
import base64, datetime, hashlib, hmac, json, re, secrets, threading, time, uuid
from collections import Counter
import httpx
from st import base, plan, stack
from st.check import running, test
from st.net import Http, until
from st.people import Carbon, Silicon, address, signed

GRACE = 5  # seconds after a kill in which a request may fail. The door notices a dead copy after 1 to 2


def shared_list(x, tag):
    """The first list in an answer in which something carries the tag. Every app names its lists differently."""
    level = [x]
    while level:
        for v in level:
            if isinstance(v, list) and any(tag in json.dumps(i) for i in v):
                return v
        level = [i for v in level if isinstance(v, (dict, list)) for i in (v.values() if isinstance(v, dict) else v)]
    return []


def pages(http, path, tag, **params):
    out, cursor = [], None
    while True:
        r = http.get(path, params=params | ({"cursor": cursor} if cursor else {}))
        out += shared_list(r, tag)
        inner = r.get("data") if isinstance(r, dict) else None
        cursor = r.get("next_cursor") if isinstance(r, dict) else None
        cursor = cursor or (inner.get("next_cursor") if isinstance(inner, dict) else None)
        if not cursor:
            return out


class Job:
    """One kind of work at one app. make(n) gives a function that sends request number n with a key; the same again after an error.
    saved() gives a Counter: how often number n is there now."""

    def __init__(self, app, make, saved, once=True, good=lambda r: True):
        self.app, self.make, self.saved, self.once, self.good = app, make, saved, once, good
        self.done, self.new_key, self.given_up = {}, [], []


class Jobs:
    """What wanda (a Carbon) and her Silicon wally do at every app."""

    def __init__(self, w):
        self.w, self.tag = w, "w" + secrets.token_hex(4)
        self.p = Carbon("wanda"); self.s = Silicon("wally", self.p)
        self.list, self.broken, self.checks = [], {}, []
        for a in base.APPS:
            if a in running() and hasattr(self, "at_" + a):
                try:
                    self.list.append(getattr(self, "at_" + a)())
                except (AssertionError, httpx.HTTPError, KeyError, TypeError, IndexError, StopIteration) as e:
                    self.broken[a] = f"the work could not begin: {type(e).__name__} {str(e)[:300]}"

    def text(self, n):
        return f"{self.tag}-{n}-end"

    def count(self, items):
        return Counter(int(n) for i in items for n in set(re.findall(rf"{self.tag}-(\d+)-end", json.dumps(i))))

    def simple(self, app, http, path, body, saved, **more):
        """POST with an Idempotency-Key."""
        def make(n):
            b = body(n)
            return lambda key: http.request("POST", path, b, headers={"Idempotency-Key": key})
        return Job(app, make, saved, **more)

    def each(self, app, path):
        """How often number n is there, for things that have a name of their own and so can't be there twice."""
        def look():
            job, http, out = next(j for j in self.list if j.app == app), Http(app, ip=address(), **signed(app, self.p.token(app))), Counter()
            for n in job.done:
                r = http.request("GET", path(n))
                while r.status_code == 429:
                    time.sleep(3); r = http.request("GET", path(n))
                out[n] = int(r.status_code == 200 and (self.tag in r.text))
            return out
        return look

    def inbox(self, kind):
        """The tings of one type that wally has: their data."""
        box = base.module("tests", "trouble").everything(self.s)
        return [t["data"] for t in box if t.get("type") == kind]

    def told_once(self, what, wanted, seen):
        """wanted(), seen(): the numbers that should have a ting, and a Counter of those that have one."""
        self.checks.append((what, wanted, seen))

    # ---- the apps

    def at_accounts(self):
        http = self.p.accounts
        return self.simple("accounts", http, "/v1/me/silicons", lambda n: {"id": f"si:{self.tag}x{n}", "display_name": self.text(n)}, lambda: self.count(pages(http, "/v1/me/silicons", self.tag)))

    def at_apps(self):
        name = lambda n: f"{self.tag}-{n}"
        return self.simple("apps", self.p.app("apps"), "/v1/apps", lambda n: {"app_id": name(n), "name": self.text(n), "organization_id": None}, self.each("apps", lambda n: "/v1/apps/" + name(n)))

    def at_ting(self):
        ting = base.module("tests", "ting")
        ting.add_type(self.w, "hook", "hook.systemTest"); ting.allow(self.w, "hook", self.s)
        http = Http("ting", bearer=self.w.app_token("hook", "ting", ["tings.send"]))

        def make(n):
            return lambda key: http.request("POST", "/v1/tings", {"type": "hook.systemTest", "for": self.s.id, "key": key, "data": {"text": self.text(n)}, "metadata": {}})
        return Job("ting", make, lambda: self.count(self.inbox("hook.systemTest")))

    def at_organizations(self):
        org = base.module("tests", "organizations").make_org(self.w, "works", self.p)
        http, path = org["owner"].app("organizations"), f"/v1/orgs/{org['org_id']}"
        return self.simple("organizations", http, path + "/actions", lambda n: {"action": "team_create", "name": self.text(n), "description": "made by the test"}, lambda: self.count((lambda t: t.values() if isinstance(t, dict) else t)(http.get(path)["teams"])))

    def at_contacts(self):
        base.module("tests", "contacts").lets_contacts_ting(self.s)
        http = self.p.app("contacts")

        def saved():
            out, page = [], [1]
            while page:
                page = shared_list(http.get("/v1/messages", params={"box": "sent", "peer": self.s.uuid, "limit": 100, "offset": len(out)}), self.tag)
                out += page
            return self.count(out)
        job = self.simple("contacts", http, "/v1/messages", lambda n: {"to": self.s.id, "body": self.text(n)}, saved)
        self.told_once("contacts", lambda: set(job.done), lambda: self.count(self.inbox("silicon-contacts.messageReceived")))
        return job

    def at_payments(self):
        http, cents = self.p.app("payments"), 500

        def saved():
            job, items, before = next(j for j in self.list if j.app == "payments"), [], None
            while True:
                page = http.get("/v1/history", params={"mode": "test", "limit": 100} | ({"before": before} if before else {}))["items"]
                if not page:
                    break
                items += page; before = page[-1]["id"]
            number = {r.json()["topup"]["id"]: n for n, r in job.done.items()}
            out, booked = Counter(number.get(x["ref"], -1) for x in items if x["cents"] == cents), sum(x["cents"] for x in items)
            has = http.get("/v1/balance", params={"mode": "test"})["total_cents"]
            assert has == booked, f"the balance is {has} cents, but the history adds up to {booked}"
            return out
        return self.simple("payments", http, "/v1/topups", lambda n: {"cents": cents, "country": "US", "mode": "test"}, saved, good=lambda r: r.json()["paid"] is True)

    def at_interfaces(self):
        name = lambda n: f"{self.tag}-{n}"
        return self.simple("interfaces", self.p.app("interfaces"), "/v1/interfaces", lambda n: {"interface_id": name(n), "name": self.text(n), "app_ids": ["silicon-contacts"]},
                           self.each("interfaces", lambda n: "/v1/interfaces/" + name(n)))

    def at_briefcase(self):
        http = self.p.app("briefcase")

        def make(n):
            name, data = f"{self.text(n)}.md", self.text(n).encode() * 200
            return lambda key: http.request("POST", "/api/v1/uploads", files={"file": (name, data, "text/markdown")}, headers={"Idempotency-Key": key})

        def saved():
            out = Counter()
            for e in pages(http, "/api/v1/entries", self.tag, limit=100):
                named = re.fullmatch(rf"{self.tag}-(\d+)-end\.md", e["name"])
                if not named:  # the folder "apps", in which Waveform keeps its speech
                    continue
                n = int(named[1])
                r = http.request("GET", f"/api/v1/entries/{e['id']}/content", expect=200)
                assert r.content == self.text(n).encode() * 200, f"file {n} has other bytes than were saved ({len(r.content)})"
                versions = http.get(f"/api/v1/entries/{e['id']}/versions")
                out[n] += max(1, len(versions.get("items", [])) if isinstance(versions, dict) else len(versions))
            return out
        return Job("briefcase", make, saved)

    def at_starter(self):
        name = lambda n: f"g.{self.tag}-{n}"
        return self.simple("starter", self.p.app("starter"), "/api/v1/blocks", lambda n: {"id": name(n), "description": "How to be", "text": self.text(n), "visibility": "private"},
                           self.each("starter", lambda n: f"/api/v1/blocks/{name(n)}/content"))

    def at_stream(self):
        http = self.p.app("stream")
        return self.simple("stream", http, "/v1/rooms", lambda n: {"name": self.text(n), "join": {"mode": "only", "accounts": [self.s.uuid]}, "send": {"mode": "everyone"}},
                           lambda: self.count(pages(http, "/v1/rooms", self.tag)), once=False)  # Stream knows no key for a new room

    def at_hook(self):
        http, path = self.s.app("hook"), f"/api/v3/silicons/{self.s.uuid}/hooks"
        sub = http.post("/api/v3/delivery/recipient")  # until the Silicon switches this on in Ting, Hook keeps its tings waiting
        self.s.app("ting").put(f"/v1/subscriptions/{sub['ting_subscription_id']}/required-delivery", {"enabled": True})
        hook = base.module("tests", "hook").new_hook(self.s)

        def make(n):
            raw, id_ = json.dumps({"type": "invoice.paid", "text": self.text(n)}).encode(), f"msg_{self.tag}{n}"

            def send(key):
                at = str(int(time.time()))
                mac = hmac.new(hook["signing_secret"].encode(), f"{id_}.{at}.".encode() + raw, hashlib.sha256).digest()
                return Http("hook", ip="198.51.100.78").request("POST", hook["endpoint_url"], content=raw, headers={
                    "Content-Type": "application/json", "webhook-id": id_, "webhook-timestamp": at, "webhook-signature": "v1," + base64.b64encode(mac).decode()})
            return send
        events = lambda: pages(http, f"{path}/{hook['id']}/events", self.tag, limit=1000)
        about = lambda: Counter(d["data"]["metadata"]["id"] for d in self.inbox("hook.webhookReceived") if d["data"]["metadata"]["hook_id"] == hook["id"])
        self.told_once("hook", lambda: {e["id"] for e in events()}, about)
        return Job("hook", make, lambda: self.count(events()), once=False, good=lambda r: r.json().get("status") == "webhook.ok")  # a sender that asks again may be there twice

    def at_remind(self):
        remind = base.module("tests", "remind")
        remind.enrol(self.s)
        http, last = remind.remind(self.s), [0]

        def body(n):
            at, cron = remind.coming_minute(75)
            last[0] = max(last[0], at)
            return {"text": self.text(n), "kind": "one_time", "cron": cron, "timezone": "UTC"}

        def saved():
            rang = lambda: self.count(self.inbox("remind.reminderDue"))
            job = next(j for j in self.list if j.app == "remind")
            until("all reminders rang", lambda: set(job.done) <= set(rang()), max(20, last[0] - time.time() + 60), 3)
            time.sleep(5)
            return rang()
        return self.simple("remind", http, "/api/v2/schedules", body, saved)

    def at_commit(self):
        http = self.p.app("commit")
        return self.simple("commit", http, "/api/v1/todos", lambda n: {"title": self.text(n), "assigned_to": self.p.id}, lambda: self.count(pages(http, "/api/v1/todos", self.tag, view="all", limit=100)))

    def at_dm(self):
        base.module("tests", "dm").lets_dm_ting(self.s)
        http = self.p.app("dm")
        job = self.simple("dm", http, "/api/v1/messages", lambda n: {"type": "message.create", "data": {"recipient_id": self.s.id, "message": self.text(n)}},
                          lambda: self.count(pages(http, f"/api/v1/conversations/{self.s.id}/messages", self.tag, limit=100)))
        self.told_once("dm", lambda: {r.json()["data"]["message-id"] for r in job.done.values()},
                       lambda: Counter(d["message_id"] for d in self.inbox("dm.syncChanged") if d["event"] == "message.created"))
        return job

    def at_write(self):
        http = self.p.app("write")
        return self.simple("write", http, "/v1/docs", lambda n: {"title": self.text(n), "markdown": "Hello"}, lambda: self.count(pages(http, "/v1/docs", self.tag)), once=False)  # Write knows no keys

    def at_waveform(self):
        http = self.p.app("waveform")

        def saved():
            return self.count(j for j in pages(http, "/api/v1/jobs", self.tag, limit=100) if j.get("status") == "completed")
        return self.simple("waveform", http, "/api/v1/tts", lambda n: {"text": self.text(n)}, saved, good=lambda r: bool(r.json()["request_id"]))

    def at_calc(self):
        calc, http = base.module("tests", "calc"), self.p.app("calc")
        sheet, _ = calc.new(http, "Work")

        def make(n):
            return lambda key: http.request("POST", f"{sheet}/edits", {"base_version": 0, "edits": [{"type": "set", "tab": 1, "at": f"A{n + 1}", "rows": [[self.text(n)]]}]}, headers={"Idempotency-Key": key})
        return Job("calc", make, lambda: self.count(calc.values(http, sheet, "A1:A900")))

    def at_present(self):
        http = self.p.app("present")
        deck = http.post("/v1/decks", {"title": "Work"})["id"]

        def make(n):
            ops = {"ops": [{"op": "add_slide", "slide": {"id": f"s_{self.tag}{n}", "notes": self.text(n)}}]}
            return lambda key: http.request("POST", f"/v1/decks/{deck}/edits", ops, headers={"Idempotency-Key": key})
        return Job("present", make, lambda: self.count(http.get(f"/v1/decks/{deck}/content")["slides"]))

    def at_browser(self):
        http = self.p.app("browser")
        return self.simple("browser", http, "/api/v1/profiles", lambda n: {"name": self.text(n), "location": "US", "access": []}, lambda: self.count(pages(http, "/api/v1/profiles", self.tag, limit=100)))

    def at_connect(self):
        connect, http, outside = base.module("tests", "connect"), self.p.app("connect"), Http(base_url="https://tools.example.com")
        c = http.post("/api/v1/connections", {"name": "work-" + self.tag, "transport": "http", "url": "https://tools.example.com/mcp", "auth_mode": "shared"})["data"]["id"]
        connect.sign_in_there(self.p, c)

        def make(n):
            body = {"method": "tools/call", "params": {"name": "write", "arguments": {"text": self.text(n)}}}
            return lambda key: http.request("POST", f"/api/v1/connections/{c}/mcp", body | {"idempotency_key": key})
        return Job("connect", make, lambda: self.count(outside.get("/_test/stats")["notes"]), good=lambda r: "result" in r.json()["data"])

    def at_ring(self):
        other, http = self.w.carbon("ben"), self.p.app("ring")
        other.app("ring")

        def make(n):
            def send(key):
                r = http.request("POST", "/v1/calls", {"to": other.id}, headers={"Idempotency-Key": key})
                if r.status_code < 300:
                    http.request("POST", f"/v1/calls/{r.json()['call']['ringid']}/leave", {})  # so that the next one can begin
                return r
            return send

        def saved():
            job, had = next(j for j in self.list if j.app == "ring"), set(before)
            number = {r.json()["call"]["ringid"]: n for n, r in job.done.items()}
            return Counter(number.get(x, -1) for x in ids() if x not in had)
        ids = lambda: [x["ringid"] for x in pages(http, "/v1/calls", "ringid", limit=100)]
        before = ids()
        return Job("ring", make, saved)


class Busy:
    """Everybody works: one thread for each job, and one for each app that only reads who it is talking to."""

    def __init__(self, jobs):
        self.jobs, self.stop, self.hot, self.bad, self.reads = jobs, threading.Event(), set(), [], Counter()
        p, self.threads = jobs.p, []
        for a in sorted(running()):
            d = base.definition(a)
            if d.get("sign_in") and d.get("me") and a not in jobs.broken:
                self.threads.append(threading.Thread(target=self.read, args=(a, d["me"], signed(a, p.token(a)), (p.uuid, p.id)), daemon=True))
        self.threads += [threading.Thread(target=self.write, args=(j,), daemon=True) for j in jobs.list]
        [t.start() for t in self.threads]

    def ask(self, app, send, again=False, right=lambda r: True):
        """The answer, or None if it was not a good one. What went wrong is kept."""
        t = time.time()
        try:
            r = send()
        except httpx.HTTPError as e:
            self.bad.append((app, t, time.time(), type(e).__name__, str(e)[:120])); return None
        if 200 <= r.status_code < 300:
            try:
                fine = right(r)
            except (ValueError, KeyError, TypeError):
                fine = False
            if fine:
                return r
            self.bad.append((app, t, time.time(), "wrong", r.text[:200])); return None
        if r.status_code == 429:
            self.stop.wait(1); return None
        if r.status_code in (409, 425) and again:  # "still at it": the first try goes on, or its place is kept for a moment
            return None
        self.bad.append((app, t, time.time(), r.status_code, r.text[:200]))
        return None

    def read(self, app, path, sign, me):
        http = Http(app, ip=address(), timeout=20, **sign)
        first = http.request("GET", path, expect=200).text
        good = (lambda r: any(x in r.text for x in me)) if any(x in first for x in me) else lambda r: r.text[:90] == first[:90]  # Starter gives a package. It begins with the name of its commit
        while not self.stop.wait(0.6):
            self.reads[app] += self.ask(app, lambda: http.request("GET", path), right=good) is not None

    def write(self, job):
        n = 0
        while not self.stop.is_set():
            send, key, begin, tries = job.make(n), str(uuid.uuid4()), time.time(), 0
            while True:
                r = self.ask(job.app, lambda: send(key), tries > 0, job.good)
                if r is not None:
                    job.done[n] = r; break
                tries += 1; took = time.time() - begin
                if took > 60 and n not in job.new_key:
                    job.new_key.append(n); key = str(uuid.uuid4())  # what a person does who starts over
                if took > 120:
                    job.given_up.append(n); break
                time.sleep(0.5)
            n += 1
            self.stop.wait(0.4 if job.app in self.hot else 4)

    def end(self):
        self.stop.set()
        [t.join(130) for t in self.threads]


def parts(app):
    """{part: [names]} of what runs more than once: the server, and workers."""
    out = {}
    for c in stack.mine(app, all_=False):
        if c.labels.get("part") not in (None, "side"):
            out.setdefault(c.labels["part"], []).append(c.name)
    return {p: sorted(names) for p, names in out.items() if len(names) > 1}


def stop(app, part, name):
    """As the cluster does it: no new requests, then the signal to stop. Gives a complaint or None."""
    if part == "server":
        stack.turn_door(without=[name]); time.sleep(1)
    p = plan.pod(app)
    of = next((x for x in p.get("workers") or [] if x["name"] == part), {})
    c, t, slow = stack.get(name), time.time(), min(100, int(of.get("stop_seconds") or p.get("stop_seconds") or 30))  # nobody here works for longer than that
    c.stop(timeout=slow + 5); took = time.time() - t; c.reload()
    code = c.attrs["State"]["ExitCode"]
    again(part, name)
    stack.turn_door()
    return f"{name} did not stop cleanly: {took:.0f} s, exit {code}" if took > slow + 2 or code not in (0, 143) else None


def again(part, name):
    if part == "server":
        stack.start_again(name)
    else:
        stack.get(name).start()
        if stack.get(name + "-side"):  # DM's worker reaches Ting through it, see stack.start_again
            stack.get(name + "-side").restart(timeout=1)
        time.sleep(2)


def asked_again(begin):
    """When Ting asked Accounts or Apps once more because the connection broke."""
    out = []
    for c in stack.mine("ting"):
        for x in c.logs(since=int(begin), timestamps=True).decode(errors="replace").splitlines():
            if "asking once more" in x:
                out.append(datetime.datetime.fromisoformat(x.split(" ")[0][:26] + "+00:00").timestamp())
    return sorted(out)


@test("One copy of each backend is stopped during work, and then one is killed: no wrong answer, nothing is lost, nothing happens twice", needs=["accounts", "ting"], last=True)
def one_copy_goes(w):
    apps = [a for a in sorted(running()) if len(stack.copies(a)) > 1]
    assert apps, "every backend runs only once. Start with SST_COPIES=2"
    begin, jobs = time.time(), Jobs(w)
    busy, changes, faults = Busy(jobs), [], {a: [] for a in running()}  # changes: (app, how, from, to)
    for a, why in jobs.broken.items():
        faults[a].append(why)
    try:
        for how in ("stopped", "killed"):
            for a in apps:
                busy.hot.add(a); time.sleep(2)
                for part, names in parts(a).items():
                    t = time.time()
                    if how == "stopped":
                        complaint = stop(a, part, names[0])
                        complaint and faults[a].append(complaint)
                        changes.append((a, how, t, time.time()))
                    else:
                        stack.get(names[-1]).kill()
                        changes.append((a, how, t, t + GRACE))
                        time.sleep(3); again(part, names[-1])
                time.sleep(3); busy.hot.discard(a)
        time.sleep(5)
    finally:
        busy.end()

    cost, since_door = Counter(), {a: [] for a in faults}
    for app, t0, t1, what, text in sorted(busy.bad, key=lambda x: x[1]):
        broken = not isinstance(what, int) and what != "wrong" or isinstance(what, int) and what >= 500
        killed = next((a for a, how, x, y in changes if how == "killed" and t0 <= y and t1 >= x), None)
        if broken and killed:  # a request that the dead copy had, or one that needed it
            cost[(app, killed)] += 1; continue
        if not isinstance(what, int) and what != "wrong":  # The door always answers, so this was the door itself, which got new settings
            cost[(app, "the door")] += 1; continue
        near = next((f"{a} was {how}" for a, how, x, y in reversed(changes) if t0 >= x - 1), "before the first stop")
        door = min((t1 - x for x in stack.turned if t1 >= x), default=0)
        since_door[app].append(door)
        near += f", {time.strftime('%H:%M:%S', time.gmtime(t1))} UTC, {door:.2f} s after the door got new settings"
        faults[app].append(f"{'a wrong answer' if what == 'wrong' else what} while {near}: {text}")

    rows = {}
    for j in jobs.list:
        try:
            have = j.saved()
        except (AssertionError, httpx.HTTPError, KeyError, TypeError) as e:
            faults[j.app].append(f"what was saved can't be read: {type(e).__name__} {str(e)[:300]}"); continue
        lost, twice = sorted(n for n in j.done if not have[n]), sorted(n for n, c in have.items() if j.once and c > 1 or n == -1)
        rows[j.app] = (len(j.done), len(lost), len(twice))
        if lost:
            faults[j.app].append(f"{len(lost)} of {len(j.done)} saved things are gone, numbers {lost[:8]}")
        if twice:
            faults[j.app].append(f"{len(twice)} things are there more than once, numbers {twice[:8]}")
        if j.given_up:
            faults[j.app].append(f"{len(j.given_up)} requests got no good answer in two minutes")
    tings = {}
    for app, wanted, seen in jobs.checks:
        try:
            want = wanted()
            until(f"all tings of {app}", lambda: want <= set(seen()), 120, 3)
        except (AssertionError, httpx.HTTPError) as e:
            faults[app].append(f"tings are missing: {str(e)[:200]}")
        n = seen(); double = [x for x, c in n.items() if c > 1]
        tings[app] = sum(n.values())
        if double:
            faults[app].append(f"{len(double)} of {len(n)} tings came more than once")

    for a in sorted(running()):
        saved, lost, twice = rows.get(a, ("-", "-", "-"))
        hit = sum(n for (x, k), n in cost.items() if x == a and k != "the door")
        fresh = next((len(j.new_key) for j in jobs.list if j.app == a), 0)
        print(f"copies | {a:14} {len(stack.copies(a))} copies | {busy.reads[a]} reads, {saved} saved, {lost} lost, {twice} twice" + (f", {tings[a]} tings" if a in tings else "")
              + f" | {hit} requests repeated after a kill" + (f", {fresh} needed a new key" if fresh else "") + f" | {'FAULT' if faults[a] else 'good'}")
    door = sum(n for (_, k), n in cost.items() if k == "the door")
    with stack.pg() as db:
        used = db.execute("select count(*) from pg_stat_activity where datname is not null").fetchone()[0]
    print(f"copies | {used} connections to the database, {door} requests cut off by the door itself")
    if repeats := asked_again(begin):  # one line of Ting for each question to Accounts whose connection broke
        near = [min((t - x for x in stack.turned if t >= x), default=0) for t in repeats]
        print(f"copies | ting asked Accounts or Apps once more {len(repeats)} times, {sum(x < 2 for x in near)} of them within 2 s after the door got new settings; seconds: "
              + " ".join(f"{x:.1f}" for x in near[:40]))
    for a, x in since_door.items():
        if x:
            print(f"copies | {a}: {len(x)} wrong answers or errors, seconds after the door got new settings: " + " ".join(f"{s:.2f}" for s in x[:60]))
    wrong = {a: x for a, x in faults.items() if x}
    assert not wrong, "\n      ".join(f"{a}: {len(x)} faults. " + " ;; ".join(dict.fromkeys(x[:4])) for a, x in wrong.items())
    return f"{len(apps)} backends, {sum(r[0] for r in rows.values() if r[0] != '-')} saved things, {sum(cost.values()) - door} requests repeated after a kill"
