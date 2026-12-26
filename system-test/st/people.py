"""Made-up Carbons and Silicons with real accounts at the real Accounts backend."""
import secrets as rnd, uuid
from . import base
from .net import Http, note, outside, outside_now, until, Unexpected
from .standins import code_in

ORIGIN = base.site("accounts")
_n = [0]


def address():
    """Everybody comes from an address of their own, as in real life. Otherwise all share one limit per address."""
    _n[0] += 1
    return f"12.{rnd.randbelow(250) + 1}.{rnd.randbelow(250) + 1}.{rnd.randbelow(250) + 1}"


def code_for(email, since, seconds=20):
    def look():
        for m in reversed(outside("api.postmarkapp.com", since)):
            if email.lower() in m["body"].lower():
                import json
                b = json.loads(m["body"])
                return code_in(b.get("TextBody") or b.get("Subject") or "")
    return until(f"the code for {email}", look, seconds, 0.2)


def signed(app, token):
    """What an Http client needs to be signed in: a bearer token, or the app's own headers."""
    own = base.definition(app).get("headers")
    return {"headers": own(token)} if own and token else {"bearer": token}


class Person:
    kind = "carbon"

    def app(self, app, **kw):
        """An Http client signed in to an app with this person's own session. How the app takes the sign-in is in apps/<app>.py."""
        if app not in self._apps:
            how = base.definition(app).get("sign_in")
            if not how:
                raise Unexpected(f"apps/{app}.py does not say how to sign in yet")
            self._apps[app] = how(self)
        return Http(app, ip=self.ip, **signed(app, self._apps[app]), **kw)

    def token(self, app):
        self.app(app)
        return self._apps[app]

    def forget(self, app):
        self._apps.pop(app, None)

    def slt(self, app):
        """A short-lived sign-in token for one app, from Accounts. Works once, for 2 minutes."""
        return self.accounts.post("/v1/me/short-lived-tokens", {"app_id": base.app_id(app)}, expect=201)["slt"]


class Carbon(Person):
    def __init__(self, name):
        tag = rnd.token_hex(4)
        self.ip, self._apps, self.email = address(), {}, f"{name}-{tag}@example.test"
        b = self.accounts = Http("accounts", ip=self.ip, headers={"Origin": ORIGIN})
        flow = b.post("/v1/flows", {"app_id": "silicon-accounts", "redirect_uri": ORIGIN + "/", "state": rnd.token_urlsafe(12), "timezone": "Asia/Kolkata"}, expect=201)["flow"]
        since = outside_now()
        b.post(f"/v1/flows/{flow['id']}/email", {"email": self.email})
        flow = b.post(f"/v1/flows/{flow['id']}/verify", {"code": code_for(self.email, since)})["flow"]
        assert flow["step"] == "signup", flow
        b.post(f"/v1/flows/{flow['id']}/signup", {"display_name": name.title(), "id": f"c:{name[:18]}-{tag}"})
        self.me = b.get("/v1/me")
        self.uuid, self.id = self.me["uuid"], self.me["id"]
        note(f"-- {name} is {self.id}")

    def with_email(self, app):
        """Signs in to an app like its command line does for a person, who shows the app their email address too. The app needs "device_flow" in its sign-in setup."""
        a = Http("accounts", basic=(base.app_id(app), base.app_secret(app)), ip=self.ip)
        d = a.post("/v1/device/authorize", {"client_id": base.app_id(app), "scope": "email", "client_label": "system test"})
        self.accounts.request("POST", f"/v1/device/{d['user_code']}/approve", expect=204)
        self._apps[app] = a.post("/v1/oauth/token", data={"grant_type": "urn:ietf:params:oauth:grant-type:device_code", "device_code": d["device_code"]})["access_token"]
        return self.app(app)

    def bearer(self):
        """Signs in like the command line does: a code by email, then a token for Accounts itself."""
        c = Http("accounts", ip=self.ip)
        since = outside_now()
        ch = c.post("/v1/cli/login/start", {"email": self.email})
        return c.post("/v1/cli/login/verify", {"challenge_id": ch["challenge_id"], "code": code_for(self.email, since), "client_label": "system test"})["access_token"]

    def silicon(self, name):
        return Silicon(name, self)


