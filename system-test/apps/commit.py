"""Commit in production mode. It signs people in with their access token of Accounts, and asks Organizations at every request."""
import secrets
from st import base
from st.net import Http


def settings(c):
    return {
        "COMMIT_ENVIRONMENT": "production",
        "COMMIT_SCHEMA_OWNER": c.key, "COMMIT_API_DATABASE_ROLE": f"{c.key}_api", "COMMIT_WORKER_DATABASE_ROLE": f"{c.key}_worker",
        "COMMIT_API_DATABASE_URL": c.db("api"), "COMMIT_WORKER_DATABASE_URL": c.db("worker"), "COMMIT_MIGRATOR_DATABASE_URL": c.db(),
        "COMMIT_APP_SECRET": c.app_secret, "COMMIT_ACCOUNTS_WEBHOOK_SECRET": c.webhook_secret(), "COMMIT_POSTMARK_SERVER_TOKEN": "made-up",
        "COMMIT_PROOF_ISSUERS": "commit.todos.list=" + c.id_of("hook"),  # for the test of proofs
        "COMMIT_REPORT_RECIPIENTS": c.if_listed("COMMIT_REPORT_RECIPIENTS", "reports@example.com"),
    }


def sign_in(person):
    a = Http("accounts", basic=(base.app_id("commit"), base.app_secret("commit")), ip=person.ip)
    return a.post("/v1/oauth/token", data={"grant_type": "urn:silicon:params:oauth:grant-type:slt", "slt": person.slt("commit")})["access_token"]


def team_project(org, member):
    """A private project that the member sees only because of a team in Organizations: (team, project)."""
    act = base.module("tests", "organizations").act
    boss, name = org["owner"].app("commit"), "Team " + secrets.token_hex(3)
    act(org, "team_create", name=name, description="made by the test")
    team = next(t for t in boss.get("/api/v1/organizations")["share_targets"] if t["type"] == "team" and t["name"] == name)
    act(org, "team_member_add", team=team["id"].split("/", 1)[1], member=member.uuid)
    return team["id"], boss.post("/api/v1/projects", {"name": name, "private": True, "team_ids": ["team:" + team["id"]]}, key=True)


APP = {"settings": settings, "sign_in": sign_in, "me": "/api/v1/me", "webhook": "/webhook/",
       "org_check": lambda w, person, org: ("GET", f"/api/v1/projects/{team_project(org, person)[1]['id']}")}
