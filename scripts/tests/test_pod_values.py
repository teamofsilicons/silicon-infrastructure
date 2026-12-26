"""Tests for pod_values.py. Run: python3 -m unittest discover -s scripts/tests"""
import contextlib
import io
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import pod_values  # noqa: E402
import yaml  # noqa: E402

DIGEST = "sha256:" + "a" * 64
POD = """
name: hook
group: app
host: backend.hook.teamofsilicons.com
serve: ["/server", "serve"]
migrate: ["/server", "migrate"]
port: 8080
needs:
  postgres: true
  files: []
  valkey: false
  other: []
env:
  SILICON_ACCOUNTS_BACKEND_URL: Where Accounts answers
  HOOK_LINK_URL: Where links lead
secrets: [DATABASE_URL]
calls: [accounts, ting]
size: { cpu: 100m, memory: 128Mi, memory_limit: 256Mi }
scale: { min: 1, max: 6, cpu_percent: 70 }
live_connections: false
jobs: []
data_today: rds, plus an encrypted sign-in file
"""
SETTINGS = "env:\n  HOOK_LINK_URL: https://backend.accounts.example.com\n"
RELEASE = f"image: {{ repository: silicon/hook, digest: '{DIGEST}' }}\ncommit: '{'1' * 40}'\n"
WORKER = "workers:\n  - { name: special, command: [/x]"


