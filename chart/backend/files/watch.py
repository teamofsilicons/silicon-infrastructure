"""Watches a new release for some minutes, and ends with an error at the first clear sign of trouble. The deploy workflow then
puts the last good release back. The chart runs this as a job after every release (templates/watch.yaml).

Signs, looked for every 15 seconds:
  crash     the new copies restarted 2 times or more, all together (server and workers)
  ready     /readyz failed 6 times in a row
  errors    in the last 5 minutes at least 10 answers were errors (5xx), more than 5 % of all, and more than 3 times the
            share in the hour before the release
  door      asked once through the load balancer, the way people come: /readyz must answer 200, and an address that needs a
            sign-in (`signed_in_path`, if the project names one) must answer 401. Wrong 6 times in a row is a sign. An answer
            of 2xx without a sign-in is one at once. No connection is no sign, because a release can't cause that
Only Python's standard library. It may list the pods and Ingresses of its own namespace and read numbers from CloudWatch, nothing else.
"""
import datetime
import hashlib
import hmac
import http.client
import json
import os
import re
import socket
import ssl
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

EVERY = float(os.environ.get("EVERY", "15"))
RESTARTS, NOT_READY, WINDOW, BEFORE = 2, 6, 300, 3600
LEAST_ERRORS, SHARE, TIMES = 10, 0.05, 3
# The exit code says the reason. Argo CD shows it, and argocd/install/notifications.yaml turns it into words.
CODES = {"crash": 11, "ready": 12, "errors": 13, "door": 14}


def say(text):
    print(json.dumps({"message": text}), flush=True)


def get(address, headers=None, data=None, context=None, timeout=5):
    with urllib.request.urlopen(urllib.request.Request(address, data=data, headers=headers or {}), timeout=timeout, context=context) as answer:
        return answer.read()


class Kubernetes:
    def __init__(self):
        folder = "/var/run/secrets/kubernetes.io/serviceaccount"
        self.token, self.context = f"{folder}/token", ssl.create_default_context(cafile=f"{folder}/ca.crt")
        with open(f"{folder}/namespace", encoding="utf-8") as file:
            self.namespace = file.read()
        self.host = f"https://{os.environ['KUBERNETES_SERVICE_HOST']}:{os.environ['KUBERNETES_SERVICE_PORT']}"

    def list(self, group, kind, **query):
        with open(self.token, encoding="utf-8") as file:         # read again each time, because it is renewed
            answer = get(f"{self.host}/{group}/namespaces/{self.namespace}/{kind}?{urllib.parse.urlencode(query)}", {"Authorization": f"Bearer {file.read()}"}, context=self.context)
        return json.loads(answer)["items"]


# ---------------------------------------------------------------- the questions

class Pods:
    """The new release's pods. A pod that is gone (server replaced, fewer copies) keeps the number of restarts it had.

    After going back, the pods can be weeks old. Of those, only restarts since the watch began count."""

    def __init__(self, cluster, release):
        self.ask = lambda: cluster.list("api/v1", "pods", labelSelector=f"silicon/release={release},app.kubernetes.io/component notin (watch,migrate)")
        self.prepare()

    def prepare(self):
        self.seen, self.old, self.first = {}, {}, None

    def restarts(self):
        return self.count(self.ask())

    def count(self, items, now=None):
        for pod in items:
            if any(owner["kind"] == "Job" for owner in pod["metadata"].get("ownerReferences", [])):
                continue                                          # timed work, not a copy that serves
            name, number = pod["metadata"]["uid"], sum(c["restartCount"] for c in pod["status"].get("containerStatuses", []))
            start = datetime.datetime.fromisoformat(pod["metadata"]["creationTimestamp"].replace("Z", "+00:00")).timestamp()
            if (now or time.time()) - start > BEFORE and name not in self.seen:
                self.old[name] = number
            elif name not in self.old:
                self.first = min(start, self.first or start)      # when the release began
            self.seen[name] = max(number, self.seen.get(name, 0))
        return sum(self.seen.values()) - sum(self.old.values())


