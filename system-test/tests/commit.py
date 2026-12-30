import json, secrets, time
from st import base, stack
from st.check import test
from st.net import Http, answer, outside, outside_now, until
from st.people import Carbon

API = "/api/v1"


def emails(person, since, subject, about):
    mails = [json.loads(m["body"]) for m in outside("api.postmarkapp.com", since)]
    return [m for m in mails if m.get("To") == person.email and m["Subject"] == subject and about in m["TextBody"]]


def wants_email(person, *kinds):
    person.app("commit").put(f"{API}/email-settings", {"email": person.email, "enabled": True, "project_completed": False} | {k: True for k in kinds})


@test("One person gives another a task. That one gets an email, does it, and the first one hears of it", main=True, needs=["accounts", "organizations"])
def task(w):
    ada, ben = w.carbon("ada"), w.carbon("ben")
    a, b = ada.app("commit"), ben.app("commit")
    wants_email(ada, "task_completed")
    wants_email(ben, "task_assigned")
    since, title = outside_now(), "Bake the bread " + secrets.token_hex(3)
    project = a.post(f"{API}/projects", {"name": "Bakery " + secrets.token_hex(3), "private": True, "carbon_ids": [ben.id], "tasks": [{"title": title, "assigned_to": ben.id}]}, key=True, expect=201)
    until("the email about the new task", lambda: emails(ben, since, "Commit: task assigned", title), 30)

    todo = next(t for t in b.get(f"{API}/todos")["items"] if t["title"] == title)
    assert todo["project_id"] == project["id"] and todo["assigned_by"]["uuid"] == ada.uuid, todo
    b.patch(f"{API}/todos/{todo['id']}", {"status": "completed"}, key=True)
    for copy in w.copies("commit"):
        seen = w.direct(copy, bearer=ada.token("commit")).get(f"{API}/projects/{project['id']}/tasks")["items"]
        assert [(t["title"], t["status"]) for t in seen] == [(title, "completed")], seen
    until("the email that the task is done", lambda: emails(ada, since, "Commit: task completed", project["name"]), 30)
    time.sleep(3)  # every copy of the worker looks at the same waiting emails
    counts = len(emails(ben, since, "Commit: task assigned", title)), len(emails(ada, since, "Commit: task completed", project["name"]))
    assert counts == (1, 1), f"emails sent: {counts}, expected one each"
    w.carbon("cleo").app("commit").request("GET", f"{API}/projects/{project['id']}", expect=[403, 404])


@test("A Silicon hears through its webhook what became of its request, also when its receiver was away for a moment", needs=["accounts", "organizations"])
def webhook(w):
    ada, scout = w.carbon("ada"), w.silicon("scout")
    s, path = scout.app("commit"), "/scout/" + secrets.token_hex(6)
    version = s.get(f"{API}/notification-settings")["version"]
    s.put(f"{API}/notification-settings", {"webhook_url": "https://receiver.example.com" + path, "todo_list_subscription": {"scope": "specific_statuses", "statuses": ["completed"]}}, headers={"If-Match": f'"{version}"'})
    todo = s.post(f"{API}/todos", {"title": "Please check the oven", "assigned_to": ada.id}, key=True, expect=201)
    since = outside_now()
    answer("receiver.example.com", "not now", path=path, status=503)
    ada.app("commit").patch(f"{API}/todos/{todo['id']}", {"status": "in_progress"}, key=True)  # not asked for, so not sent
    ada.app("commit").patch(f"{API}/todos/{todo['id']}", {"status": "completed"}, key=True)
    arrived = lambda: [m for m in outside("receiver.example.com", since) if m["path"] == path]
    until("the webhook comes a second time", lambda: len(arrived()) >= 2, 30)
    time.sleep(3)
    first, second, *more = arrived()
    assert not more, f"sent {2 + len(more)} times, though the second one was accepted"
    body = json.loads(second["body"])
    assert first["body"] == second["body"] and first["headers"]["idempotency-key"] == second["headers"]["idempotency-key"] == body["event_id"], (first, second)
    assert body["silicon_uuid"] == scout.uuid and body["type"] == "todo.status_changed" and todo["id"] in second["body"], body


