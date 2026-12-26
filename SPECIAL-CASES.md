# Special cases: Ring, Stream, Space Station, and converters

Last updated: 2026-12-26

Most backends answer a request and forget it. These do not. "To test" means: not proven yet, so it is tried on the new cluster before anybody uses it.

## Ring: live calls

Ring has three programs: the server (sign-in, call list, notifications), LiveKit (carries sound and picture, over UDP), and the media program (the voices of
silicons, recordings, transcripts).

**Decided:** the server and the media program are normal pods. LiveKit runs in the same cluster on a **small separate group of servers for calls**.
- Only these servers have ports open to the internet: 7882-7892/udp, 3478/udp and 7881/tcp. No other app and no database runs on them, and they can't reach the database.
- One LiveKit per server, never on a cheap Spot server, which AWS may take back with two minutes' notice.
- **LiveKit's own Valkey**, apart from everybody else's. It must not be emptied or restarted while calls run.
- A call lives on one LiveKit. When its server breaks, the call breaks and people call again. Several servers help with more calls, not with this.
- **Stopping:** LiveKit lets running calls end before it stops. AWS replaces servers after at most 21 days with Auto Mode, so this has to be tried.
**To test:** a real call through such a server, and an update during a call.

## Stream: live rooms

Any copy can take any connection and passes it on to the copy where the room lives.

- **WebSocket and HTTP** go through the shared load balancer, like every other app: `backend.stream.teamofsilicons.com`, port 8080.
- **QUIC (UDP)** has its own name, `quic.stream.teamofsilicons.com`: port 443 outside, port 8781 in the pod. Either behind a UDP load balancer or on the call servers. The
  AWS manager compares the prices. On the call servers, the name in DNS would have to follow every new server, and our DNS is at Namecheap, so I recommend the load balancer.
- A UDP load balancer forgets a connection after 120 silent seconds, and that can't be changed. Stream sends a sign of life every 10 seconds, so this fits.
- **Between the copies:** TCP 8080 and UDP 8781, only among Stream's own pods. The chart gives them a common address to find each other.
- **Certificate:** with QUIC the program itself does the encryption, so it needs certificate and key as files. cert-manager gets them from Let's Encrypt and renews them by itself; Stream reads them again
  within 60 seconds. For this, one line is set once at Namecheap. This is the one extra piece to look after.
- **Stopping** takes up to 630 seconds: running rooms may end in peace.
**To test:** UDP through a load balancer with EKS Auto Mode (AWS's page shows only TCP), and the certificate's renewal.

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
**To test first on the new cluster:** that Landlock is switched on in the system of AWS's servers. If not, the separate pod is the protection that remains, and the
converters wait until we have looked at it.

## Sources
- LiveKit: [Kubernetes](https://docs.livekit.io/transport/self-hosting/kubernetes/), [several servers](https://docs.livekit.io/transport/self-hosting/distributed/), [ports](https://docs.livekit.io/transport/self-hosting/ports-firewall/)
- AWS: [Network Load Balancer](https://docs.aws.amazon.com/elasticloadbalancing/latest/network/network-load-balancers.html), [its targets](https://docs.aws.amazon.com/elasticloadbalancing/latest/network/load-balancer-target-groups.html), [with Auto Mode](https://docs.aws.amazon.com/eks/latest/userguide/auto-configure-nlb.html), [certificates for own programs](https://docs.aws.amazon.com/acm/latest/userguide/acm-exportable-certificates.html)
- Our own pages: the pod plans of Stream, Calc and Present
