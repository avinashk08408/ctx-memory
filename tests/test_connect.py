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


class OpenCodeExtensionTests(TempDBCase):
    def test_extension_only_install_is_detected_and_configured(self):
        for editor_dir in (".vscode", ".cursor"):
            with self.subTest(editor_dir=editor_dir):
                home = Path(self.tmp) / editor_dir.replace(".", "")
                ext = home / editor_dir / "extensions" / "sst-dev.opencode-1.0.1"
                ext.mkdir(parents=True)
                config_home = home / ".config"
                with mock.patch.object(connect.Path, "home", return_value=home), \
                     mock.patch.object(connect.shutil, "which", return_value=None), \
                     mock.patch.object(connect, "_app_bundle_installed", return_value=False), \
                     mock.patch.dict(os.environ, {"XDG_CONFIG_HOME": str(config_home)}):
                    states = {state["app"]: state for state in connect.client_states()}
                    self.assertTrue(states["opencode"]["installed"])
                    result = connect.install_app_config("opencode")
                    cfg_path = config_home / "opencode" / "opencode.json"
                    self.assertEqual(result["config_path"], str(cfg_path))
                    cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
                    self.assertIn("ctx", cfg["mcp"]["servers"])
                    reloaded = {state["app"]: state for state in connect.client_states()}
                    self.assertTrue(reloaded["opencode"]["configured"])

    def test_unrelated_extensions_do_not_mark_opencode_installed(self):
        home = Path(self.tmp)
        ext = home / ".vscode" / "extensions" / "someone.other-extension-1.0.0"
        ext.mkdir(parents=True)
        with mock.patch.object(connect.Path, "home", return_value=home), \
             mock.patch.object(connect.shutil, "which", return_value=None), \
             mock.patch.object(connect, "_app_bundle_installed", return_value=False):
            states = {state["app"]: state for state in connect.client_states()}
        self.assertFalse(states["opencode"]["installed"])

    def test_vscode_connect_auto_configures_detected_ai_extensions(self):
        home = Path(self.tmp) / "home"
        workspace = Path(self.tmp) / "workspace"
        workspace.mkdir()
        for name in ("sst-dev.opencode-1.0.1", "anthropic.claude-code-2.0.0", "openai.chatgpt-1.0.0"):
            (home / ".vscode" / "extensions" / name).mkdir(parents=True)
        config_home = home / ".config"
        with mock.patch.object(connect.Path, "home", return_value=home), \
             mock.patch.object(connect.shutil, "which", return_value=None), \
             mock.patch.object(connect, "_app_bundle_installed", return_value=False), \
             mock.patch.dict(os.environ, {"XDG_CONFIG_HOME": str(config_home)}):
            result = connect.install_app_config("vscode", self.db, str(workspace))
            extensions = {item["app"]: item for item in result["extensions"]}
            self.assertEqual(set(extensions), {"opencode", "claude-code", "codex"})
            self.assertTrue(all(item["status"] == "connected" for item in extensions.values()))
            self.assertTrue((workspace / ".vscode" / "mcp.json").is_file())
            self.assertEqual(extensions["opencode"]["config_path"], str(config_home / "opencode" / "opencode.json"))
            self.assertIn("ctx", json.loads(Path(extensions["opencode"]["config_path"]).read_text(encoding="utf-8"))["mcp"]["servers"])
            self.assertTrue(Path(extensions["claude-code"]["config_path"]).is_file())
            self.assertTrue(Path(extensions["codex"]["config_path"]).is_file())
            states = {state["app"]: state for state in connect.client_states(str(workspace))}
            self.assertTrue(states["opencode"]["configured"])
            self.assertTrue(states["claude-code"]["configured"])
            self.assertTrue(states["codex"]["configured"])
            again = {item["app"]: item for item in connect.install_app_config("vscode", self.db, str(workspace))["extensions"]}
            self.assertTrue(all(item["status"] == "already_connected" for item in again.values()))

    def test_cursor_connect_only_auto_configures_cursor_extensions(self):
        home = Path(self.tmp) / "home"
        workspace = Path(self.tmp) / "workspace"
        workspace.mkdir()
        (home / ".cursor" / "extensions" / "sst-dev.opencode-1.0.1").mkdir(parents=True)
        (home / ".vscode" / "extensions" / "anthropic.claude-code-2.0.0").mkdir(parents=True)
        config_home = home / ".config"
        with mock.patch.object(connect.Path, "home", return_value=home), \
             mock.patch.object(connect.shutil, "which", return_value=None), \
             mock.patch.object(connect, "_app_bundle_installed", return_value=False), \
             mock.patch.dict(os.environ, {"XDG_CONFIG_HOME": str(config_home)}):
            result = connect.install_app_config("cursor", self.db, str(workspace))
            self.assertEqual([item["app"] for item in result["extensions"]], ["opencode"])
            self.assertFalse((home / ".claude.json").exists())
            cursor = json.loads((workspace / ".cursor" / "mcp.json").read_text(encoding="utf-8"))
            self.assertIn("ctx", cursor["mcpServers"])
            self.assertFalse((home / ".cursor" / "mcp.json").exists())


