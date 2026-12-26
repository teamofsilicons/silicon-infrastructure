"""Names, addresses and made-up secrets. Nothing here is real, and nothing leaves the closed network `sst`."""
import base64, hashlib, hmac, importlib.util, json, os, pathlib

ROOT = pathlib.Path(__file__).resolve().parent.parent
STATE = pathlib.Path("/state")
RESULTS = pathlib.Path("/results")
CA = "/ca/ca-certificates.crt"
NET = "sst"
DOMAIN = "teamofsilicons.com"
REGION = "us-east-1"
RUNNER_IP = "11.77.0.9"
# The order matters: who comes later asks who comes earlier.
APPS = ("accounts apps ting organizations contacts payments interfaces briefcase starter stream hook remind commit dm "
        "write waveform calc present connect extend browser ring").split()


def host(app):
    return f"backend.{app}.{DOMAIN}"


def url(app):
    return "https://" + host(app)


def site(app):
    return f"https://{app}.{DOMAIN}"


def seed():
    f = STATE / "seed"
    if not f.exists():
        STATE.mkdir(exist_ok=True)
        f.write_text(os.urandom(32).hex())
    return bytes.fromhex(f.read_text())


def raw(name, n=32):
    return hmac.new(seed(), name.encode(), hashlib.sha512).digest()[:n]


def secret(name, kind="text"):
    """The same made-up secret for the same name, until ./stop.sh. kind: text, hex, b64 or b64url (32 bytes)."""
    r = raw(name)
    if kind == "hex":
        return r.hex()
    if kind == "b64":
        return base64.b64encode(r).decode()
    if kind == "b64url":
        return base64.urlsafe_b64encode(r).decode().rstrip("=")
    return "sst-" + r.hex()[:44]


def module(folder, name):
    p = ROOT / folder / (name + ".py")
    if not p.exists():
        return None
    s = importlib.util.spec_from_file_location(f"{folder}_{name}".replace("-", "_"), p)
    m = importlib.util.module_from_spec(s)
    s.loader.exec_module(m)
    return m


def definition(app):
    """apps/<app>.py, or an empty one."""
    m = module("apps", app)
    return m.APP if m else {}


def app_id(app):
    return definition(app).get("app_id", app)


def app_secret(app):
    return f"sa_app_{app_id(app)}_" + base64.b32encode(raw("app:" + app, 25)).decode()


def local_port(app):
    return 9101 + APPS.index(app)


def save(name, value):
    (STATE / (name + ".json")).write_text(json.dumps(value))


def load(name, default=None):
    f = STATE / (name + ".json")
    return json.loads(f.read_text()) if f.exists() else default


def finding(app, text):
    """Something the project has to fix or decide. Printed at the end and kept until ./stop.sh."""
    all_ = load("findings", {})
    if text not in all_.setdefault(app, []):
        all_[app].append(text)
        save("findings", all_)
    print(f"  FINDING {app}: {text}")
