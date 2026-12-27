#!/usr/bin/env python3
"""Works out from deploy/pod.yaml which images a project has, and hands them to the build and to the registry.

  images.py plan --pod deploy/pod.yaml --bake build.json     writes the build plan, and `app`, `server_image` and
                                                             `worker_images` (CONVERTER_IMAGE=... for the tests) to $GITHUB_OUTPUT
  images.py push --pod deploy/pod.yaml --commit C            pushes what was built, writes `images` to $GITHUB_OUTPUT

The server's image is always there. A worker with its own `dockerfile` has one more. The build folder is always the root
of the repo. push needs REGISTRY (the address of our image store), docker and the AWS command line.
"""
import argparse
import json
import os
import re
import subprocess
import sys
from pathlib import Path

try:
    import yaml
except ImportError:
    sys.exit("PyYAML is missing. Install it with: python3 -m pip install pyyaml")

NAME = re.compile(r"^[a-z]([a-z0-9-]*[a-z0-9])?$")
COMMIT = re.compile(r"^[0-9a-f]{40}$")
DIGEST = re.compile(r"^sha256:[0-9a-f]{64}$")


class Stop(Exception):
    """The project's file is wrong, or a step failed."""


def read(pod_file, root=Path(".")):
    """The app's name, and its images as name: Dockerfile. pod_values.py checks everything else in the file."""
    pod = yaml.safe_load(Path(pod_file).read_text(encoding="utf-8"))
    if not isinstance(pod, dict):
        raise Stop(f"{pod_file} is empty")
    app = str(pod.get("name"))
    if not NAME.match(app) or len(app) > 30:
        raise Stop("`name` must be lower case letters, digits and `-`, at most 30 characters")
    images = {"server": "Dockerfile"}
    for worker in pod.get("workers") or []:
        if not worker.get("dockerfile"):
            continue
        name, file = str(worker.get("name")), str(worker["dockerfile"])
        if not NAME.match(name) or name == "server" or name in images:
            raise Stop(f"the worker's name `{name}` can't be used")
        images[name] = file
    top = Path(root).resolve()
    for file in images.values():
        path = (top / file).resolve()
        if not path.is_relative_to(top) or not path.is_file():
            raise Stop(f"{file} is not in this repo")
    return app, images


def local(app, name):
    return f"silicon-local/{app}:{name}"


def repository(app, name):
    return f"silicon/{app}" if name == "server" else f"silicon/{app}-{name}"


def plan(app, images, commit="unknown"):
    """The build plan for `docker buildx bake`: all images of the project side by side, for ARM."""
    return {
        "group": {"default": {"targets": [f"image-{name}" for name in images]}},
        "target": {f"image-{name}": {
            "context": ".", "dockerfile": file, "platforms": ["linux/arm64"], "tags": [local(app, name)], "output": ["type=docker"],
            "args": {"GIT_COMMIT_SHA": commit},  # so that a running server can say which version it is. A Dockerfile without this ARG ignores it
            # GitHub's own cache, no extra service. Only the finished image, because Rust's build files would fill it at once.
            "cache-from": [f"type=gha,scope={name}"], "cache-to": [f"type=gha,scope={name},mode=min,ignore-error=true"],
        } for name, file in images.items()},
    }


def run(command, **more):
    return subprocess.run(command, text=True, check=False, **more)


def stored(app, name, commit):
    """The digest our image store has for this commit, or None."""
    done = run(["aws", "ecr", "describe-images", "--repository-name", repository(app, name), "--image-ids", f"imageTag={commit}", "--output", "json"],
               capture_output=True, timeout=60)
    if done.returncode != 0:
        if "ImageNotFoundException" in done.stderr:
            return None
        if "RepositoryNotFoundException" in done.stderr:
            raise Stop(f"the image store has no place for {repository(app, name)}. Is it in needs.yaml, and did Terraform run?")
        raise Stop(f"the image store can't be asked about {repository(app, name)}")
    digest = json.loads(done.stdout)["imageDetails"][0]["imageDigest"]
    if not DIGEST.match(digest):
        raise Stop("the image store gave a strange answer")
    return digest