class Silicon(Person):
    kind = "silicon"

    def __init__(self, name, custodian):
        self.ip, self._apps, self.custodian = address(), {}, custodian
        r = custodian.accounts.post("/v1/me/silicons", {"id": f"si:{name[:18]}-{rnd.token_hex(4)}", "display_name": name.title()}, key=True)
        self.id, self.uuid, self.stk = r["silicon"]["id"], r["silicon"]["uuid"], r["stk"]
        t = Http("accounts", ip=self.ip).post("/v1/silicons/login", {"id": self.id, "stk": self.stk, "client_label": "system test"})
        self.accounts = Http("accounts", bearer=t["access_token"], ip=self.ip)
        note(f"-- {name} is {self.id}")


def new_key():
    return str(uuid.uuid4())


def webhook_secret(app):
    all_ = base.load("webhooks", {})
    if app not in all_:
        h = Http("accounts", basic=(base.app_id(app), base.app_secret(app)))
        all_[app] = h.post(f"/v1/apps/{base.app_id(app)}/webhook/generate-secret")["secret"]
        base.save("webhooks", all_)
    return all_[app]


def set_webhook(app, path, events=None):
    """Tells Accounts where the backend wants its messages. APP = {"webhook": "/v1/accounts/webhook"} does it after every start."""
    webhook_secret(app)
    Http("accounts", basic=(base.app_id(app), base.app_secret(app))).put(f"/v1/apps/{base.app_id(app)}/webhook", {"url": base.url(app) + path, "events": events})


def register_apps(only=None):
    """Tells Accounts about our apps, the way Silicon Apps does it."""
    from . import plan
    items = []
    for a in [*base.APPS, "interface"]:  # Interface is no backend, but Waveform and Briefcase take its requests
        if a == "accounts" or (only and a not in only):
            continue
        x = base.definition(a)
        signin = {"methods": {"email": True, "phone": True, "google": False, "apple": False}, "required_fields": [], "optional_fields": ["email", "timezone"], "allow_signup": True,
                  "redirect_uris": [base.url(a) + "/v1/auth/callback", base.site(a) + "/auth/callback"], "allowed_origins": [base.site(a)]} | x.get("signin", {})
        items.append({"app_id": base.app_id(a), "name": a.title(), "description": f"{a.title()} in the system test", "logo_url": None, "logo_dark_url": None, "homepage_url": base.site(a),
                      "owner_id": "c:mira-owner", "owner_email": "mira@example.test", "secret": base.app_secret(a), "status": "active", "signin_defaults": signin})
    h = Http("accounts", bearer=base.secret("accounts:internal"))
    return h.post("/v1/internal/apps/sync", {"apps": items})


def set_signin(app):
    """The app's own sign-in setup. Accounts takes signin_defaults only for an app that is new to it."""
    x = base.definition(app).get("signin")
    if x:
        Http("accounts", basic=(base.app_id(app), base.app_secret(app))).patch(f"/v1/apps/{base.app_id(app)}/signin-config", x, expect=200)


class Work(Person):
    """A work account in an organization. It signs in through the personal account that it is linked to."""

    def __init__(self, person, account):
        self.ip, self._apps, self.personal, self.accounts = person.ip, {}, person, person.accounts
        self.uuid, self.id, self.kind, self.email = account["uuid"], account["id"], account.get("kind", "carbon"), person.email
        note(f"-- work account {self.id}")

    def slt(self, app):
        return self.accounts.post("/v1/me/short-lived-tokens", {"app_id": base.app_id(app), "account_uuid": self.uuid}, expect=201)["slt"]
