"""The MCP wrapper is tested against a stand-in for the 'mcp' package, which may not be installed
where the tests run. The real SDK is exercised by the launch test on the Connect page."""

import contextlib
import inspect
import io
import os
import sys
import types
import unittest

from ctx_memory import access, db, server, service
from ctx_memory.errors import CTXError
from helpers import TempDBCase

SECTION_ARGS = {k: f"{k} text" for k, _ in service.SECTIONS}


class FakeContext:
    """Looks like the MCP Context: ctx.session.client_params.clientInfo.name"""

    def __init__(self, name):
        info = types.SimpleNamespace(name=name)
        self.session = types.SimpleNamespace(client_params=types.SimpleNamespace(clientInfo=info))


class FakeFastMCP:
    def __init__(self, name, instructions=None):
        self.name, self.instructions, self.tools = name, instructions, {}

    def tool(self):
        def register(fn):
            self.tools[fn.__name__] = fn
            return fn
        return register

    def run(self):
        pass


class ServerTests(TempDBCase):
    def setUp(self):
        super().setUp()
        mods = {n: types.ModuleType(n) for n in ("mcp", "mcp.server", "mcp.server.fastmcp")}
        mods["mcp.server.fastmcp"].FastMCP = FakeFastMCP
        mods["mcp.server.fastmcp"].Context = FakeContext
        self.patched = {k: sys.modules.get(k) for k in mods}
        sys.modules.update(mods)
        self.addCleanup(self.restore)
        os.environ["CTX_DB_PATH"] = self.db
        self.addCleanup(os.environ.pop, "CTX_DB_PATH", None)
        os.environ.pop("CTX_APP_APPROVAL", None)
        self.addCleanup(os.environ.pop, "CTX_APP_APPROVAL", None)
        self.mcp = server.create_server()
        self.t = self.mcp.tools
        self.app = FakeContext("Visual Studio Code")

    def restore(self):
        for k, v in self.patched.items():
            if v is None:
                sys.modules.pop(k, None)
            else:
                sys.modules[k] = v

    def allow(self, name="Visual Studio Code"):
        conn = db.connect(self.db)
        db.set_app_status(conn, name, "allowed")
        conn.close()

    def test_exactly_the_documented_tools(self):
        self.assertEqual(sorted(self.t), sorted(service.TOOL_NAMES))
        self.assertEqual(self.mcp.name, "ctx")

    def test_summary_tool_has_a_parameter_for_every_section(self):
        params = inspect.signature(self.t["import_summary_conversation"]).parameters
        for key, _ in service.SECTIONS:
            self.assertIn(key, params)
        doc = self.t["import_summary_conversation"].__doc__
        self.assertIn("Do not invent", doc)
        self.assertIn("Not discussed", doc)

    def test_docstrings_state_the_limits_the_ai_will_read(self):
        self.assertIn("ONLY the messages", self.t["import_conversation"].__doc__)
        self.assertIn("not full transcripts", self.t["search_context"].__doc__)
        self.assertIn("nothing is copied to the clipboard", self.t["load_context"].__doc__)

    def test_unapproved_app_is_refused_and_recorded_as_waiting(self):
        with self.assertRaises(CTXError) as cm:
            self.t["load_context"](self.app, "demo")
        self.assertIn("Waiting for your approval", cm.exception.message)
        self.assertIn("Visual Studio Code", cm.exception.message)
        conn = db.connect(self.db)
        self.assertEqual([(a["name"], a["status"], a["last_tool"]) for a in db.list_apps(conn)],
                         [("Visual Studio Code", "pending", "load_context")])
        self.assertEqual(db.totals(conn)["conversation_count"], 0)

    def test_nothing_is_saved_while_waiting_for_approval(self):
        with self.assertRaises(CTXError):
            self.t["import_summary_conversation"](self.app, "demo", "claude", "Plan", conversation_id="", **SECTION_ARGS)
        self.assertEqual(db.totals(db.connect(self.db))["conversation_count"], 0)

    def test_full_flow_plan_in_one_app_continue_in_another(self):
        self.allow("claude-ai")
        self.allow("chatgpt")
        planner, builder = FakeContext("claude-ai"), FakeContext("chatgpt")
        saved = self.t["import_summary_conversation"](planner, "astra", "Claude Opus", "Astra plan", conversation_id="", **SECTION_ARGS)
        self.assertEqual((saved["saved_count"], saved["record_kind"]), (10, "summary"))
        listed = self.t["list_saved_context"](builder, "")
        self.assertEqual(listed["projects"][0]["project_id"], "astra")
        loaded = self.t["load_context"](builder, "astra")
        self.assertIn("## Tech stack\ntech_stack text", loaded["text"])
        self.assertIn("Astra plan", loaded["title"])
        self.assertIn("incomplete or out of date", loaded["note"])
        found = self.t["search_context"](builder, "astra", "tech_stack")
        self.assertNotIn("excerpt_parts", found["results"][0])

    def test_blocked_app_stays_blocked(self):
        conn = db.connect(self.db)
        db.set_app_status(conn, "Visual Studio Code", "denied")
        with self.assertRaises(CTXError) as cm:
            self.t["list_saved_context"](self.app, "")
        self.assertIn("blocked", cm.exception.message)

    def test_incomplete_summary_is_rejected_not_half_saved(self):
        self.allow()
        args = dict(SECTION_ARGS, tech_stack="   ")
        with self.assertRaises(CTXError) as cm:
            self.t["import_summary_conversation"](self.app, "demo", "claude", "Plan", conversation_id="", **args)
        self.assertIn("tech_stack", cm.exception.message)
        self.assertEqual(db.totals(db.connect(self.db))["conversation_count"], 0)

    def test_approval_can_be_switched_off(self):
        os.environ["CTX_APP_APPROVAL"] = "off"
        self.t["import_conversation"](self.app, "demo", "vscode", "c", "T", [{"role": "user", "content": "hi there"}])
        self.assertEqual(db.totals(db.connect(self.db))["conversation_count"], 1)

    def test_app_with_no_name_is_one_unknown_app(self):
        broken = types.SimpleNamespace(session=None)
        self.assertEqual(server.client_name(broken), "unknown app")
        self.assertEqual(server.client_name(FakeContext("  Cursor\n ")), "Cursor")
        self.assertEqual(server.client_name(FakeContext("")), "unknown app")

    def test_main_runs_the_server_on_stdio(self):
        ran = []
        original = FakeFastMCP.run
        FakeFastMCP.run = lambda self: ran.append(True)
        self.addCleanup(setattr, FakeFastMCP, "run", original)
        server.main()
        self.assertEqual(ran, [True])