class EditorAIClientExtensionTests(TempDBCase):
    def test_vscode_connect_auto_configures_cline_roo_and_continue(self):
        home = Path(self.tmp) / "home"
        workspace = Path(self.tmp) / "workspace"
        workspace.mkdir(parents=True)
        for name in ("saoudrizwan.claude-dev-3.1.0", "rooveterinaryinc.roo-cline-3.2.0", "continue.continue-1.4.0"):
            (home / ".vscode" / "extensions" / name).mkdir(parents=True)
        config_home = home / ".config"
        with mock.patch.object(connect.Path, "home", return_value=home), \
             mock.patch.object(connect.shutil, "which", return_value=None), \
             mock.patch.object(connect, "_app_bundle_installed", return_value=False), \
             mock.patch.dict(os.environ, {"XDG_CONFIG_HOME": str(config_home), "CLINE_MCP_SETTINGS_PATH": ""}):
            result = connect.install_app_config("vscode", self.db, str(workspace))
            extensions = {item["app"]: item for item in result["extensions"]}
            self.assertEqual(set(extensions), {"cline", "roo-code", "continue"})
            self.assertTrue(all(item["status"] == "connected" for item in extensions.values()))
            cline = json.loads(Path(extensions["cline"]["config_path"]).read_text(encoding="utf-8"))
            roo = json.loads((workspace / ".roo" / "mcp.json").read_text(encoding="utf-8"))
            cont = json.loads((workspace / ".continue" / "mcpServers" / "ctx.json").read_text(encoding="utf-8"))
            for cfg in (cline, roo, cont):
                entry = cfg["mcpServers"]["ctx"]
                self.assertIn("ctx", json.dumps(entry))
                self.assertTrue(entry["command"])
            states = {state["app"]: state for state in connect.client_states(str(workspace))}
            for app in ("cline", "roo-code", "continue"):
                self.assertTrue(states[app]["installed"], app)
                self.assertTrue(states[app]["configured"], app)
            again = {item["app"]: item for item in connect.install_app_config("vscode", self.db, str(workspace))["extensions"]}
            self.assertTrue(all(item["status"] == "already_connected" for item in again.values()))

    def test_cline_legacy_global_storage_config_is_reused(self):
        home = Path(self.tmp) / "home"
        legacy = home / ".config" / "Code" / "User" / "globalStorage" / "saoudrizwan.claude-dev" / "settings" / "cline_mcp_settings.json"
        legacy.parent.mkdir(parents=True)
        legacy.write_text('{"mcpServers": {}}', encoding="utf-8")
        with mock.patch.object(connect.Path, "home", return_value=home), \
             mock.patch.dict(os.environ, {"XDG_CONFIG_HOME": str(home / ".config"), "CLINE_MCP_SETTINGS_PATH": ""}):
            result = connect.install_app_config("cline")
            self.assertEqual(result["config_path"], str(legacy))
            self.assertIn("ctx", json.loads(legacy.read_text(encoding="utf-8"))["mcpServers"])

    def test_continue_needs_workspace_for_standalone_config(self):
        self.assertEqual(connect.app_config_path("continue", "/tmp/work"), Path("/tmp/work/.continue/mcpServers/ctx.json"))
        with self.assertRaises(ValueError):
            connect.app_config_path("continue")

    def test_zed_connect_scans_zed_extensions(self):
        home = Path(self.tmp) / "home"
        workspace = Path(self.tmp) / "workspace"
        workspace.mkdir()
        data_home = home / ".local" / "share"
        config_home = home / ".config"
        for name in ("opencode", "cline"):
            (data_home / "zed" / "extensions" / "installed" / name).mkdir(parents=True)
        with mock.patch.object(connect.Path, "home", return_value=home), \
             mock.patch.object(connect.shutil, "which", return_value=None), \
             mock.patch.object(connect, "_app_bundle_installed", return_value=False), \
             mock.patch.dict(os.environ, {"XDG_DATA_HOME": str(data_home), "XDG_CONFIG_HOME": str(config_home),
                                          "CLINE_MCP_SETTINGS_PATH": ""}):
            states = {state["app"]: state for state in connect.client_states(str(workspace))}
            self.assertTrue(states["opencode"]["installed"])
            self.assertTrue(states["cline"]["installed"])
            result = connect.install_app_config("zed", self.db, str(workspace))
            extensions = {item["app"]: item for item in result["extensions"]}
            self.assertEqual(set(extensions), {"opencode", "cline"})
            self.assertTrue(all(item["status"] == "connected" for item in extensions.values()))
            zed = json.loads((workspace / ".zed" / "settings.json").read_text(encoding="utf-8"))
            self.assertIn("ctx", zed["context_servers"])
            self.assertFalse((config_home / "zed" / "settings.json").exists())
            self.assertTrue(Path(extensions["opencode"]["config_path"]).is_file())
            self.assertTrue(Path(extensions["cline"]["config_path"]).is_file())


