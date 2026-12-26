"""Without Docker and in seconds: do apps/*.py fit deploy/pod.yaml at the commits of commits.txt, and do all files load? The projects lie beside this repo.
python3 -m venv v && v/bin/pip install -r <(sed -n 's/^RUN pip install --no-cache-dir //p' runner/Dockerfile | tr ' ' '\\n'); v/bin/python tools/settings.py"""
import datetime, os, pathlib, subprocess, sys, tempfile, yaml
import docker
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent)); sys.dont_write_bytecode = True
docker.DockerClient = lambda *a, **k: None
from st import base

tmp = pathlib.Path(tempfile.mkdtemp())
from cryptography import x509  # a throwaway certificate, so that st.net loads
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
k, n, now = ec.generate_private_key(ec.SECP256R1()), x509.Name([]), datetime.datetime.now(datetime.timezone.utc)
c = x509.CertificateBuilder().subject_name(n).issuer_name(n).public_key(k.public_key()).serial_number(1).not_valid_before(now).not_valid_after(now + datetime.timedelta(1)).sign(k, hashes.SHA256())
(tmp / "ca").write_bytes(c.public_bytes(serialization.Encoding.PEM))
base.STATE, base.CA = tmp / "state", str(tmp / "ca")
from st import check, people, plan

people.webhook_secret = lambda a: "made-up-" + a
TOS = base.ROOT.parent.parent
COMMITS = dict(x.split()[:2] for x in (base.ROOT / "commits.txt").read_text().splitlines() if x and x[0] != "#")


def newest(app):
    x = subprocess.run(["git", "-C", str(TOS / f"silicon-{app}"), "show", f"{COMMITS.get(app)}:deploy/pod.yaml"], capture_output=True, text=True)
    return yaml.safe_load(x.stdout) if x.returncode == 0 else None


plan.pod = newest
for a in sys.argv[1:] or base.APPS:
    p, before = newest(a), len(check.TESTS)
    try:
        d = base.definition(a)
        has = base.module("tests", a) is not None
        tests = f"{len(check.TESTS) - before} tests" if has else "no tests"
        if not p:
            print(f"{a}: not in commits.txt, {tests}"); continue
        s, m, problems = plan.settings(a)
        print(f"{a}: {len(s)} settings, workers {[x[0] for x in plan.programs(a)[1:]]}, {tests}, {'signs in' if d.get('sign_in') else 'NO sign_in'}")
        for x in problems:
            print("   -", x)
    except Exception as e:  # noqa: BLE001
        print(f"{a}: {type(e).__name__} {e}")
