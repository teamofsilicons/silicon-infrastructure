#!/usr/bin/env python3
"""Does the server keep a quiet connection? The load balancer keeps one for 900 seconds. A server that closes it sooner answers a call now and
then with a 502, when both happen in the same moment. So a server keeps it longer than that, or closes it right after each answer.

  quiet.py watch IMAGE FILE    beside the project's tests: looks for a running server of this image, makes one call, then sends nothing for 80 seconds
  quiet.py result FILE         afterwards: fails if the server closed the connection by itself

Nobody waits 15 minutes for it: servers that close too early do it after 2 to 30 seconds by default, or after 60 or 75.
If no server runs long enough in the tests, there is no answer, and that is no failure."""
import json, os, re, select, socket, subprocess, sys, time
PORT, QUIET = int(os.environ.get("QUIET_PORT", 8080)), float(os.environ.get("QUIET_SECONDS", 80))


def docker(*words):
    return subprocess.run(["docker", *words], capture_output=True, text=True, timeout=20).stdout


def servers(image):
    """Address and start time of every running container of this image."""
    ids = docker("ps", "-q", "--no-trunc", "--filter", f"ancestor={image}").split()
    for c in json.loads(docker("inspect", *ids) or "[]") if ids else []:
        for network in c["NetworkSettings"]["Networks"].values():
            if network["IPAddress"]:
                yield c["Id"] + c["State"]["StartedAt"], network["IPAddress"]


def call(connection):
    """One GET /healthz. The head of the answer in small letters, or nothing."""
    connection.settimeout(5)
    connection.sendall(b"GET /healthz HTTP/1.1\r\nHost: localhost\r\n\r\n")
    answer = b""
    while b"\r\n\r\n" not in answer:
        part = connection.recv(65536)
        if not part:
            return ""
        answer += part
    head, _, body = answer.partition(b"\r\n\r\n")
    length = re.search(rb"content-length: *(\d+)", head.lower())
    while length and len(body) < int(length[1]):
        part = connection.recv(65536)
        if not part:
            return ""
        body += part
    return head.decode(errors="replace").lower() + "\r\n"


def answers(address):
    try:
        with socket.create_connection((address, PORT), 3) as connection:
            return " 200" in call(connection).split("\r\n")[0]
    except OSError:
        return False


def look(address):
    """"kept", "closes after each answer", the seconds after which the server closed it, or None: this container says nothing about it."""
    try:
        with socket.create_connection((address, PORT), 3) as connection:
            head = call(connection)
            if " 200" not in head.split("\r\n")[0]:
                return None
            if re.search(r"\r\nconnection: *close\r\n", head):
                return "closes after each answer"
            start = time.monotonic()
            readable, _, _ = select.select([connection], [], [], QUIET)
            if not readable:
                return "kept"
            seconds = time.monotonic() - start
    except OSError:
        return None
    # The tests may have stopped the server just now. Only one that still answers has closed the connection by itself.
    time.sleep(3)
    return seconds if answers(address) else None


def watch(image, file):
    seen = {}
    while True:
        try:
            for key, address in servers(image):
                if seen.get(key, 0) >= 3 or not answers(address):
                    continue
                seen[key] = seen.get(key, 0) + 1
                found = look(address)
                if found is not None:
                    with open(file, "w", encoding="utf-8") as out:
                        json.dump(found, out)
                    return
        except (OSError, ValueError, KeyError, subprocess.TimeoutExpired):
            pass # the containers of the tests come and go
        time.sleep(1)


def result(file):
    try:
        with open(file, encoding="utf-8") as read:
            found = json.load(read)
    except (OSError, ValueError):
        print(f"::notice::No server ran for {QUIET:.0f} seconds in the tests, so nobody knows whether it keeps quiet connections.")
        return 0
    if isinstance(found, str):
        print(f"Quiet connections: {found}. Good.")
        return 0
    print(f"::error::The server closes a quiet connection after {found:.0f} seconds, but the load balancer keeps it for 900. A call in that moment gets a 502. "
          "Keep it longer than 900 seconds, or close it right after each answer (Connection: close).")
    return 1


if __name__ == "__main__":
    if len(sys.argv) == 4 and sys.argv[1] == "watch":
        watch(*sys.argv[2:])
    elif len(sys.argv) == 3 and sys.argv[1] == "result":
        sys.exit(result(sys.argv[2]))
    else:
        sys.exit(__doc__)