class MissingPackageTests(unittest.TestCase):
    def test_clear_message_on_stderr_when_mcp_is_missing(self):
        saved = {k: sys.modules.pop(k) for k in list(sys.modules) if k == "mcp" or k.startswith("mcp.")}
        sys.modules["mcp"] = None  # makes `import mcp...` raise ImportError
        try:
            err = io.StringIO()
            with contextlib.redirect_stderr(err), self.assertRaises(SystemExit) as cm:
                server.main()
            self.assertEqual(cm.exception.code, 1)
            self.assertIn("needs the 'mcp' package", err.getvalue())
        finally:
            sys.modules.pop("mcp", None)
            sys.modules.update(saved)


class AccessCliTests(TempDBCase):
    def test_list_allow_deny_forget(self):
        def run(*argv):
            out, err = io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                code = access.main([*argv, "--db", self.db])
            return code, out.getvalue(), err.getvalue()
        os.environ.pop("CTX_APP_APPROVAL", None)
        self.assertIn("No app has called CTX yet", run("list")[1])
        with self.assertRaises(CTXError):
            access.require("ChatGPT", "load_context", self.db)
        self.assertIn("pending  ChatGPT", run("list")[1])
        self.assertEqual(run("allow", "ChatGPT")[0], 0)
        self.assertEqual(access.require("ChatGPT", "load_context", self.db), "ChatGPT")
        self.assertEqual(run("deny", "ChatGPT")[0], 0)
        with self.assertRaises(CTXError):
            access.require("ChatGPT", "load_context", self.db)
        self.assertEqual(run("forget", "ChatGPT")[0], 0)
        self.assertEqual(run("forget", "ChatGPT")[0], 1)


class ConversationHandoffServerTests(ServerTests):
    def test_full_and_budgeted_conversation_handoff_tools(self):
        self.allow("claude-ai")
        self.allow("opencode")
        saver, loader = FakeContext("claude-ai"), FakeContext("opencode")
        messages = []
        for i in range(1, 21):
            message = {"role": "user" if i % 2 else "assistant", "content": f"turn-{i} " + "y" * 250}
            if i == 12:
                message["interrupted"] = True
            messages.append(message)
        saved = self.t["import_conversation"](saver, "demo", "claude-ai", "conv-9", "Full chat", messages)
        self.assertEqual((saved["record_kind"], saved["saved_count"]), ("messages", 20))
        full = self.t["load_context"](loader, "demo", mode="full")
        self.assertEqual((full["handoff_mode"], full["included_messages"]), ("full", 20))
        budgeted = self.t["load_context"](loader, "demo", mode="budgeted", budget_chars=3000)
        self.assertEqual(budgeted["handoff_mode"], "budgeted")
        self.assertGreater(budgeted["omitted_messages"], 0)
        self.assertLessEqual(len(budgeted["text"]), 3000)
        read = self.t["read_conversation_messages"](loader, "demo", start=1, limit=20)
        self.assertEqual((read["total_messages"], read["returned_count"], read["has_more"]), (20, 20, False))
        self.assertTrue(read["messages"][11]["interrupted"])
        self.assertIn("budgeted", self.t["load_context"].__doc__.lower())
        self.assertIn("read_conversation_messages", self.t["load_context"].__doc__)
        self.assertIn("interrupted", self.t["import_conversation"].__doc__)

    def test_read_tool_requires_approval(self):
        other = FakeContext("Unapproved Reader")
        with self.assertRaises(CTXError) as cm:
            self.t["read_conversation_messages"](other, "demo")
        self.assertIn("Waiting for your approval", cm.exception.message)
