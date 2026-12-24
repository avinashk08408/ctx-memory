import re
import shutil
import subprocess
import unittest
from pathlib import Path

STATIC = Path(__file__).parent.parent / "src" / "ctx_memory" / "static"
JS = (STATIC / "app.js").read_text(encoding="utf-8")
HTML = (STATIC / "index.html").read_text(encoding="utf-8")
CSS = (STATIC / "app.css").read_text(encoding="utf-8")


class FrontendTests(unittest.TestCase):
    def test_user_text_never_goes_through_html_parsing(self):
        for banned in ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write", "eval(", "new Function"):
            self.assertNotIn(banned, JS, banned)

    def test_page_only_loads_local_assets(self):
        urls = re.findall(r'(?:src|href)="([^"#][^"]*)"', HTML)
        for url in urls:
            self.assertTrue(url.startswith("/"), url)
        self.assertNotIn("http://", HTML.replace("http://www.w3.org", ""))
        self.assertNotIn("https://", HTML)

    def test_every_nav_link_has_a_view(self):
        for route in re.findall(r'data-route="(\w+)"', HTML):
            self.assertRegex(JS, rf"views\.{route}\s*=", route)

    def test_plain_language_labels_present(self):
        for label in ("Import chat text", "Search saved context", "Connect an AI app", "Copy setup instructions"):
            self.assertIn(label, HTML + JS)

    def test_honest_limits_are_stated(self):
        for phrase in ("does not read your chat history", "not complete conversations", "Only your AI app knows",
                       "Connecting VS Code does not connect any other app"):
            self.assertIn(phrase, JS)


    def test_help_guide_covers_setup_and_handoff(self):
        for phrase in ("views.help", "Help & guide", "Connect an AI app", "Save context",
                       "Transfer context", "Use the dashboard", "Manual MCP connection without the dashboard",
                       "import_summary_conversation", "import_conversation", "load_context"):
            self.assertIn(phrase, JS)

    def test_copy_only_reports_success_after_the_browser_confirms(self):
        self.assertRegex(JS, r"await copyText\(getText\(\)\);\s*status\.textContent = \"Copied")

    def test_dashboard_update_and_notification_center_controls(self):
        for phrase in ("Check for updates", "Install latest version", "/api/update/apply", "notification-panel",
                       "notifications.v1", "toastTimer = window.setTimeout(hideToast, 5000)",
                       "No update is available", "You have the current version installed: CTX ",
                       "older update service"):
            self.assertIn(phrase, JS + HTML)
        self.assertNotIn("No update feed is configured", JS)
        self.assertNotIn("refresh(false);", JS)
        self.assertIn('class: "row update-actions" }, checkBtn, out, installBtn', JS)
        self.assertIn('"aria-live": "polite", hidden: true', JS)
        self.assertIn('aria-expanded="true"', CSS)
        self.assertIn(".notification-panel", CSS)

    def test_notification_button_only_changes_to_blue_when_open(self):
        self.assertNotIn(".icon-button:hover", CSS)
        self.assertNotIn("button:hover:not(:disabled)", CSS)
        self.assertIn("button:not(.icon-button):hover:not(:disabled)", CSS)
        self.assertNotIn("filter: blur(.35px)", CSS)
        self.assertRegex(CSS, r'\.icon-button\[aria-expanded="true"\] \{[^}]*background: var\(--accent\)')

    def test_status_page_keeps_ctx_on_this_computer_section(self):
        self.assertRegex(JS, r'root\.append\(sectionHead\("CTX on this computer", "Runtime and storage details"\),\s*el\("section"')
        self.assertIn('el("dt", { text: "Database state" })', JS)
        self.assertIn('el("dt", { text: "Updates" })', JS)

    def test_dark_topbar_uses_theme_surface(self):
        self.assertNotIn("background: rgba(255,255,255,.94)", CSS)
        self.assertRegex(CSS, r"\.topbar \{[^}]*background: var\(--surface\)")
        self.assertIn('html[data-theme="dark"] .topbar', CSS)

    def test_sidebar_footer_card_is_removed(self):
        self.assertNotIn("side-foot", HTML + CSS)
        self.assertNotIn("Stored on this computer", HTML)

    @unittest.skipUnless(shutil.which("node"), "node is not installed")
    def test_javascript_parses(self):
        done = subprocess.run(["node", "--check", str(STATIC / "app.js")], capture_output=True, text=True)
        self.assertEqual(done.returncode, 0, done.stderr)
