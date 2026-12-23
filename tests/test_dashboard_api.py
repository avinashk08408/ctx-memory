import http.client
import json
import threading

from ctx_memory import dashboard, service
from helpers import TempDBCase


class DashboardCase(TempDBCase):
    def setUp(self):
        super().setUp()
        self.server = dashboard.make_server("127.0.0.1", 0, self.db)
        self.port = self.server.server_address[1]
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)

    def call(self, method, path, body=None, headers=None, host=None, raw=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=30)
        conn.putrequest(method, path, skip_host=True)
        conn.putheader("Host", host or f"127.0.0.1:{self.port}")
        data = raw if raw is not None else (json.dumps(body).encode() if body is not None else None)
        hdrs = dict(headers or {})
        if body is not None and "Content-Type" not in hdrs:
            hdrs["Content-Type"] = "application/json"
        for k, v in hdrs.items():
            conn.putheader(k, v)
        if data is not None:
            conn.putheader("Content-Length", str(len(data)))
        conn.endheaders(data)
        resp = conn.getresponse()
        payload = resp.read()
        conn.close()
        try:
            parsed = json.loads(payload)
        except ValueError:
            parsed = payload
        return resp.status, parsed, resp

    def paste(self, **over):
        body = {"project_id": "demo", "source": "ChatGPT", "title": "Storage talk", "text": "We chose SQLite because it is local.\nFTS5 handles search."}
        body.update(over)
        return self.call("POST", "/api/import", body)


