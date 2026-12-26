#!/usr/bin/env python3
"""Makes kubeconform schemas from the CustomResourceDefinitions of exactly our versions: argo_schemas.py FOLDER
The versions come from argocd/install/kustomization.yaml and argocd/production/platform.yaml, so there is one place for them.
AWS publishes none for its own two kinds. Those are written by hand in schemas/."""
import json
import re
import shutil
import sys
import time
import urllib.request
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
VERSION = re.search(r"argo-cd/(v[0-9.]+)/", (ROOT / "argocd/install/kustomization.yaml").read_text()).group(1)

HELPERS = dict(re.findall(r"- helper: ([a-z-]+)\n\s+repo: \S+\n\s+version: v?([0-9.]+)", (ROOT / "argocd/production/platform.yaml").read_text()))
RAW = "https://raw.githubusercontent.com"
ADDRESSES = [f"{RAW}/argoproj/argo-cd/{VERSION}/manifests/crds/{name}-crd.yaml" for name in ("application", "applicationset", "appproject")] + [
    f"{RAW}/external-secrets/external-secrets/v{HELPERS['external-secrets']}/config/crds/bases/external-secrets.io_clustersecretstores.yaml",
    f"{RAW}/cert-manager/cert-manager/v{HELPERS['cert-manager']}/deploy/crds/cert-manager.io_clusterissuers.yaml",
    f"{RAW}/kubernetes-sigs/karpenter/main/pkg/apis/crds/karpenter.sh_nodepools.yaml"]   # Auto Mode doesn't say which version it runs


def strict(schema, top=True):
    """Unknown keys are mistakes, except where the definition allows them."""
    if isinstance(schema, dict):
        if schema.get("type") == "object" and "properties" in schema and "additionalProperties" not in schema \
                and not schema.get("x-kubernetes-preserve-unknown-fields"):
            schema["additionalProperties"] = False
        for value in schema.values():
            strict(value, False)
        if top:
            schema["properties"].setdefault("apiVersion", {"type": "string"})
            schema["properties"].setdefault("kind", {"type": "string"})
    elif isinstance(schema, list):
        for value in schema:
            strict(value, False)
    return schema


def main():
    folder = Path(sys.argv[1])
    folder.mkdir(parents=True, exist_ok=True)
    for file in (Path(__file__).parent / "schemas").glob("*.json"):
        shutil.copy(file, folder)
    for address in ADDRESSES:
        for attempt in range(4):
            try:
                with urllib.request.urlopen(address, timeout=30) as answer:
                    crd = yaml.load(answer.read(), Loader=getattr(yaml, "CSafeLoader", yaml.SafeLoader))
                break
            except OSError:
                if attempt == 3:
                    raise
                time.sleep(3)
        for version in crd["spec"]["versions"]:
            schema = strict(version["schema"]["openAPIV3Schema"])
            (folder / f"{crd['spec']['names']['singular']}_{version['name']}.json").write_text(json.dumps(schema))
    print(f"schemas of Argo CD {VERSION}, {HELPERS}")


if __name__ == "__main__":
    main()
