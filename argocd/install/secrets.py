#!/usr/bin/env python3
"""Makes the three Secrets that Argo CD needs. Reads the cluster App's key (JSON) from standard input, see setup.sh.
The third one tells the chart what must not be in Git: the image store, names of buckets, and our networks."""
import json
import os
import sys

app = json.load(sys.stdin)
# REPOSITORY and GITHUB_API are only for the test in tests/argocd, which has a stand-in for GitHub.
repository = os.environ.get("REPOSITORY", "https://github.com/teamofsilicons/silicon-infrastructure.git")


def setting(name, kind, needed=False):
    """A JSON value from the environment, checked, so that a typing mistake is found here and not in every app."""
    value = json.loads(os.environ.get(name) or json.dumps(kind()))
    if not isinstance(value, kind) or (needed and not value):
        sys.exit(f"{name} must be a JSON {'list' if kind is list else 'object'}")
    return json.dumps(value)


def secret(name, kind, data, labels=None, annotations=None):
    return {"apiVersion": "v1", "kind": "Secret", "metadata": {
        "name": name, "namespace": "argocd", "labels": {**({"argocd.argoproj.io/secret-type": kind} if kind else {}), **(labels or {})},
        "annotations": annotations or {}}, "stringData": data}


json.dump({"apiVersion": "v1", "kind": "List", "items": [
    secret("silicon-infrastructure", "repository", {
        "type": "git", "url": repository, "githubAppID": str(app["app_id"]), "githubAppInstallationID": str(app["installation_id"]),
        "githubAppPrivateKey": app["private_key"], **({"githubAppEnterpriseBaseUrl": os.environ["GITHUB_API"]} if "GITHUB_API" in os.environ else {})}),
    secret("argocd-notifications-secret", None, {
        "github-appID": str(app["app_id"]), "github-installationID": str(app["installation_id"]), "github-privateKey": app["private_key"]}),
    secret("in-cluster", "cluster", {"name": "in-cluster", "server": "https://kubernetes.default.svc", "config": '{"tlsClientConfig":{"insecure":false}}'},
           {"silicon/environment": "production"},
           {"silicon/registry": os.environ["REGISTRY"], "silicon/bucket-prefix": os.environ["BUCKET_PREFIX"],
            "silicon/load-balancer-cidrs": setting("LOAD_BALANCER_CIDRS", list, needed=True), "silicon/data-cidrs": setting("DATA_CIDRS", list),
            "silicon/s3-cidrs": setting("S3_CIDRS", list), "silicon/bucket-names": setting("BUCKET_NAMES", dict)}),
]}, sys.stdout)
