"""Starter in production mode. Its HTTP library (reqwest 0.12, rustls-tls) trusts only its built-in certificates, so Accounts and Briefcase are reached through localhost.
Its session comes in two headers instead of a bearer token. Search by meaning is off, because its address (Gemini) can't be reached with that library either."""
import base64, hashlib, struct, zlib
from st.net import Http, until

YAML = "silicon:\n  id: si:garden\nisi: {}\naccess: {}\nflow: []\n"
ME = "s.system-test"  # a starter that anybody signed in may pull


def settings(c):
    return {
        "STARTER_DATABASE_URL": c.db(), "STARTER_AUTH_ENCRYPTION_KEY": c.secret("auth", "hex"), "STARTER_ACCOUNTS_APP_ID": c.app_id, "STARTER_ACCOUNTS_APP_SECRET": c.app_secret,
        "STARTER_ACCOUNTS_WEBHOOK_SECRET": c.webhook_secret(), "SILICON_STARTER_URL": c.site("starter"),
        "SILICON_ACCOUNTS_BACKEND_URL": c.local("accounts"), "SILICON_BRIEFCASE_BACKEND_URL": c.local("briefcase"),
    }


def headers(token):
    session, _, context = token.partition("|")
    return {"X-Starter-Session": session, "X-Starter-Context": context}


def bundle(files):
    """(commit, a Git bundle in base64) with one commit, as `git bundle create` makes it."""
    objects = []

    def add(kind, data):
        objects.append((("commit", "tree", "blob").index(kind) + 1, data))
        return hashlib.sha1(f"{kind} {len(data)}\0".encode() + data).hexdigest()
    tree = add("tree", b"".join(f"100644 {n}\0".encode() + bytes.fromhex(add("blob", d.encode())) for n, d in sorted(files.items())))
    who = "Test <test@example.test> 1760000000 +0000"
    commit = add("commit", f"tree {tree}\nauthor {who}\ncommitter {who}\n\nFirst\n".encode())
    pack = b"PACK" + struct.pack(">II", 2, len(objects))
    for kind, data in objects:
        n, first = len(data) >> 4, kind << 4 | len(data) & 15
        while n:
            pack, first, n = pack + bytes([first | 128]), n & 127, n >> 7
        pack += bytes([first]) + zlib.compress(data)
    return commit, base64.b64encode(f"# v2 git bundle\n{commit} HEAD\n{commit} refs/heads/main\n\n".encode() + pack + hashlib.sha1(pack).digest()).decode()


def sign_in(person):
    s = Http("starter", ip=person.ip).post("/auth/cli", {"slt": person.slt("starter")}, key=True)
    token = f"{s['session_id']}|{s['context_id']}"
    http = Http("starter", headers=headers(token), ip=person.ip)
    if http.request("GET", APP["me"]).status_code == 404:
        made = http.request("POST", "/api/v1/starters", {"id": ME, "name": "System test", "yaml": YAML}, expect=[201, 409])
        if made.status_code == 201:
            commit, packed = bundle({"silicon.yaml": YAML})
            http.post(f"/api/v1/starters/{ME}/push", {"commit": commit, "bundle_base64": packed, "yaml": YAML})
        until("the first starter", lambda: http.get(APP["me"]))
    return token


APP = {"settings": settings, "sign_in": sign_in, "headers": headers, "me": f"/api/v1/starters/{ME}/archive?mode=pull", "webhook": "/webhooks/accounts", "via_localhost": ["accounts", "briefcase"]}
