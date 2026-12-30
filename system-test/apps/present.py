"""Present has no modes: its defaults are production. It takes the access token of Accounts and has no session of its own.
Its converter, a program of its own with a browser inside, opens files and makes files and pictures. Both know one secret."""
from st import base
from st.net import Http


def settings(c):
    return {
        "PRESENT_DATABASE_URL": c.db(), "PRESENT_APP_SECRET": c.app_secret, "PRESENT_ACCOUNTS_WEBHOOK_SECRET": c.webhook_secret(), "PRESENT_POSTMARK_TOKEN": "made-up",
        "PRESENT_CONVERTER_URL": "http://present-converter:8080", "CONVERTER_SECRET": c.secret("converter"),
        "SILICON_PRESENT_BACKEND_URL": c.url("present"), "SILICON_PRESENT_URL": c.site("present"), "SILICON_ACCOUNTS_BACKEND_URL": c.url("accounts"),
        "SILICON_CONTACTS_BACKEND_URL": c.url("contacts"), "SILICON_ORGANIZATIONS_BACKEND_URL": c.url("organizations"), "SILICON_TING_BACKEND_URL": c.url("ting"),
    }


def sign_in(person):
    a = Http("accounts", basic=(base.app_id("present"), base.app_secret("present")), ip=person.ip)
    return a.post("/v1/oauth/token", data={"grant_type": "urn:silicon:params:oauth:grant-type:slt", "slt": person.slt("present")})["access_token"]


def org_check(w, person, org):
    """A presentation that is shared with the whole organization."""
    boss = org["owner"].app("present")
    deck = boss.post("/v1/decks", {"title": "For all of us"})["id"]
    everybody = next(t for t in boss.get("/v1/organizations")["share_targets"] if t["type"] == "organization" and t["org_id"] == org["org_id"])
    boss.put(f"/v1/decks/{deck}/groups", {"principal": f"organization:{everybody['id']}", "role": "viewer"})
    return "GET", f"/v1/decks/{deck}"


APP = {"settings": settings, "sign_in": sign_in, "me": "/v1/me", "org_check": org_check, "webhook": "/v1/accounts/webhook"}
