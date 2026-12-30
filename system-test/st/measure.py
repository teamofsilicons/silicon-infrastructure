"""Memory and processor per container, idle and in use, and which app sends how many requests to others."""
import collections, json, threading, time
import httpx
from . import base, stack

IDLE, BUSY, RATE = 20, 30, 20  # seconds, seconds, requests per second to every app


def look(cs):
    out = {}

    def one(c):
        s = c.stats(stream=False, one_shot=True); m = s["memory_stats"]
        out[c.name] = (time.time(), s["cpu_stats"]["cpu_usage"]["total_usage"], (m.get("usage", 0) - m.get("stats", {}).get("inactive_file", 0)) / 1048576, m.get("limit", 0) / 1048576)
    ts = [threading.Thread(target=one, args=(c,)) for c in cs]
    [t.start() for t in ts]; [t.join() for t in ts]
    return out


def use(app, path, token, end, took, bad, limited):
    """RATE requests per second from four connections, each at its own fixed times."""
    from .net import Http
    from .people import signed

    def one(k):
        h, i = Http(app, timeout=20, **signed(app, token)), 0
        t0 = time.time() + k / RATE
        while (at := t0 + i * 4 / RATE) < end:
            time.sleep(max(0, at - time.time())); t = time.time()
            try:
                r = h.c.get(path)
                (took if r.status_code == 200 else limited if r.status_code == 429 else bad).append(time.time() - t)
            except httpx.HTTPError:
                bad.append(time.time() - t)
            i += 1
    return [threading.Thread(target=one, args=(k,), daemon=True) for k in range(4)]


def door(since, who):
    n = collections.Counter()
    for line in open("/door/access.log"):
        r = json.loads(line)
        if r["ts"] >= since:
            n[(who.get(r["request"]["remote_ip"], "?"), r["request"]["host"])] += 1
    return n


def run():
    from . import check
    from .people import Carbon
    cs = [c for c in stack.mine(all_=False) if c.labels.get("part") != "side" and c.name != "sst-runner"]
    who = {c.attrs["NetworkSettings"]["Networks"][base.NET]["IPAddress"]: c.labels.get("app") or c.name for c in stack.mine(all_=False) if base.NET in c.attrs["NetworkSettings"]["Networks"]}
    who[base.RUNNER_IP] = "the test"
    a = look(cs); t0 = time.time(); time.sleep(IDLE); b = look(cs); idle_door = door(t0, who)
    ada, apps = Carbon("ada"), {}
    for app in sorted(check.running()):
        d = base.definition(app)
        if d.get("sign_in") and d.get("me"):
            apps[app] = (d["me"], ada.token(app))
    time.sleep(2)
    took, bad, limited, threads = collections.defaultdict(list), collections.defaultdict(list), collections.defaultdict(list), []
    t1 = time.time(); c1 = look(cs)
    for app, (path, token) in apps.items():
        threads += use(app, path, token, t1 + BUSY, took[app], bad[app], limited[app])
    [t.start() for t in threads]; [t.join(BUSY + 25) for t in threads]
    c2 = look(cs); busy = door(t1, who); seconds = time.time() - t1
    rows, total = [], [0, 0]
    print(f"{'container':32}{'limit':>8}{'idle':>9}{'in use':>9}{'idle':>10}{'in use':>10}   (memory in MB, processor in thousandths of a core)")
    for c in sorted(cs, key=lambda c: c.name):
        n = c.name
        cpu = lambda x, y: (y[n][1] - x[n][1]) / 1e6 / (y[n][0] - x[n][0])
        row = {"name": n, "app": c.labels.get("app"), "part": c.labels.get("part"), "limit_mb": round(a[n][3]), "idle_mb": round(b[n][2], 1), "busy_mb": round(c2[n][2], 1), "idle_m": round(cpu(a, b), 1), "busy_m": round(cpu(c1, c2), 1)}
        rows.append(row); total[0] += row["idle_mb"]; total[1] += row["busy_mb"]
        print(f"{n:32}{row['limit_mb']:8}{row['idle_mb']:9}{row['busy_mb']:9}{row['idle_m']:10}{row['busy_m']:10}")
    print(f"all together: {total[0]:.0f} MB idle, {total[1]:.0f} MB in use\n")
    print(f"In use means: {RATE} requests per second to each app's own page of the signed-in person, for {BUSY} s")
    for app in apps:
        x = sorted(took[app]) or [0]
        print(f"{app:16} answered {len(took[app]):4}, failed {len(bad[app]):3}, refused by its own limit {len(limited[app]):3}, middle {x[len(x) // 2] * 1000:.0f} ms, slowest 5 percent from {x[int(len(x) * .95)] * 1000:.0f} ms")
    print("\nRequests between the backends, for each request that the app got (from people and from other backends)")
    per, got = collections.Counter(), collections.Counter()
    for (_, host), n in busy.items():
        for a in base.APPS:
            if host in (base.host(a), f"localhost:{base.local_port(a)}"):
                got[a] += n
    for (src, host), n in busy.items():
        if src in base.APPS:
            per[(src, host)] = n / max(1, got[src])
    for a, n in got.most_common():
        print(f"{a:16} got {n / seconds:6.1f} requests per second")
    for (src, host), n in per.most_common():
        print(f"{src:16} -> {host:46} {n:.2f}")
    print("\nRequests between the backends while nobody uses them, per minute")
    for (src, host), n in idle_door.most_common():
        if src != "the test":
            print(f"{src:16} -> {host:46} {n * 60 / IDLE:.0f}")
    base.RESULTS.mkdir(exist_ok=True)
    (base.RESULTS / "measure.json").write_text(json.dumps({"containers": rows, "per_request": [[*k, round(v, 3)] for k, v in per.items()], "idle_per_minute": [[*k, v * 60 / IDLE] for k, v in idle_door.items()], "seconds": seconds}, indent=1))
