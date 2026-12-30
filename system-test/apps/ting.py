def settings(c):
    return {"DATABASE_URL": c.db(), "TING_ENCRYPTION_KEY": c.secret("key", "hex"), "TING_ACCOUNTS_APP_SECRET": c.app_secret,
            "TING_ACCOUNTS_WEBHOOK_SECRET": c.webhook_secret(), "TING_BROWSER_ORIGINS": c.site("ting"), "SILICON_ACCOUNTS_BACKEND_URL": c.url("accounts"), "SILICON_APPS_BACKEND_URL": c.url("apps")}


def sign_in(person):
    from st.net import Http
    return Http("ting", ip=person.ip).post("/v1/session", {"slt": person.slt("ting")}, key=True)["session_token"]


def after_start(c):
    from st import base, stack
    if stack.copies("apps"):
        base.module("apps", "apps").tell_ting()


APP = {"settings": settings, "sign_in": sign_in, "me": "/v1/me", "webhook": "/v1/accounts/webhook", "after_start": after_start}