def push(app, images, commit, registry):
    """Pushes each image once. A tag can't change, so an image that is already there from an earlier try stays as it is."""
    if not COMMIT.match(commit):
        raise Stop("--commit must be the full commit")
    password = run(["aws", "ecr", "get-login-password"], capture_output=True, timeout=60)
    if password.returncode != 0 or run(["docker", "login", "--username", "AWS", "--password-stdin", registry], input=password.stdout,
                                       capture_output=True, timeout=60).returncode != 0:
        raise Stop("can't sign in to the image store")
    digests = {}
    try:
        for name in images:
            digests[name] = stored(app, name, commit)
            if not digests[name]:
                target = f"{registry}/{repository(app, name)}:{commit}"
                if run(["docker", "tag", local(app, name), target]).returncode or run(["docker", "push", "--quiet", target],
                                                                                    stdout=subprocess.DEVNULL, timeout=900).returncode:
                    raise Stop(f"{repository(app, name)} could not be pushed")
                digests[name] = stored(app, name, commit)
            if not digests[name]:
                raise Stop(f"{repository(app, name)} was pushed but isn't there")
            print(f"{repository(app, name)}: {digests[name]}")
    finally:
        run(["docker", "logout", registry], capture_output=True)
    return digests


def promote(app, images, source, commit):
    """Give the already-tested source images the production commit's immutable tag."""
    if not COMMIT.match(source) or not COMMIT.match(commit):
        raise Stop("--source and --commit must be full commits")
    digests = {}
    for name in images:
        digest = stored(app, name, source)
        if not digest:
            raise Stop(f"{repository(app, name)} has no tested image for {source}")
        existing = stored(app, name, commit)
        if existing and existing != digest:
            raise Stop(f"{repository(app, name)} already has a different image for {commit}")
        if not existing:
            manifest = run(["aws", "ecr", "batch-get-image", "--repository-name", repository(app, name),
                            "--image-ids", f"imageTag={source}", "--query", "images[0].imageManifest", "--output", "text"],
                           capture_output=True, timeout=60)
            if manifest.returncode != 0 or not manifest.stdout.strip():
                raise Stop(f"{repository(app, name)} has no manifest for {source}")
            copied = run(["aws", "ecr", "put-image", "--repository-name", repository(app, name),
                          "--image-tag", commit, "--image-manifest", manifest.stdout.strip()],
                         capture_output=True, timeout=60)
            if copied.returncode != 0:
                raise Stop(f"{repository(app, name)} could not be promoted")
            existing = stored(app, name, commit)
        if existing != digest:
            raise Stop(f"{repository(app, name)} was promoted with a different digest")
        digests[name] = digest
    return digests


def main(arguments=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("plan", "push", "promote"):
        sub = commands.add_parser(name)
        sub.add_argument("--pod", default="deploy/pod.yaml")
        if name == "plan":
            sub.add_argument("--bake", required=True)
            sub.add_argument("--commit", default=os.environ.get("GITHUB_SHA") or "unknown")
        elif name == "push":
            sub.add_argument("--commit", required=True)
        else:
            sub.add_argument("--source", required=True)
            sub.add_argument("--commit", required=True)
    options = parser.parse_args(arguments)
    try:
        app, images = read(options.pod)
        if options.command == "plan":
            Path(options.bake).write_text(json.dumps(plan(app, images, options.commit), indent=2), encoding="utf-8")
            workers = " ".join(f"{n.upper().replace('-', '_')}_IMAGE={local(app, n)}" for n in images if n != "server")
            result = {"app": app, "server_image": local(app, "server"), "worker_images": workers}
            print(f"{app}: " + ", ".join(f"{repository(app, n)} from {f}" for n, f in images.items()))
        elif options.command == "push":
            result = {"images": json.dumps(push(app, images, options.commit, os.environ["REGISTRY"]), sort_keys=True)}
        else:
            result = {"images": json.dumps(promote(app, images, options.source, options.commit), sort_keys=True)}
    except (Stop, yaml.YAMLError, OSError, subprocess.TimeoutExpired) as problem:
        print(f"Stopped: {problem}", file=sys.stderr)
        return 1
    if os.environ.get("GITHUB_OUTPUT"):
        with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as file:
            file.writelines(f"{key}={value}\n" for key, value in result.items())
    return 0


if __name__ == "__main__":
    sys.exit(main())
