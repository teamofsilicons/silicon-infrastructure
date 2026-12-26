import collections, json, sys, time
from . import base


def up(names):
    from . import people, plan, stack
    apps = [a for a in base.APPS if (a in names if names else True) and plan.pod(a)]
    for a in names:
        if a not in apps and a in base.APPS:
            print(f"{a}: no pods/{a}.yaml, build it first")
    stack.shared()
    ok, bad = [], []
    for a in apps:
        t = time.time()
        try:
            started = stack.start_app(a)
            for name, health in started:
                if health:
                    stack.ready(name, port=None if health is True else health)
            stack.turn_door()
            if a == "accounts":
                stack.wait("Accounts through the door", lambda: __import__("st.net", fromlist=["Http"]).Http("accounts").get("/readyz", expect=200))
                people.register_apps()
            people.set_signin(a)
            if base.definition(a).get("webhook"):
                people.set_webhook(a, base.definition(a)["webhook"])
            after = base.definition(a).get("after_start")
            if after:
                after(plan.Values(a, plan.pod(a)))
            ok.append(a)
            print(f"{a} {plan.commit(a)}: {len(started)} containers answer after {time.time() - t:.0f} s")
        except (Exception, SystemExit) as e:  # noqa: BLE001 - one backend that fails must not stop the others
            bad.append(a)
            print(f"{a}: DOES NOT START: {type(e).__name__} {e}")
            stack.save_logs()
    stack.turn_door()
    base.save("up", {"ok": ok, "bad": bad, "at": time.time()})
    findings()
    return 1 if bad else 0


def findings():
    for a, xs in base.load("findings", {}).items():
        for x in xs:
            print(f"finding | {a} | {x}")


def status():
    from . import stack
    for c in sorted(stack.mine(), key=lambda c: c.name):
        print(f"{c.name:30} {c.status:10} {c.attrs['State'].get('Health', {}).get('Status', '')} restarts={c.attrs['RestartCount']} oom={c.attrs['State']['OOMKilled']}")


def requests_():
    from . import stack
    who = {}
    for c in stack.mine():
        ip = c.attrs["NetworkSettings"]["Networks"].get(base.NET, {}).get("IPAddress")
        who[ip] = c.labels.get("app") or c.name
    who[base.RUNNER_IP] = "the test"
    n, slow = collections.Counter(), collections.defaultdict(list)
    for line in open("/door/access.log"):
        r = json.loads(line)
        k = (who.get(r["request"]["remote_ip"], r["request"]["remote_ip"]), r["request"]["host"])
        n[k] += 1; slow[k].append(r["duration"])
    total = collections.Counter()
    for (a, _), x in n.items():
        total[a] += x
    out = [{"from": a, "to": h, "requests": x, "slowest_5_percent_ms": round(sorted(slow[(a, h)])[int(x * .95) if x > 1 else 0] * 1000)} for (a, h), x in n.most_common()]
    for r in out:
        print(f"{r['from']:16} -> {r['to']:46} {r['requests']:7}  95%: {r['slowest_5_percent_ms']} ms")
    base.RESULTS.mkdir(exist_ok=True)
    (base.RESULTS / "requests.json").write_text(json.dumps(out, indent=1))


def numbers(seconds=20):
    from . import stack
    cs = [c for c in stack.mine(all_=False)]

    def look():
        out = {}
        for c in cs:
            s = c.stats(stream=False, one_shot=True)
            m = s["memory_stats"]
            out[c.name] = (time.time(), s["cpu_stats"]["cpu_usage"]["total_usage"], m.get("usage", 0) - m.get("stats", {}).get("inactive_file", 0), m.get("limit", 0), s.get("pids_stats", {}).get("current"))
        return out
    a = look(); time.sleep(float(seconds)); b = look()
    out = []
    for n in sorted(b):
        cpu = (b[n][1] - a[n][1]) / 1e9 / (b[n][0] - a[n][0])
        out.append({"name": n, "memory_mb": round(b[n][2] / 1048576, 1), "limit_mb": round(b[n][3] / 1048576), "cpu_m": round(cpu * 1000, 1), "threads": b[n][4]})
        print(f"{n:30} {out[-1]['memory_mb']:8} MB of {out[-1]['limit_mb']:5}   {out[-1]['cpu_m']:7} m processor   {out[-1]['threads']} threads")
    print(f"all together: {sum(x['memory_mb'] for x in out):.0f} MB")
    base.RESULTS.mkdir(exist_ok=True)
    (base.RESULTS / f"numbers-{int(time.time())}.json").write_text(json.dumps(out, indent=1))


def main(a):
    cmd, rest = (a[0], a[1:]) if a else ("status", [])
    if cmd == "standins":
        from . import standins
        return standins.serve()
    if cmd == "s3":
        from . import s3
        return s3.main()
    if cmd == "side":
        from . import side
        return side.serve([int(p) for p in rest])
    from . import certs
    certs.authority()
    from . import stack
    if cmd == "up":
        return up(rest)
    if cmd == "both":  # start and test in one go, because each command waits for a place
        from . import check
        return up(rest) | (check.run(rest) or 0)
    if cmd == "talks":
        from . import talks
        return talks.table()
    if cmd == "measure":
        from . import measure
        return measure.run()
    if cmd == "test":
        from . import check
        return check.run(rest)
    if cmd == "down":
        for c in (x for n in rest for x in stack.mine(n)) if rest else stack.mine():
            c.remove(force=True, v=True)
        return stack.turn_door() if rest else None
    if cmd == "logs":
        for c in [stack.get(rest[0])] if rest[0].startswith("sst-") else stack.mine(rest[0]):
            print(f"==== {c.name}\n{stack.tail(c, int(rest[1]) if len(rest) > 1 else 40)}")
        return
    if cmd == "sql":
        with stack.pg(base.app_id(rest[0]).replace("-", "_")) as c:
            for row in c.execute(rest[1]).fetchall():
                print(row)
        return
    return {"status": status, "findings": findings, "requests": requests_, "numbers": lambda: numbers(*rest), "door": stack.turn_door,
            "register": lambda: __import__("st.people", fromlist=["x"]).register_apps() and None}[cmd]()


sys.exit(main(sys.argv[1:]) or 0)
