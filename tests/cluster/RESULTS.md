# Trial cluster: test results

26 December 2026, commit 3cea08a, GitHub run 51908448062. A throwaway cluster on GitHub with the sample app and the real Accounts. **38 of 38 checks good.**

| What happens | Result |
|---|---|
| An update, one copy | 0 of 6,001 requests lost, 12 seconds |
| An update, two copies | 0 of 8,001 lost, 18 seconds. The copies run on two servers |
| An update of Accounts, one copy | 0 of 3,751 lost, 12 seconds |
| A new version never gets ready | Reported after 37 seconds. The old one keeps working, 0 of 7,001 lost |
| A new version crashes at the start | Reported after 36 seconds. The old one keeps working, 0 of 7,000 lost |
| `migrate` fails | Reported after 6 seconds. The old one keeps working, 0 of 4,000 lost |
| A server is emptied, two copies | 0 of 6,001 lost |
| A server is emptied, one copy | **200 of 6,000 lost** (503), until the new copy is ready |
| A server dies | Noticed after 53 seconds, everything runs elsewhere after 85. **1,270 of 7,305 requests lost** in that time, although a second copy was running |
| Much load | A third copy after 32 seconds, 0 of 6,001 lost |
| A practice copy | Reaches its own database, its own bucket and other practice copies. No way to real apps, the internet or Kubernetes |
| Accounts at rest | 10m processor, 9 MiB memory |

**Different on AWS:** the load balancer there asks every copy each 10 seconds whether it is well, and this one doesn't. So a dead server should cost fewer requests there; we haven't measured it.
**Not tested here:** the real size of the servers (here they are containers on one computer), AWS's own load balancer, servers that AWS adds by itself, RDS, and the other 21 real apps.
