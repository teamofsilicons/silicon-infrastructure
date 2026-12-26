import io, math, secrets, struct, wave
from concurrent.futures import ThreadPoolExecutor
from st.check import test
from st.net import Http, allowed, answer, outside, outside_now, private, until

API, GEMINI = "/api/v1", "generativelanguage.googleapis.com"


def recording(seconds=0.5):
    """A tiny WAV file with a hum."""
    f = io.BytesIO()
    with wave.open(f, "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(8000)
        w.writeframes(b"".join(struct.pack("<h", int(9000 * math.sin(math.tau * 440 * n / 8000))) for n in range(int(8000 * seconds))))
    return f.getvalue()


def speak(http, text, key=True, **kw):
    return http.post(f"{API}/tts", {"text": text}, key=key, **kw)


def upload(person, data):
    """The person puts a recording where Waveform may read it: into Waveform's folder of their own Briefcase, which Waveform names."""
    folder = person.app("waveform").post(f"{API}/stt/source-target", {})["folder_id"]
    return person.app("briefcase").post("/api/v1/uploads", data={"parent_id": folder}, files={"file": (f"memo-{secrets.token_hex(4)}.wav", data, "audio/wav")}, expect=201, key=True)


def is_mp3(data):
    return data[:3] == b"ID3" or (data[0] == 0xFF and data[1] & 0xE0 == 0xE0)


def asked(since):
    return [r for r in outside(GEMINI, since) if r["path"].startswith("/v1beta/interactions")]


def by_app(w, app, person, scope):
    """Another app that calls Waveform for the person, with a proof from Accounts."""
    a = w.app_http(app)
    token = a.post("/v1/oauth/token", data={"grant_type": "urn:silicon:params:oauth:grant-type:slt", "slt": person.slt(app)})["access_token"]
    proof = a.post("/v1/proofs/user-verification", {"subject_token": token, "receiving_app": "waveform", "scopes": [scope]}, key=True)["proof_token"]
    return Http("waveform", headers={"Authorization": "Proof " + proof})


@test("Text becomes speech in the person's own Briefcase, once and paid once, and a recording from there becomes text", main=True, needs=["accounts", "briefcase"])
def main_path(w):
    ada, ben = w.carbon("ada"), w.carbon("ben")
    a, text, key, since = ada.app("waveform"), "The kestrel flies at nine " + secrets.token_hex(3), secrets.token_hex(12), outside_now()
    copies = [w.direct(c, bearer=ada.token("waveform")) for c in w.copies("waveform")]

    # The same request reaches both copies at once: only one of them asks the provider.
    with ThreadPoolExecutor(len(copies)) as pool:
        first = list(pool.map(lambda c: c.request("POST", f"{API}/tts", {"text": text}, headers={"Idempotency-Key": key}, expect=[200, 409]), copies))
    said = next(r for r in first if r.status_code == 200).json()
    assert said["storage"]["status"] == "stored" and said["provider"] == "gemini" and said["duration_ms"] == 1000, said
    for c in copies:
        assert speak(c, text, key)["file_url"] == said["file_url"], "a repeated request got another file"
        assert c.get(f"{API}/jobs/{said['request_id']}")["status"] == "completed"
    assert len(asked(since)) == 1, f"the provider was asked {len(asked(since))} times"

    # The file is Ada's: she finds and plays it in Briefcase.
    his = ada.app("briefcase")
    file = next(e for e in his.get("/api/v1/entries", params={"path": "apps/waveform"})["items"] if e["permanent_url"] == said["file_url"])
    sound = his.request("GET", f"/api/v1/entries/{file['id']}/content", expect=200).content
    assert is_mp3(sound), sound[:20]

    # Ada uploads a recording herself. Waveform reads all of it, writes it down, and leaves nothing at the provider.
    data = recording()
    memo, since = upload(ada, data), outside_now()
    heard = a.post(f"{API}/stt", {"file_url": memo["permanent_url"]}, key=True)
    assert heard["transcript"] == f"a recording of {len(data)} bytes", heard
    until("the recording is deleted at the provider", lambda: [r for r in outside(GEMINI, since) if r["method"] == "DELETE"], 10)

    # Ben gets neither the recording nor a trace of it.
    b, since = ben.app("waveform"), outside_now()
    b.post(f"{API}/stt", {"file_url": memo["permanent_url"]}, key=True, expect=[403, 404])
    b.request("GET", f"{API}/jobs/{said['request_id']}", expect=404)
    with private():
        assert text not in str(b.get(f"{API}/jobs")) and not outside(GEMINI, since)


@test("If the first speech provider fails, the next one writes the recording down", needs=["accounts", "briefcase"])
def fallback(w):
    ada, words = w.carbon("ada"), "heard by the second " + secrets.token_hex(3)
    memo = upload(ada, recording())
    answer(GEMINI, {"error": {"message": "down"}}, path="/upload/v1beta/files", status=503)
    answer("api.openai.com", {"text": words}, path="/v1/audio/transcriptions")
    r = ada.app("waveform").post(f"{API}/stt", {"file_url": memo["permanent_url"]}, key=True)
    assert (r["transcript"], r["provider"]) == (words, "openai"), r


@test("access 24: Without access to Briefcase, Waveform keeps the speech itself, for that person only, until they allow it again", needs=["accounts", "briefcase"])
def access(w):
    eve, ben = w.carbon("eve"), w.carbon("ben")
    e = eve.app("waveform")
    assert speak(e, "stored")["storage"]["status"] == "stored"

    def held(r):
        return r["storage"]["status"] == "held" and r["file_url"] is None and r["storage"]["reason"] == "storage_not_authorized"
    e.delete(f"{API}/storage-authorizations")
    kept = speak(e, "Keep this here")
    assert held(kept), kept
    for c in w.copies("waveform"):
        assert is_mp3(w.direct(c, bearer=eve.token("waveform")).request("GET", f"{API}/audio/{kept['request_id']}", expect=200).content)
    ben.app("waveform").request("GET", f"{API}/audio/{kept['request_id']}", expect=[403, 404])

    # Allowed again, then ended in Accounts instead of in Waveform. Waveform must not bring it back by itself.
    e.post(f"{API}/storage-authorizations", expect=201)
    with allowed():
        assert speak(e, "stored again")["storage"]["status"] == "stored"
    proof = next(p for p in eve.accounts.get("/v1/me/proofs", params={"status": "active"})["items"] if (p["issuing_app"]["app_id"], p["receiving_app"]["app_id"]) == ("waveform", "briefcase"))
    eve.accounts.delete(f"/v1/me/proofs/{proof['proof_id']}")
    until("Waveform stores nothing any more", lambda: held(speak(e, "Is it over?")), 75, 5)
    assert held(speak(e, "Still over?")), "Waveform gave itself access to Briefcase again"


@test("access 25: Another app speaks for a person only with their proof, for the allowed scope, and gets the speech back itself", needs=["accounts", "briefcase"])
def for_another_app(w):
    ada = w.carbon("ada")
    i = by_app(w, "interface", ada, "waveform.tts")
    said = speak(i, "Said by Interface")
    assert said["storage"] == said["storage"] | {"status": "held", "reason": "delegated_call"}, said
    assert is_mp3(i.request("GET", f"{API}/audio/{said['request_id']}", expect=200).content)
    job = ada.app("waveform").get(f"{API}/jobs/{said['request_id']}")
    assert job["issuing_app"] == "interface", job
    memo = upload(ada, recording())
    i.post(f"{API}/stt", {"file_url": memo["permanent_url"]}, key=True, expect=[401, 403])  # the proof is for speaking only
    i.request("GET", f"{API}/jobs", expect=[401, 403])  # and not for the history
    speak(by_app(w, "commit", ada, "waveform.tts"), "Said by Commit", expect=[401, 403])  # Waveform does not allow this app


@test("access 26: A custodian sees the history of their Silicon until they give it away in Accounts", needs=["accounts", "briefcase"])
def custodian(w):
    ada, ben = w.carbon("ada"), w.carbon("ben")
    nova, words = ada.silicon("nova"), "Nova says " + secrets.token_hex(3)
    speak(nova.app("waveform"), words)

    def sees(person):
        r = person.app("waveform").request("GET", f"{API}/jobs", params={"account": nova.id}, expect=[200, 403])
        return r.status_code == 200 and words in r.text
    with allowed():
        assert sees(ada), "the custodian does not see it"
    with private():
        assert not sees(ben)
    ada.accounts.post(f"/v1/me/silicons/{nova.uuid}/transfer", {"to": ben.id}, key=True)
    with allowed():
        request = until("the request to take over Nova", lambda: [r for r in ben.accounts.get("/v1/me/custodian-requests")["items"] if r["silicon"]["uuid"] == nova.uuid], 10)[0]
    ben.accounts.post(f"/v1/me/custodian-requests/{request['id']}/accept", key=True)
    until("the old custodian doesn't see it", lambda: not sees(ada), 20)
    with allowed():
        until("the new custodian sees it", lambda: sees(ben), 20)