class WorkspaceScopedEditorTests(TempDBCase):
    def test_cursor_workspace_config_is_per_folder_and_removes_global_ctx(self):
        home = Path(self.tmp) / "home"
        workspace_a = Path(self.tmp) / "workspace-a"
        workspace_b = Path(self.tmp) / "workspace-b"
        workspace_a.mkdir()
        workspace_b.mkdir()
        global_cfg = home / ".cursor" / "mcp.json"
        global_cfg.parent.mkdir(parents=True)
        global_cfg.write_text(json.dumps({"mcpServers": {"ctx": {"command": "old"}, "other": {"command": "keep"}}}), encoding="utf-8")
        with mock.patch.object(connect.Path, "home", return_value=home):
            with self.assertRaises(ValueError):
                connect.install_app_config("cursor", self.db)
            result = connect.install_app_config("cursor", self.db, str(workspace_a))
            self.assertEqual(result["config_path"], str(workspace_a / ".cursor" / "mcp.json"))
            self.assertIn("ctx", json.loads((workspace_a / ".cursor" / "mcp.json").read_text(encoding="utf-8"))["mcpServers"])
            self.assertFalse((workspace_b / ".cursor" / "mcp.json").exists())
            global_data = json.loads(global_cfg.read_text(encoding="utf-8"))
            self.assertNotIn("ctx", global_data["mcpServers"])
            self.assertIn("other", global_data["mcpServers"])
            self.assertTrue((home / ".cursor" / "mcp.json.bak").is_file())
            states = {item["app"]: item for item in connect.client_states(str(workspace_a))}
            self.assertTrue(states["cursor"]["configured"])
            states_b = {item["app"]: item for item in connect.client_states(str(workspace_b))}
            self.assertFalse(states_b["cursor"]["configured"])

    def test_zed_workspace_config_is_per_folder_and_removes_global_ctx(self):
        home = Path(self.tmp) / "home"
        workspace_a = Path(self.tmp) / "workspace-a"
        workspace_b = Path(self.tmp) / "workspace-b"
        workspace_a.mkdir()
        workspace_b.mkdir()
        config_home = home / ".config"
        global_cfg = config_home / "zed" / "settings.json"
        global_cfg.parent.mkdir(parents=True)
        global_cfg.write_text(json.dumps({"theme": "One Dark", "context_servers": {"ctx": {"command": "old"}, "keep": {"command": "other"}}}), encoding="utf-8")
        with mock.patch.object(connect.Path, "home", return_value=home), \
             mock.patch.dict(os.environ, {"XDG_CONFIG_HOME": str(config_home)}):
            with self.assertRaises(ValueError):
                connect.install_app_config("zed", self.db)
            result = connect.install_app_config("zed", self.db, str(workspace_a))
            self.assertEqual(result["config_path"], str(workspace_a / ".zed" / "settings.json"))
            self.assertIn("ctx", json.loads((workspace_a / ".zed" / "settings.json").read_text(encoding="utf-8"))["context_servers"])
            self.assertFalse((workspace_b / ".zed" / "settings.json").exists())
            global_data = json.loads(global_cfg.read_text(encoding="utf-8"))
            self.assertEqual(global_data["theme"], "One Dark")
            self.assertNotIn("ctx", global_data["context_servers"])
            self.assertIn("keep", global_data["context_servers"])
            states = {item["app"]: item for item in connect.client_states(str(workspace_a))}
            self.assertTrue(states["zed"]["configured"])
            states_b = {item["app"]: item for item in connect.client_states(str(workspace_b))}
            self.assertFalse(states_b["zed"]["configured"])
            no_workspace = {item["app"]: item for item in connect.client_states()}
            self.assertFalse(no_workspace["zed"]["configured"])
            self.assertFalse(no_workspace["cursor"]["configured"])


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
