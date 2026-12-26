#!/usr/bin/env python3
"""Makes the Secrets that Argo CD needs (setup.sh): secrets.py SETTINGS < KEY_OF_THE_CLUSTER_APP
Without a key it makes only the one with the settings.
SETTINGS is Terraform's output `argocd_settings`, a JSON object. Each of its values becomes the annotation silicon/<name> of the
secret `in-cluster`, and from there Argo CD passes it to the charts. So account numbers and addresses are never in Git."""
import json
import os
import sys

settings, app = json.loads(sys.argv[1]), json.loads(sys.stdin.read() or "null")
# REPOSITORY and GITHUB_API are only for the test in tests/argocd, which has a stand-in for GitHub.
repository = os.environ.get("REPOSITORY", "https://github.com/teamofsilicons/silicon-infrastructure.git")
NEEDED = ("registry", "region", "bucket-prefix", "bucket-names", "load-balancer-cidrs", "data-cidrs", "s3-cidrs", "network-cidr", "package-checker", "certificates",
          "certificate-zone", "certificate-zone-id", "log-group", "platform")
missing = [name for name in NEEDED if not isinstance(settings.get(name), str)]
if missing:
    sys.exit(f"Terraform's output argocd_settings has no text for: {', '.join(missing)}")


def secret(name, kind, data, labels=None, annotations=None):
    return {"apiVersion": "v1", "kind": "Secret", "metadata": {
        "name": name, "namespace": "argocd", "labels": {**({"argocd.argoproj.io/secret-type": kind} if kind else {}), **(labels or {})},
        "annotations": annotations or {}}, "stringData": data}


items = [secret("in-cluster", "cluster", {"name": "in-cluster", "server": "https://kubernetes.default.svc", "config": '{"tlsClientConfig":{"insecure":false}}'},
                {"silicon/environment": "production"}, {f"silicon/{name}": value for name, value in settings.items()})]
if app:
    number, place, key = str(app["app_id"]), str(app["installation_id"]), app["private_key"]
    items += [
        secret("silicon-infrastructure", "repository", {
            "type": "git", "url": repository, "githubAppID": number, "githubAppInstallationID": place, "githubAppPrivateKey": key,
            **({"githubAppEnterpriseBaseUrl": os.environ["GITHUB_API"]} if "GITHUB_API" in os.environ else {})}),
        secret("argocd-notifications-secret", None, {"github-appID": number, "github-installationID": place, "github-privateKey": key})]
json.dump({"apiVersion": "v1", "kind": "List", "items": items}, sys.stdout)