class ApiTests(DashboardCase):
    def test_status_before_and_after_saving(self):
        st, data, _ = self.call("GET", "/api/status")
        self.assertEqual(st, 200)
        self.assertTrue(data["database_ready"])
        self.assertEqual(data["database_path"], self.db)
        self.assertEqual(data["tools"], list(service.TOOL_NAMES))
        self.assertEqual(len(data["tools"]), len(service.TOOL_NAMES))
        self.assertEqual(data["totals"]["conversation_count"], 0)
        self.paste()
        self.assertEqual(self.call("GET", "/api/status")[1]["totals"]["conversation_count"], 1)

    def test_paste_search_open_delete_flow(self):
        st, data, _ = self.paste()
        self.assertEqual(st, 200)
        [saved] = data["imports"]
        self.assertEqual((saved["project_id"], saved["record_kind"]), ("demo", "transcript"))
        st, res, _ = self.call("GET", "/api/search?project=demo&q=sqlite+local")
        self.assertEqual((st, res["result_count"]), (200, 1))
        self.assertTrue(res["results"][0]["excerpt_parts"])
        st, conv, _ = self.call("GET", f"/api/conversations/{saved['record_id']}")
        self.assertIn("FTS5", conv["conversation"]["messages"][0]["content"])
        self.assertEqual(self.call("GET", "/api/projects")[1]["projects"][0]["project_id"], "demo")
        self.assertEqual(self.call("DELETE", f"/api/conversations/{saved['record_id']}")[0], 200)
        self.assertEqual(self.call("GET", "/api/search?project=demo&q=sqlite")[1]["result_count"], 0)
        self.assertEqual(self.call("GET", f"/api/conversations/{saved['record_id']}")[0], 404)

    def test_file_and_message_imports(self):
        st, data, _ = self.call("POST", "/api/import", {"project_id": "demo", "source": "File", "file_name": "notes.md", "file_text": "# Notes\nabout zebras"})
        self.assertEqual((st, data["imports"][0]["title"]), (200, "notes"))
        msgs = [{"role": "user", "content": "hello structured"}, {"role": "assistant", "content": "hi"}]
        st, data, _ = self.call("POST", "/api/import", {"project_id": "demo", "source": "x", "title": "T", "messages": msgs})
        self.assertEqual(data["imports"][0]["record_kind"], "messages")

    def test_bad_import_is_an_error_and_saves_nothing(self):
        for over in ({"title": ""}, {"project_id": ""}, {"text": "  "}, {"source": ""}):
            with self.subTest(over=over):
                st, data, _ = self.paste(**over)
                self.assertEqual(st, 400)
                self.assertFalse(data["ok"])
                self.assertTrue(data["error"])
        st, data, _ = self.call("POST", "/api/import", {"project_id": "d", "source": "s", "file_name": "x.pdf", "file_text": "abc"})
        self.assertEqual(st, 400)
        self.assertIn("not supported", data["error"])
        self.assertEqual(self.call("GET", "/api/status")[1]["totals"]["conversation_count"], 0)

    def test_search_errors_and_empty(self):
        self.assertEqual(self.call("GET", "/api/search?project=demo&q=")[0], 400)
        st, data, _ = self.call("GET", "/api/search?project=ghost&q=sqlite")
        self.assertEqual((st, data["result_count"]), (200, 0))
        self.assertIn("no saved project", data["hint"])

    def test_delete_project(self):
        self.paste()
        self.assertEqual(self.call("DELETE", "/api/projects/demo")[1]["deleted_conversations"], 1)
        self.assertEqual(self.call("DELETE", "/api/projects/demo")[0], 404)

    def test_connect_endpoints(self):
        st, data, _ = self.call("GET", "/api/connect?workspace=C%3A%5CCTX")
        self.assertEqual(st, 200)
        self.assertEqual(data["vscode_config_path"], "C:\\CTX\\.vscode\\mcp.json")
        cfg = json.loads(data["vscode_config"])["servers"]["ctx"]
        self.assertEqual((cfg["type"], cfg["args"], cfg["cwd"]), ("stdio", ["-m", "ctx_memory.server"], "C:\\CTX"))
        self.assertIn("three separate steps", data["instructions"])
        st, chk, _ = self.call("POST", "/api/connect/check", {"workspace": self.tmp})
        self.assertEqual((st, chk["configured"]), (200, False))

    def test_connect_client_status_endpoint(self):
        st, data, _ = self.call("GET", "/api/connect/clients")
        self.assertEqual(st, 200)
        clients = {item["app"]: item for item in data["clients"]}
        self.assertIn("opencode", clients)
        self.assertIn("installed", clients["opencode"])
        self.assertIn("configured", clients["opencode"])
        self.assertEqual(self.call("GET", "/api/connect/clients?workspace=%2Ftmp%2Fdemo")[0], 200)

    def test_unknown_routes(self):
        self.assertEqual(self.call("GET", "/api/nothing")[0], 404)
        self.assertEqual(self.call("GET", "/nope.html")[0], 404)
        self.assertEqual(self.call("GET", "/api/conversations/abc")[0], 404)


