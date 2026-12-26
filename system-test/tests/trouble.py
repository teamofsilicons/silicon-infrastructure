"""Trouble during use. Nothing may be lost, and everything must recover by itself."""
import secrets, threading, time
import httpx
from st import base, stack
from st.check import running, test
from st.net import Http, until
from st.people import signed


class Use:
    """People who use every app all the time. Counts what fails."""

    def __init__(self, w, apps):
        self.stop, self.bad, self.n, self.gaps = threading.Event(), [], {}, {}
        ada = w.carbon("ada")
        self.threads = []
        for a in apps:
            d = base.definition(a)
            if d.get("sign_in") and d.get("me"):
                self.threads.append(threading.Thread(target=self._go, args=(a, d["me"], signed(a, ada.token(a))), daemon=True))
        for t in self.threads:
            t.start()

    def _go(self, a, path, sign):
        h, last = Http(a, timeout=15, **sign), time.time()
        while not self.stop.is_set():
            t = time.time()
            try:
                s = h.c.get(path).status_code
            except httpx.HTTPError as e:
                s = type(e).__name__
            self.n[a] = self.n.get(a, 0) + 1
            if s in (200, 429):  # 429: this app's own limit for one person
                self.gaps[a] = max(self.gaps.get(a, 0), t - last); last = time.time()
            else:
                self.bad.append((t, a, s))
            time.sleep(0.25)

    def end(self):
        self.stop.set()
        for t in self.threads:
            t.join(20)
        return self.bad


def everything(scout):
    """The whole inbox: [{id, data}]"""
    out, cursor = [], None
    while True:
        p = scout.app("ting").get("/v1/inbox", params={"limit": 100} | ({"cursor": cursor} if cursor else {}))
        out += p["items"]; cursor = p.get("next_cursor")
        if not cursor:
            return out


@test("Each backend is stopped and started again during use: it works again, what was saved is there, and nothing happens twice", needs=["accounts", "ting"], last=True)
def stop_each(w):
    ting = base.module("tests", "ting")
    scout, run, org = w.silicon("scout"), secrets.token_hex(4), w.org() if "organizations" in running() else None
    ting.add_type(w, "hook", "hook.systemTest"); ting.allow(w, "hook", scout)
    saved = {}  # something of each app that a member of the organization can open
    for a in sorted(running() - {"accounts"}) if org else []:
        d = base.definition(a)
        if d.get("sign_in") and d.get("org_check"):
            method, path = d["org_check"](w, org["member"], org)
            org["member"].app(a).request(method, path, expect=[200, 201, 204]); saved[a] = (method, path)
    use, sent, given_up, done = Use(w, sorted(running())), [], [], threading.Event()

    def sender():
        """Sends one ting after the other, each with one key until Ting takes it, as our backends do."""
        i = 0
        while not done.is_set():
            key, end = f"{run}-{i}", time.time() + 90
            while True:
                try:
                    sent.append(ting.send(w, "hook", scout.id, "hook.systemTest", {"run": run, "n": i}, key)["id"]); break
                except (AssertionError, httpx.HTTPError) as e:
                    if time.time() > end:
                        given_up.append(str(e)[:200]); break
                    time.sleep(0.5)
            i += 1; time.sleep(0.25)
    t = threading.Thread(target=sender, daemon=True); t.start()
    slow, away, wrong = {}, {}, []
    for a in sorted(running()):
        names, t0 = stack.copies(a), time.time()
        for n in names:
            c = stack.get(n); c.stop(timeout=35); took = time.time() - t0; c.reload()
            if took > 32 or c.attrs["State"]["ExitCode"] not in (0, 143):
                slow[a] = f"{took:.0f} s, exit {c.attrs['State']['ExitCode']}"
        t1 = time.time()
        for n in names:
            stack.start_again(n)
        d = base.definition(a)
        if d.get("sign_in") and d.get("me"):
            until(f"{a} works again with the old sign-in", lambda: w.carbon("ada").app(a).request("GET", d["me"]).status_code == 200, 60)
        away[a] = round(time.time() - t1, 1)
    settled = time.time() + 2
    time.sleep(5); done.set(); t.join(120); bad = use.end()
    for a, (method, path) in saved.items():
        r = org["member"].app(a).request(method, path)
        if r.status_code not in (200, 201, 204):
            wrong.append(f"{a} lost {path}: {r.status_code}")
    late = {}
    for at, a, s in bad:
        if at > settled:  # all backends run again, and still one does not answer
            late[a] = s
    box = [x for x in everything(scout) if (x.get("data") or {}).get("run") == run]
    ids, ns = {x["id"] for x in box}, [x["data"]["n"] for x in box]
    assert set(sent) <= ids and not given_up, f"{len(set(sent) - ids)} of {len(sent)} accepted tings are not in the inbox, {len(given_up)} never went out"
    assert len(ns) == len(set(ns)), f"{len(ns) - len(set(ns))} tings came twice"
    assert not wrong and not slow and not late, "; ".join(wrong + ([f"did not stop cleanly: {slow}"] if slow else []) + ([f"still failing: {late}"] if late else []))
    return f"{len(sent)} tings and {len(saved)} saved things all there once; ready again after {max(away.values())} s at most ({max(away, key=away.get)})"


