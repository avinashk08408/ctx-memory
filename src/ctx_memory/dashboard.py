"""The local dashboard: a small web page plus a JSON API, served only on this computer."""

from __future__ import annotations

import argparse
import json
import os
import platform
import sys
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib import util as importlib_util
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, unquote, urlsplit

from . import __version__, access, connect, db, importer, paths, service, updates
from .errors import CTXError, NotFoundError
from .netguard import host_header_ok, require_loopback

STATIC_DIR = Path(__file__).parent / "static"
STATIC_TYPES = {
    "index.html": "text/html; charset=utf-8",
    "app.css": "text/css; charset=utf-8",
    "app.js": "application/javascript; charset=utf-8",
    "favicon.svg": "image/svg+xml",
}
MAX_BODY = 8 * 1024 * 1024


def status_info(db_path: str | Path | None = None) -> dict[str, Any]:
    path = Path(db_path) if db_path else paths.database_path()
    existed = path.exists()
    info: dict[str, Any] = {
        "version": __version__,
        "python": platform.python_version(),
        "platform": sys.platform,
        "database_path": str(path),
        "database_path_source": paths.database_path_source() if not db_path else "the --db option",
        "database_env_var": paths.DB_ENV_VAR,
        "database_existed": existed,
        "mcp_package_installed": importlib_util.find_spec("mcp") is not None,
        "tools": list(service.TOOL_NAMES),
        "server_command": connect.server_command(),
        "database_ready": False,
        "database_error": None,
        "database_size_bytes": 0,
        "totals": {"project_count": 0, "conversation_count": 0, "passage_count": 0},
    }
    try:
        conn = db.connect(path)
        try:
            info["totals"] = db.totals(conn)
        finally:
            conn.close()
        info["database_ready"] = True
        info["database_size_bytes"] = path.stat().st_size
    except CTXError as exc:
        info["database_error"] = exc.message
    return info


