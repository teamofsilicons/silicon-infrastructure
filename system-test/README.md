# System test

Last updated: 2026-12-26

Starts all Silicon backends together on one ARM machine of GitHub and proves that they work with each other: every app can send a request, get one and send data to the others it
really talks to, with one sign-in from Accounts. Backends only: HTTP, WebSocket and SSE, no web pages. All people, data, keys and payments are made up. Space Station is not part of it.

**Run it:** change the number in `start` on the branch `system-test` and push. Once `system-test.yml` is on `main`, the button "Run workflow" works too. `tests: hook write` in `start` runs only those. `tests: none` only builds the images.

**Several copies:** `copies: 2` in `start` runs two of each backend and worker whose `deploy/pod.yaml` allows it. All tests then use both copies, and `tests/copies.py` runs too:
everybody works at every app, one copy of each is stopped, then one is killed. Interrupted requests are repeated with the same key. At the end everything must be there exactly once.

**What runs:** `commits.txt` names one commit for each app. An image is built once for each commit and then kept. `run.sh` does the same on any machine with Docker and the images.

**What everybody can see:** the log of a run is public. It shows what starts, what works, who talks to whom and the measurements. If something that should work
doesn't, the log says why. Checks about who may see or do what are counted on their own: "access checks: 90 ok, 1 failed". The lines below it name those that failed, and why.
Everything that looks like a key or a token is masked (`public.py`), although all of them are made up. In a test, `expect=403` counts by itself, and everything else about access goes into `with private():` (`st/net.py`).

## How it is built

- **The door** (Caddy) answers `https://backend.<app>.teamofsilicons.com` with a throwaway certificate. The network has no way to the internet and every container trusts only this certificate, so
  nothing can reach a live server. Backends keep their real addresses.
- **Services outside** (email, SMS, payments, AI) end at one stand-in, `st/standins.py`. It sends nothing and remembers what it got.
- **S3** is `adobe/s3mock` behind the real bucket addresses, with `st/s3.py` for what S3 does and S3Mock doesn't. Postgres has one database and one normal user for each app.
- **Containers** run like pods: one copy, read-only disk, not as administrator, memory limit and settings from the app's `deploy/pod.yaml`. A setting that is not listed there is not passed on.
- **The order:** the tests of each app, then taking access away, the table of who talks to whom, then trouble (each backend stopped, Accounts away for a minute, Postgres restarted), and at the end
  each app's most important path once more.

## Adding a backend

**`apps/<app>.py`**: made-up values for the settings, and what Accounts has to know.

```python
def settings(c):                      # c = st.plan.Values
    return {
        "DATABASE_URL": c.db(),       # c.db("worker") for one of needs.postgres_users
        "HOOK_APP_SECRET": c.app_secret,          # this app's secret at Accounts
        "HOOK_KEY": c.secret("key", "b64url"),    # made up, stable: text, hex, b64 or b64url (32 bytes)
        "SHARED_WITH_DM": c.shared("dm-hook"),    # the same value in both apps
    }

def sign_in(person):                  # turns a person into this app's own session token
    from st.net import Http
    return Http("hook", ip=person.ip).post("/v1/auth/slt", {"slt": person.slt("hook")}, key=True)["access_token"]

APP = {
    "app_id": "hook",                 # its id at Accounts, when it is not the short name
    "settings": settings, "sign_in": sign_in,
    "me": "/v1/me",                   # a GET that answers 200 only for a signed-in person
    "org_check": lambda w, person, org: ("GET", f"/v1/orgs/{org['org_id']}/things"),   # works for a member, must fail after removal. Leave out without organizations
    "webhook": "/v1/accounts/webhook",               # where the app takes the messages of Accounts. Its secret is c.webhook_secret(), made by Accounts
    "via_localhost": ["ting"],        # only for programs with their own list of certificates: c.local("ting") then leads to Ting without TLS
    "signin": {"required_fields": ["email"]},        # changes to the sign-in setup at Accounts
    "outside": ["api.example.com"],                  # more hosts for the stand-in. Handlers go to standins/<app>.py
    "database": lambda c, sql: sql.execute("..."),   # as administrator, before migrate (users, extensions)
    "after_migrate": lambda c, sql: sql.execute("..."),  # as administrator, after migrate (grants), only what production does too
    "after_start": lambda c: ...,                    # after it answers, for example registering ting types if the app does not do it
}
```

- Use the defaults: addresses of other backends need no value, `SILICON_..._URL` is filled in when `deploy/pod.yaml` lists it as needed. Give values only for what is needed.
- If it needs a setting that `deploy/pod.yaml` does not list, put the name in `"not_in_pod_yaml": ["NAME"]`. That passes it on and records a finding.

**`tests/<app>.py`**: tests through the door, with people from the world `w`.

```python
from st.check import test
from st.net import Ws, outside, answer, until

@test("A webhook arrives and is delivered", main=True, needs=["ting"])
def webhook(w):
    ada, scout = w.carbon("ada"), w.silicon("scout")      # made once for a run, shared by all tests
    org = w.org()                                         # {"org_id", "owner", "member"}: an organization with two work accounts, which are persons too
    hook = ada.app("hook")                                # an HTTP client, signed in
    thing = hook.post("/v1/things", {"name": "x"}, expect=201, key=True)   # key=True sends an Idempotency-Key
    until("it is delivered", lambda: hook.get(f"/v1/things/{thing['id']}")["status"] == "delivered")
```

- `main=True` for the app's most important path, from start to end with the real neighbours. Then a few short ones for what matters between apps. The app's own test covers the rest.
- Live connections: `ada.app("dm").sse(path)` and `Ws("ting", path)`; both have `wait(fits, seconds)`, which returns the first event that fits.
- Every request and answer is kept, so a failure prints exactly what was asked and answered.
- A test says what a person would expect, and does not get weaker to pass. When a backend is wrong, it stays red.
