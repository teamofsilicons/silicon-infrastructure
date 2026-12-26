"""Write in production mode, with its converter, a program of its own that opens and makes files. The box around it needs Landlock in the Linux kernel of the Mac that runs
the test (`cat /sys/kernel/security/lsm`). Without it, only the test with files fails. Voice comments would go to Deepgram, where a stand-in answers; no test makes one."""
from st import base
from st.net import Http


def settings(c):
    return {
        "WRITE_ENVIRONMENT": "production", "WRITE_DATABASE_URL": c.db(), "WRITE_APP_SECRET": c.app_secret, "WRITE_TICKET_SECRET": c.secret("ticket", "text"),
        "WRITE_ACCOUNTS_WEBHOOK_SECRET": c.webhook_secret(), "WRITE_POSTMARK_TOKEN": "made-up", "WRITE_MAIL_FROM": "Write <write@example.test>",
        "WRITE_CONVERTER_URL": "http://write-converter:8080", "WRITE_DEEPGRAM_API_KEY": "made-up",
        "SILICON_WRITE_BACKEND_URL": c.url("write"), "SILICON_WRITE_URL": c.site("write"), "SILICON_ACCOUNTS_BACKEND_URL": c.url("accounts"),
        "SILICON_CONTACTS_BACKEND_URL": c.url("contacts"), "SILICON_ORGANIZATIONS_BACKEND_URL": c.url("organizations"), "SILICON_TING_BACKEND_URL": c.url("ting"),
    }


def sign_in(person):
    a = Http("accounts", basic=(base.app_id("write"), base.app_secret("write")), ip=person.ip)
    return a.post("/v1/oauth/token", data={"grant_type": "urn:silicon:params:oauth:grant-type:slt", "slt": person.slt("write")})["access_token"]


def org_check(w, person, org):
    """A doc that is shared with the whole organization."""
    boss = org["owner"].app("write")
    doc = boss.post("/v1/docs", {"title": "For all of us", "markdown": "Hello"})["id"]
    everybody = next(t for t in boss.get("/v1/organizations")["share_targets"] if t["type"] == "organization" and t["org_id"] == org["org_id"])
    boss.post(f"/v1/docs/{doc}/sharing", {"to": f"organization:{everybody['id']}", "role": "viewer"})
    return "GET", f"/v1/docs/{doc}/markdown"


APP = {"settings": settings, "sign_in": sign_in, "me": "/v1/me", "org_check": org_check, "webhook": "/v1/webhooks/accounts", "outside": ["api.deepgram.com"],
       "signin": {"device_flow": True}}
