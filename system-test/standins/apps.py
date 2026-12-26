"""Stands in for Apps' package checker: an x86 server of our own that starts an uploaded Linux package in a locked box and tries three commands.
Here nothing is started. It checks the token and the SHA-256, and says that all three commands worked."""
import base64, hashlib, json
from st import base


def checker(r):
    if r["path"] != "/validate":
        return None
    b = json.loads(r["body"])
    right = r["headers"].get("authorization") == "Bearer " + base.secret("apps:runner")
    same = hashlib.sha256(base64.b64decode(b["package_base64"])).hexdigest() == b["package_sha256"]
    if not (right and same):
        return 401 if same else 422, {"Content-Type": "application/json"}, json.dumps({"error": "wrong token" if same else "wrong SHA-256", "validation": []}).encode()

    def ran(command, out):
        return {"command": command, "exit_code": 0, "stdout": out if isinstance(out, str) else json.dumps(out), "stderr": ""}
    return 200, {"Content-Type": "application/json"}, json.dumps({"isolated": True, "target": b["target"], "validation": [
        ran("--help", f"{b['app_id']}: made for the system test"), ran("accounts --json", {"app_id": b["app_id"]}), ran("login status --json", {"authenticated": False})]}).encode()


HOSTS = {"sst-standins": checker}