@test("Accounts is away for a minute: the others stay up, say so clearly, and recover", needs=["accounts", "ting"], last=True)
def accounts_away(w):
    apps = sorted(running() - {"accounts"})
    tokens = {a: w.carbon("ada").token(a) for a in apps if base.definition(a).get("sign_in") and base.definition(a).get("me")}
    names, not_ready, still, wrong = stack.copies("accounts"), set(), set(), {}
    try:
        for n in names:
            stack.get(n).stop(timeout=30)
        end = time.time() + 60
        while time.time() < end:
            for a in apps:
                for c in stack.copies(a):
                    if httpx.get(f"http://{c}:8080/readyz", timeout=10).status_code >= 300:
                        not_ready.add(c)
                if a in tokens:
                    s = Http(a, timeout=30, **signed(a, tokens[a])).c.get(base.definition(a)["me"]).status_code
                    if s == 200:
                        still.add(a)
                    elif s in (401, 403):
                        wrong[a] = s  # this would sign people out although nothing is wrong with their sign-in
            time.sleep(3)
    finally:
        for n in names:
            stack.start_again(n)
    t0, back = time.time(), {}
    for a in tokens:
        until(f"{a} works again", lambda: Http(a, **signed(a, tokens[a])).c.get(base.definition(a)["me"]).status_code == 200, 60)
        back[a] = round(time.time() - t0)
    assert not not_ready, f"/readyz failed at {sorted(not_ready)} because Accounts was away"
    assert not wrong, f"these answered as if the sign-in was wrong (people would be signed out): {wrong}"
    return f"worked without Accounts: {', '.join(sorted(still)) or 'none'}; slowest to recover: {max(back.values(), default=0)} s"


@test("Postgres restarts: all come back by themselves, and nothing is gone", needs=["accounts", "ting"], last=True)
def postgres(w):
    ting = base.module("tests", "ting")
    scout = w.silicon("scout")
    ting.add_type(w, "hook", "hook.systemTest"); ting.allow(w, "hook", scout)
    before = [ting.send(w, "hook", scout.id, "hook.systemTest", {"n": i})["id"] for i in range(5)]
    ages = {c.name: c.attrs["State"]["StartedAt"] for c in stack.mine(all_=False)}
    stack.get("sst-postgres").restart(timeout=30)
    stack.wait("Postgres", lambda: stack.pg().execute("select 1").fetchone())
    t0, late = time.time(), {}
    for a in sorted(running()):
        for c in stack.copies(a):
            stack.ready(c, 60)
        d = base.definition(a)
        if d.get("sign_in") and d.get("me"):
            until(f"{a} works again", lambda: w.carbon("ada").app(a).request("GET", d["me"]).status_code == 200, 60)
        late[a] = round(time.time() - t0)
    died = [c.name for c in stack.mine(all_=True) if c.name in ages and c.name != "sst-postgres" and c.attrs["State"]["StartedAt"] != ages[c.name] or c.status == "exited" and not c.name.endswith("migrate")]
    have = {x["id"] for x in scout.app("ting").get("/v1/inbox", params={"limit": 100})["items"]}
    assert set(before) <= have, "tings are gone"
    assert not died, f"these stopped instead of waiting for the database: {died}"
    return f"all back after {max(late.values())} s"
