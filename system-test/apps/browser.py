"""Browser. It has no separate production mode: it always behaves as in production.
The machines that run the browsers (Browser Use), search (TinyFish) and the video compressor (Lambda) are in standins/browser.py."""
from st import base
from st.net import Http


def settings(c):
    return {
        "SB_DATABASE_URL": c.db(), "SB_ENCRYPTION_KEY": c.secret("key", "hex"),
        "SILICON_BROWSER_BACKEND_URL": c.url("browser"), "SILICON_BROWSER_URL": c.site("browser"), "SILICON_ACCOUNTS_BACKEND_URL": c.url("accounts"),
        "ACCOUNTS_APP_ID": c.app_id, "ACCOUNTS_APP_SECRET": c.app_secret, "ACCOUNTS_WEBHOOK_SECRET": c.webhook_secret(),
        "BROWSER_USE_API_KEY": "made-up", "TINYFISH_API_KEYS": "made-up-1,made-up-2",
        "SB_RECORDINGS_COMPRESSOR": "sst-browser-compressor", "SB_RECORDINGS_REGION": c.region,
        "SB_STOP_SECONDS": "170",  # as pod.yaml asks for when several copies are allowed
        # SB_RECORDINGS_BUCKET comes from needs.files in deploy/pod.yaml.
    }


def sign_in(person):
    return Http("browser", ip=person.ip).post("/api/v1/auth/exchange", {"short_lived_token": person.slt("browser"), "contract_version": 2})["data"]["access_token"]


# No org_check: Browser knows no organizations. A profile is shared with single people.
APP = {"settings": settings, "sign_in": sign_in, "me": "/api/v1/me", "webhook": "/webhooks/accounts",
       "outside": ["api.browser-use.com", "api.search.tinyfish.ai", "api.fetch.tinyfish.ai", "lambda.us-east-1.amazonaws.com"]}
