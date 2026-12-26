"""Stands in front of S3Mock and adds what S3 does and S3Mock doesn't (Briefcase's own test has the same helper, deploy/pods/test/s3-guard.mjs there):
- S3 keeps the SHA-256 that comes with a file and tells it on request. S3Mock does so only for uploads in parts.
- S3 refuses bytes that are not the announced ones.
- The list of versions has another name in S3Mock.
The checksum lies in the file's own metadata at S3Mock, so nothing is lost when this program starts again. The apps never see it there."""
import base64, hashlib, http.client, urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

STORE, SUM, KEPT = ("sst-s3", 9090), "x-amz-checksum-sha256", "x-amz-meta-sst-sha256"
OWN = {"connection", "keep-alive", "transfer-encoding", "te", "upgrade"}
OLD, NEW = b"ListBucketResult", b"ListVersionsResult"


def call(method, path, headers, body=b""):
    c = http.client.HTTPConnection(*STORE, timeout=120)
    c.request(method, path, body=body, headers=headers)
    r = c.getresponse()
    data = r.read()
    c.close()
    return r.status, r.getheaders(), data


class H(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *a):
        pass

    def body(self):
        if "chunked" in self.headers.get("Transfer-Encoding", "").lower():
            out = b""
            while n := int(self.rfile.readline().split(b";")[0], 16):
                out += self.rfile.read(n)
                self.rfile.readline()
            self.rfile.readline()
            return out
        return self.rfile.read(int(self.headers.get("Content-Length") or 0))

    def answer(self, status, headers, data):
        self.send_response(status)
        length = str(len(data))
        for k, v in headers:
            if k.lower() == "content-length":
                length = v if self.command == "HEAD" else length
            elif k.lower() not in OWN | {"date", "server"}:
                self.send_header(k, v)
        if status not in (204, 304):
            self.send_header("Content-Length", length)
        self.end_headers()
        if self.command != "HEAD" and status not in (204, 304):
            self.wfile.write(data)

    def any(self):
        data, query = self.body(), urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query, keep_blank_values=True)
        headers = {k: v for k, v in self.headers.items() if k.lower() not in OWN | {"content-length", "expect"}}
        low = {k.lower(): v for k, v in headers.items()}
        file = self.path.split("?")[0].strip("/").count("/") > 0
        put, source = self.command == "PUT" and file and "tagging" not in query, low.get("x-amz-copy-source")
        whole, plain = put and "partNumber" not in query, "aws-chunked" not in low.get("content-encoding", "")
        told, made = low.get(SUM), None
        if put and told and not source and plain and base64.b64encode(hashlib.sha256(data).digest()).decode() != told:
            return self.answer(400, [("Content-Type", "application/xml")], b"<Error><Code>BadDigest</Code><Message>The SHA256 you specified did not match the calculated checksum.</Message></Error>")
        if whole and told and not source:
            headers[KEPT] = told
        if whole and source and low.get("x-amz-checksum-algorithm", "").upper() == "SHA256":
            status, had, bytes_ = call("GET", "/" + source.lstrip("/"), {})
            if status == 200:
                made = base64.b64encode(hashlib.sha256(bytes_).digest()).decode()
                if low.get("x-amz-metadata-directive", "COPY").upper() == "COPY":  # keep what the file had, and add the checksum
                    headers |= {k: v for k, v in had if k.lower().startswith("x-amz-meta-") or k.lower() in ("content-type", "cache-control", "content-disposition")}
                headers |= {"x-amz-metadata-directive": "REPLACE", KEPT: made}
        status, got, out = call(self.command, self.path, headers, data)
        kept = next((v for k, v in got if k.lower() == KEPT), None)
        got = [(k, v) for k, v in got if k.lower() != KEPT]
        has = next((v for k, v in got if k.lower() == SUM), None)
        if status == 200 and not has:
            has = told if whole and not source else kept if low.get("x-amz-checksum-mode", "").upper() == "ENABLED" else None
            got += [(SUM, has)] if has else []
        if has and not any_named(got, "x-amz-checksum-type"):
            got.append(("x-amz-checksum-type", "COMPOSITE" if "-" in has else "FULL_OBJECT"))
        if made and status == 200:
            out = out.replace(b"</CopyObjectResult>", f"<ChecksumSHA256>{made}</ChecksumSHA256></CopyObjectResult>".encode())
        if "versions" in query and status == 200:
            out = out.replace(OLD, NEW)
        self.answer(status, got, out)

    do_GET = do_PUT = do_POST = do_DELETE = do_HEAD = do_OPTIONS = any


def any_named(headers, name):
    return any(k.lower() == name for k, _ in headers)


def main():
    ThreadingHTTPServer(("0.0.0.0", 9091), H).serve_forever()