class SecurityTests(DashboardCase):
    def test_wrong_host_header_blocked(self):
        for host in ("evil.example.com", "evil.example.com:80", "127.0.0.1.evil.com"):
            self.assertEqual(self.call("GET", "/api/status", host=host)[0], 403, host)

    def test_cross_site_writes_blocked(self):
        st, _, _ = self.call("POST", "/api/import", {"project_id": "d", "source": "s", "title": "t", "text": "x"},
                             headers={"Origin": "https://evil.example.com"})
        self.assertEqual(st, 403)
        st, _, _ = self.call("DELETE", "/api/projects/demo", headers={"Origin": "https://evil.example.com"})
        self.assertEqual(st, 403)
        st, _, _ = self.call("POST", "/api/import", {"project_id": "d", "source": "s", "title": "t", "text": "x"},
                             headers={"Origin": f"http://127.0.0.1:{self.port}"})
        self.assertEqual(st, 200)

    def test_posts_must_be_json(self):
        st, data, _ = self.call("POST", "/api/import", raw=b"project_id=d", headers={"Content-Type": "text/plain"})
        self.assertEqual(st, 400)
        st, data, _ = self.call("POST", "/api/import", raw=b"{broken", headers={"Content-Type": "application/json"})
        self.assertEqual((st, data["error"]), (400, "The request was not valid JSON."))

    def test_oversized_body_rejected(self):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        conn.putrequest("POST", "/api/import", skip_host=True)
        conn.putheader("Host", f"127.0.0.1:{self.port}")
        conn.putheader("Content-Type", "application/json")
        conn.putheader("Content-Length", str(50 * 1024 * 1024))
        conn.endheaders()
        self.assertEqual(conn.getresponse().status, 413)

    def test_static_pages_and_headers_and_no_path_traversal(self):
        st, body, resp = self.call("GET", "/")
        self.assertEqual(st, 200)
        self.assertIn(b"CTX Memory", body)
        self.assertIn("script-src 'self'", resp.getheader("Content-Security-Policy"))
        self.assertEqual(resp.getheader("X-Content-Type-Options"), "nosniff")
        for name in ("/app.js", "/app.css", "/favicon.svg"):
            self.assertEqual(self.call("GET", name)[0], 200, name)
        for bad in ("/../pyproject.toml", "/%2e%2e/pyproject.toml", "/static/../server.py", "/server.py", "/__init__.py"):
            self.assertEqual(self.call("GET", bad)[0], 404, bad)

    def test_user_text_is_returned_as_data_not_markup(self):
        evil = "<img src=x onerror=alert(1)> sqlite"
        self.paste(text=evil, title="<b>t</b>")
        _, res, resp = self.call("GET", "/api/search?project=demo&q=sqlite")
        self.assertTrue(resp.getheader("Content-Type").startswith("application/json"))
        self.assertIn("<img", res["results"][0]["excerpt"])  # stored verbatim; the page shows it with textContent

    def test_only_loopback_allowed(self):
        with self.assertRaises(ValueError):
            dashboard.make_server("0.0.0.0", 0, self.db)


class HandoffApiTests(DashboardCase):
    def test_handoff_endpoint(self):
        rid = self.paste()[1]["imports"][0]["record_id"]
        st, data, _ = self.call("GET", f"/api/handoff?ids={rid}&destination=Grok")
        self.assertEqual(st, 200)
        self.assertIn("continuing a discussion in Grok", data["text"])
        self.assertEqual(self.call("GET", "/api/handoff?ids=")[0], 400)
        self.assertEqual(self.call("GET", "/api/handoff?ids=abc")[0], 400)
        self.assertEqual(self.call("GET", "/api/handoff?ids=9999")[0], 404)


class AppsApiTests(DashboardCase):
    def test_approve_block_forget_flow(self):
        from ctx_memory import access
        with self.assertRaises(Exception):
            access.require("ChatGPT", "load_context", self.db)
        st, data, _ = self.call("GET", "/api/apps")
        self.assertEqual([(a["name"], a["status"]) for a in data["apps"]], [("ChatGPT", "pending")])
        self.assertEqual(self.call("POST", "/api/apps/set", {"name": "ChatGPT", "status": "allowed"})[0], 200)
        self.assertEqual(access.require("ChatGPT", "load_context", self.db), "ChatGPT")
        self.assertEqual(self.call("GET", "/api/apps")[1]["apps"][0]["status"], "allowed")
        self.assertEqual(self.call("POST", "/api/apps/set", {"name": "ChatGPT", "status": "root"})[0], 400)
        self.assertEqual(self.call("POST", "/api/apps/remove", {"name": "ChatGPT"})[0], 200)
        self.assertEqual(self.call("POST", "/api/apps/remove", {"name": "ChatGPT"})[0], 404)

    def test_cross_site_cannot_approve_an_app(self):
        st, _, _ = self.call("POST", "/api/apps/set", {"name": "Evil", "status": "allowed"}, headers={"Origin": "https://evil.example.com"})
        self.assertEqual(st, 403)
        self.assertEqual(self.call("GET", "/api/apps")[1]["apps"], [])
