import base64, hashlib, hmac, json, secrets, time
from collections import Counter
from datetime import datetime
from st import base
from st.check import test
from st.net import answer, outside, outside_now, until

RECEIVER = "receiver.example.com"


def remind(person):
    return person.app("remind", headers={"X-Remind-API-Version": "2"})


def coming_minute(room=20):
    """The next full minute that is at least `room` seconds away, and the rule that rings once then."""
    at = (int(time.time() + room) // 60 + 1) * 60
    t = time.gmtime(at)
    return at, f"{t.tm_min} {t.tm_hour} * * *"


def new_reminder(silicon, text, cron):
    return remind(silicon).post("/api/v2/schedules", {"text": text, "kind": "one_time", "cron": cron, "timezone": "UTC"}, expect=201, key=True)


def receiver(silicon, path, secret):
    """A webhook address of the Silicon at a host outside."""
    return remind(silicon).post("/api/v2/webhooks", {"endpoint_url": f"https://{RECEIVER}{path}", "signing_secret": secret}, expect=201)


def ringing(ws, ids):
    """The tings about these reminders."""
    return [t["data"] for m in ws.events if isinstance(m, dict) for t in m.get("tings", []) if t["type"] == "remind.reminderDue" and t["data"]["schedule_id"] in ids]


def posts(path, since):
    return [r for r in outside(RECEIVER, since) if r["path"] == path]


def enrol(silicon):
    assert remind(silicon).get("/api/v2/auth/me")["can_manage_reminders"] is True
    until("Remind may write to the Silicon in Ting", lambda: remind(silicon).get("/api/v2/ting")["registered_at"])


@test("Reminders ring exactly once, on time, by Ting and by webhook, although two copies of the worker run", main=True, needs=["accounts", "ting"])
def exactly_once(w):
    ada, scout = w.carbon("ada"), w.silicon("scout")
    enrol(scout)
    path, secret, since = "/remind/" + secrets.token_hex(4), "made-up-" + secrets.token_hex(8), outside_now()
    receiver(scout, path, secret)
    ws = base.module("tests", "ting").listen(w, scout)
    at, cron = coming_minute()
    made = {new_reminder(scout, f"Water plant {i} 🌱", cron)["id"]: f"Water plant {i} 🌱" for i in range(8)}
    assert time.time() < at, "the test was too slow, the reminders are for tomorrow now"
    left = at - time.time() + 30
    until("all rang in Ting", lambda: {t["schedule_id"] for t in ringing(ws, made)} == set(made), left)
    until("all arrived at the webhook", lambda: {json.loads(p["body"])["payload"]["schedule_id"] for p in posts(path, since)} == set(made), 30)
    time.sleep(5)  # a second worker that rings too would have done it by now
    tings, hooks = ringing(ws, made), posts(path, since)
    assert Counter(t["schedule_id"] for t in tings) == Counter(list(made)), f"tings: {Counter(t['schedule_id'] for t in tings)}"
    assert Counter(json.loads(p["body"])["payload"]["schedule_id"] for p in hooks) == Counter(list(made)), "a webhook came more than once"
    for t in tings:
        assert t["text"] == made[t["schedule_id"]] and datetime.fromisoformat(t["scheduled_for"]).timestamp() == at, t
    for p in hooks:
        h, body = p["headers"], json.loads(p["body"])
        mac = hmac.new(secret.encode(), f"{h['webhook-id']}.{h['webhook-timestamp']}.{p['body']}".encode(), hashlib.sha256).digest()
        assert h["webhook-signature"] == "v1," + base64.b64encode(mac).decode(), "the signature of the webhook is wrong"
        assert body["payload"]["silicon_uuid"] == scout.uuid and p["at"] >= at - 0.5, body
    # The custodian can look it up, and it says the truth.
    for id_ in made:
        runs = until("it is written down as delivered", lambda: [x for x in remind(ada).get(f"/api/v2/schedules/{id_}/executions")["items"] if x["status"] == "delivered"])
        assert len(runs) == 1 and (runs[0]["ting_status"], runs[0]["webhook_status"]) == ("accepted", "delivered"), runs
    ws.close()
    remind(scout).request("DELETE", "/api/v2/webhook")
    return f"the last webhook came {max(p['at'] for p in hooks) - at:.1f} s after the minute"


@test("The receiver is broken for a moment: the webhook comes again, the ting does not", needs=["accounts", "ting"])
def retry(w):
    scout = w.silicon("scout")
    enrol(scout)
    path, since = "/remind/" + secrets.token_hex(4), outside_now()
    receiver(scout, path, "made-up-secret")
    answer(RECEIVER, "broken", path=path, status=503)
    ws = base.module("tests", "ting").listen(w, scout)
    at, cron = coming_minute(5)
    id_ = new_reminder(scout, "Call Ben", cron)["id"]
    until("it was tried twice", lambda: len(posts(path, since)) >= 2, at - time.time() + 75)
    time.sleep(3)
    tries = posts(path, since)
    assert len(tries) == 2 and len({p["headers"]["webhook-id"] for p in tries}) == 1, f"{len(tries)} tries, ids {[p['headers']['webhook-id'] for p in tries]}"
    assert len(ringing(ws, [id_])) == 1, f"{len(ringing(ws, [id_]))} tings for one reminder"
    ws.close()
    remind(scout).request("DELETE", "/api/v2/webhook")


@test("access 19: Only the Silicon, its custodian and who they share with see its reminders")
def sharing(w):
    ada, ben, scout = w.carbon("ada"), w.carbon("ben"), w.silicon("scout")
    path = "/api/v2/schedules/" + remind(scout).post("/api/v2/schedules", {"text": "Every new year", "kind": "recurring", "cron": "0 0 1 1 *", "timezone": "Asia/Kolkata"}, expect=201, key=True)["id"]
    assert remind(ada).get(path)["text"] == "Every new year"
    remind(ben).get(path, expect=404)
    remind(ada).post("/api/v2/viewers", {"id": ben.id, "silicon_id": scout.id})
    assert remind(ben).get(path)["text"] == "Every new year"
    remind(ben).request("DELETE", path, expect=[403, 404])
    remind(ada).delete(f"/api/v2/viewers/{ben.uuid}", params={"silicon_id": scout.id})
    remind(ben).get(path, expect=404)
    remind(scout).delete(path)