class Door:
    """Calls the app through the load balancer. Its address is in the Ingress, so this works before the DNS record points to it."""

    def __init__(self, cluster, host, signed_in, port=443, context=None):
        self.ask, self.host, self.signed_in = lambda: cluster.list("apis/networking.k8s.io/v1", "ingresses"), host, signed_in
        self.port, self.context = port, context or ssl.create_default_context()

    def answer(self, address, path):
        """The certificate must fit the app's own name, not the load balancer's."""
        line = http.client.HTTPSConnection(self.host, timeout=5, context=self.context)
        with socket.create_connection((address, self.port), 5) as plain, self.context.wrap_socket(plain, server_hostname=self.host) as line.sock:
            line.request("GET", path)
            return line.getresponse().status

    def problem(self):
        """What is wrong as (text, sure), or None. An error means that nobody can tell."""
        found = [a.get("hostname") or a["ip"] for one in self.ask() for a in one["status"].get("loadBalancer", {}).get("ingress", [])]
        if not found:
            raise LookupError("there is no load balancer yet")
        code = self.answer(found[0], "/readyz")
        if code != 200:
            return f"/readyz answered {code} through the load balancer, not 200", False
        code = self.answer(found[0], self.signed_in) if self.signed_in else 401
        return None if code == 401 else (f"{self.signed_in} answered {code} without a sign-in, not 401", 200 <= code < 300)


def is_ready(address):
    try:
        get(address)
        return True
    except (urllib.error.URLError, OSError):
        return False


def too_many_errors(now, before):
    """now and before are (all answers, answers that were errors)."""
    total, errors = now
    if errors < LEAST_ERRORS or errors <= SHARE * total:
        return False
    usual = before[1] / before[0] if before[0] else 0
    return errors / max(total, errors) > TIMES * usual


# ---------------------------------------------------------------- where the numbers come from

class FromAddress:
    """For the trial cluster: ADDRESS?from=SECONDS&to=SECONDS answers {"requests": 100, "errors": 2}."""

    def __init__(self, address):
        self.address = address

    def numbers(self, start, end):
        answer = json.loads(get(f"{self.address}?{urllib.parse.urlencode({'from': int(start), 'to': int(end)})}"))
        return answer["requests"], answer["errors"]


def signed(service, region, target, body, keys, moment):
    """The headers of one request to AWS (Signature Version 4)."""
    host, day, stamp = f"{service}.{region}.amazonaws.com", moment.strftime("%Y%m%d"), moment.strftime("%Y%m%dT%H%M%SZ")
    headers = {"content-type": "application/x-amz-json-1.0", "host": host, "x-amz-date": stamp, "x-amz-target": target}
    if keys.get("Token"):
        headers["x-amz-security-token"] = keys["Token"]
    names, scope = ";".join(sorted(headers)), f"{day}/{region}/{service}/aws4_request"
    text = "\n".join(["POST", "/", "", *(f"{k}:{headers[k]}" for k in sorted(headers)), "", names, hashlib.sha256(body).hexdigest()])
    key = ("AWS4" + keys["SecretAccessKey"]).encode()
    for part in (day, region, service, "aws4_request"):
        key = hmac.new(key, part.encode(), hashlib.sha256).digest()
    signature = hmac.new(key, "\n".join(["AWS4-HMAC-SHA256", stamp, scope, hashlib.sha256(text.encode()).hexdigest()]).encode(), hashlib.sha256)
    headers["authorization"] = f"AWS4-HMAC-SHA256 Credential={keys['AccessKeyId']}/{scope}, SignedHeaders={names}, Signature={signature.hexdigest()}"
    return f"https://{host}/", headers