@test("access 6: A Silicon takes tasks from strangers only after its custodian allowed them", needs=["accounts", "organizations"])
def allowed(w):
    ada, ben, scout = w.carbon("ada"), w.carbon("ben"), w.silicon("scout")
    ask = {"title": "Do something for me", "assigned_to": scout.id}
    refused = ben.app("commit").request("POST", f"{API}/todos", ask, headers={"Idempotency-Key": secrets.token_hex(12)}, expect=403)
    assert refused.json()["error"]["code"] == "silicon_not_reachable", refused.text
    path = f"{API}/silicons/{scout.uuid}/allowed-accounts/{ben.uuid}"
    ben.app("commit").request("PUT", path, expect=[403, 404])  # he can't allow himself
    ada.app("commit").put(path)
    assert ben.app("commit").post(f"{API}/todos", ask, key=True, expect=201)["assigned_to"]["uuid"] == scout.uuid
    ada.app("commit").delete(path)
    ben.app("commit").request("POST", f"{API}/todos", ask, headers={"Idempotency-Key": secrets.token_hex(12)}, expect=403)


@test("access 7: Whoever leaves a team in Organizations loses its projects in Commit at once", needs=["accounts", "organizations"])
def team(w):
    org = w.org()
    member, act = org["member"], base.module("tests", "organizations").act
    team_id, project = base.module("apps", "commit").team_project(org, member)
    path = f"{API}/projects/{project['id']}"
    assert member.app("commit").get(path)["id"] == project["id"]
    w.carbon("ben").app("commit").request("GET", path, expect=[403, 404])
    act(org, "team_member_remove", team=team_id.split("/", 1)[1], member=member.uuid)
    for copy in w.copies("commit"):
        w.direct(copy, bearer=member.token("commit")).request("GET", path, expect=[403, 404])


@test("A contact saved in Commit is in Contacts, and what Contacts knew besides stays", needs=["accounts", "contacts"])
def contacts(w):
    ada, scout, name = w.carbon("ada"), w.silicon("scout"), "Oven " + secrets.token_hex(3)
    ada.app("contacts").post("/v1/contacts", {"id": scout.id, "name": "old name", "note": "bakes on Fridays", "trust": 1})
    a = ada.app("commit")
    a.put(f"{API}/contacts/connection", {"enabled": True})
    a.post(f"{API}/contacts", {"id": scout.id, "name": name, "trust": 200})
    c = ada.app("contacts").get(f"/v1/contacts/{scout.uuid}")
    assert (c["name"], c["trust"], c["note"]) == (name, 200, "bakes on Fridays"), c
    a.put(f"{API}/contacts/connection", {"enabled": False})
    a.request("POST", f"{API}/contacts", {"id": scout.id, "name": "again", "trust": 1}, expect=403)


@test("The owner of a project closed the account ten days ago: the work stays, and belongs to the other member", needs=["accounts", "organizations"])
def closed(w):
    ben, gone = w.carbon("ben"), Carbon("gina")
    project = gone.app("commit").post(f"{API}/projects", {"name": "Shared " + secrets.token_hex(3), "private": True, "carbon_ids": [ben.id], "tasks": [{"title": "still to do"}]}, key=True, expect=201)
    gone.accounts.delete("/v1/me", {"confirm": gone.id})
    with stack.pg("accounts") as c:  # Accounts keeps a closed account for ten days, so this one is made to be closed eleven days ago
        assert c.execute("update accounts set archived_at = now() - interval '11 days' where uuid = %s and status = 'archived'", (gone.uuid,)).rowcount == 1
    path = f"{API}/projects/{project['id']}"
    until("the project belongs to the other member", lambda: ben.app("commit").get(path)["owner"]["uuid"] == ben.uuid, 150)
    assert [t["title"] for t in ben.app("commit").get(path + "/tasks")["items"]] == ["still to do"]


@test("access 8: Another app acts for a person only where Commit allows that app", needs=["accounts", "organizations"])
def proofs(w):
    ada, hook = w.carbon("ada"), w.app_http("hook")
    token = hook.post("/v1/oauth/token", data={"grant_type": "urn:silicon:params:oauth:grant-type:slt", "slt": ada.slt("hook")})["access_token"]

    def acts(*scopes):
        p = hook.post("/v1/proofs/user-verification", {"subject_token": token, "receiving_app": "commit", "scopes": list(scopes)}, key=True)["proof_token"]
        return Http("commit", headers={"Authorization": "Proof " + p})
    acts("commit.todos.list").get(f"{API}/todos")
    todo = {"title": "not allowed", "assigned_to": ada.id}
    for scopes, why in ((["commit.todos.list"], "proof_scope_missing"), (["commit.todos.create"], "proof_issuer_not_allowed")):
        r = acts(*scopes).request("POST", f"{API}/todos", todo, headers={"Idempotency-Key": secrets.token_hex(12)}, expect=403)
        assert r.json()["error"]["code"] == why, r.text
    Http("commit", bearer=token).request("GET", f"{API}/todos", expect=401)  # Hook's own token of the same person