class Base(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.root = Path(self.folder.name)
        self.addCleanup(self.folder.cleanup)

    def run_script(self, *arguments):
        """Returns (exit code, everything it said)."""
        said = io.StringIO()
        with contextlib.redirect_stdout(said), contextlib.redirect_stderr(said):
            try:
                code = pod_values.main([str(a) for a in arguments])
            except SystemExit as problem:
                if isinstance(problem.code, str):
                    print(problem.code)
                code = problem.code if isinstance(problem.code, int) else 1
        return code, said.getvalue()

    def app(self, pod=POD, settings=SETTINGS, release=RELEASE, env="production", name="hook", needs=True):
        folder = self.root / "apps" / name / env
        folder.mkdir(parents=True, exist_ok=True)
        for file, text in (("pod", pod), ("settings", settings), ("release", release)):
            (folder / f"{file}.yaml").write_text(text)
        if needs:
            code, said = self.needs(name, folder / "pod.yaml")
            self.assertEqual(code, 0, said)
        return folder

    def needs(self, name, *files):
        return self.run_script("needs", "--root", self.root, "--app", name, *[x for f in files for x in ("--from", f)])

    def render(self, *more, app="hook", env="production"):
        return self.run_script("render", "--root", self.root, "--app", app, "--env", env, *more)

    def values(self, **files):
        folder = self.app(**files)
        code, said = self.render(env=files.get("env", "production"))
        self.assertEqual(code, 0, said)
        return yaml.safe_load((folder / "values.yaml").read_text())


class Check(Base):
    def check(self, text):
        file = self.root / "pod.yaml"
        file.write_text(text)
        return self.run_script("check", file)

    def good(self, more="", pod=POD):
        code, said = self.check(pod + more)
        self.assertEqual(code, 0, said)
        return said

    def bad(self, text, more="", pod=POD):
        code, said = self.check(pod + more)
        self.assertEqual(code, 1, "accepted, but should be refused")
        self.assertIn(text, said)

    def test_the_example_of_the_standard(self):
        self.good()
        self.good("""
migrate_secrets: [HOOK_MIGRATOR_DATABASE_URL]
workers:
  - name: worker
    command: ["/hook-worker"]
    size: { cpu: 50m, memory: 64Mi, memory_limit: 256Mi }
    scale: { min: 1, max: 3, cpu_percent: 70 }
    health: true
    secrets: { DATABASE_URL: WORKER_DATABASE_URL }
optional: [HOOK_LINK_URL]
max_request_mb: 2
max_request_seconds: 30
stop_seconds: 30
""")

    def test_typing_mistakes(self):
        self.bad("I don't know `migrat_secrets`. Did you mean `migrate_secrets`?", "migrat_secrets: [A]\n")
        self.bad("I don't know `postgress`. Did you mean `postgres`?", pod=POD.replace("postgres: true", "postgress: true"))
        self.bad("I don't know `cpus`. Did you mean `cpu`?", pod=POD.replace("cpu: 100m", "cpus: 100m"))
        self.bad("Did you mean `reachable`?", WORKER + ", reachabel: true }\n")
        self.bad("`secrets` is there twice", "secrets: [OTHER]\n")
        self.bad("isn't valid YAML (line", "a: [\n")

    def test_missing_and_wrong(self):
        self.bad("`host` is missing", pod=POD.replace("host: ", "# "))
        self.bad("`serve` is missing", pod=POD.replace("serve: ", "# "))
        self.bad("without https://", pod=POD.replace("host: ", "host: https://"))
        self.bad("port 8080", pod=POD.replace("port: 8080", "port: 80"))
        self.bad("at most 30 characters", pod=POD.replace("name: hook", "name: " + "a" * 31))
        self.bad("must be core or app", pod=POD.replace("group: app", "group: other"))
        self.bad("must be a list of texts", pod=POD.replace('["/server", "serve"]', "/server serve"))
        self.bad("isn't a usable name", pod=POD.replace("DATABASE_URL", "database-url"))
        self.bad("also in env", "migrate_secrets: [HOOK_LINK_URL]\n")
        self.bad("neither in env nor in secrets", "optional: [NOBODY_KNOWS]\n")
        self.bad("AWS account number", "# 123456789012\n")
        kinds = [found for found, pattern in pod_values.PRIVATE if pattern.search("sha256:4be210987654321a0f commit: a123456789012")]
        self.assertEqual(kinds, [])   # 12 digits by chance inside a fingerprint
        self.assertTrue(pod_values.PRIVATE[0][1].search("123456789012.dkr.ecr.example.com"))

    def test_size_and_scale(self):
        self.bad("is more than memory_limit", pod=POD.replace("memory: 128Mi", "memory: 1Gi"))
        self.bad("write it like 128Mi", pod=POD.replace("memory: 128Mi", "memory: 128M"))
        self.bad("min (7) is more than max (6)", pod=POD.replace("min: 1", "min: 7"))
        self.bad("whole number", pod=POD.replace("min: 1", "min: two"))
        self.bad("must be at least 1", pod=POD.replace("min: 1", "min: 0"))

    def test_stop_first(self):
        pod = POD.replace("max: 6", "max: 1")
        self.good("update: start_first\nstop_seconds: 600\n")
        self.good("update: stop_first\n", pod)
        self.good("update: stop_first\n", POD.replace("scale: {", "# scale: {"))
        self.bad("must be start_first or stop_first", "update: never\n")
        self.bad("so max must be 1, not 6", "update: stop_first\n")
        self.bad("can be 30 at most, not 31", "update: stop_first\nstop_seconds: 31\n", pod)
        self.bad("worker special: scale: with `update: stop_first`", WORKER + ", update: stop_first, scale: { max: 2 } }\n")
        self.bad("can be 30 at most, not 600", "stop_seconds: 600\n" + WORKER + ", update: stop_first }\n")
        self.good("stop_seconds: 600\n" + WORKER + ", update: stop_first, stop_seconds: 20 }\n")
        self.bad("would end every running call", WORKER + ", update: stop_first, calls_server: true }\n", POD.replace("  other: []\n", "  other: []\n  udp: [7882]\n"))

    def test_workers_and_jobs(self):
        self.good(WORKER + ", dockerfile: a/Dockerfile, reachable: true, health: true, secrets: [], internet: false }\n")
        self.bad("`OTHER` isn't in the `secrets` list", WORKER + ", secrets: [OTHER] }\n")
        self.bad("is only for the migrate command", "migrate_secrets: [MIGRATOR_URL]\n" + WORKER + ", secrets: { DATABASE_URL: MIGRATOR_URL } }\n")
        self.bad("already used by the infrastructure", WORKER.replace("special", "migrate") + " }\n")
        self.bad("path from the project's root", WORKER + ", dockerfile: ../Dockerfile }\n")
        self.assertIn("before it is ready", self.good(WORKER + ", reachable: true }\n"))
        job = 'jobs: [{ name: cleanup, schedule: "15 3 * * *", command: [/x], max_minutes: 10 }]\n'
        pod = POD.replace("jobs: []\n", "")
        self.good(job, pod)
        self.good(job.replace("15 3 * * *", "*/5 8-18 1,15 * MON-FRI"), pod)
        self.bad("the hour `25` must be 0 to 23", job.replace("15 3", "15 25"), pod)
        self.bad("five parts", job.replace("15 3 * * *", "@daily"), pod)
        self.bad("`max_minutes` is missing", job.replace(", max_minutes: 10", ""), pod)
        self.bad("workers and jobs share their names", job + WORKER.replace("special", "cleanup") + " }\n", pod)

    def test_needs(self):
        def needs(line):
            return POD.replace("  other: []\n", f"  other: []\n  {line}\n")
        self.good(pod=needs("aws: ['lambda:InvokeFunction']"))
        self.bad("isn't a usable name", pod=needs("aws: ['*']"))
        self.bad("isn't a usable name", pod=needs("aws: ['*:*']"))
        self.bad("1024 to 65535", pod=needs("udp: [53]"))
        self.good(pod=needs("udp: ['7882-7892', 3478]\n  tcp: [7881]"))
        self.bad("must be a port", pod=needs("udp: ['7892-7882']"))
        self.bad("must be a port", pod=needs("tcp: ['8000-8100']"))
        self.bad("ports are too many", pod=needs("udp: ['10000-20000']"))
        self.good(pod=needs("certificate: quic.example.com\n  udp: [8781]"))
        self.bad("exactly one port", pod=needs("certificate: quic.example.com"))
        self.good(pod=POD.replace("other: []", "other: [redis, clickhouse]"))
        self.bad("is there twice", pod=needs("postgres_users: [api, hook_api]"))
        self.assertIn("isn't told the bucket's name", self.good(pod=POD.replace("files: []", "files: [{ name: uploads, holds: Photos }]")))

    def test_old_names_of_accounts(self):
        for name in ("ACCOUNTS_URL", "ACCOUNTS_BACKEND_URL"):
            self.bad(f"`{name}` is the old name. Use `SILICON_ACCOUNTS_BACKEND_URL`", pod=POD.replace("SILICON_ACCOUNTS_BACKEND_URL", name))

    def test_addresses(self):
        self.bad("`SILICON_TINGS_BACKEND_URL` isn't in the shared list of our addresses (chart/backend/files/addresses.yaml). Did you mean `SILICON_TING_BACKEND_URL`?",
                 pod=POD.replace("SILICON_ACCOUNTS_", "SILICON_TINGS_"))
        self.bad("is an address, not a secret", pod=POD.replace("[DATABASE_URL]", "[DATABASE_URL, SILICON_TING_BACKEND_URL]"))
        self.bad("is an address, not a secret", WORKER + ", secrets: { SILICON_TING_BACKEND_URL: TING } }\n")
        self.assertEqual(len([n for n in pod_values.ADDRESSES if n.endswith("_BACKEND_URL")]), 22)
        for name, address in pod_values.ADDRESSES.items():
            app = name.removeprefix("SILICON_").removesuffix("_URL").removesuffix("_BACKEND").lower()
            if name not in ("SILICON_REMIND_DOCS_URL",):
                self.assertEqual(address, f"https://{'backend.' if 'BACKEND' in name else ''}{app}.teamofsilicons.com")

    def test_wrong_older_names(self):
        self.good("also_hosts: [api.hook.teamofsilicons.com]\n")
        self.bad("must end in .teamofsilicons.com", "also_hosts: [api.hook.example.com]\n")
        self.bad("is already the `host`", "also_hosts: [backend.hook.teamofsilicons.com]\n")
        self.bad("is the address of another backend", "also_hosts: [backend.ting.teamofsilicons.com]\n")
        self.bad("isn't a usable name", "also_hosts: ['*.hook.teamofsilicons.com']\n")
        self.bad("is there twice", "also_hosts: [api.hook.teamofsilicons.com, api.hook.teamofsilicons.com]\n")
        self.bad("9 is the most", f"also_hosts: [{', '.join(f'a{i}.hook.teamofsilicons.com' for i in range(10))}]\n")

    def test_calls_and_peers(self):
        self.good("peers: { tcp: [8090], udp: [8781] }\n")
        self.bad("List them in needs.tcp and needs.udp", "calls_server: true\n")
        udp = POD.replace("  other: []\n", "  other: []\n  udp: [7882]\n  tcp: [7881]\n")
        self.bad("special and server run on the servers for calls. Exactly one", "calls_server: true\n" + WORKER + ", calls_server: true }\n", udp)
        self.good("calls_server: true\n" + WORKER + ", calls_server: true, public_ports: true }\n", udp)
        self.bad("Exactly one", "calls_server: true\npublic_ports: true\n" + WORKER + ", calls_server: true, public_ports: true }\n", udp)
        self.bad("needs `calls_server: true` for that", WORKER + ", public_ports: true }\n", udp)
        self.bad("neither in env nor in secrets", "practice_stand_ins: [NOTHING]\n")

    def test_inner_ports_and_paths(self):
        worker = WORKER + ", inner_ports: [7880], health: port }\n"
        self.good("inner_ports: [8081]\npaths: [{ path: /rtc, worker: special, port: 7880 }]\n" + worker)
        self.bad("not 8080", "inner_ports: [8080]\n")
        self.bad("so list one there", WORKER + ", health: port }\n")
        self.bad("there is no worker `other`", "paths: [{ path: /rtc, worker: other, port: 7880 }]\n" + worker)
        self.bad("must be in the `inner_ports`", "paths: [{ path: /rtc, worker: special, port: 7881 }]\n" + worker)
        self.bad("look like /rtc", "paths: [{ path: rtc, worker: special, port: 7880 }]\n" + worker)
        self.bad("everybody could reach them", "inner_ports: [7881]\n", POD.replace("  other: []\n", "  other: []\n  tcp: [7881]\n"))

    def test_limits(self):
        self.good("stop_seconds: 660\nmax_request_seconds: 660\nmax_request_mb: 512\n")
        self.bad("5 to 660", "stop_seconds: 661\n")
        self.bad("1 to 900", "max_request_seconds: 901\n")
        self.bad("1 to 512", "max_request_mb: 513\n")
        self.bad("5 to 660", WORKER + ", stop_seconds: 661 }\n")

    def test_the_three_exceptions(self):
        def named(name):
            return POD.replace("name: hook", f"name: {name}").replace("  other: []\n", "  other: []\n  udp: [7882]\n")
        self.good("max_request_mb: 1024\n", named("extend"))
        self.bad("1 to 1024", "max_request_mb: 1025\n", named("extend"))
        self.good("max_request_mb: 5120\n", named("briefcase"))
        self.bad("1 to 5120", "max_request_mb: 5121\n", named("briefcase"))
        self.good(WORKER + ", calls_server: true, stop_seconds: 18000 }\n", named("ring"))
        self.bad("5 to 18000", WORKER + ", calls_server: true, stop_seconds: 18001 }\n", named("ring"))
        self.bad("5 to 660", WORKER + ", stop_seconds: 18000 }\n", named("ring"))
        self.bad("5 to 660", WORKER + ", calls_server: true, stop_seconds: 18000 }\n", named("hook"))

    def test_long_requests(self):
        self.assertIn("cut off at every update", self.good("max_request_seconds: 120\n"))


class Render(Base):
    def test_values(self):
        values = self.values(settings=SETTINGS + "scale: { min: 3 }\nsize: { memory: 200Mi }\nsecrets_version: 2\n")
        self.assertEqual(values["host"], "backend.hook.teamofsilicons.com")
        self.assertEqual(values["server"]["scale"], {"min": 3, "max": 6, "cpu_percent": 70})
        self.assertEqual(values["server"]["size"], {"cpu": "100m", "memory": "200Mi", "memory_limit": "256Mi", "tmp": "64Mi"})
        self.assertEqual(values["image"], {"repository": "silicon/hook", "digest": DIGEST})
        self.assertEqual(values["secrets"], {"path": "/silicon/production/hook", "version": "2", "shared": ["DATABASE_URL"], "migrate": []})

    def test_practice(self):
        pod = POD.replace("[DATABASE_URL]", "[DATABASE_URL, TING_KEY]") + "practice_stand_ins: [TING_KEY, HOOK_LINK_URL]\n"
        stand_ins = "practice_stand_ins:\n  TING_KEY: not-a-key\n  HOOK_LINK_URL: http://links.example.com\n"
        values = self.values(pod=pod, settings=SETTINGS + "practice: true\n" + stand_ins)
        self.assertEqual((values["practice"], values["secrets"]["path"], values["secrets"]["shared"]), (True, "/silicon/practice/hook", ["DATABASE_URL"]))
        self.assertEqual(values["server"]["secrets"], {"DATABASE_URL": "DATABASE_URL"})
        self.assertEqual(values["settings"], {"TING_KEY": "not-a-key", "HOOK_LINK_URL": "http://links.example.com"})
        real = self.values(pod=pod, settings=SETTINGS + "practice: false\n" + stand_ins)
        self.assertEqual((real["secrets"]["path"], real["server"]["secrets"]["TING_KEY"]), ("/silicon/production/hook", "TING_KEY"))
        self.assertEqual(real["settings"], {"HOOK_LINK_URL": "https://backend.accounts.example.com"})
        (self.root / "apps/hook/production/values.yaml").unlink()
        self.refused("`TING_KEY` needs a harmless value for the practice copy", pod=pod, settings=SETTINGS + "practice: true\n")

    def test_shared_addresses(self):
        name = "SILICON_ACCOUNTS_BACKEND_URL"
        self.assertNotIn(name, self.values()["settings"])                         # needs no value: the chart has it
        (self.root / "apps/hook/production/values.yaml").unlink()
        self.refused(f"env: `{name}` comes from the shared list", settings=SETTINGS + f"  {name}: https://example.com\n")
        pod = POD + WORKER + ", env: { SILICON_TING_BACKEND_URL: Ting } }\n"
        own = "workers:\n  special:\n    env:\n      SILICON_TING_BACKEND_URL: https://example.com\n"
        self.refused("workers.special.env: `SILICON_TING_BACKEND_URL` comes from the shared list", pod=pod, settings=SETTINGS + own)

    def test_another_address_only_in_practice(self):
        pod = POD + "practice_stand_ins: [SILICON_TING_BACKEND_URL]\n"            # not even in `env`
        other = "practice_stand_ins: { SILICON_TING_BACKEND_URL: 'https://ting.invalid' }\n"
        self.assertEqual(self.values(pod=pod, settings=SETTINGS + "practice: true\n" + other)["settings"]["SILICON_TING_BACKEND_URL"], "https://ting.invalid")
        self.assertNotIn("SILICON_TING_BACKEND_URL", self.values(pod=pod, settings=SETTINGS + other)["settings"])

    def test_ting_in_practice(self):
        pod = POD + "practice_stand_ins: [SILICON_TING_BACKEND_URL]\n"
        practice = SETTINGS + "practice: true\n"
        self.assertEqual(self.values(pod=pod, settings=practice)["settings"]["SILICON_TING_BACKEND_URL"], "https://ting.invalid")   # nobody has to think of it
        together = self.values(settings=practice + "practice_ting: true\n")
        self.assertEqual((together["practiceTing"], self.values(settings=practice).get("practiceTing")), (True, None))
        (self.root / "apps/hook/production/values.yaml").unlink()
        self.refused("goes only together with `practice: true`", settings=SETTINGS + "practice_ting: true\n")

    def test_package_checker(self):
        self.assertFalse(self.values()["privateAccess"]["packageChecker"])
        self.assertTrue(self.values(pod=POD.replace("other: []", "other: [package-checker]"))["privateAccess"]["packageChecker"])

    def test_paused(self):
        running, paused = self.values(), self.values(settings=SETTINGS + "paused: true\n")
        self.assertEqual((running.pop("paused"), paused.pop("paused")), (False, True))
        self.assertEqual(running, paused)                     # the chart does the rest, and migrate stays
        (self.root / "apps/hook/production/values.yaml").unlink()
        self.refused("must be true or false", settings=SETTINGS + "paused: soon\n")

    def test_move_data(self):
        text = "paused: true\nmove_data:\n  commands: [[/server, move-data, --from, /old]]\n  env: { OLD_FILE: /old/a, NUMBER: 010 }\n  secrets: { OLD_URL: DATABASE_URL }\n  size: { memory_limit: 1Gi }\n"
        move = self.values(settings=SETTINGS + text)["moveData"]
        self.assertEqual(move, {"commands": [["/server", "move-data", "--from", "/old"]], "settings": {"OLD_FILE": "/old/a", "NUMBER": "010"}, "secrets": {"OLD_URL": "DATABASE_URL"},
                                "beforeMigrate": False, "size": {"cpu": "100m", "memory": "128Mi", "memory_limit": "1Gi", "tmp": "64Mi"}, "room": "5Gi"})
        more = self.values(settings=SETTINGS + text + "  from_store: [OWNER]\n")
        self.assertEqual((more["moveData"]["secrets"], more["secrets"]["shared"]), ({"OLD_URL": "DATABASE_URL", "OWNER": "OWNER"}, ["DATABASE_URL", "OWNER"]))
        self.assertNotIn("OWNER", more["server"]["secrets"])
        self.assertNotIn("moveData", self.values())
        (self.root / "apps/hook/production/values.yaml").unlink()
        self.refused("only together with `paused: true`", settings=SETTINGS + text.replace("paused: true\n", ""))
        self.refused("with secrets of the server", settings=SETTINGS + text.replace("OLD_URL: DATABASE_URL", "OLD_URL: OTHER"))
        self.refused("`commands` is missing", settings=SETTINGS + "paused: true\nmove_data: { room: 1Gi }\n")

    def test_also_hosts(self):
        pod = POD + "also_hosts: [old.hook.teamofsilicons.com, api.hook.teamofsilicons.com]\n"
        both = ["api.hook.teamofsilicons.com", "old.hook.teamofsilicons.com"]
        self.assertEqual(self.values(pod=pod)["alsoHosts"], both)
        self.assertEqual(yaml.safe_load((self.root / "apps/hook/needs.yaml").read_text())["also_hosts"], both)
        self.assertEqual(self.values()["alsoHosts"], [])
        needs = self.root / "apps/hook/needs.yaml"            # a file from before this line existed allows none
        needs.write_text(needs.read_text().replace("also_hosts: []\n", ""))
        self.assertEqual(self.render()[0], 0)
        (self.root / "apps/hook/production/values.yaml").unlink()
        self.refused("isn't allowed yet: also_hosts: api.hook.teamofsilicons.com", pod=pod, needs=False)

    def test_two_apps_with_the_same_older_name(self):
        line = "also_hosts: [api.hook.teamofsilicons.com]\n"
        self.app(pod=POD + line)
        ting = self.app(name="ting", pod=POD.replace("name: hook", "name: ting").replace("backend.hook", "backend.ting") + line, needs=False)
        code, said = self.needs("ting", ting / "pod.yaml")
        self.assertEqual(code, 1)
        self.assertIn("`api.hook.teamofsilicons.com` already belongs to the app `hook`", said)

    def test_signed_in_path(self):
        self.assertEqual(self.values()["signedInPath"], "")
        self.assertEqual(self.values(pod=POD + "signed_in_path: /v1/me\n")["signedInPath"], "/v1/me")
        (self.root / "apps/hook/production/values.yaml").unlink()
        self.refused("must be a path like /v1/me", pod=POD + "signed_in_path: https://example.com/v1/me\n", needs=False)

    def test_update_and_stop_seconds(self):
        pod = POD.replace("scale: {", "# scale: {") + "update: stop_first\n" + WORKER + ", stop_seconds: 600 }\n"
        values = self.values(pod=pod)
        self.assertEqual((values["server"]["update"], values["server"]["scale"]["max"], values["stop"]["seconds"]), ("stop_first", 1, 30))
        self.assertEqual((values["workers"][0]["update"], values["workers"][0]["stopSeconds"]), ("start_first", 600))
        (self.root / "apps/hook/production/values.yaml").unlink()
        self.refused("so max must be 1, not 3", pod=pod, settings=SETTINGS + "scale: { max: 3 }\n")

    def test_the_region_is_filled_in(self):
        pod = POD.replace("secrets: [", "  AWS_REGION: Region of the bucket\nsecrets: [")
        self.assertNotIn("AWS_REGION", self.values(pod=pod)["settings"])
        (self.root / "apps/hook/production/values.yaml").unlink()
        for name in ("AWS_REGION", "AWS_EC2_METADATA_DISABLED"):
            self.refused(f"`{name}` is filled in by the infrastructure", pod=pod, settings=SETTINGS + f"  {name}: x\n")

    def test_ports_go_to_one_program(self):
        pod = POD.replace("  other: []\n", "  other: []\n  udp: ['7882-7884']\n  tcp: [7881]\n")
        self.assertEqual(self.values(pod=pod)["server"]["ports"], {"tcp": [7881], "udp": [7882, 7883, 7884]})
        values = self.values(pod=pod + WORKER + ", calls_server: true }\n")
        self.assertEqual((values["server"]["ports"], values["workers"][0]["ports"]["tcp"], values["workers"][0]["callsServer"]), ({"tcp": [], "udp": []}, [7881], True))

    def test_settings_stay_text(self):
        names = {"A": "yes", "B": "1.10", "C": "007", "D": "'on'", "E": "8080"}
        pod = POD.replace("secrets: [", "".join(f"  {n}: x\n" for n in names) + "secrets: [")
        values = self.values(pod=pod, settings=SETTINGS + "".join(f"  {n}: {v}\n" for n, v in names.items()))
        self.assertEqual({n: values["settings"][n] for n in names}, {"A": "yes", "B": "1.10", "C": "007", "D": "on", "E": "8080"})

    def refused(self, text, **files):
        folder = self.app(**files)
        code, said = self.render()
        self.assertEqual(code, 1)
        self.assertIn(text, said)
        self.assertFalse((folder / "values.yaml").exists(), "a values.yaml was written although something is wrong")

    def test_missing_value(self):
        self.refused("`HOOK_LINK_URL` has no value for production", settings="env: {}\n")
        self.refused("`HOOK_LINK_URL` has no value for production", settings="env:\n  HOOK_LINK_URL:\n")

    def test_wrong_settings(self):
        self.refused("is a secret. Its value belongs in the AWS Parameter Store (/silicon/production/hook/DATABASE_URL)", settings=SETTINGS + "  DATABASE_URL: x\n")
        self.refused("Did you mean `HOOK_LINK_URL`?", settings=SETTINGS + "  HOOK_LINKS_URL: x\n")
        self.refused("an address with a password in it", settings="env:\n  HOOK_LINK_URL: postgres://a:b@example.com\n")
        self.refused("is filled in by the infrastructure", settings=SETTINGS + "  TRUSTED_PROXY_NETWORKS: x\n")
        self.refused("I don't know `replicas`", settings=SETTINGS + "replicas: 3\n")

    def test_wrong_release(self):
        self.refused("without the address of the image store", release=RELEASE.replace("silicon/hook", "example.com/silicon/hook"))
        self.refused("must be sha256:", release=RELEASE.replace(DIGEST, "latest"))
        self.refused("must be the full commit", release=RELEASE.replace("1" * 40, "abc"))
        self.refused('must look like "2026-12-26T01:02:03Z"', release=RELEASE + "released_at: yesterday\n")
        self.refused('must look like "teamofsilicons/silicon-hook"', release=RELEASE + "repo: https://github.com/x/y\n")

    def test_release_time_and_repo_change_nothing(self):
        first = self.values()
        self.assertEqual(first, self.values(release=RELEASE + 'released_at: "2026-12-26T01:02:03Z"\nrepo: teamofsilicons/silicon-hook\n'))

    def test_going_back_runs_no_migrate(self):
        pod = POD + "migrate_secrets: [MIGRATOR_URL]\n" + WORKER + " }\n"
        forward, back = self.values(pod=pod), self.values(pod=pod, release=RELEASE + "back: true\n")
        self.assertEqual((forward["migrate"], back["migrate"]), ({"command": ["/server", "migrate"]}, {"command": []}))
        forward.pop("migrate"), back.pop("migrate")
        self.assertEqual(forward, back)
        self.assertEqual(self.values(pod=pod, release=RELEASE + "back: false\n")["migrate"], {"command": ["/server", "migrate"]})
        (self.root / "apps/hook/production/values.yaml").unlink()
        self.refused("must be true or false", release=RELEASE + "back: maybe\n")

    def test_a_commit_of_digits_stays_text(self):
        self.assertEqual(self.values(release=RELEASE.replace(f"'{'1' * 40}'", "1" * 38 + "e1"))["commit"], "1" * 38 + "e1")

    def test_worker_images(self):
        pod = POD + WORKER + ", dockerfile: a/Dockerfile }\n"
        self.refused("the image of the worker `special` is missing", pod=pod)
        images = f"images: {{ special: {{ repository: silicon/hook-special, digest: '{DIGEST}' }} }}\n"
        self.assertEqual(self.values(pod=pod, release=RELEASE + images)["workers"][0]["image"]["repository"], "silicon/hook-special")
        (self.root / "apps/hook/production/values.yaml").unlink()
        self.refused("I don't know `special`", release=RELEASE + images)

    def test_env_of_a_worker(self):
        pod = POD + WORKER + ", env: { SMTP_HOST: Where mail goes, HOOK_LINK_URL: Another one } }\n"
        own = "workers:\n  special:\n    env:\n      SMTP_HOST: 007\n"
        self.refused("workers.special.env: `HOOK_LINK_URL` has no value for production", pod=pod, settings=SETTINGS + own)
        values = self.values(pod=pod, settings=SETTINGS + own + "      HOOK_LINK_URL: https://b.example.com\n")
        self.assertEqual(values["workers"][0]["settings"], {"HOOK_LINK_URL": "https://b.example.com", "SMTP_HOST": "007"})
        self.assertEqual(values["settings"], {"HOOK_LINK_URL": "https://backend.accounts.example.com"})
        (self.root / "apps/hook/production/values.yaml").unlink()
        self.refused("is a secret", pod=pod, settings=SETTINGS + own + "      DATABASE_URL: x\n")
        self.refused("in its env and in its secrets", pod=POD + WORKER + ", env: { DATABASE_URL: x } }\n", needs=False)

    def test_secrets_of_migrate_and_workers(self):
        pod = POD.replace("secrets: [DATABASE_URL]", "secrets: [DATABASE_URL, KEY]") + "migrate_secrets: [DATABASE_URL, MIGRATOR_URL]\n" + WORKER
        values = self.values(pod=pod + ", secrets: [KEY] }\n")
        self.assertEqual(values["secrets"]["migrate"], ["DATABASE_URL", "MIGRATOR_URL"])
        self.assertEqual(values["server"]["secrets"], {"DATABASE_URL": "DATABASE_URL", "KEY": "KEY"})
        self.assertEqual(values["workers"][0]["secrets"], {"KEY": "KEY"})
        self.assertEqual(self.values(pod=pod + ", secrets: [] }\n")["workers"][0]["secrets"], {})
        self.assertEqual(self.values(pod=pod + " }\n")["workers"][0]["secrets"], values["server"]["secrets"])
        values = self.values(pod=pod + ", secrets: { DATABASE_URL: WORKER_URL } }\n")
        self.assertEqual(values["workers"][0]["secrets"], {"DATABASE_URL": "WORKER_URL"})
        self.assertEqual(values["secrets"]["shared"], ["DATABASE_URL", "KEY", "WORKER_URL"])

    def test_optional_secrets(self):
        pod = POD.replace("[DATABASE_URL]", "[DATABASE_URL, SENTRY_URL]") + "optional: [SENTRY_URL]\n"
        self.assertEqual(self.values(pod=pod)["server"]["secrets"], {"DATABASE_URL": "DATABASE_URL"})
        self.assertIn("SENTRY_URL", self.values(pod=pod, settings=SETTINGS + "optional_secrets: [SENTRY_URL]\n")["server"]["secrets"])

    def test_own_valkey(self):
        self.refused("goes only together with", settings=SETTINGS + "own_valkey: true\n")
        with_it = POD.replace("valkey: false", "valkey: true")
        self.assertNotEqual(with_it, POD)
        values = self.values(pod=with_it, settings=SETTINGS + "own_valkey: true\n")
        self.assertEqual((values["ownValkey"], values["privateAccess"]["valkey"]), (True, False))
        values = self.values(pod=with_it)
        self.assertEqual((values.get("ownValkey"), values["privateAccess"]["valkey"]), (None, True))

    def test_from_store(self):
        pod = POD.replace("  HOOK_LINK_URL: Where links lead\n", "  HOOK_LINK_URL: Where links lead\n  HOOK_ADMINS: Who runs it\n") + "migrate_secrets: [MIGRATOR_URL]\n" + WORKER + (
            ", secrets: { URL: DATABASE_URL } }\n  - { name: renderer, command: [/y], secrets: [] }\n")
        self.refused("isn't in the `env` list", pod=pod, settings=SETTINGS + "from_store: [HOOK_ADMINS, NOBODY]\n")
        self.refused("Only one of the two", pod=pod, settings=SETTINGS + "from_store: [HOOK_ADMINS, HOOK_LINK_URL]\n")
        self.refused("is known already", pod=pod, settings=SETTINGS + "from_store_unlisted: [HOOK_ADMINS]\n")
        more = self.values(pod=pod, settings=SETTINGS + "from_store: [HOOK_ADMINS]\nfrom_store_unlisted: [HOOK_LIMIT]\n")
        self.assertEqual(more["server"]["secrets"]["HOOK_LIMIT"], "HOOK_LIMIT")
        self.assertIn("HOOK_LIMIT", more["secrets"]["shared"])
        values = self.values(pod=pod, settings=SETTINGS + "from_store: [HOOK_ADMINS]\n")
        self.assertEqual(values["server"]["secrets"], {"DATABASE_URL": "DATABASE_URL", "HOOK_ADMINS": "HOOK_ADMINS"})
        self.assertEqual([w["secrets"] for w in values["workers"]], [{"URL": "DATABASE_URL", "HOOK_ADMINS": "HOOK_ADMINS"}, {}])
        self.assertEqual((values["secrets"]["shared"], values["secrets"]["migrate"]), (["DATABASE_URL", "HOOK_ADMINS"], ["HOOK_ADMINS", "MIGRATOR_URL"]))
        self.assertNotIn("HOOK_ADMINS", values["settings"])

    def test_names_that_pod_yaml_does_not_mention(self):
        self.assertEqual(self.values(settings=SETTINGS + "env_unlisted: { HOOK_TIMER: 'off' }\n")["settings"],
                         {"HOOK_LINK_URL": "https://backend.accounts.example.com", "HOOK_TIMER": "off"})
        (self.root / "apps/hook/production/values.yaml").unlink()
        for name in ("HOOK_LINK_URL", "DATABASE_URL", "SILICON_TING_BACKEND_URL"):
            self.refused(f"env_unlisted: `{name}` is known already", settings=SETTINGS + f"env_unlisted: {{ {name}: x }}\n")
        self.refused("env_unlisted: must be `NAME: value` lines", settings=SETTINGS + "env_unlisted: [HOOK_TIMER]\n")

    def test_buckets(self):
        pod = POD.replace("files: []", "files: [{ name: uploads, holds: Photos, env: HOOK_BUCKET }]").replace("secrets: [", "  HOOK_BUCKET: The bucket\nsecrets: [")
        self.assertEqual(self.values(pod=pod)["buckets"], [{"name": "uploads", "env": "HOOK_BUCKET"}])

    def test_check_finds_old_files(self):
        folder = self.app()
        self.assertEqual(self.render("--check")[0], 1)
        self.render()
        self.assertEqual(self.render("--check")[0], 0)
        (folder / "settings.yaml").write_text(SETTINGS + "scale: { max: 9 }\n")
        code, said = self.render("--check")
        self.assertEqual(code, 1)
        self.assertIn("out of date", said)
        self.assertEqual(self.run_script("render", "--root", self.root, "--all")[0], 0)
        self.assertEqual(self.run_script("render", "--root", self.root, "--all", "--check")[0], 0)

    def test_all_goes_on_after_a_missing_file(self):
        self.app()
        (self.app(name="ting", pod=POD.replace("name: hook", "name: ting")) / "settings.yaml").unlink()
        code, said = self.run_script("render", "--root", self.root, "--all")
        self.assertEqual(code, 1)
        self.assertIn("this file is missing", said)
        self.assertTrue((self.root / "apps/hook/production/values.yaml").exists())


class Needs(Base):
    """An app must not be able to give itself rights on AWS."""

    def test_missing_needs(self):
        self.app(needs=False)
        code, said = self.render()
        self.assertEqual(code, 1)
        self.assertIn("A person writes it once", said)

    def test_asking_for_more_stops(self):
        extra = {
            "aws: lambda:InvokeFunction": lambda p: p.replace("  other: []\n", "  other: []\n  aws: ['lambda:InvokeFunction']\n"),
            "tcp: 7881": lambda p: p.replace("  other: []\n", "  other: []\n  tcp: [7881]\n"),
            "certificate: quic.example.com": lambda p: p.replace("  other: []\n", "  other: []\n  udp: [8781]\n  certificate: quic.example.com\n"),
            "calls_server": lambda p: p.replace("  other: []\n", "  other: []\n  udp: [8781]\n") + "calls_server: true\n",
            "udp: 8781": lambda p: p.replace("  other: []\n", "  other: []\n  udp: [8781]\n"),
            "postgres_users: hook_worker": lambda p: p.replace("  other: []\n", "  other: []\n  postgres_users: [worker]\n"),
            "postgres_users: ting_owner": lambda p: p.replace("  other: []\n", "  other: []\n  postgres_users: [ting_owner]\n"),
            "valkey": lambda p: p.replace("valkey: false", "valkey: true"),
            "other: clickhouse": lambda p: p.replace("other: []", "other: [clickhouse]"),
            "files: uploads": lambda p: p.replace("files: []", "files: [{ name: uploads, holds: Photos }]"),
            "secrets: OTHER_KEY": lambda p: p.replace("[DATABASE_URL]", "[DATABASE_URL, OTHER_KEY]"),
            "secrets: WORKER_URL": lambda p: p + WORKER + ", secrets: { DATABASE_URL: WORKER_URL } }\n",
            "migrate_secrets: OWNER_URL": lambda p: p + "migrate_secrets: [OWNER_URL]\n",
            "images: special": lambda p: p + WORKER + ", dockerfile: a/Dockerfile }\n",
            "host: `backend.accounts.teamofsilicons.com`": lambda p: p.replace("backend.hook", "backend.accounts"),
            "group: `core`": lambda p: p.replace("group: app", "group: core"),
        }
        folder = self.app()
        for text, change in extra.items():
            with self.subTest(text):
                changed = change(POD)
                self.assertNotEqual(changed, POD)
                (folder / "pod.yaml").write_text(changed)
                code, said = self.render()
                self.assertEqual(code, 1)
                self.assertIn("asks for something that isn't allowed yet: " + text, said)
                self.assertFalse((folder / "values.yaml").exists())
        (folder / "pod.yaml").write_text(POD)
        self.assertEqual(self.render()[0], 0)

    def test_a_secret_of_migrate_must_not_reach_the_server(self):
        folder = self.app(pod=POD + "migrate_secrets: [OWNER_URL]\n")
        (folder / "pod.yaml").write_text(POD.replace("[DATABASE_URL]", "[DATABASE_URL, OWNER_URL]"))
        code, said = self.render()
        self.assertEqual(code, 1)
        self.assertIn("isn't allowed yet: secrets: OWNER_URL", said)

    def test_browser_access_is_a_right_too(self):
        def pod(browser):
            return POD.replace("files: []", f"files: [{{ name: uploads, holds: Photos, env: BUCKET, browser: {browser} }}]")
        folder = self.app(pod=pod("false"))
        (folder / "pod.yaml").write_text(pod("true"))
        self.assertIn("files: uploads with browser: true", self.render()[1])

    def test_asking_for_less_is_fine(self):
        folder = self.app(pod=POD.replace("  other: []\n", "  other: [clickhouse]\n  aws: ['lambda:InvokeFunction']\n  udp: [8781]\n").replace("valkey: false", "valkey: true"))
        (folder / "pod.yaml").write_text(POD)
        self.assertEqual(self.render()[0], 0)

    def test_a_broken_needs_file_allows_nothing(self):
        self.app()
        file = self.root / "apps/hook/needs.yaml"
        for text in (file.read_text().replace("aws: []", "aws: ['*']"), file.read_text().replace("aws: []\n", ""), file.read_text() + "admin: true\n", ""):
            file_text = file.read_text()
            file.write_text(text)
            self.assertEqual(self.render()[0], 1)
            file.write_text(file_text)

    def test_two_versions(self):
        """Staging already runs a version without the bucket, production still needs it."""
        old = POD.replace("files: []", "files: [{ name: uploads, holds: Photos }]")
        production, staging = self.app(pod=old, env="production"), self.app(env="staging", needs=False)
        code, said = self.needs("hook", staging / "pod.yaml")
        self.assertEqual(code, 1)
        self.assertIn("production runs a version that still needs files: uploads", said)
        self.assertEqual(self.needs("hook", staging / "pod.yaml", production / "pod.yaml")[0], 0)
        self.assertEqual(self.render(env="production")[0], 0)
        self.assertEqual(self.render(env="staging")[0], 0)

    def test_database_users(self):
        def pod(name, users):
            return POD.replace("name: hook", f"name: {name}").replace("backend.hook", f"backend.{name}").replace("  other: []\n", f"  other: []\n  postgres_users: {users}\n")
        self.app(pod=pod("hook", "[worker, silicon_hook_api]"))
        self.assertEqual(yaml.safe_load((self.root / "apps/hook/needs.yaml").read_text())["postgres_users"], ["hook_worker", "silicon_hook_api"])
        for users, name in (("[silicon_hook_api]", "ting"), ("[hook_worker]", "ting"), ("[worker]", "hook")):
            folder = self.app(name=name, pod=pod(name, users), needs=False)
            code, said = self.needs(name, folder / "pod.yaml")
            if name == "ting":
                self.assertEqual(code, 1)
                self.assertIn("already belongs to the app `hook`", said)
        # The owner of another app's database counts too: `space-station` owns space_station.
        self.app(name="space-station", pod=pod("space-station", "[]"))
        folder = self.app(name="ting", pod=pod("ting", "[space_station]"), needs=False)
        self.assertIn("already belongs to the app `space-station`", self.needs("ting", folder / "pod.yaml")[1])


class Databases(unittest.TestCase):
    """move/databases.txt, from which the new server gets its databases, against the needs.yaml files."""
    here = Path(__file__).resolve().parents[2]

    def test_owner(self):
        self.assertEqual(pod_values.owner_of("space-station"), "space_station")
        self.assertEqual(pod_values.owner_of("commit", ["api", "worker"]), "commit")
        self.assertEqual(pod_values.owner_of("hook", ["migrator", "api"]), "hook_migrator")
        self.assertEqual(pod_values.owner_of("hook", ["hook_api", "hook_migrator"]), "hook_migrator")

    def test_the_list(self):
        listed = {}
        for line in (self.here / "move/databases.txt").read_text().splitlines():
            if line.strip() and not line.startswith("#"):
                database, app, _, *users = line.split()
                listed.setdefault(app, {})[database] = [(user.split("=")[0], user.split("=")[1].split(",")) for user in users]
        needs = {file.parent.name: yaml.safe_load(file.read_text()) for file in self.here.glob("apps/*/needs.yaml")}
        self.assertEqual(set(listed), {app for app, need in needs.items() if need["postgres"]} - {"briefcase", "sample"})     # Briefcase has a list of its own, and sample is only for tests
        for app, databases in listed.items():
            need, main = needs[app], databases[pod_values.database_of(app)]
            asked = [pod_values.full_user(app, user) for user in need["postgres_users"]]
            owner = pod_values.owner_of(app, need["postgres_users"])
            self.assertEqual(main[0][0], owner, app)
            made = [user for users in databases.values() for user, _ in users]
            self.assertEqual(sorted(made), sorted({owner, *asked}), app)
            stored = sorted(name for users in databases.values() for _, names in users for name in names)
            known = {*need["secrets"], *need["migrate_secrets"]}
            self.assertEqual(stored, sorted(name for name in known if name.endswith("DATABASE_URL")), app)
            if need["migrate_secrets"]:
                self.assertTrue(set(main[0][1]) <= set(need["migrate_secrets"]), f"{app}: the owner's address is only for migrate")

    def test_names_of_the_functions(self):
        """Terraform makes the functions, and the apps call them by these names."""
        made = (self.here / "terraform/production/5-functions/main.tf").read_text()
        for app, setting in {"briefcase": "BRIEFCASE_RENDER_FUNCTION", "browser": "SB_RECORDINGS_COMPRESSOR"}.items():
            name = yaml.safe_load((self.here / f"apps/{app}/production/settings.yaml").read_text())["env"][setting]
            self.assertIn(f'= "{name}"', made)


if __name__ == "__main__":
    unittest.main()
