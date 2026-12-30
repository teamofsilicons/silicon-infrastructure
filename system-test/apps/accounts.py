import json


def settings(c):
    return {
        "ACCOUNTS_ENVIRONMENT": "production", "ACCOUNTS_DOCS_URL": "https://developers.teamofsilicons.com/docs/accounts", "ACCOUNTS_DATABASE_URL": c.db(), "ACCOUNTS_DATABASE_MAX_CONNECTIONS": "5",
        "ACCOUNTS_PUBLIC_URL": c.site("accounts"), "SILICON_ACCOUNTS_BACKEND_URL": c.url("accounts"), "ACCOUNTS_DELIVERY": "providers", "ACCOUNTS_COOKIE_SECURE": "true",
        "ACCOUNTS_TOKEN_PEPPER": c.secret("pepper", "b64url"), "ACCOUNTS_ENCRYPTION_KEYRING": json.dumps({"1": c.secret("ring", "b64url")}), "ACCOUNTS_ENCRYPTION_CURRENT_VERSION": "1",
        "ACCOUNTS_JWT_PRIVATE_KEY": c.secret("jwt", "b64url"), "ACCOUNTS_JWT_KEY_ID": "sst-1", "ACCOUNTS_INTERNAL_TOKEN": c.secret("internal"),
        "ACCOUNTS_INTERFACES_INTERNAL_TOKEN": c.shared("accounts-interfaces"), "ACCOUNTS_SITE_KEY": c.secret("site-key"),
        "ACCOUNTS_POSTMARK_SERVER_TOKEN": "made-up", "ACCOUNTS_POSTMARK_FROM": "accounts@example.test", "ACCOUNTS_REPORT_RECIPIENTS": "reports@example.test",
        "ACCOUNTS_TWILIO_ACCOUNT_SID": "AC" + "0" * 32, "ACCOUNTS_TWILIO_AUTH_TOKEN": "made-up", "ACCOUNTS_TWILIO_VERIFY_SERVICE_SID": "VA" + "0" * 32,
        "ACCOUNTS_TRUST_FORWARDED_FOR": "true" if "ACCOUNTS_TRUST_FORWARDED_FOR" in c.pod["env"] else None, "SILICON_DEVELOPERS_URL": "https://developers.teamofsilicons.com",
        "ACCOUNTS_PROFILE_DIRECTORY_APP_IDS": ",".join(c.id_of(a) for a in ("organizations", "contacts", "dm", "commit", "briefcase")),
        "SILICON_ORGANIZATIONS_BACKEND_URL": c.url("organizations"), "SILICON_ORGANIZATIONS_URL": c.site("organizations"), "SILICON_TING_BACKEND_URL": c.url("ting"),
        "SILICON_INTERFACES_BACKEND_URL": c.url("interfaces"), "SILICON_APPS_URL": c.site("apps"),
    }


APP = {"settings": settings}
