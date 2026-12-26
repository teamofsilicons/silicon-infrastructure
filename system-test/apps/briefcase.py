"""Briefcase in production mode. It takes the access token of Accounts, has no session of its own, and asks Organizations at each request who the person is there."""
import secrets
from st import base
from st.net import Http

# Which app may do what for a person: the production value in its docs/migration/decisions.md (S4), plus Starter,
# which stores what is published in Briefcase and is missing in that list.
MAY = {
    "uploads.reserve": "waveform|extend|browser|interface|starter", "uploads.commit": "waveform|extend|browser|interface|starter",
    "uploads.status": "waveform|extend|browser|interface|starter", "uploads.cancel": "waveform|extend|browser|interface",
    "entries.list": "waveform|browser|interface", "files.read": "waveform|extend|browser|interface", "folders.create": "interface|starter",
    "entries.trash": "extend", "invitations.create": "extend|interface", "link_access.update": "interface|starter",
}


def settings(c):
    return {
        "BRIEFCASE_ENVIRONMENT": "production",
        "SILICON_BRIEFCASE_BACKEND_URL": c.url("briefcase"), "SILICON_BRIEFCASE_URL": c.site("briefcase"), "SILICON_ACCOUNTS_BACKEND_URL": c.url("accounts"),
        "SILICON_ORGANIZATIONS_BACKEND_URL": c.url("organizations"), "SILICON_CONTACTS_BACKEND_URL": c.url("contacts"),
        # Three users: the owner changes the tables, the server sees one drive at a time (row rules), the worker sees all.
        "BRIEFCASE_DATABASE_URL": c.db("briefcase_accounts_api"), "BRIEFCASE_WORKER_DATABASE_URL": c.db("briefcase_accounts_worker"), "BRIEFCASE_MIGRATOR_DATABASE_URL": c.db(),
        "BRIEFCASE_APP_SECRET": c.app_secret, "BRIEFCASE_ACCOUNTS_WEBHOOK_SECRET": c.webhook_secret(),
        "BRIEFCASE_PROOF_ISSUERS": " ".join(f"briefcase.{scope}={apps}" for scope, apps in MAY.items()), "BRIEFCASE_PROOF_FIRST_PARTY_ISSUERS": "interface",
        "BRIEFCASE_S3_REGION": c.region, "BRIEFCASE_S3_KEY_PREFIX": "accounts", "BRIEFCASE_POSTMARK_SERVER_TOKEN": "made-up",
        "BRIEFCASE_S3_FORMER_BUCKET": c.bucket("former"),  # only a name that older files would carry. This bucket does not exist, and nothing asks for it
    }


def database(c, sql):
    # The worker refuses to start without BYPASSRLS (src/infrastructure/postgres/mod.rs, verify_cross_tenant_role). `migrate` runs as the owner of the tables and can't give it.
    sql.execute('alter role "briefcase_accounts_worker" bypassrls')
    base.finding("briefcase", "a step by hand before the first migrate: an administrator of the database makes the users briefcase_accounts_api and briefcase_accounts_worker, "
                              "the second with BYPASSRLS (deploy/postgres/001_runtime_roles.sql, with other passwords)")
    base.finding("briefcase", "BRIEFCASE_PROOF_ISSUERS needs starter in production too. The list in docs/migration/decisions.md (S4) leaves it out, and then nobody can publish in Starter")


def sign_in(person):
    a = Http("accounts", basic=(base.app_id("briefcase"), base.app_secret("briefcase")), ip=person.ip)
    return a.post("/v1/oauth/token", data={"grant_type": "urn:silicon:params:oauth:grant-type:slt", "slt": person.slt("briefcase")})["access_token"]


def org_check(w, person, org):
    """A file in the owner's drive, shared with the whole organization."""
    e = base.module("tests", "briefcase").store(org["owner"], f"team-notes-{secrets.token_hex(3)}.md", "for all of us")
    org["owner"].app("briefcase").post(f"/api/v1/entries/{e['id']}/invitations", {"principal": {"type": "organization", "id": org["org_id"]}}, expect=201, key=True)
    return "GET", f"/api/v1/entries/{e['id']}/content"


APP = {"settings": settings, "database": database, "sign_in": sign_in, "me": "/api/v1/me", "org_check": org_check, "webhook": "/webhook/"}
