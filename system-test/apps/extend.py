"""Extend as in production. It takes the access token of Accounts and has no session of its own."""
import secrets
from st import base


def settings(c):
    return {
        "EXTEND_ENVIRONMENT": "production", "EXTEND_DATABASE_URL": c.db(),
        "SILICON_EXTEND_BACKEND_URL": c.url("extend"), "SILICON_EXTEND_URL": c.site("extend"),
        "SILICON_ACCOUNTS_BACKEND_URL": c.url("accounts"), "EXTEND_APP_ID": c.app_id, "EXTEND_APP_SECRET": c.app_secret, "EXTEND_ACCOUNTS_WEBHOOK_SECRET": c.webhook_secret(),
        "SILICON_BRIEFCASE_BACKEND_URL": c.url("briefcase"), "SILICON_BRIEFCASE_URL": c.site("briefcase"), "SILICON_TING_BACKEND_URL": c.url("ting"),
        "SILICON_CONTACTS_BACKEND_URL": c.url("contacts"), "SILICON_ORGANIZATIONS_BACKEND_URL": c.url("organizations"),
        "EXTEND_DELEGATION_ENCRYPTION_KEY": c.secret("delegation", "b64url"),
        "EXTEND_POSTMARK_SERVER_TOKEN": "made-up", "EXTEND_REPORT_RECIPIENTS": "bugs@example.test",
        # EXTEND_UPLOADS_BUCKET comes from needs.files in deploy/pod.yaml.
    }


def sign_in(person):
    from st.net import Http
    a = Http("accounts", basic=(base.app_id("extend"), base.app_secret("extend")), ip=person.ip)
    return a.post("/v1/oauth/token", data={"grant_type": "urn:silicon:params:oauth:grant-type:slt", "slt": person.slt("extend")})["access_token"]


def org_check(w, person, org):
    """A device of the organization, shared with a team in which the person is."""
    act, extend = base.module("tests", "organizations").act, base.module("tests", "extend")
    team = act(org, "team_create", name="Phones " + secrets.token_hex(3))["team"]
    act(org, "team_member_add", team=team, member=person.uuid)
    device, _ = extend.new_phone(org["owner"], organization_id=org["org_id"], team_ids=[team])
    return "GET", f"/api/v2/devices/{device}"


APP = {"settings": settings, "sign_in": sign_in, "me": "/api/v2/me", "webhook": "/webhooks/accounts", "org_check": org_check}
