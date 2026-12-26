"""Ring as in production. A Silicon signs in with a short-lived token, a Carbon with a code from the sign-in page, as in Ring's phone app."""
import base64, hashlib, json, secrets, urllib.parse
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec
from st import base
from st.net import Http

PHONE = "com.teamofsilicons.ring:/auth/callback"


def key_pair(hexed):
    """A key made from a made-up secret, so it stays the same: (the key, its public half)."""
    k = ec.derive_private_key(int(hexed, 16) % (2 ** 255) + 1, ec.SECP256R1())
    return k, k.public_key().public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)


def settings(c):
    b64 = lambda b: base64.urlsafe_b64encode(b).decode().rstrip("=")
    apple, (web, web_public) = key_pair(c.secret("apple", "hex"))[0], key_pair(c.secret("web push", "hex"))
    pem = apple.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption())
    livekit = c.secret("livekit")
    return {
        "DATABASE_URL": c.db(), "SILICON_RING_BACKEND_URL": c.url("ring"), "SILICON_RING_URL": c.site("ring"),
        "RING_ENCRYPTION_KEY": c.secret("key", "hex"), "RING_ACCOUNTS_APP_SECRET": c.app_secret, "RING_ACCOUNTS_WEBHOOK_SECRET": c.webhook_secret(),
        "RING_MEDIA_SECRET": c.secret("media"), "RING_MEDIA_SERVER_URL": "ws://ring:8081/internal/media",
        "RING_LIVEKIT_URL": "http://ring-livekit:7880", "RING_LIVEKIT_API_KEY": "sst", "RING_LIVEKIT_API_SECRET": livekit,
        "RING_LIVEKIT_KEYS": "sst: " + livekit, "LIVEKIT_REDIS_ADDRESS": "sst-valkey:6379",
        "LIVEKIT_RTC_USE_EXTERNAL_IP": "false",  # else it asks servers on the internet for its address, and this network has no internet
        "RING_APNS_KEY_BASE64": base64.b64encode(pem).decode(), "RING_APNS_KEY_ID": "MADEUPKEY1", "RING_APNS_TEAM_ID": "MADEUPTEAM",
        "RING_VAPID_PRIVATE_KEY": b64(web.private_numbers().private_value.to_bytes(32, "big")), "RING_VAPID_PUBLIC_KEY": b64(web_public),
        "OPENAI_API_KEY": "made-up", "DEEPGRAM_API_KEY": "made-up", "RING_S3_PREFIX": "production/",
        # RING_S3_BUCKET comes from needs.files in deploy/pod.yaml.
    }


def after_start(c):
    # ring-ting-types.json is a copy of deploy/ting-types.json.
    base.finding("ring", "somebody has to register its ting types by hand before a release (deploy/ting-types.py). Without them Ting refuses every ting of Ring")
    accounts = Http("accounts", basic=(c.app_id, c.app_secret))
    proof = accounts.post("/v1/proofs/app-verification", {"receiving_app": c.id_of("ting"), "scopes": ["types.manage"]}, key=True)["proof_token"]
    for name, x in json.loads((base.ROOT / "apps" / "ring-ting-types.json").read_text()).items():
        Http("ting", bearer=proof).post(f"/v1/apps/{c.app_id}/types", {"type": name} | x)


def code(person):
    """What the sign-in page does for somebody who is signed in to Accounts in this browser: (code, verifier)."""
    verifier, b = secrets.token_urlsafe(48), person.accounts
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
    flow = b.post("/v1/flows", {"app_id": base.app_id("ring"), "redirect_uri": PHONE, "state": secrets.token_urlsafe(12), "code_challenge": challenge, "code_challenge_method": "S256"}, expect=201)["flow"]
    steps = {"choose_method": ("continue", None), "select_account": ("select-account", {"account_uuid": person.uuid}), "details": ("details/continue", {"share": []})}
    for _ in range(4):
        if flow["step"] not in steps:
            break
        what, body = steps[flow["step"]]
        flow = b.post(f"/v1/flows/{flow['id']}/{what}", body)["flow"]
    assert flow["step"] == "complete", flow
    return dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(flow["redirect_to"]).query))["code"], verifier


def sign_in(person):
    ring = Http("ring", ip=person.ip)
    if person.kind == "silicon":
        return ring.post("/v1/auth/silicon", {"slt": person.slt("ring"), "label": "system test"})["session_token"]
    c, verifier = code(person)
    return ring.post("/v1/auth/carbon", {"code": c, "code_verifier": verifier, "redirect_uri": PHONE, "label": "system test"})["session_token"]


# No org_check: Ring knows no organizations, anybody can call anybody.
APP = {"settings": settings, "sign_in": sign_in, "me": "/v1/me", "webhook": "/v1/accounts/webhook", "after_start": after_start, "signin": {"redirect_uris": [
    base.url("ring") + "/v1/auth/web/callback", PHONE, "http://127.0.0.1/auth/callback"]}, "outside": ["api.push.apple.com"]}
