import json
import os
import sys
import tempfile
import textwrap
from pathlib import Path
from unittest import mock

from ctx_memory import connect, service
from helpers import TempDBCase

FAKE_OK = textwrap.dedent('''
    import json, sys
    for line in sys.stdin:
        msg = json.loads(line)
        if msg.get("method") == "initialize":
            out = {"jsonrpc": "2.0", "id": msg["id"], "result": {"protocolVersion": "2024-11-05", "capabilities": {}, "serverInfo": {"name": "ctx", "version": "1"}}}
        elif msg.get("method") == "tools/list":
            out = {"jsonrpc": "2.0", "id": msg["id"], "result": {"tools": [{"name": n} for n in ["import_conversation", "import_summary_conversation", "search_context", "load_context", "read_conversation_messages", "list_saved_context"]]}}
        else:
            continue
        print(json.dumps(out), flush=True)
''')
FAKE_ONE_TOOL = FAKE_OK.replace('"load_context", ', '')
FAKE_CRASH = "import sys\nprint('ModuleNotFoundError: No module named mcp', file=sys.stderr)\nsys.exit(1)\n"
FAKE_HANG = "import time\ntime.sleep(60)\n"
FAKE_NOISE = "print('hello, not json', flush=True)\n" + FAKE_OK


class SetupTextTests(TempDBCase):
    def test_vscode_config_matches_the_documented_shape(self):
        cfg = connect.vscode_config("C:\\CTX")["servers"]["ctx"]
        self.assertEqual(cfg, {"type": "stdio", "command": sys.executable, "args": ["-m", "ctx_memory.server"], "cwd": "C:\\CTX"})
        self.assertNotIn("cwd", connect.vscode_config()["servers"]["ctx"])
        json.dumps(connect.vscode_config("C:\\CTX"))  # serialisable, backslashes escaped correctly

    def test_db_override_is_carried_into_the_config(self):
        os.environ["CTX_DB_PATH"] = self.db
        self.addCleanup(os.environ.pop, "CTX_DB_PATH", None)
        self.assertEqual(connect.vscode_config()["servers"]["ctx"]["env"], {"CTX_DB_PATH": self.db})
        self.assertEqual(connect.generic_config()["mcpServers"]["ctx"]["env"], {"CTX_DB_PATH": self.db})

    def test_config_path_uses_dot_vscode(self):
        self.assertEqual(connect.vscode_config_path("C:\\CTX"), "C:\\CTX\\.vscode\\mcp.json")
        self.assertEqual(connect.vscode_config_path("C:\\CTX\\"), "C:\\CTX\\.vscode\\mcp.json")
        self.assertIn(".vscode", connect.vscode_config_path(None))

    def test_instructions_separate_the_three_ideas_and_promise_nothing_extra(self):
        text = connect.setup_instructions("C:\\CTX")
        self.assertIn("three separate steps", text)
        self.assertIn("other AI apps need their own connection", text)
        for tool in service.TOOL_NAMES:
            self.assertIn(tool, text)
        self.assertNotIn("automatically", text.lower().replace("does not", ""))


class ChatGPTSupportTests(TempDBCase):
    def test_chatgpt_installs_into_the_shared_codex_config_and_is_detected(self):
        with mock.patch.object(connect.Path, "home", return_value=Path(self.tmp)):
            result = connect.install_app_config("chatgpt")
            cfg = Path(self.tmp) / ".codex" / "config.toml"
            self.assertEqual(result["config_path"], str(cfg))
            self.assertEqual(connect.app_config_path("chatgpt"), cfg)
            text = cfg.read_text(encoding="utf-8")
            self.assertIn("[mcp_servers.ctx]", text)
            self.assertIn(f'cwd = "{Path(self.tmp)}"', text)
            self.assertIn("Work locally", result["restart"])
            with mock.patch.object(connect.shutil, "which", side_effect=lambda name: "/usr/bin/chatgpt" if name == "chatgpt" else None), \
                 mock.patch.object(connect, "_app_bundle_installed", return_value=False):
                states = {state["app"]: state for state in connect.client_states()}
        self.assertTrue(states["chatgpt"]["installed"])
        self.assertTrue(states["chatgpt"]["configured"])
        self.assertEqual(states["chatgpt"]["config_path"], str(cfg))


