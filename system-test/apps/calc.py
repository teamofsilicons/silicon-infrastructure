"""Calc. It has no modes: what is not set is as in production. Its WebSocket to Ting trusts only certificates that are built in (crates/calc-ting/src/lib.rs,
tls_config), so it reaches Ting through localhost. The notification setting then takes plain http only if Accounts is on localhost too
(crates/calc-api/src/notify_preferences.rs, http)."""
from st import base
from st.net import Http


def settings(c):
    return {
        "SILICON_ACCOUNTS_BACKEND_URL": c.local("accounts"), "SILICON_TING_BACKEND_URL": c.local("ting"),
        "SILICON_CONTACTS_BACKEND_URL": c.url("contacts"), "SILICON_ORGANIZATIONS_BACKEND_URL": c.url("organizations"), "SILICON_CALC_URL": c.site("calc"),
        "CALC_DATABASE_URL": c.db(), "CALC_APP_SECRET": c.app_secret,
    }


def after_start(c):
    # deploy/ting-types.json of Calc, as scripts/register-ting-types.py sends it.
    base.finding("calc", "its seven ting types are registered by hand with scripts/register-ting-types.py, which is not in the image")
    accounts = Http("accounts", basic=(c.app_id, c.app_secret))
    proof = accounts.post("/v1/proofs/app-verification", {"receiving_app": c.id_of("ting"), "scopes": ["types.manage"]}, key=True)["proof_token"]
    anything = {"type": "object"}
    one = {"type": "object", "required": ["import_id"], "properties": {"import_id": {"type": "string", "format": "uuid"}}, "additionalProperties": False}
    for name, text, schema in [
            ("mentionReceived", "Someone mentioned you in a Calc comment.", anything), ("commentCreated", "Someone commented on a sheet you own.", anything),
            ("commentReplied", "Someone replied in a comment thread you participate in.", anything), ("threadResolved", "Someone resolved a comment thread you started.", anything),
            ("copyMerged", "Someone merged a copy into your sheet.", anything), ("sheetShared", "A sheet or folder was shared with you.", anything),
            ("importFinished", "An import being observed in this session finished or needs attention.", one)]:
        Http("ting", bearer=proof).post(f"/v1/apps/{c.app_id}/types", {"type": f"{c.app_id}.{name}", "description": text, "schema": schema})


def sign_in(person):
    a = Http("accounts", basic=(base.app_id("calc"), base.app_secret("calc")), ip=person.ip)
    return a.post("/v1/oauth/token", data={"grant_type": "urn:silicon:params:oauth:grant-type:slt", "slt": person.slt("calc")})["access_token"]


def org_check(w, person, org):
    """A sheet of the owner, shared with the whole organization."""
    http = org["owner"].app("calc")
    sheet = http.post("/v1/sheets", {"title": "Numbers for all of us"}, expect=201)["id"]
    everyone = next(t for t in http.get("/v1/organizations")["share_targets"] if t["type"] == "organization" and t["org_id"] == org["org_id"])
    http.put(f"/v1/sheets/{sheet}/group-shares", {"principal": "organization:" + everyone["id"], "role": "viewer"})
    return "GET", f"/v1/sheets/{sheet}"


# It gets no webhook of Accounts: it asks Accounts at every request whether the sign-in still counts.
APP = {"settings": settings, "sign_in": sign_in, "me": "/v1/me", "org_check": org_check, "after_start": after_start, "via_localhost": ["accounts", "ting"]}
