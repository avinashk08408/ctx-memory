import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from ctx_memory import app


class AppLauncherTests(unittest.TestCase):
    def test_state_round_trip_and_matching_clear(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "app.json"
            app.write_state("http://127.0.0.1:9000/", path)
            self.assertEqual(app.read_state(path)["url"], "http://127.0.0.1:9000/")
            app.clear_state("http://127.0.0.1:9001/", path)
            self.assertTrue(path.exists())
            app.clear_state("http://127.0.0.1:9000/", path)
            self.assertFalse(path.exists())

    def test_browser_args_open_an_app_window(self):
        args = app.browser_args("/usr/bin/brave-browser", "http://127.0.0.1:9000/", Path("/tmp/ctx-profile"))
        self.assertEqual(args[0], "/usr/bin/brave-browser")
        self.assertIn("--app=http://127.0.0.1:9000/", args)
        self.assertIn("--user-data-dir=/tmp/ctx-profile", args)

    def test_browser_override_requires_an_existing_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            browser = Path(tmp) / "browser"
            browser.write_text("", encoding="utf-8")
            with mock.patch.dict(os.environ, {"CTX_APP_BROWSER": str(browser)}):
                self.assertEqual(app.find_app_browser(), str(browser))
            with mock.patch.dict(os.environ, {"CTX_APP_BROWSER": str(Path(tmp) / "missing")}):
                self.assertIsNone(app.find_app_browser())

    def test_server_ready_rejects_non_loopback_urls(self):
        self.assertFalse(app.server_ready("https://example.com/"))


if __name__ == "__main__":
    unittest.main()
