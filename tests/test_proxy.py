import http.client
import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

from ctx_memory import proxy, service
from helpers import TempDBCase


class FakeUpstream(BaseHTTPRequestHandler):
    seen = []
    status = 200

    def log_message(self, *a):
        pass

    def do_POST(self):
        body = self.rfile.read(int(self.headers.get("Content-Length", 0)))
        FakeUpstream.seen.append({"path": self.path, "auth": self.headers.get("Authorization"), "body": json.loads(body or b"{}")})
        out = json.dumps({"ok": True}).encode()
        self.send_response(FakeUpstream.status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(out)))
        self.end_headers()
        self.wfile.write(out)

    do_GET = do_POST


class ProxyTests(TempDBCase):
    def setUp(self):
        super().setUp()
        FakeUpstream.seen, FakeUpstream.status = [], 200
        self.up = HTTPServer(("127.0.0.1", 0), FakeUpstream)
        threading.Thread(target=self.up.serve_forever, daemon=True).start()
        self.addCleanup(self.up.server_close)
        self.addCleanup(self.up.shutdown)
        self.upstream = f"http://127.0.0.1:{self.up.server_address[1]}"
        service.import_messages("demo", "s", "1", "Notes", [{"role": "user", "content": "We use SQLite locally."}], db_path=self.db)

    def start(self, **kw):
        server = proxy.make_proxy_server(self.upstream, port=0, db_path=self.db, **kw)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        return server.server_address[1]

    def post(self, port, payload, headers=None, path="/v1/chat/completions"):
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=15)
        conn.request("POST", path, json.dumps(payload), {"Content-Type": "application/json", **(headers or {})})
        resp = conn.getresponse()
        body = resp.read()
        return resp, body

    REQ = {"model": "m", "messages": [{"role": "user", "content": "what did we say about sqlite?"}]}

    def test_default_is_plain_forwarding_with_nothing_added(self):
        port = self.start(project="demo")
        resp, body = self.post(port, self.REQ, {"Authorization": "Bearer abc"})
        self.assertEqual((resp.status, json.loads(body)), (200, {"ok": True}))
        seen = FakeUpstream.seen[0]
        self.assertEqual(seen["body"], self.REQ)
        self.assertEqual(seen["auth"], "Bearer abc")
        self.assertEqual(resp.getheader("X-CTX-Excerpts-Added"), "0")

    def test_injection_requires_explicit_opt_in_and_a_project(self):
        with self.assertRaises(ValueError):
            proxy.make_proxy_server(self.upstream, port=0, inject=True)

    def test_injection_adds_labelled_excerpts_when_enabled(self):
        port = self.start(project="demo", inject=True)
        resp, _ = self.post(port, self.REQ)
        sent = FakeUpstream.seen[0]["body"]["messages"]
        self.assertEqual(sent[0]["role"], "system")
        self.assertIn("not verbatim transcripts", sent[0]["content"])
        self.assertIn("SQLite locally", sent[0]["content"])
        self.assertEqual(sent[1], self.REQ["messages"][0])
        self.assertEqual(resp.getheader("X-CTX-Excerpts-Added"), "1")

    def test_no_match_means_request_untouched(self):
        port = self.start(project="demo", inject=True)
        req = {"messages": [{"role": "user", "content": "completely unrelated zebra"}]}
        self.post(port, req)
        self.assertEqual(FakeUpstream.seen[0]["body"], req)

    def test_server_key_used_when_client_sends_none_and_errors_pass_through(self):
        port = self.start(api_key="server-key")
        self.post(port, self.REQ)
        self.assertEqual(FakeUpstream.seen[0]["auth"], "Bearer server-key")
        FakeUpstream.status = 401
        resp, _ = self.post(port, self.REQ)
        self.assertEqual(resp.status, 401)

    def test_unreachable_upstream_is_a_502_with_a_message(self):
        server = proxy.make_proxy_server("http://127.0.0.1:1", port=0, db_path=self.db)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        resp, body = self.post(server.server_address[1], self.REQ)
        self.assertEqual(resp.status, 502)
        self.assertIn("could not be reached", json.loads(body)["error"]["message"])

    def test_only_v1_paths_and_only_localhost(self):
        port = self.start()
        self.assertEqual(self.post(port, {}, path="/other")[0].status, 404)
        with self.assertRaises(ValueError):
            proxy.make_proxy_server(self.upstream, host="0.0.0.0")
        with self.assertRaises(ValueError):
            proxy.make_proxy_server("ftp://x")
