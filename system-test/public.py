"""Everybody can read the log of a run here. The tests themselves only count the checks about who may see or do what (st/check.py, st/net.py).
This lets through the lines we know, and masks whatever looks like a key or a token."""
import re, sys
MASK = re.compile(r"eyJ[\w.-]+|(sa_app_\w+?_|slt_|whsec_|stk_|sst-)[\w-]{16,}|://[^:/ ]+:[^@ ]+@")
SHOW = re.compile(r"(ok|waits|FAILS|log) |access checks: |\S+ [0-9a-f]{10,}: \d+ containers|\S+: DOES NOT START|Who talks|from  |app  |container  |Once more|\d+ ok, "
                  r"|Requests between|In use means|all together|\S+ +(-> |answered |got )|\S+ +\S+ +\d+ +\d+ +\d+ +\d+|sst-\S+ +\d+( +[\d.]+){4}|finding \|")
WHY = re.compile(r"FAILS|\S+: DOES NOT START")
why = False  # the lines below these say why, until the next line of a known form
for line in sys.stdin:
    known = SHOW.match(line)
    why = bool(WHY.match(line)) or why and not known
    if known or why or not line.strip():
        print(MASK.sub("***", line.rstrip()[:1200]), flush=True)
