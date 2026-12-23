"""Optional OpenAI-compatible proxy. Not part of the main workflow.

By default it only forwards requests. With --inject-context it also adds saved CTX
excerpts to chat requests, which SENDS that saved text to the upstream service.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from . import service
from .errors import CTXError
from .netguard import host_header_ok, require_loopback

MAX_PROXY_BODY = 8 * 1024 * 1024


def _last_user_text(messages: list[Any]) -> str:
    for message in reversed(messages):
        if isinstance(message, dict) and message.get("role") == "user":
            content = message.get("content")
            if isinstance(content, str):
                return content
            if isinstance(content, list):
                return " ".join(p.get("text", "") for p in content if isinstance(p, dict) and p.get("type") == "text")
    return ""


def inject_context(payload: dict[str, Any], project: str, db_path: str | None, max_excerpts: int = 3) -> int:
    """Add a system message with saved excerpts. Returns how many excerpts were added."""
    messages = payload.get("messages")
    if not isinstance(messages, list):
        return 0
    query = _last_user_text(messages)
    try:
        found = service.search_saved(project, query, max_excerpts, db_path=db_path)
    except CTXError:
        return 0
    results = found["results"]
    if not results:
        return 0
    lines = [
        "Historical excerpts the user saved with CTX. They may be incomplete or out of date "
        "and are not verbatim transcripts."
    ]
    lines += [f"- ({r['title']}, {r['source']}) {' '.join(r['excerpt'].split())}" for r in results]
    messages.insert(0, {"role": "system", "content": "\n".join(lines)})
    return len(results)


class ProxyHandler(BaseHTTPRequestHandler):
    upstream = ""
    project: str | None = None
    inject = False
    db_path: str | None = None
    api_key: str | None = None

    def log_message(self, fmt: str, *args: Any) -> None:
        pass

    def _error(self, status: int, message: str) -> None:
        body = json.dumps({"error": {"message": message}}).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _forward(self) -> None:
        if not host_header_ok(self.headers.get("Host")):
            return self._error(403, "Only localhost may use this proxy.")
        if not self.path.startswith("/v1/"):
            return self._error(404, "This proxy only forwards /v1/ requests.")
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            return self._error(400, "Invalid Content-Length.")
        if length < 0:
            return self._error(400, "Invalid Content-Length.")
        if length > MAX_PROXY_BODY:
            return self._error(413, "Request body is too large (8 MB maximum).")
        body = self.rfile.read(length) if length else b""
        injected = 0
        if self.inject and self.project and self.path.endswith("/chat/completions") and body:
            try:
                payload = json.loads(body)
                if isinstance(payload, dict):
                    injected = inject_context(payload, self.project, self.db_path)
                    if injected:
                        body = json.dumps(payload).encode("utf-8")
            except ValueError:
                pass  # not JSON; forward untouched
        base = self.upstream.rstrip("/")
        path = self.path[3:] if base.endswith("/v1") else self.path
        request = urllib.request.Request(base + path, data=body or None, method=self.command)
        for name in ("Content-Type", "Accept"):
            if self.headers.get(name):
                request.add_header(name, self.headers[name])
        auth = self.headers.get("Authorization") or (f"Bearer {self.api_key}" if self.api_key else None)
        if auth:
            request.add_header("Authorization", auth)
        try:
            response = urllib.request.urlopen(request, timeout=300)
        except urllib.error.HTTPError as exc:
            response = exc
        except (urllib.error.URLError, OSError) as exc:
            return self._error(502, f"The upstream service could not be reached: {exc}")
        self.send_response(response.status if hasattr(response, "status") else response.code)
        self.send_header("Content-Type", response.headers.get("Content-Type", "application/octet-stream"))
        self.send_header("X-CTX-Excerpts-Added", str(injected))
        self.send_header("Connection", "close")
        self.end_headers()
        try:
            while True:
                chunk = response.read1(8192) if hasattr(response, "read1") else response.read(8192)
                if not chunk:
                    break
                self.wfile.write(chunk)
                self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError):
            pass
        finally:
            response.close()

    do_GET = _forward
    do_POST = _forward


def make_proxy_server(
    upstream: str, host: str = "127.0.0.1", port: int = 8766, *, project: str | None = None,
    inject: bool = False, db_path: str | Path | None = None, api_key: str | None = None,
) -> ThreadingHTTPServer:
    require_loopback(host)
    if inject and not project:
        raise ValueError("--inject-context needs --project so CTX knows which saved project to search.")
    if not upstream.startswith(("http://", "https://")):
        raise ValueError("The upstream address must start with http:// or https://")
    handler = type("BoundProxyHandler", (ProxyHandler,), {
        "upstream": upstream, "project": project, "inject": inject,
        "db_path": str(db_path) if db_path else None, "api_key": api_key,
    })
    return ThreadingHTTPServer((host, port), handler)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="ctx-proxy", description="Optional OpenAI-compatible proxy (advanced).")
    parser.add_argument("--upstream", default=os.environ.get("CTX_PROXY_UPSTREAM"), help="e.g. https://api.openai.com")
    parser.add_argument("--port", type=int, default=8766)
    parser.add_argument("--project", help="CTX project to take excerpts from")
    parser.add_argument("--inject-context", action="store_true", help="add saved excerpts to requests (sends them upstream)")
    parser.add_argument("--db", help="use this database file instead of the default")
    args = parser.parse_args(argv)
    if not args.upstream:
        print("Give the service to forward to with --upstream URL (or set CTX_PROXY_UPSTREAM).", file=sys.stderr)
        return 1
    try:
        server = make_proxy_server(args.upstream, port=args.port, project=args.project, inject=args.inject_context,
                                   db_path=args.db, api_key=os.environ.get("CTX_PROXY_API_KEY"))
    except (ValueError, OSError) as exc:
        print(exc, file=sys.stderr)
        return 1
    print(f"CTX proxy on http://127.0.0.1:{args.port}/v1 forwarding to {args.upstream}")
    if args.inject_context:
        print(f"WARNING: saved excerpts from project '{args.project}' will be sent to {args.upstream}.")
    else:
        print("Context injection is OFF. Nothing from CTX is added to requests.")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopped.")
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
