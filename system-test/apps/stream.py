"""Stream as in production. It takes the access token of Accounts, has no session of its own and hears nothing from Accounts:
it asks again every minute whether a live session may go on. QUIC's encryption ends in the server, so it needs a certificate as files."""
from st import base


def settings(c):
    return {
        "DATABASE_URL": c.db(), "ACCOUNTS_APP_SECRET": c.app_secret, "STREAM_COPY_SECRET": c.secret("copies"),
        "STREAM_PUBLIC_QUIC_HOST": c.pod["needs"]["certificate"], "STREAM_PUBLIC_QUIC_PORT": "443",
        "STREAM_TLS_CERT": "/etc/ssl/certs/stream/fullchain.pem", "STREAM_TLS_KEY": "/etc/ssl/certs/stream/privkey.pem",
        "SILICON_ACCOUNTS_BACKEND_URL": c.url("accounts"), "SILICON_ORGANIZATIONS_BACKEND_URL": c.url("organizations"),
        "SILICON_CONTACTS_BACKEND_URL": c.url("contacts"), "SILICON_TING_BACKEND_URL": c.url("ting"), "SILICON_STREAM_URL": c.site("stream"),
        "STREAM_DRAIN_SECONDS": "15",  # 600 in production. Nobody wants to wait that long in a test
    }


def database(c, sql):
    """Not about the database, but this runs before the start: the certificate that deploy/pod.yaml asks for (needs.certificate).
    The cluster gets it by itself and puts it into the pod, under /certificate. Here it is where the containers can read it."""
    import os
    from st import certs
    os.makedirs("/ca/stream", exist_ok=True)
    certs._leaf([c.pod["needs"]["certificate"]], "/ca/stream/fullchain.pem", "/ca/stream/privkey.pem")
    os.chmod("/ca/stream/privkey.pem", 0o644)


def sign_in(person):
    from st.net import Http
    a = Http("accounts", basic=(base.app_id("stream"), base.app_secret("stream")), ip=person.ip)
    return a.post("/v1/oauth/token", data={"grant_type": "urn:silicon:params:oauth:grant-type:slt", "slt": person.slt("stream")})["access_token"]


def org_check(w, person, org):
    """A room of the organization, open to all its members."""
    if "stream_room" not in org:
        org["stream_room"] = org["owner"].app("stream").post("/v1/rooms", {"name": "Everybody", "organization": {"id": org["org_id"]}, "join": {"mode": "everyone"}}, expect=201)["id"]
    return "GET", f"/v1/rooms/{org['stream_room']}"


APP = {"app_id": "silicon-stream", "settings": settings, "database": database, "sign_in": sign_in, "me": "/v1/me", "org_check": org_check}
