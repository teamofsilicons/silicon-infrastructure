"""Hook in production mode. It signs people in with their access token of Accounts, and has no session of its own."""
from st import base
from st.net import Http


def settings(c):
    return {
        "HOOK_DATABASE_URL": c.db("api"), "HOOK_WORKER_DATABASE_URL": c.db("worker"), "HOOK_MIGRATOR_DATABASE_URL": c.db("migrator"),
        "HOOK_API_DATABASE_ROLE": f"{c.key}_api", "HOOK_WORKER_DATABASE_ROLE": f"{c.key}_worker",
        "HOOK_ENCRYPTION_KEYS": "1:" + c.secret("ring", "b64url"), "HOOK_ENCRYPTION_CURRENT_VERSION": "1", "HOOK_CURSOR_SIGNING_KEY": c.secret("cursor", "b64url"),
        "HOOK_APP_SECRET": c.app_secret, "HOOK_ACCOUNTS_WEBHOOK_SECRET": c.webhook_secret(),
    }


def database(c, sql):
    base.finding("hook", "who owns the database? deploy/pods/README.md says the login hook_migrator, the infrastructure's CONTRACT.md says hook, and its move/new-database.sh takes the user named first. Here hook_migrator was made the owner by hand")
    sql.execute(f'alter database "{c.key}" owner to "{c.key}_migrator"')


def after_start(c):
    base.finding("hook", "its ting type is registered by hand, by \"Ting's operator\" (docs/ting-delivery.md). Hook has no command for it")
    accounts = Http("accounts", basic=(c.app_id, c.app_secret))
    proof = accounts.post("/v1/proofs/app-verification", {"receiving_app": c.id_of("ting"), "scopes": ["types.manage"]}, key=True)["proof_token"]
    Http("ting", bearer=proof).post(f"/v1/apps/{c.app_id}/types", {
        "type": f"{c.app_id}.webhookReceived", "description": "A webhook arrived for a Silicon",
        "schema": {"type": "object", "required": ["type", "data"], "properties": {"type": {"const": "new_event"}, "data": {"type": "object", "required": ["sender", "metadata"]}}}})


def sign_in(person):
    a = Http("accounts", basic=(base.app_id("hook"), base.app_secret("hook")), ip=person.ip)
    return a.post("/v1/oauth/token", data={"grant_type": "urn:silicon:params:oauth:grant-type:slt", "slt": person.slt("hook")})["access_token"]


APP = {"settings": settings, "sign_in": sign_in, "me": "/api/v3/auth/status", "webhook": "/webhook", "database": database, "after_start": after_start}
