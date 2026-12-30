"""Which backend talked to which, and did it work? Read from the door's log, so it counts only what really went from one backend to another."""
import collections, json, re
from . import base, plan, stack


def expected():
    """{(from, to)}: the addresses that deploy/pod.yaml of an app lists, and the messages of Accounts to every app that takes them."""
    out, up = set(), {a for a in base.APPS if stack.copies(a)}
    for a in up:
        p = plan.pod(a)
        given = plan.settings(a)[0]
        for b in up - {a}:
            if f"SILICON_{b.upper()}_BACKEND_URL" in plan.names(p.get("env")) or any(v.startswith((base.url(b), f"http://localhost:{base.local_port(b)}")) for v in given.values()):
                out.add((a, b))
        if a != "accounts" and base.definition(a).get("webhook"):
            out.add(("accounts", a))
    out.discard(("accounts", "interfaces"))  # Accounts uses this address only to check links
    out.discard(("accounts", "organizations"))  # and this one for the links in invitations
    return out


def read(since=0, broken=None):
    """{(from, to): Counter(ok, data, refused, broken)}. What broke before `since` does not count: while everything starts, not everybody is there yet."""
    who = {}
    for c in stack.mine():
        ip = c.attrs["NetworkSettings"]["Networks"].get(base.NET, {}).get("IPAddress")
        if ip and c.labels.get("app"):
            who[ip] = c.labels["app"]
    to = {base.host(a): a for a in base.APPS} | {f"localhost:{base.local_port(a)}": a for a in base.APPS}
    n = collections.defaultdict(collections.Counter)
    for line in open("/door/access.log"):
        r = json.loads(line)
        a, b = who.get(r["request"]["remote_ip"]), to.get(r["request"]["host"])
        if not a or not b or a == b or r["request"]["uri"].startswith(("/readyz", "/healthz")):
            continue
        s, k = r["status"], n[(a, b)]
        if s < 400:  # 101: a live connection. 0: ended by the caller
            k["ok"] += 1
            k["data"] += r["request"]["method"] not in ("GET", "HEAD", "OPTIONS")
        else:
            if s < 500:
                k["refused"] += 1
            elif r["ts"] > since:
                k["broken"] += 1
                if broken is not None:
                    path = re.sub(r"[0-9a-f-]{16,}|(?<=/)[^/]*[0-9][^/]*(?=/|$)(?<!/v1)(?<!/v2)", "*", r["request"]["uri"].split("?")[0])
                    broken[f"{a} -> {b} {r['request']['method']} {path} {s}"] += 1
    return n


def table(since=0):
    broken = collections.Counter()
    n, want = read(since, broken), expected()
    pairs = sorted(want | set(n), key=lambda x: (base.APPS.index(x[0]), base.APPS.index(x[1])))
    out = ["", "Who talks to whom (requests that arrived; data = something was sent or changed)", f"{'from':14} {'to':14} {'ok':>6} {'data':>6} {'refused':>8} {'broken':>7}"]
    for a, b in pairs:
        k = n.get((a, b), {})
        out.append(f"{a:14} {b:14} {k.get('ok', 0):6} {k.get('data', 0):6} {k.get('refused', 0):8} {k.get('broken', 0):7}" + ("" if k.get("ok") else "   NOT SEEN" if not k else "   NEVER WORKED"))
    out += [f"broken: {what}, {times} times" for what, times in broken.most_common(20)]
    apps = [a for a in base.APPS if stack.copies(a)]
    good = {p for p, k in n.items() if k["ok"]}
    out += ["", f"{'app':14} sends to / gets from (what worked)"]
    for a in apps:
        out.append(f"{a:14} -> {', '.join(b for x, b in sorted(good) if x == a) or 'nobody'}   <- {', '.join(x for x, b in sorted(good) if b == a) or 'nobody'}")
    print("\n".join(out))
    base.RESULTS.mkdir(exist_ok=True)
    (base.RESULTS / "talks.json").write_text(json.dumps([{"from": a, "to": b, "expected": (a, b) in want, **n.get((a, b), {})} for a, b in pairs], indent=1))
