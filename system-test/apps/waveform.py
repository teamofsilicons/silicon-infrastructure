"""Waveform in production mode. It takes the access token of Accounts, stores what it makes in the person's Briefcase, and asks speech
providers outside (standins/waveform.py stands in for the first of them, Gemini)."""
from st import base
from st.net import Http


def settings(c):
    return {
        "WAVEFORM_DATABASE_URL": c.db(), "WAVEFORM_APP_SECRET": c.app_secret, "WAVEFORM_ACCOUNTS_WEBHOOK_SECRET": c.webhook_secret(),
        "WAVEFORM_PROOF_ISSUERS": "waveform.tts=interface;waveform.stt=interface",
        "WAVEFORM_ENCRYPTION_KEY": c.secret("encryption", "hex"), "WAVEFORM_IDEMPOTENCY_DIGEST_KEY": c.secret("digest"),
        # Production needs a key for all four.
        "WAVEFORM_GEMINI_API_KEY": "made-up", "WAVEFORM_ELEVENLABS_API_KEY": "made-up", "WAVEFORM_OPENAI_API_KEY": "made-up", "WAVEFORM_DEEPGRAM_API_KEY": "made-up",
        "WAVEFORM_POSTMARK_TOKEN": "made-up",
    }


def sign_in(person):
    a = Http("accounts", basic=(base.app_id("waveform"), base.app_secret("waveform")), ip=person.ip)
    return a.post("/v1/oauth/token", data={"grant_type": "urn:silicon:params:oauth:grant-type:slt", "slt": person.slt("waveform")})["access_token"]


# No org_check: Waveform knows no organizations, everything belongs to one account.
APP = {"settings": settings, "sign_in": sign_in, "me": "/api/v1/me", "strict": ("DELETE", "/api/v1/storage-authorizations"), "webhook": "/webhooks/accounts",
       "outside": ["api.elevenlabs.io", "api.deepgram.com"]}