class FromCloudWatch:
    """The load balancer's own numbers for this app's target group. The name of a target group begins with the app's name."""

    def __init__(self, app):
        short = re.sub(r"[^A-Za-z0-9]", "", app)[:8]
        self.name = re.compile(rf"^targetgroup/[a-z0-9]+-{short}-{short}-[0-9a-f]+/")
        self.region, self.groups = os.environ["AWS_REGION"], []

    def ask(self, action, question):
        """The pod gets its short-lived AWS rights from EKS Pod Identity. They are fetched again each time, once a minute."""
        with open(os.environ["AWS_CONTAINER_AUTHORIZATION_TOKEN_FILE"], encoding="utf-8") as file:
            keys = json.loads(get(os.environ["AWS_CONTAINER_CREDENTIALS_FULL_URI"], {"Authorization": file.read()}))
        body = json.dumps(question).encode()
        address, headers = signed("monitoring", self.region, f"GraniteServiceVersion20100801.{action}", body, keys,
                                  datetime.datetime.now(datetime.timezone.utc))
        return json.loads(get(address, headers, body, timeout=10))

    def find(self):
        more = {}
        while True:
            answer = self.ask("ListMetrics", {"Namespace": "AWS/ApplicationELB", "MetricName": "RequestCount", **more})
            for metric in answer.get("Metrics", []):
                names = {d["Name"]: d["Value"] for d in metric["Dimensions"]}
                if set(names) == {"LoadBalancer", "TargetGroup"} and self.name.match(names["TargetGroup"]):
                    self.groups.append(metric["Dimensions"])
            if not answer.get("NextToken"):
                break
            more = {"NextToken": answer["NextToken"]}
        if not self.groups:
            raise LookupError("CloudWatch has no numbers for this app yet")

    def numbers(self, start, end):
        if not self.groups:
            self.find()
        questions = [{"Id": f"{kind}{n}", "MetricStat": {"Metric": {"Namespace": "AWS/ApplicationELB", "MetricName": name, "Dimensions": group},
                                                         "Period": 60, "Stat": "Sum"}}
                     for n, group in enumerate(self.groups) for kind, name in (("r", "RequestCount"), ("e", "HTTPCode_Target_5XX_Count"))]
        answer = self.ask("GetMetricData", {"StartTime": int(start), "EndTime": int(end), "MetricDataQueries": questions})
        sums = {"r": 0, "e": 0}
        for result in answer["MetricDataResults"]:
            sums[result["Id"][0]] += sum(result["Values"])
        return sums["r"], sums["e"]


# ---------------------------------------------------------------- the watch

def watch(seconds, pods, ready, numbers, door=lambda: None, clock=time.time, sleep=time.sleep, every=EVERY):
    """Returns the reason to go back, or None when all was well."""
    start, bad, wrong, before, asked, silent = clock(), 0, 0, None, 0, set()

    def quietly(name, question):
        """A question that gets no answer is no sign of trouble. It is said once, and the other signs still count."""
        try:
            result = question()
            silent.discard(name)
            return result
        except Exception as problem:  # pylint: disable=broad-except
            if name not in silent:
                say(f"{name} can't be read ({type(problem).__name__}: {str(problem)[:200]}). The other signs still count")
                silent.add(name)
            return None

    while True:
        restarts = quietly("the restarts", pods.restarts)
        if restarts is not None and restarts >= RESTARTS:
            say(f"the new copies restarted {restarts} times")
            return "crash"
        bad = 0 if ready() else bad + 1
        if bad >= NOT_READY:
            say(f"/readyz failed {bad} times in a row")
            return "ready"
        if wrong is not None:                                     # until it was right once
            answer = quietly("the load balancer", lambda: door() or "right")
            if answer == "right":
                wrong = None
            elif answer:
                wrong += 1
                if answer[1] or wrong >= NOT_READY:
                    say(f"{answer[0]}. Asked {wrong} times")
                    return "door"
            else:
                wrong = 0
        now = clock()
        if now - asked >= min(60, every * 4):                     # CloudWatch has one number a minute
            asked, begin = now, pods.first or start
            if before is None:
                before = quietly("the errors", lambda: numbers(begin - BEFORE, begin))
            recent = before is not None and quietly("the errors", lambda: numbers(max(begin, now - WINDOW), now))
            if recent and too_many_errors(recent, before):
                say(f"{recent[1]:.0f} of {recent[0]:.0f} answers were errors. In the hour before: {before[1]:.0f} of {before[0]:.0f}")
                return "errors"
        if now - start >= seconds:
            say(f"watched for {now - start:.0f} seconds, all is well")
            return None
        sleep(every)


def main():
    app, source = os.environ["APP"], os.environ["ERRORS_FROM"]
    if source == "cloudwatch":
        try:
            numbers = FromCloudWatch(app).numbers
        except KeyError as missing:
            name = str(missing)

            def numbers(*_):
                raise LookupError(f"{name} is not set, so this pod has no AWS rights")
    else:
        numbers = FromAddress(source).numbers
    cluster = Kubernetes()
    door = Door(cluster, os.environ["HOST"], os.environ.get("SIGNED_IN_PATH")).problem
    reason = watch(float(os.environ["WATCH_SECONDS"]), Pods(cluster, os.environ["RELEASE"]), lambda: is_ready(f"http://{app}:8080/readyz"), numbers, door)
    sys.exit(CODES[reason] if reason else 0)


if __name__ == "__main__":
    main()
