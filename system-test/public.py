"""Everybody can read the log of a run here. All people, data and keys in it are made up.
This lets through the lines we know, and masks whatever looks like a key or a token."""
import re, sys
from st.mask import mask
SHOW = re.compile(r"(ok|waits|FAILS|log) |access checks: |\S+ [0-9a-f]{10,}: \d+ containers|\S+: DOES NOT START|Who talks|from  |app  |container  |Once more|\d+ ok, "
                  r"|Requests between|In use means|all together|\S+ +(-> |answered |got )|\S+ +\S+ +\d+ +\d+ +\d+ +\d+|sst-\S+ +\d+( +[\d.]+){4}|finding \||copies \|")
WHY = re.compile(r"FAILS|\S+: DOES NOT START")
why = False  # the lines below these say why, until the next line of a known form
for line in sys.stdin:
    known = SHOW.match(line)
    why = bool(WHY.match(line)) or why and not known
    if known or why or not line.strip():
        print(mask(line.rstrip())[:1200], flush=True)
