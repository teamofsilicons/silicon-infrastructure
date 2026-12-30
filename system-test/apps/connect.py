"""Connect has no modes: with DATABASE_URL set it runs as in production. It takes the access token of Accounts and has no session of its own."""
import secrets
from st import base
from st.net import Http


def settings(c):
    return {
        "DATABASE_URL": c.db(), "CONNECT_MASTER_KEY": c.secret("master", "hex"), "CONNECT_APP_SECRET": c.app_secret, "CONNECT_ACCOUNTS_WEBHOOK_SECRET": c.webhook_secret(), "POSTMARK_SERVER_TOKEN": "made-up",
        "SILICON_CONNECT_BACKEND_URL": c.url("connect"), "SILICON_CONNECT_URL": c.site("connect"), "SILICON_ACCOUNTS_BACKEND_URL": c.url("accounts"),
        "SILICON_ORGANIZATIONS_BACKEND_URL": c.url("organizations"), "SILICON_CONTACTS_BACKEND_URL": c.url("contacts"), "SILICON_TING_BACKEND_URL": c.url("ting"),
    }


def sign_in(person):
    a = Http("accounts", basic=(base.app_id("connect"), base.app_secret("connect")), ip=person.ip)
    return a.post("/v1/oauth/token", data={"grant_type": "urn:silicon:params:oauth:grant-type:slt", "slt": person.slt("connect")})["access_token"]


def org_check(w, person, org):
    """A connection of the organization that all its members may use."""
    boss = org["owner"].app("connect")
    everybody = next(f"{t['type']}:{t['id']}" for t in boss.get("/api/v1/organizations")["data"]["share_targets"] if t["type"] == "organization" and t["org_id"] == org["org_id"])
    made = boss.post("/api/v1/connections", {"name": "team-" + secrets.token_hex(3), "transport": "http", "url": "https://tools.example.com/mcp", "auth_mode": "shared", "owner": everybody, "visibility": everybody})
    return "GET", f"/api/v1/connections/{made['data']['id']}"


APP = {"app_id": "silicon-connect", "settings": settings, "sign_in": sign_in, "me": "/api/v1/me", "org_check": org_check, "webhook": "/webhooks/accounts", "outside": ["tools.example.com"]}
