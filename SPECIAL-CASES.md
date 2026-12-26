# Special cases: Ring, Stream, Space Station, and converters

Last updated: 2026-12-26

Most backends answer a request and forget it. These do not. "To test" means: not proven yet, so it is one of the first tests in staging.

## Ring: live calls

Ring has three programs: the server (sign-in, call list, notifications), LiveKit (carries sound and picture, over UDP), and the media program (the voices of
silicons, recordings, transcripts).

| Way | Good | Bad |
|---|---|---|
| **A. Server in pods, LiveKit and the media program on one small server of their own** | Works the way calls work today. No tricks with UDP | One server that we still update by hand, at a quiet moment |
| B. Everything in Kubernetes | One way for all | LiveKit needs the server's own network, one LiveKit per server, public servers, Valkey, and up to 5 hours to stop. Our servers are private, which LiveKit says it doesn't support |
| C. LiveKit's own cloud | Nothing to look after | Calls go through another company, with its own price. Not looked into |

**Recommendation: A.** The part that people sign in to and that needs no downtime becomes normal pods. The call part stays simple. A call always lives on one
LiveKit server, also with B, so B would not save a running call when its server breaks. When one server is no longer enough, add a second one plus Valkey.
What A needs: records in Postgres, recordings in S3, and nothing kept on the media server, so that it can be built again from a file at any time.

## Stream: live rooms

Stream's manager has a plan in which any copy can take any connection and passes it on to the copy where the room lives. That fits Kubernetes.

- **WebSocket and HTTP** go through the shared load balancer, like every other app.
- **QUIC (UDP)** needs a second load balancer, a Network Load Balancer, only for Stream. It sends all packets of one connection to the same copy. It
  forgets a connection after 120 silent seconds, and that can't be changed; Stream sends a sign of life every 10 seconds, so this fits.
- When a phone changes from Wi-Fi to mobile, its connection may arrive at another copy. Then it has to connect again.
- **Certificate:** with QUIC the program itself does the encryption, so it needs the certificate in the pod. AWS can hand out a certificate for this, and
  it has to be put in place again at every renewal. This is the one extra piece to look after.
- **Stopping:** rooms move to another copy and people reconnect within seconds, so 30 seconds are enough. No hours of waiting.

**Recommendation:** first WebSocket and HTTP in pods. The new relay's UDP part stays on one small server of its own, next to Ring's, until the way with the second
load balancer has passed a test in staging. Then it moves in too, and the small server goes away.
**To test:** a UDP load balancer made by EKS Auto Mode (AWS's page shows only TCP examples), and the QUIC certificate.

## Space Station: ClickHouse and Redis

- **The backend** runs in pods.
- **Its Postgres** moves into the shared database server like all others.
- **Redis becomes Valkey**, run by AWS (ElastiCache), the smallest size. Before that, its manager has to confirm that nothing is stored only in Redis.
- **ClickHouse** holds more than 9 million records and needs its own disk and much memory. It must not run as a normal pod.

| Way for ClickHouse | Good | Bad |
|---|---|---|
| **A. One server of its own, as today** | Known, cheap, backups exist | One server: when it breaks, queries stop until it is restored |
| B. Inside Kubernetes | One way for all | A database with a disk is the hardest thing to run there |
| C. ClickHouse Cloud | Nothing to look after | Another company and another bill. Not looked into |

**Recommendation: A.** A new server in the new network, filled from a backup; the old one stays as it is until everything has been compared.

## Converters: Calc, Write, Present

They open files from strangers with LibreOffice, pandoc or Chromium, inside a cage. The cage they use today (`bwrap`) is refused in a normal pod, and that is
right: allowing it would weaken all pods. Calc's manager tested another cage (Landlock plus a filter), and it worked in Docker.

**Recommendation:** the converter is a pod of its own, with no secrets, no internet, and only its own app can reach it. Then even a broken cage gives away
nothing. `deploy/pod.yaml` has the lines for it (`workers`: `dockerfile`, `reachable`, `secrets`, `internet`).
**To test first in staging:** that Landlock is switched on in the system of AWS's servers. If not, the separate pod is the protection that remains, and the
converters wait until we have looked at it.

## Sources
- LiveKit: [Kubernetes](https://docs.livekit.io/transport/self-hosting/kubernetes/), [several servers](https://docs.livekit.io/transport/self-hosting/distributed/), [ports](https://docs.livekit.io/transport/self-hosting/ports-firewall/)
- AWS: [Network Load Balancer](https://docs.aws.amazon.com/elasticloadbalancing/latest/network/network-load-balancers.html), [its targets](https://docs.aws.amazon.com/elasticloadbalancing/latest/network/load-balancer-target-groups.html), [with Auto Mode](https://docs.aws.amazon.com/eks/latest/userguide/auto-configure-nlb.html), [certificates for own programs](https://docs.aws.amazon.com/acm/latest/userguide/acm-exportable-certificates.html)
- Our own pages: the pod plans of Stream, Calc and Present
