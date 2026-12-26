"""DM in test mode, because its WebSocket to Ting trusts only the certificates that are built into the program (Cargo.toml: tokio-tungstenite
with rustls-tls-webpki-roots). So Ting is reached through http://localhost, and production mode refuses http (src/config.rs, validate_url).
Test mode also accepts a weaker database address and sends no invitations and reports by email. Everything else is the same.
Speech is off: it needs a WebSocket to Deepgram, which has the same problem."""
from urllib.parse import urlsplit
from st import base
from st.net import Http


def settings(c):
    return {
        "DM_ENVIRONMENT": "test", "SILICON_TING_BACKEND_URL": c.local("ting"),
        "SILICON_DM_BACKEND_URL": c.url("dm"), "SILICON_DM_URL": c.site("dm"), "SILICON_ACCOUNTS_BACKEND_URL": c.url("accounts"), "SILICON_CONTACTS_BACKEND_URL": c.url("contacts"),
        "DM_DATABASE_URL": c.db("dm_accounts_runtime"), "DM_MIGRATOR_DATABASE_URL": c.db(), "DM_RUNTIME_DATABASE_ROLE": urlsplit(c.db("dm_accounts_runtime")).username,
        "DM_DATA_KEY": c.secret("data", "b64"),
        "DM_APP_SECRET": c.app_secret, "DM_ACCOUNTS_WEBHOOK_SECRET": c.webhook_secret(), "DM_GIPHY_API_KEY": "made-up", "DM_POSTMARK_SERVER_TOKEN": "made-up",
    }


def after_start(c):
    """The two ting types, with the schemas of DM's deploy folder."""
    base.finding("dm", "its two ting types are registered by hand (docs/reference/ting.md). DM has no command for it")
    text = lambda n, **k: {"type": "string", "minLength": 1, "maxLength": n} | k
    fields = {"schema_version": {"const": 2}, "event": {"enum": ["message." + e for e in ("created", "updated", "deleted", "delivered", "read", "failed")]}, "conversation_id": text(1024),
              "message_id": {"type": "string", "pattern": "^[0-9a-z]{3,}$"}, "delivery_id": {"type": "string", "format": "uuid"}, "delivery_sequence": {"type": "integer", "minimum": 1}}
    more = {"event": {"const": "reaction.added"}, "emoji": text(64), "text": text(1024), "url": {"type": "string", "format": "uri", "maxLength": 4096}}
    accounts = Http("accounts", basic=(c.app_id, c.app_secret))
    proof = accounts.post("/v1/proofs/app-verification", {"receiving_app": c.id_of("ting"), "scopes": ["types.manage"]}, key=True)["proof_token"]
    for name, about, props, extra in (("syncChanged", "Something changed in a conversation", fields, {}), ("reactionAdded", "Somebody reacted to a message", fields | more, {"reactor": {"type": ["string", "null"], "maxLength": 255}})):
        Http("ting", bearer=proof).post(f"/v1/apps/{c.app_id}/types", {"type": f"{c.app_id}.{name}", "description": about, "schema": {
            "$schema": "https://json-schema.org/draft/2020-12/schema", "type": "object", "required": list(props), "additionalProperties": False, "properties": props | extra}})


def sign_in(person):
    a = Http("accounts", basic=(base.app_id("dm"), base.app_secret("dm")), ip=person.ip)
    return a.post("/v1/oauth/token", data={"grant_type": "urn:silicon:params:oauth:grant-type:slt", "slt": person.slt("dm")})["access_token"]


APP = {"settings": settings, "after_start": after_start, "via_localhost": ["ting"],
       "sign_in": sign_in, "me": "/api/v1/me", "webhook": "/webhook/"}
