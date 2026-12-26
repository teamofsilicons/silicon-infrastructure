"""Contacts has no modes: its defaults are production. It registers its ting types itself and does not listen to Accounts' webhooks."""


def settings(c):
    return {"DATABASE_URL": c.db(), "CONTACTS_APP_SECRET": c.app_secret, "CONTACTS_ENCRYPTION_KEY": c.secret("key", "b64")}


def sign_in(person):
    from st.net import Http
    return Http("contacts", ip=person.ip).post("/v1/auth/slt", {"slt": person.slt("contacts")})["session_token"]


APP = {"app_id": "silicon-contacts", "settings": settings, "sign_in": sign_in, "me": "/v1/me"}
