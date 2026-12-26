#!/usr/bin/env python3
"""Makes kubeconform schemas from the CustomResourceDefinitions of exactly our Argo CD version: argo_schemas.py FOLDER
The version comes from argocd/install/kustomization.yaml, so there is one place for it."""
import json
import re
import sys
import time
import urllib.request
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
VERSION = re.search(r"argo-cd/(v[0-9.]+)/", (ROOT / "argocd/install/kustomization.yaml").read_text()).group(1)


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
    for name in ("application", "applicationset", "appproject"):
        address = f"https://raw.githubusercontent.com/argoproj/argo-cd/{VERSION}/manifests/crds/{name}-crd.yaml"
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
            (folder / f"{name}_{version['name']}.json").write_text(json.dumps(schema))
    print(f"schemas of Argo CD {VERSION}")


if __name__ == "__main__":
    main()