class Handler(BaseHTTPRequestHandler):
    server_version = "CTXDashboard"
    db_path: str | None = None
    port: int = 0

    # -- plumbing ---------------------------------------------------------
    def log_message(self, fmt: str, *args: Any) -> None:  # keep the terminal quiet
        pass

    def _send(self, status: int, body: bytes, content_type: str, api: bool = False) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Cache-Control", "no-store" if api else "no-cache")
        if not api:
            self.send_header(
                "Content-Security-Policy",
                "default-src 'self'; img-src 'self' data:; style-src 'self'; script-src 'self'; "
                "frame-ancestors 'none'; base-uri 'none'; form-action 'none'",
            )
        self.end_headers()
        self.wfile.write(body)

    def _json(self, status: int, payload: Any) -> None:
        self._send(status, json.dumps(payload, ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8", api=True)

    def _fail(self, status: int, message: str) -> None:
        self._json(status, {"ok": False, "error": message})

    def _origin_ok(self) -> bool:
        origin = self.headers.get("Origin")
        if not origin:
            return True
        parts = urlsplit(origin)
        return parts.hostname in ("127.0.0.1", "localhost") and parts.port == self.port

    def _body(self) -> Any:
        if not (self.headers.get("Content-Type") or "").lower().startswith("application/json"):
            raise CTXError("Requests must be sent as JSON.")
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            raise CTXError("The request had an invalid length.") from None
        if length <= 0:
            raise CTXError("The request was empty.")
        if length > MAX_BODY:
            err = CTXError("That is more text than the dashboard accepts at once (8 MB). Import it with ctx-import instead.")
            err.status = 413
            raise err
        try:
            return json.loads(self.rfile.read(length).decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            raise CTXError("The request was not valid JSON.") from None

    def _dispatch(self, method: str) -> None:
        if not host_header_ok(self.headers.get("Host")):
            return self._fail(403, "This page only answers requests addressed to localhost.")
        split = urlsplit(self.path)
        path, query = split.path, parse_qs(split.query)
        if method != "GET" and not self._origin_ok():
            return self._fail(403, "Cross-site requests are not allowed.")
        try:
            if path.startswith("/api/"):
                return self._json(200, self._api(method, path, query))
            if method != "GET":
                return self._fail(405, "Not allowed.")
            return self._static(path)
        except CTXError as exc:
            return self._fail(exc.status, exc.message)
        except Exception as exc:  # never pretend a failure was a success
            print(f"[ctx-dashboard] unexpected error: {exc!r}", file=sys.stderr)
            return self._fail(500, "Something went wrong inside CTX. Details were printed in the terminal running ctx-dashboard.")

    def do_GET(self) -> None: self._dispatch("GET")
    def do_POST(self) -> None: self._dispatch("POST")
    def do_DELETE(self) -> None: self._dispatch("DELETE")

    def _static(self, path: str) -> None:
        name = "index.html" if path in ("/", "") else path.lstrip("/")
        if name not in STATIC_TYPES:
            return self._fail(404, "Page not found.")
        try:
            body = (STATIC_DIR / name).read_bytes()
        except OSError:
            return self._fail(404, "Page not found.")
        self._send(200, body, STATIC_TYPES[name])

    # -- API --------------------------------------------------------------
    def _api(self, method: str, path: str, query: dict[str, list[str]]) -> Any:
        def q(name: str, default: str = "") -> str:
            return (query.get(name) or [default])[0]

        def open_db():
            return db.connect(self.db_path)

        if method == "GET":
            if path == "/api/status":
                return {"ok": True, **status_info(self.db_path)}
            if path == "/api/projects":
                conn = open_db()
                try:
                    return {"ok": True, "projects": db.list_projects(conn)}
                finally:
                    conn.close()
            if path == "/api/conversations":
                project = service.normalize_project_id(q("project")) if q("project") else None
                conn = open_db()
                try:
                    return {"ok": True, "conversations": db.list_conversations(conn, project, limit=200)}
                finally:
                    conn.close()
            if path.startswith("/api/conversations/"):
                conn = open_db()
                try:
                    return {"ok": True, "conversation": db.get_conversation(conn, _int_id(path.rsplit("/", 1)[1]))}
                finally:
                    conn.close()
            if path == "/api/search":
                return service.search_saved(q("project"), q("q"), q("limit", "5"), db_path=self.db_path)
            if path == "/api/apps":
                conn = open_db()
                try:
                    apps = db.list_apps(conn)
                    opencode_path = connect.app_config_path("opencode")
                    opencode_configured = False
                    if opencode_path.exists():
                        try:
                            config_data = json.loads(connect.strip_jsonc(opencode_path.read_text(encoding="utf-8-sig")))
                            opencode_configured = bool(config_data.get("mcp", {}).get("servers", {}).get("ctx"))
                        except (OSError, ValueError, AttributeError):
                            pass
                    return {"ok": True, "apps": apps, "configured_clients": ["OpenCode"] if opencode_configured else [], "approval_required": access.approval_required()}
                finally:
                    conn.close()
            if path == "/api/handoff":
                try:
                    ids = [int(x) for x in q("ids").split(",") if x.strip()]
                except ValueError:
                    raise CTXError("Saved item numbers must be whole numbers.") from None
                return service.build_handoff(ids, q("destination"), db_path=self.db_path)
            if path == "/api/connect":
                ws = q("workspace").strip() or None
                return {
                    "ok": True,
                    "instructions": connect.setup_instructions(ws),
                    "vscode_config": json.dumps(connect.vscode_config(ws, self.db_path), indent=2),
                    "vscode_config_path": connect.vscode_config_path(ws),
                    "generic_config": json.dumps(connect.generic_config(self.db_path), indent=2),
                    "claude_config": json.dumps(connect.claude_config(self.db_path), indent=2),
                    "claude_config_path": str(connect.app_config_path("claude")),
                    "opencode_config": json.dumps(connect.opencode_config(self.db_path), indent=2),
                    "opencode_config_path": str(connect.app_config_path("opencode")),
                }
            if path == "/api/connect/clients":
                ws = q("workspace").strip() or None
                return {"ok": True, "clients": connect.client_states(ws)}
            if path == "/api/update":
                return {"ok": True, **updates.check_for_update(refresh=q("refresh") == "1")}
            raise NotFoundError("Unknown address.")
        if method == "POST":
            body = self._body()
            if not isinstance(body, dict):
                raise CTXError("The request must be a JSON object.")
            if path == "/api/import":
                return self._import(body)
            if path == "/api/connect/check":
                return {"ok": True, **connect.check_configured(str(body.get("workspace") or ""))}
            if path == "/api/connect/install":
                app = str(body.get("app") or "").strip().lower()
                workspace = str(body.get("workspace") or "") or None
                state = next((item for item in connect.client_states(workspace) if item["app"] == app), None)
                if state is None:
                    raise CTXError("Choose a supported AI application.")
                if not state["installed"]:
                    raise CTXError(f"{state['label']} is not installed on this computer. Install it first, then press Connect.")
                if state["error"]:
                    raise CTXError(f"Could not read {state['label']}'s settings: {state['error']}")
                try:
                    result = connect.install_app_config(app, self.db_path, workspace)
                except ValueError as exc:
                    raise CTXError(str(exc)) from exc
                return {"ok": True, **result}
            if path == "/api/connect/custom":
                try:
                    result = connect.install_custom_config(str(body.get("app") or ""), str(body.get("config_path") or ""), self.db_path)
                except ValueError as exc:
                    raise CTXError(str(exc)) from exc
                return {"ok": True, **result}
            if path in ("/api/apps/set", "/api/apps/remove"):
                name = access.normalize_app_name(body.get("name"))
                conn = open_db()
                try:
                    if path.endswith("remove"):
                        db.delete_app(conn, name)
                    else:
                        db.set_app_status(conn, name, str(body.get("status")))
                finally:
                    conn.close()
                return {"ok": True}
            if path == "/api/connect/probe":
                return {"ok": True, **connect.probe_server()}
            if path == "/api/update/apply":
                result = updates.apply_update()
                threading.Timer(1.2, _exit_for_update, args=(self.server,)).start()
                return {"ok": True, **result}
            raise NotFoundError("Unknown address.")
        if method == "DELETE":
            if path.startswith("/api/conversations/"):
                conn = open_db()
                try:
                    db.delete_conversation(conn, _int_id(path.rsplit("/", 1)[1]))
                finally:
                    conn.close()
                return {"ok": True}
            if path.startswith("/api/projects/"):
                conn = open_db()
                try:
                    removed = db.delete_project(conn, service.normalize_project_id(unquote(path.split("/", 3)[3])))
                finally:
                    conn.close()
                return {"ok": True, "deleted_conversations": removed}
            raise NotFoundError("Unknown address.")
        raise CTXError("Not allowed.")

    def _import(self, body: dict[str, Any]) -> dict[str, Any]:
        common = dict(project_id=body.get("project_id"), source=body.get("source"), db_path=self.db_path)
        if "file_text" in body:
            name = str(body.get("file_name") or "pasted.txt")
            results = importer.import_content(
                name, str(body["file_text"]), title=body.get("title") or None,
                conversation_id=body.get("conversation_id") or None, **common,
            )
        elif "messages" in body:
            results = [service.import_messages(
                common["project_id"], common["source"], body.get("conversation_id"), body.get("title"),
                body.get("messages"), db_path=self.db_path)]
        else:
            results = [service.import_transcript(
                common["project_id"], common["source"], body.get("conversation_id"), body.get("title"),
                body.get("text"), db_path=self.db_path)]
        return {"ok": True, "imports": results}


def _exit_for_update(server: ThreadingHTTPServer) -> None:
    try:
        server.shutdown()
    except Exception:
        pass
    os._exit(0)


def _int_id(raw: str) -> int:
    try:
        return int(raw)
    except ValueError:
        raise NotFoundError("That saved conversation could not be found.") from None


def make_server(host: str = "127.0.0.1", port: int = 8765, db_path: str | Path | None = None) -> ThreadingHTTPServer:
    require_loopback(host)
    server = ThreadingHTTPServer((host, port), Handler)
    # Per-server settings live on a subclass so two servers (e.g. in tests) never share state.
    server.RequestHandlerClass = type("BoundHandler", (Handler,), {"db_path": str(db_path) if db_path else None, "port": server.server_address[1]})
    return server


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="ctx-dashboard", description="Open the CTX dashboard in your browser (this computer only).")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--auto-port", action="store_true", help="if the requested port is busy, use the next available port")
    parser.add_argument("--db", help="use this database file instead of the default")
    parser.add_argument("--no-browser", action="store_true", help="do not open a browser window")
    args = parser.parse_args(argv)
    try:
        server = make_server(args.host, args.port, args.db)
    except ValueError as exc:
        print(exc, file=sys.stderr)
        return 1
    except OSError as exc:
        if args.auto_port and args.port != 0:
            try:
                server = make_server(args.host, 0, args.db)
            except (OSError, ValueError) as fallback_exc:
                print(f"CTX could not start the dashboard: {fallback_exc}", file=sys.stderr)
                return 1
        else:
            print(f"CTX could not start the dashboard on port {args.port}: {exc}. Try another port with --port 8800, or use --auto-port.", file=sys.stderr)
            return 1
    url = f"http://{args.host}:{server.server_address[1]}/"
    print(f"CTX dashboard is running at {url}\nDatabase: {args.db or paths.database_path()}\nPress Ctrl+C to stop.")
    if not args.no_browser:
        webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopped.")
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
