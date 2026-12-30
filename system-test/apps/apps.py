"""Silicon Apps as in production. It signs people in with a session of its own, takes over the apps that Accounts knows, and tells Accounts about new ones."""
import io, secrets, tarfile
from st import base
from st.net import Http, outside_now, until

NEEDED = ("linux-x86_64", "windows-x86_64", "macos-aarch64")  # each needs a package, or a public reason of 200 to 1000 characters
REASON = "This app was made by the system test of the Silicon backends. It only exists while the test runs, on one computer, and nobody installs it. " \
         "So there is a package for one system, and this text is the public reason for leaving out the others, as the rules ask for it."


def settings(c):
    return {
        "APPS_BIND": "0.0.0.0:8080", "DATABASE_URL": c.db(),
        "SILICON_APPS_BACKEND_URL": c.url("apps"), "SILICON_APPS_URL": c.site("apps"), "SILICON_ACCOUNTS_BACKEND_URL": c.url("accounts"),
        "SILICON_TING_BACKEND_URL": c.local("ting"), "SILICON_ORGANIZATIONS_BACKEND_URL": c.url("organizations"),
        "APPS_ACCOUNTS_APP_SECRET": c.app_secret, "APPS_ACCOUNTS_SERVICE_TOKEN": base.secret("accounts:internal"), "APPS_IMPORT_ACCOUNTS": "1",
        "APPS_SIGNING_KEYS": "sst-1:" + c.secret("signing", "b64"), "SILICON_APPS_PAGES_KEY": c.secret("pages"),
        "APPS_RUNNER_URL": "http://sst-standins:9000", "APPS_RUNNER_TOKEN": c.secret("runner"), "APPS_RUNNER_TARGETS": "linux-x86_64",  # standins/apps.py
    }


def sign_in(person):
    return Http("apps", ip=person.ip).post("/v1/auth/exchange", {"slt": person.slt("apps")})["access_token"]


def owner():
    """The person our own apps belong to. Accounts made the account when it was told about the apps (st/people.py, register_apps)."""
    from st.people import Person, address, code_for
    p = Person()
    p.id, p.email, p.ip, p._apps = "c:mira-owner", "mira@example.test", address(), {}
    a, since = Http("accounts", ip=p.ip), outside_now()
    ask = a.post("/v1/cli/login/start", {"email": p.email})
    token = a.post("/v1/cli/login/verify", {"challenge_id": ask["challenge_id"], "code": code_for(p.email, since), "client_label": "system test"})["access_token"]
    p.accounts = Http("accounts", bearer=token, ip=p.ip)
    p.uuid = p.accounts.get("/v1/me")["uuid"]
    return p


def package(app_id, target, version="1.0.0", content=b""):
    """A real package: apps.yaml and one program, in a .tar.gz."""
    about = f"schema_version: 1\napp_id: {app_id}\nversion: {version}\ncommand: {app_id}\ntargets:\n  {target}:\n    binary: bin/{app_id}\n"
    out = io.BytesIO()
    with tarfile.open(fileobj=out, mode="w:gz") as tar:
        for name, data, mode in (("apps.yaml", about.encode(), 0o644), (f"bin/{app_id}", b"#!/bin/sh\necho hello\n" + content, 0o755)):
            i = tarfile.TarInfo(name)
            i.size, i.mode = len(data), mode
            tar.addfile(i, io.BytesIO(data))
    return out.getvalue()


def release(http, app_id, packages, version="1.0.0"):
    """Uploads {target: package}, makes a release of them and moves it to production."""
    ids = []
    for target, data in packages.items():
        h = {"Content-Type": "application/gzip"} | ({} if target.startswith("linux") else {"X-Apps-Platform-Confirmed": "true"})
        ids.append(http.post(f"/v1/apps/{app_id}/packages/{target}", content=data, headers=h, key=True)["id"])
    r = http.post(f"/v1/apps/{app_id}/releases", {"version": version, "package_ids": ids, "notes": "Made by the system test.", "unsupported_targets": {t: REASON for t in NEEDED if t not in packages}}, key=True)
    return http.post(f"/v1/apps/{app_id}/releases/{r['id']}/promote", {"version": version}, key=True)


def describe(http, app_id, name, site):
    """What the store page needs before an app may be published."""
    text = f"{name} in the system test of the Silicon backends. "
    http.patch(f"/v1/apps/{app_id}", {"tagline": f"{name} for the system test"[:60], "description": (text + REASON)[:500], "links": {"website": site},
                                      "interface_api_documentation_url": site + "/docs"}, key=True)


def after_start(c):
    """Puts our own apps into the catalog. Ting asks Apps who the authors of an app are.

    As in real life the server takes them over from Accounts, as drafts that belong to their owner. The owner then publishes them.
    Accounts itself never comes along: it does not name itself in its list, and its name is reserved."""
    http, ours = owner().app("apps"), {base.app_id(a): a for a in base.APPS if a != "accounts"}

    def there():
        apps = {x["app_id"]: x for x in http.get("/v1/apps", params={"mine": "true", "limit": 100})["items"]}
        missing = set(ours) - set(apps)
        assert not missing, f"missing in the catalog: {', '.join(sorted(missing))}"
        return apps
    apps = until("Apps has taken over our apps from Accounts", there, 90)
    for app_id, a in ours.items():
        if apps[app_id]["published"]:
            continue
        describe(http, app_id, apps[app_id]["name"], base.site(a))
        if a == "apps":  # the only one that must have a package
            release(http, app_id, {"macos-aarch64": package(app_id, "macos-aarch64")})
        else:
            http.put(f"/v1/apps/{app_id}/mcp", {"endpoint": {"url": base.url(a) + "/mcp", "oauth": False}}, key=True)
        http.post(f"/v1/apps/{app_id}/publish", {}, key=True)


def tell_ting():
    """The same as the command `/server ting-register` (crates/server/src/ting.rs, register_type). Neither serve nor migrate does it. Ting starts after Apps, so apps/ting.py calls this."""
    base.finding("apps", "a step by hand once Ting runs: `/server ting-register`. Without it no live hint goes through Ting. Payments, Connect, Write and Present register their kinds of tings by themselves")
    me = base.app_id("apps")
    proof = Http("accounts", basic=(me, base.app_secret("apps"))).post("/v1/proofs/app-verification", {"receiving_app": base.app_id("ting"), "scopes": ["types.manage"]}, key=True)["proof_token"]
    Http("ting", bearer=proof).post(f"/v1/apps/{me}/types", {
        "type": "silicon-apps.eventsAvailable", "description": "An active Silicon Apps event watcher should reconcile its authorized event feed.",
        "schema": {"type": "object", "properties": {}, "additionalProperties": False}})


def copies(app):
    from st.stack import copies
    return copies(app)


def org_check(w, person, org):
    """An app of the organization, private, that the person may read because the owner allowed it."""
    app_id, http = "team-" + secrets.token_hex(4), org["owner"].app("apps")
    http.post("/v1/apps", {"app_id": app_id, "name": "Team app", "organization_id": org["org_id"]}, key=True)
    http.put(f"/v1/apps/{app_id}/organization-access", {"grants": [{"subject": {"type": "account", "id": person.uuid}, "permissions": ["read"]}]}, key=True)
    return "GET", f"/v1/apps/{app_id}"


APP = {"via_localhost": ["ting"], "app_id": "silicon-apps", "settings": settings, "sign_in": sign_in, "me": "/v1/me", "org_check": org_check, "after_start": after_start,
       "signin": {"redirect_uris": [base.site("apps") + "/v1/auth/callback"]}}
