"""Stands in for a service on the internet that Connect signs people in to: OAuth, and an MCP server with two tools at https://tools.example.com/mcp.
An access token lives 20 seconds at first, so Connect renews it before the first call. A renewal token works once, like at Google."""
import base64, hashlib, json, secrets, threading, time, urllib.parse

ME = "https://tools.example.com"
codes, tokens, notes, stats, lock = {}, {}, [], {"renewed": 0, "refused": 0}, threading.Lock()


def answer(body, status=200, **headers):
    return status, {"Content-Type": "application/json"} | {k.replace("_", "-"): v for k, v in headers.items()}, json.dumps(body).encode()


def give(client, lives):
    access, renew = "access-" + secrets.token_hex(12), "renew-" + secrets.token_hex(12)
    tokens[access], tokens[renew] = ("access", client, time.time() + lives), ("renew", client, time.time() + 3600)
    return answer({"access_token": access, "refresh_token": renew, "token_type": "Bearer", "expires_in": lives, "scope": "tools"})


def tool(name, args):
    if name == "write":
        notes.append(args["text"])
    said = {"account": "ada-at-tools", "notes": len(notes)}
    return {"content": [{"type": "text", "text": json.dumps(said)}], "structuredContent": said, "isError": False}


def service(r):
    u = urllib.parse.urlsplit(r["path"])
    q, form = dict(urllib.parse.parse_qsl(u.query)), dict(urllib.parse.parse_qsl(r["body"])) if "form" in r["headers"].get("content-type", "") else {}
    with lock:
        if u.path == "/_test/stats":
            return answer(stats | {"notes": notes})
        if u.path.startswith("/.well-known/oauth-protected-resource"):
            return answer({"resource": ME + "/mcp", "authorization_servers": [ME], "scopes_supported": ["tools"]})
        if u.path == "/.well-known/oauth-authorization-server":
            return answer({"issuer": ME, "authorization_endpoint": ME + "/oauth/authorize", "token_endpoint": ME + "/oauth/token", "registration_endpoint": ME + "/oauth/register", "response_types_supported": ["code"],
                           "grant_types_supported": ["authorization_code", "refresh_token"], "code_challenge_methods_supported": ["S256"], "token_endpoint_auth_methods_supported": ["none"]})
        if u.path == "/oauth/register":
            return answer(json.loads(r["body"]) | {"client_id": "client-" + secrets.token_hex(6), "token_endpoint_auth_method": "none"}, 201)
        if u.path == "/oauth/authorize":  # the person says yes at once
            code = "code-" + secrets.token_hex(12)
            codes[code] = q
            return 302, {"Location": q["redirect_uri"] + "?" + urllib.parse.urlencode({"code": code, "state": q["state"]})}, b""
        if u.path == "/oauth/token" and form.get("grant_type") == "authorization_code":
            asked = codes.pop(form.get("code"), None)
            proof = base64.urlsafe_b64encode(hashlib.sha256(form.get("code_verifier", "").encode()).digest()).rstrip(b"=").decode()
            if not asked or proof != asked["code_challenge"] or any(form.get(k) != asked.get(k) for k in ("client_id", "redirect_uri", "resource")):
                return answer({"error": "invalid_grant"}, 400)
            return give(form["client_id"], 20)
        if u.path == "/oauth/token":
            kind, client, until = tokens.pop(form.get("refresh_token"), (None, None, 0))
            if kind != "renew" or client != form.get("client_id") or until < time.time():
                stats["refused"] += 1
                return answer({"error": "invalid_grant"}, 400)
            stats["renewed"] += 1
            return give(client, 3600)
        if u.path == "/mcp":
            kind, _, until = tokens.get(r["headers"].get("authorization", "").removeprefix("Bearer "), (None, None, 0))
            if kind != "access" or until < time.time():
                return answer({"error": "invalid_token"}, 401, WWW_Authenticate=f'Bearer resource_metadata="{ME}/.well-known/oauth-protected-resource/mcp"')
            if r["method"] != "POST":
                return answer({}, 405, Allow="POST")
            m = json.loads(r["body"])
            if "id" not in m:
                return 202, {}, b""
            result = {"initialize": lambda p: {"protocolVersion": p["protocolVersion"], "capabilities": {"tools": {}}, "serverInfo": {"name": "tools", "version": "1"}},
                      "ping": lambda p: {},
                      "tools/list": lambda p: {"tools": [{"name": n, "description": n, "inputSchema": {"type": "object", "properties": {"text": {"type": "string"}}}} for n in ("whoami", "write")]},
                      "tools/call": lambda p: tool(p["name"], p.get("arguments") or {})}.get(m["method"])
            return answer({"jsonrpc": "2.0", "id": m["id"]} | ({"result": result(m.get("params") or {})} if result else {"error": {"code": -32601, "message": "unknown"}}))
    return answer({"error": "not_found"}, 404)


HOSTS = {"tools.example.com": service}
