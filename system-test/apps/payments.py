"""Payments in production mode, with money on live settings. The keys look like live keys but are made up, and Razorpay is a stand-in (standins/payments.py)."""
from st import base
from st.net import Http


def settings(c):
    return {
        # Production insists on live keys, on Razorpay's own address and on PAYMENTS_DELIVERY=live (crates/server/src/main.rs, serve).
        "PAYMENTS_ENVIRONMENT": "production", "PAYMENTS_DELIVERY": "live",
        "RAZORPAY_KEY_ID": "rzp_" + "live_madeupforthetest", "RAZORPAY_KEY_SECRET": c.secret("razorpay"), "RAZORPAY_WEBHOOK_SECRET": c.secret("razorpay-webhook"),
        "PAYMENTS_DATABASE_URL": c.db(), "PAYMENTS_ENCRYPTION_KEY": c.secret("key", "b64"), "PAYMENTS_APP_SECRET": c.app_secret,
        "PAYMENTS_ADMINS": "c:mira-owner",  # in real life account uuids. The server takes ids too, and this account is made while the test starts
        "PAYMENTS_GSTIN": "29AAAAA0000A1Z5", "PAYMENTS_LEGAL_NAME": "Made-up Company Private Limited", "PAYMENTS_ADDRESS": "1 Example Street, Nowhere",
        "PAYMENTS_POSTMARK_TOKEN": "made-up", "SILICON_DEVELOPERS_URL": f"https://developers.{base.DOMAIN}",
        "SILICON_PAYMENTS_BACKEND_URL": c.url("payments"), "SILICON_PAYMENTS_URL": c.site("payments"), "SILICON_ACCOUNTS_BACKEND_URL": c.url("accounts"),
        "SILICON_ORGANIZATIONS_BACKEND_URL": c.url("organizations"), "SILICON_APPS_BACKEND_URL": c.url("apps"), "SILICON_TING_BACKEND_URL": c.url("ting"),
    }


def sign_in(person):
    return Http("payments", ip=person.ip).post("/v1/auth/slt", {"slt": person.slt("payments")})["session_token"]


APP = {"app_id": "silicon-payments", "settings": settings, "sign_in": sign_in, "me": "/v1/me", "outside": ["open.er-api.com"],
       "org_check": lambda w, person, org: ("GET", "/v1/balance?mode=test")}  # what the organization lets this member spend
