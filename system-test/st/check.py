"""The test runner. A test is a function with one argument, the world:

    from st.check import test

    @test("A webhook arrives and is delivered", main=True)
    def webhook(w):
        ada = w.carbon("ada")
        hook = ada.app("hook")
        ...
"""
import concurrent.futures, json, os, re, threading, time, traceback
from . import base, net, people, stack, talks

TESTS = []


def test(title, main=False, needs=(), last=False):
    """main: this is the app's most important path. needs: other backends that must run. last: runs after all others (trouble)."""
    def add(f):
        f.title, f.main, f.needs, f.last = title, main, needs, last
        TESTS.append(f)
        return f
    return add


class World:
    """People and organizations are made once for a run and shared, because every sign-up costs an email code."""

    def __init__(self):
        self._c, self._s, self._o, self.lock = {}, {}, {}, threading.RLock()

    def carbon(self, name):
        with self.lock:
            if name not in self._c:
                self._c[name] = people.Carbon(name)
            return self._c[name]

    def silicon(self, name, custodian="ada"):
        with self.lock:
            if name not in self._s:
                self._s[name] = people.Silicon(name, self.carbon(custodian))
            return self._s[name]

    def org(self, name="acme", owner="ada"):
        """{"org_id", "owner" (work account, a Person)}: see tests/organizations.py for how it is made."""
        with self.lock:
            if name not in self._o:
                self._o[name] = base.module("tests", "organizations").make_org(self, name, self.carbon(owner))
            return self._o[name]

    def app_http(self, app):
        """Accounts, called with an app's own id and secret."""
        return net.Http("accounts", basic=(base.app_id(app), base.app_secret(app)))

    def app_token(self, from_app, to_app, scopes):
        """A proof with which one of our backends calls another (for example to send a ting)."""
        return self.app_http(from_app).post("/v1/proofs/app-verification", {"receiving_app": base.app_id(to_app), "scopes": list(scopes)}, key=True)["proof_token"]

    copies = staticmethod(stack.copies)

    def direct(self, container, **kw):
        """One certain copy, without the door: w.direct("sst-ting-2")"""
        return net.Http(base_url=f"http://{container}:8080", **kw)


def is_open(t, e):
    """The log is public. A test called "access N" that fails may have found an open door, so it is only counted, unless something was plainly closed or broken."""
    if not t.title.startswith("access "):
        return False
    if net.trail.open:
        return True
    if isinstance(e, net.Broken) or not isinstance(e, AssertionError):  # or the test itself broke
        return False
    return not re.search(r" answered [45]\d\d, expected ", str(e))


def running():
    return {a for a in base.APPS if stack.copies(a)}


def run(files=None, keep_going=True):
    known = files or [p.stem for p in sorted((base.ROOT / "tests").glob("*.py"))]
    up, results, w, begin = running(), [], World(), time.time()
    order = []
    for name in sorted(known, key=lambda n: base.APPS.index(n) if n in base.APPS else 99):
        before = len(TESTS)
        if base.module("tests", name) is None:
            print(f"no tests/{name}.py"); continue
        order += [(name, t) for t in TESTS[before:]]
    def one(name, t):
        missing = [a for a in ([name] if name in base.APPS else []) + list(t.needs) if a not in up]
        r = {"app": name, "title": t.title, "main": t.main}
        net.trail.items, net.trail.open = [], False
        t0 = time.time()
        if missing:
            r["result"] = "waits"; r["why"] = "does not run yet: " + ", ".join(missing)
        else:
            try:
                extra = t(w)
                r["result"] = "ok"
                if extra:
                    r["note"] = str(extra)
            except Exception as e:  # noqa: BLE001 - one broken test must not stop the others
                r["result"], r["why"] = "FAILS", f"{type(e).__name__}: {e}" if not isinstance(e, net.Unexpected) else str(e)
                r["where"] = traceback.format_exc().strip().splitlines()[-4:]
                r["trail"], r["open"] = net.trail.items[-14:], is_open(t, e)
        r["seconds"] = round(time.time() - t0, 1)
        out = [f"{r['result']:5} {name:14} {t.title} ({r['seconds']} s)" + (f"  [{r['note']}]" if r.get("note") else "")]
        if r["result"] == "FAILS":
            out += ["      " + r["why"]] + ["      " + x.strip() for x in r["where"][:-1] if x.strip(" ^~")] + ["        | " + (x if len(x) < 420 else x[:210] + " ... " + x[-200:]) for x in r["trail"][-5:]]
        elif r["result"] == "waits":
            out.append("      " + r["why"])
        if t.title.startswith("access "):
            if r["result"] == "ok" or r.get("open"):
                net.access.note(r.get("open") and f"{t.title}: {r['why']}")
            if (r["result"] != "FAILS" or r.get("open")) and not os.environ.get("SST_PRIVATE"):
                return r
        print("\n".join(out))
        return r

    # The apps side by side, the tests of one app one after the other. What disturbs everybody comes at the end, alone.
    together = [[(n, t) for n, t in order if n == name and name in base.APPS and not t.last] for name in dict.fromkeys(n for n, _ in order)]
    with concurrent.futures.ThreadPoolExecutor(5) as pool:
        for group in pool.map(lambda g: [one(*x) for x in g], together):
            results += group
    results += [one(n, t) for n, t in order if not t.last and n not in base.APPS]
    talks.table(begin)  # before the trouble, because a container may get another address when it starts again
    trouble = [one(n, t) for n, t in order if t.last]
    results += trouble
    if trouble:
        print("\nOnce more after the trouble: each app's most important path")
        results += [one(n, t) | {"title": "Once more after the trouble: " + t.title} for n, t in order if t.main and not t.last]
    base.RESULTS.mkdir(exist_ok=True)
    (base.RESULTS / "test.json").write_text(json.dumps(results, indent=1, ensure_ascii=False))
    shown = [r for r in results if not r["title"].startswith("access ") or r["result"] == "FAILS" and not r["open"]]
    bad = [r for r in shown if r["result"] == "FAILS"]
    stack.save_logs({r["app"] for r in bad})
    print(f"\n{sum(r['result'] == 'ok' for r in shown)} ok, {len(bad)} fail, {sum(r['result'] == 'waits' for r in shown)} wait for their backend")
    print(f"access checks: {net.access.ok} ok, {len(net.access.bad)} failed (which ones is not public)")
    if os.environ.get("SST_PRIVATE"):
        print("\n".join("   " + x for x in net.access.bad))
    return 1 if bad or net.access.bad else 0
