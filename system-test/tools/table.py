"""The newest result of every test, one line per backend. Reads results/runs."""
import json, pathlib, sys
here = pathlib.Path(__file__).resolve().parent.parent
last = {}
for f in sorted((here / "results/runs").glob("*.json")):
    for r in json.loads(f.read_text()):
        if r["result"] == "waits" and (r["app"], r["title"]) in last:
            continue
        last[(r["app"], r["title"])] = r | {"run": f.stem}
for app in sys.argv[1:] + ["access", "trouble"]:
    mine = [r for (a, _), r in last.items() if a == app]
    pod = here / f"pods/{app}.yaml"
    commit = pod.read_text().split("\n")[0].split()[-1] if pod.exists() else "no image"
    count = {k: sum(r["result"] == k for r in mine) for k in ("ok", "FAILS", "waits")}
    print(f"{app:14} {commit:11} {count['ok']} ok, {count['FAILS']} fail, {count['waits']} wait")
    for r in mine:
        if r["result"] != "ok":
            print(f"      {r['result']:5} {r['title']}  [{r['run']}]")
