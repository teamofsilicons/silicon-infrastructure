"""Everybody can read the log of a run here. So this shows only what can't help an attacker: what starts and works, who talks to whom, the measurements,
and the reason of a failure when something that should work didn't (st/check.py decides). Other failures are only counted."""
import re, sys
MASK = re.compile(r"eyJ[\w.-]+|(sa_app_\w+?_|slt_|whsec_|stk_|sst-)[\w-]{16,}|://[^:/ ]+:[^@ ]+@")
SHOW = re.compile(r"(ok|waits) |\S+ [0-9a-f]{10,}: \d+ containers|\S+: DOES NOT START|Who talks|from  |app  |container  |Once more|\d+ ok, |Requests between|In use means|all together"
                  r"|\S+ +(-> |answered |got )|\S+ +\S+ +\d+ +\d+ +\d+ +\d+|sst-\S+ +\d+( +[\d.]+){4}|finding \|")
hidden = shown = 0
start = False  # the lines below "DOES NOT START" say why, until the next line that starts at the left with a known form
for line in sys.stdin:
    known = SHOW.match(line)
    if line.startswith("PUBLIC "):
        line, known = line[7:], True
        shown += line.startswith("FAILS")
    elif line.startswith("FAILS"):
        hidden += 1
    start = "DOES NOT START" in line or start and not known and not line.startswith("FAILS")
    if known or start or not line.strip():
        print(MASK.sub("***", line.rstrip()[:1200]), flush=True)
if hidden:
    print(f"{hidden} more tests did not pass. Their reasons are not public.")
