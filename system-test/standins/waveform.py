"""Stands in for Gemini where Waveform uses it: it says one second of a hum for any text, and "hears" how many bytes a recording has.
Nothing is generated and nothing is paid."""
import base64, json, math, re, secrets, struct

HOST = "generativelanguage.googleapis.com"
HUM = b"".join(struct.pack("<h", int(9000 * math.sin(math.tau * 220 * n / 24000))) for n in range(24000))
SIZE = {}  # recording: its size, until Waveform deletes it


def answer(body, status=200, **headers):
    return status, {"Content-Type": "application/json"} | headers, json.dumps(body).encode()


def done(content):
    return answer({"status": "completed", "steps": [{"content": [content]}]})


def gemini(r):
    path = r["path"].split("?")[0]
    if path == "/upload/v1beta/files":  # a recording is announced, then sent to the address in the answer
        name = secrets.token_hex(8)
        SIZE[name] = int(r["headers"]["x-goog-upload-header-content-length"])
        return answer({}, **{"x-goog-upload-url": f"https://{HOST}/upload/{name}"})
    if m := re.fullmatch(r"/upload/(\w+)", path):
        if int(r["headers"]["content-length"]) != SIZE[m[1]]:
            return answer({"error": "not all bytes came"}, 400)
        return answer({"file": {"name": "files/" + m[1], "uri": f"https://{HOST}/v1beta/files/{m[1]}", "mimeType": r["headers"]["content-type"], "state": "ACTIVE"}})
    if m := re.fullmatch(r"/v1beta/files/(\w+)", path):
        return answer({}, 200 if SIZE.pop(m[1], None) else 404) if r["method"] == "DELETE" else None
    if path == "/v1beta/interactions":
        asked = json.loads(r["body"])["input"]
        if isinstance(asked, str):
            return done({"type": "audio", "mime_type": "audio/l16", "sample_rate": 24000, "channels": 1, "data": base64.b64encode(HUM).decode()})
        return done({"type": "text", "text": f"a recording of {SIZE[asked[0]['uri'].rsplit('/', 1)[1]]} bytes"})
    return None  # Briefcase and Starter ask Gemini for other things


HOSTS = {HOST: gemini}
