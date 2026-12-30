def settings(c):
    return {"ORGANIZATIONS_DATABASE_URL": c.db(), "ORGANIZATIONS_APP_SECRET": c.app_secret, "ORGANIZATIONS_SESSION_KEY": c.secret("session"), "ORGANIZATIONS_ENVIRONMENT": "production",
            "ORGANIZATIONS_REPORT_RECIPIENTS": c.if_listed("ORGANIZATIONS_REPORT_RECIPIENTS", "reports@example.com")}


def sign_in(person):
    from st.net import Http
    return Http("organizations", ip=person.ip).post("/v1/auth/slt", {"slt": person.slt("organizations")}, key=True)["access_token"]


APP = {"app_id": "silicon-organizations", "settings": settings, "sign_in": sign_in, "me": "/v1/me",
       "org_check": lambda w, person, org: ("GET", f"/v1/orgs/{org['org_id']}")}
