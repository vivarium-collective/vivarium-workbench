"""A local image registry speaking the OCI distribution API the way ghcr.io does, for ``lib/compose_build``'s tests.

It serves what it is given (``add_tag``, ``add_blob``: real bytes from ``tests/_fixtures/compose_build/``) and
answers like ghcr.io: an unauthenticated ``GET /v2/<name>/manifests/<ref>`` gets ``401`` with
``WWW-Authenticate: Bearer realm=<this registry>/token,service=…,scope=repository:<name>:pull``, and the token
endpoint hands a bearer token out, anonymously for a public repository or only to ``basic`` credentials for a
private one (``private=True``); ``redirect_token_to`` makes the token endpoint answer 302 to that URL instead.
``token_fault`` makes the token endpoint fail: ``"drop"`` closes the connection unanswered, ``"truncate"`` cuts its
answer short, a number answers that status with a body that is not JSON. ``manifest_fault="truncate"`` cuts short an
answer that would hand a manifest out; ``"drop"`` closes every manifest request unanswered, the first anonymous one
too. A
manifest is answered with its ``Docker-Content-Digest`` (the sha256 of its bytes) and its own media type. ``calls``
records each request path and its Authorization header.
"""
from __future__ import annotations

import base64
import hashlib
import json
import secrets
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import parse_qs, urlsplit


def digest_of(data: bytes) -> str:
    return "sha256:" + hashlib.sha256(data).hexdigest()


class OciRegistry:
    def __init__(self, name: str, *, private: bool = False, basic: str | None = None,
                 redirect_token_to: str | None = None, token_fault: str | int | None = None,
                 manifest_fault: str | None = None) -> None:
        self.name = name
        self.private = private
        self.basic = basic
        self.redirect_token_to = redirect_token_to
        self.token_fault = token_fault
        self.manifest_fault = manifest_fault
        self.manifests: dict[str, tuple[bytes, str]] = {}  # tag or digest -> (bytes, media type)
        self.blobs: dict[str, bytes] = {}
        self.calls: list[tuple[str, str | None]] = []
        self._tokens: set[str] = set()
        self._server: ThreadingHTTPServer | None = None
        self.host = ""

    # -- content ---------------------------------------------------------------------------------------------------
    def add_manifest(self, data: bytes, media_type: str, *tags: str) -> str:
        digest = digest_of(data)
        self.manifests[digest] = (data, media_type)
        for tag in tags:
            self.manifests[tag] = (data, media_type)
        return digest

    def add_blob(self, data: bytes) -> str:
        digest = digest_of(data)
        self.blobs[digest] = data
        return digest

    @property
    def repository(self) -> str:
        return f"{self.host}/{self.name}"

    # -- serving ---------------------------------------------------------------------------------------------------
    def _answer(self, path: str, query: dict, auth: str | None) -> tuple[int, dict, bytes]:
        if path == "/token":
            if isinstance(self.token_fault, int):
                return self.token_fault, {}, b"token service down"
            if self.redirect_token_to:
                return 302, {"Location": self.redirect_token_to}, b""
            if self.private and auth != "Basic " + base64.b64encode((self.basic or "").encode()).decode():
                return 401, {}, json.dumps({"errors": [{"code": "UNAUTHORIZED"}]}).encode()
            token = secrets.token_hex(8)
            self._tokens.add(token)
            return 200, {"Content-Type": "application/json"}, json.dumps({"token": token}).encode()
        prefix = f"/v2/{self.name}/"
        if not path.startswith(prefix):
            return 404, {}, b""
        scheme, _, presented = (auth or "").partition(" ")
        if scheme != "Bearer" or presented not in self._tokens:
            challenge = (f'Bearer realm="http://{self.host}/token",service="{self.host}",'
                         f'scope="repository:{self.name}:pull"')
            return 401, {"WWW-Authenticate": challenge}, b""
        kind, _, ref = path[len(prefix):].partition("/")
        if kind == "manifests" and ref in self.manifests:
            data, media_type = self.manifests[ref]
            return 200, {"Content-Type": media_type, "Docker-Content-Digest": digest_of(data)}, data
        if kind == "blobs" and ref in self.blobs:
            return 200, {"Content-Type": "application/octet-stream"}, self.blobs[ref]
        return 404, {}, b""

    def start(self) -> "OciRegistry":
        registry = self

        class H(BaseHTTPRequestHandler):
            def do_GET(self) -> None:  # noqa: N802 - http.server's name
                parts = urlsplit(self.path)
                auth = self.headers.get("Authorization")
                registry.calls.append((parts.path, auth))
                fault = (registry.token_fault if parts.path == "/token"
                         else registry.manifest_fault if "/manifests/" in parts.path else None)
                if fault == "drop":
                    self.close_connection = True   # no status line: as ghcr.io's token service did on 2026-12-02
                    return
                status, headers, body = registry._answer(parts.path, parse_qs(parts.query), auth)
                cut = fault == "truncate" and status == 200
                self.send_response(status)
                for k, v in headers.items():
                    self.send_header(k, v)
                self.send_header("Content-Length", str(len(body) + 100 if cut else len(body)))
                self.end_headers()
                self.wfile.write(body[: len(body) // 2] if cut else body)
                if cut:
                    self.close_connection = True   # the client reads fewer bytes than Content-Length promised

            def log_message(self, *a: Any) -> None:
                pass

        self._server = ThreadingHTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=self._server.serve_forever, daemon=True).start()
        self.host = f"127.0.0.1:{self._server.server_address[1]}"
        return self

    def stop(self) -> None:
        if self._server:
            self._server.shutdown()
            self._server.server_close()
