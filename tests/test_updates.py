import functools
import hashlib
import http.server
import io
import json
import os
import tarfile
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

from ctx_memory import updates


class VersionTests(unittest.TestCase):
    def test_newer_version_comparison(self):
        self.assertTrue(updates.is_newer("0.2.0", "0.1.0"))
        self.assertTrue(updates.is_newer("0.10.0", "0.9.9"))
        self.assertTrue(updates.is_newer("v1.0.0", "0.9.9"))
        self.assertFalse(updates.is_newer("0.1.0", "0.1.0"))
        self.assertFalse(updates.is_newer("0.0.9", "0.1.0"))
        self.assertFalse(updates.is_newer("0.2.0-beta.1", "0.2.0"))

    def test_missing_channel_is_reported(self):
        with mock.patch.dict(os.environ, {}, clear=True):
            info = updates.check_for_update(refresh=True)
        self.assertFalse(info["configured"])
        self.assertFalse(info["update_available"])
        self.assertIn("not configured", info["message"].lower())

    def test_packaged_build_uses_website_manifest_by_default(self):
        with mock.patch.dict(os.environ, {}, clear=True), mock.patch.object(updates.sys, "frozen", True, create=True):
            self.assertEqual(updates.manifest_url(), updates.DEFAULT_UPDATE_URL)
        with mock.patch.dict(os.environ, {}, clear=True):
            self.assertEqual(updates.manifest_url(), "")

    def test_explicit_update_url_overrides_default(self):
        with mock.patch.dict(os.environ, {updates.UPDATE_URL_ENV: "https://example.test/manifest.json"}, clear=True), \
             mock.patch.object(updates.sys, "frozen", True, create=True):
            self.assertEqual(updates.manifest_url(), "https://example.test/manifest.json")


class ReleaseFeedTests(unittest.TestCase):
    def setUp(self):
        updates._cache.clear()
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.web = self.root / "web"
        self.web.mkdir()
        self.bundle = self.root / "bundle"
        self.bundle.mkdir()

        app = self.bundle / "ctx-memory-9.9.9" / "CTX Memory"
        (app / "_internal").mkdir(parents=True)
        (app / "CTX Memory").write_text("#!/bin/sh\n", encoding="utf-8")
        (app / "_internal" / "marker.txt").write_text("new version", encoding="utf-8")
        archive = self.web / "ctx-memory-9.9.9-linux-x86_64.tar.gz"
        with tarfile.open(archive, "w:gz") as tar:
            tar.add(self.bundle / "ctx-memory-9.9.9", arcname="ctx-memory-9.9.9")
        self.sha = hashlib.sha256(archive.read_bytes()).hexdigest()
        self.size = archive.stat().st_size
        manifest = {
            "version": "9.9.9",
            "notes": "Test release",
            "platforms": {
                "linux": {
                    "file": archive.name,
                    "size": self.size,
                    "sha256": self.sha,
                }
            },
        }
        (self.web / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")

        class QuietHandler(http.server.SimpleHTTPRequestHandler):
            def log_message(self, fmt, *args):
                pass

        handler = functools.partial(QuietHandler, directory=str(self.web))
        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}/manifest.json"
        self.env = mock.patch.dict(os.environ, {
            updates.UPDATE_URL_ENV: self.url,
            "XDG_DATA_HOME": str(self.root / "data"),
        })
        self.env.start()
        self.addCleanup(self.env.stop)

    def test_manifest_detects_update_and_resolves_relative_asset(self):
        info = updates.check_for_update(refresh=True)
        self.assertTrue(info["configured"])
        self.assertTrue(info["update_available"])
        self.assertEqual(info["latest_version"], "9.9.9")
        self.assertEqual(info["release_notes"], "Test release")
        self.assertEqual(info["asset"]["name"], "ctx-memory-9.9.9-linux-x86_64.tar.gz")
        self.assertEqual(info["asset"]["size"], self.size)
        self.assertNotIn("_asset", info)
        self.assertNotIn("url", info["asset"])

    def test_stage_downloads_verifies_and_unpacks_update(self):
        internal = updates._check(refresh=True)
        target = self.root / "installed" / "CTX Memory"
        (target / "_internal").mkdir(parents=True)
        (target / "CTX Memory").write_text("old", encoding="utf-8")
        staged = updates._stage_linux_update(internal["_asset"], target)
        self.assertEqual((staged["new_dir"] / "CTX Memory").read_text(encoding="utf-8"), "#!/bin/sh\n")
        self.assertEqual((staged["new_dir"] / "_internal" / "marker.txt").read_text(encoding="utf-8"), "new version")
        script = staged["script"].read_text(encoding="utf-8")
        self.assertIn(str(target), script)
        self.assertIn("nohup", script)
        self.assertIn('rm -rf "$STAGING"', script)

    def test_bad_checksum_is_rejected(self):
        internal = updates._check(refresh=True)
        asset = dict(internal["_asset"])
        asset["sha256"] = "0" * 64
        target = self.root / "installed" / "CTX Memory"
        (target / "_internal").mkdir(parents=True)
        with self.assertRaises(updates.UpdateError) as caught:
            updates._stage_linux_update(asset, target)
        self.assertIn("checksum", caught.exception.message.lower())
        self.assertFalse(any(path.name.startswith(".ctx-memory-update") for path in target.parent.iterdir()) if target.parent.exists() else False)

    def test_apply_refuses_source_install(self):
        with self.assertRaises(updates.UpdateError) as caught:
            updates.apply_update()
        self.assertIn("source", caught.exception.message.lower())


class DashboardUpdateApiTests(unittest.TestCase):
    def test_update_endpoint_returns_public_info(self):
        from test_dashboard_api import DashboardCase
        case = DashboardCase()
        case.setUp()
        self.addCleanup(case.doCleanups)
        with mock.patch.object(updates, "check_for_update", return_value={
            "current_version": "0.1.0", "latest_version": "0.2.0", "update_available": True,
            "configured": True, "can_install": True, "install_kind": "standalone-linux",
            "install_reason": None, "message": "", "release_notes": "", "published_at": None,
            "asset": None, "error": None,
        }):
            status, data, _ = case.call("GET", "/api/update")
        self.assertEqual(status, 200)
        self.assertTrue(data["ok"])
        self.assertEqual(data["latest_version"], "0.2.0")
        self.assertTrue(data["update_available"])

    def test_unconfigured_update_endpoint_is_not_an_error(self):
        from test_dashboard_api import DashboardCase
        case = DashboardCase()
        case.setUp()
        self.addCleanup(case.doCleanups)
        with mock.patch.dict(os.environ, {}, clear=True), mock.patch.object(updates, "_cache", {}):
            status, data, _ = case.call("GET", "/api/update?refresh=1")
        self.assertEqual(status, 200)
        self.assertTrue(data["ok"])
        self.assertFalse(data["configured"])
        self.assertFalse(data["update_available"])
        self.assertIn("not configured", data["message"].lower())


if __name__ == "__main__":
    unittest.main()
