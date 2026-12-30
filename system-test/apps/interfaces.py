"""Interfaces has no modes: its defaults are production. It takes the access token of Accounts and has no session of its own."""
import secrets
from st import base
from st.net import Http


def settings(c):
    return {
        "INTERFACES_DATABASE_URL": c.db(), "INTERFACES_SEAL_KEY": c.secret("seal"), "ACCOUNTS_INTERNAL_TOKEN": c.shared("accounts-interfaces"),
        "SILICON_INTERFACES_BACKEND_URL": c.url("interfaces"), "SILICON_ACCOUNTS_BACKEND_URL": c.url("accounts"), "SILICON_ORGANIZATIONS_BACKEND_URL": c.url("organizations"),
    }


def sign_in(person):
    a = Http("accounts", basic=(base.app_id("interfaces"), base.app_secret("interfaces")), ip=person.ip)
    return a.post("/v1/oauth/token", data={"grant_type": "urn:silicon:params:oauth:grant-type:slt", "slt": person.slt("interfaces")})["access_token"]


def org_check(w, person, org):
    """A private interface of the organization that the person may read because the owner allowed it."""
    i, http = "team-" + secrets.token_hex(4), org["owner"].app("interfaces")
    made = http.post("/v1/interfaces", {"interface_id": i, "name": "Team tool", "app_ids": ["silicon-contacts"], "organization_id": org["org_id"]}, key=True)["interface"]
    http.put(f"/v1/interfaces/{i}/organization-access", {"revision": made["revision"], "access": {"grants": [{"subject": {"type": "account", "id": person.uuid}, "permissions": ["read"]}]}}, key=True)
    return "GET", f"/v1/interfaces/{i}"


APP = {"app_id": "silicon-interfaces", "settings": settings, "sign_in": sign_in, "me": "/v1/me", "org_check": org_check}