class PackagedServerTests(TempDBCase):
    def test_packaged_app_uses_bundled_ctx_server(self):
        with tempfile.TemporaryDirectory() as tmp:
            app_file = Path(tmp) / "CTX Memory"
            server = Path(tmp) / "ctx-server" / "ctx-server"
            server.parent.mkdir()
            server.write_text("", encoding="utf-8")
            with mock.patch.object(sys, "frozen", True, create=True), mock.patch.object(sys, "executable", str(app_file)):
                self.assertEqual(connect.server_command(), [str(server.resolve())])
                entry = connect.generic_config()["mcpServers"]["ctx"]
                self.assertEqual(entry["command"], str(server.resolve()))
                self.assertEqual(entry["args"], [])
                vscode = connect.vscode_config()["servers"]["ctx"]
                self.assertEqual((vscode["command"], vscode["args"]), (str(server.resolve()), []))


class ConfigCheckTests(TempDBCase):
    def write_cfg(self, text):
        os.makedirs(os.path.join(self.tmp, ".vscode"), exist_ok=True)
        with open(os.path.join(self.tmp, ".vscode", "mcp.json"), "w", encoding="utf-8") as f:
            f.write(text)

    def test_not_checked_without_a_folder(self):
        self.assertFalse(connect.check_configured("")["checked"])

    def test_missing_file_explains_the_dot(self):
        r = connect.check_configured(self.tmp)
        self.assertFalse(r["configured"])
        self.assertIn("with a dot", r["detail"])

    def test_detects_ctx_even_with_comments(self):
        self.write_cfg('{ // my servers\n "servers": { "memory": { "type": "stdio", "command": "%s", "args": ["-m", "ctx_memory.server"] /* ok */ } } }' % sys.executable.replace("\\", "\\\\"))
        r = connect.check_configured(self.tmp)
        self.assertTrue(r["configured"])
        self.assertEqual(r["server_name"], "memory")
        self.assertIsNone(r["command_warning"])

    def test_warns_when_python_path_does_not_exist(self):
        self.write_cfg(json.dumps({"servers": {"ctx": {"command": "C:\\\\nope\\\\python.exe" if os.name == "nt" else "/nope/python", "args": ["-m", "ctx_memory.server"]}}}))
        r = connect.check_configured(self.tmp)
        self.assertTrue(r["configured"])
        self.assertIn("does not exist", r["command_warning"])

    def test_other_servers_only_and_broken_json(self):
        self.write_cfg(json.dumps({"servers": {"other": {"command": "node", "args": ["x.js"]}}}))
        self.assertFalse(connect.check_configured(self.tmp)["configured"])
        self.write_cfg("{ not json")
        r = connect.check_configured(self.tmp)
        self.assertFalse(r["configured"])
        self.assertIn("could not be read", r["detail"])

    def test_jsonc_stripper_keeps_urls_in_strings(self):
        self.assertEqual(json.loads(connect.strip_jsonc('{"u": "http://a/b//c", /* x */ "n": 1 // y\n}')), {"u": "http://a/b//c", "n": 1})


class ProbeTests(TempDBCase):
    def script(self, code):
        path = os.path.join(self.tmp, "fake_server.py")
        with open(path, "w", encoding="utf-8") as f:
            f.write(code)
        return [sys.executable, path]

    def test_good_server_lists_tools(self):
        r = connect.probe_server(self.script(FAKE_OK), timeout=15)
        self.assertTrue(r["started"])
        self.assertIsNone(r["error"])
        self.assertEqual(r["tools"], list(service.TOOL_NAMES))

    def test_missing_tool_is_reported(self):
        r = connect.probe_server(self.script(FAKE_ONE_TOOL), timeout=15)
        self.assertTrue(r["started"])
        self.assertIn("load_context", r["error"])

    def test_crash_shows_start_up_error_not_success(self):
        r = connect.probe_server(self.script(FAKE_CRASH), timeout=15)
        self.assertFalse(r["started"])
        self.assertIn("No module named mcp", r["stderr"])
        self.assertIn("stopped right after it was launched (exit code 1)", r["error"])

    def test_hang_times_out(self):
        r = connect.probe_server(self.script(FAKE_HANG), timeout=1.5)
        self.assertFalse(r["started"])
        self.assertIn("did not answer within", r["error"])

    def test_command_that_cannot_launch(self):
        r = connect.probe_server([os.path.join(self.tmp, "no-such-program")], timeout=5)
        self.assertFalse(r["started"])
        self.assertIn("could not be launched", r["error"])

    def test_stray_non_json_output_is_ignored(self):
        r = connect.probe_server(self.script(FAKE_NOISE), timeout=15)
        self.assertTrue(r["started"] and not r["error"])
