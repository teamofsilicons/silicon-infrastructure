"""Remind in production mode. It takes the access token of Accounts, and has no session of its own."""
import json
from urllib.parse import urlsplit
from st import base, stack
from st.net import Http


def settings(c):
    return {
        "REMIND_ENVIRONMENT": "production", "REMIND_WORKER_OPERATIONAL_BIND_ADDR": "0.0.0.0:8080",
        "REMIND_DATABASE_URL": c.db("remind_runtime"), "REMIND_MIGRATOR_DATABASE_URL": c.db("migrator"),
        "REMIND_APP_SECRET": c.app_secret, "REMIND_ACCOUNTS_WEBHOOK_SECRET": c.webhook_secret(), "REMIND_PROOF_ISSUERS": "remind.schedules.read=interface",
        "REMIND_ENCRYPTION_CURRENT_VERSION": "1", "REMIND_ENCRYPTION_KEYRING": json.dumps({"1": c.secret("ring", "b64url")}),
        "REMIND_POSTMARK_SERVER_TOKEN": "made-up",
    }


def database(c, sql):
    base.finding("remind", "who owns the database? deploy/pods/README.md says the login remind_migrator, the infrastructure's CONTRACT.md says remind, and its move/new-database.sh takes the user named first. Here remind_migrator was made the owner by hand")
    sql.execute(f'alter database "{c.key}" owner to "{c.key}_migrator"')


def after_migrate(c, sql):
    base.finding("remind", "somebody must run deploy/runtime-grants.sql by hand after the first migrate (docs/deployment.md wants it after every one). Remind's migrate does not set these rights, unlike that of Hook, Commit and DM")
    r, rw = f'"{urlsplit(c.db("remind_runtime")).username}"', "SELECT, INSERT, UPDATE, DELETE"
    for x in (f'SET ROLE "{c.key}_migrator"', f"GRANT USAGE ON SCHEMA public TO {r}", f"GRANT {rw} ON ALL TABLES IN SCHEMA public TO {r}", f"GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO {r}",
              f"REVOKE ALL ON public._sqlx_migrations FROM {r}", f"GRANT SELECT ON public._sqlx_migrations TO {r}",
              f"ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT {rw} ON TABLES TO {r}", f"ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT USAGE, SELECT ON SEQUENCES TO {r}"):
        sql.execute(x)


def after_start(c):
    base.finding("remind", "somebody must run `/remind-worker --register-ting` by hand once (deploy/pods/README.md)")
    code, out = stack.get("sst-remind-worker-1").exec_run(["/remind-worker", "--register-ting"])
    assert code == 0, f"/remind-worker --register-ting ended with {code}: {out.decode(errors='replace')[-800:]}"


def sign_in(person):
    a = Http("accounts", basic=(base.app_id("remind"), base.app_secret("remind")), ip=person.ip)
    return a.post("/v1/oauth/token", data={"grant_type": "urn:silicon:params:oauth:grant-type:slt", "slt": person.slt("remind")})["access_token"]


APP = {"settings": settings, "sign_in": sign_in, "me": "/api/v2/auth/me", "webhook": "/webhook/", "database": database, "after_migrate": after_migrate, "after_start": after_start}
