import os
import shutil
import tempfile
import unittest


class TempDBCase(unittest.TestCase):
    """Gives every test its own empty database file, never the real one."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="ctx-test-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.db = os.path.join(self.tmp, "ctx.sqlite3")
        saved = os.environ.pop("CTX_DB_PATH", None)
        if saved is not None:
            self.addCleanup(os.environ.__setitem__, "CTX_DB_PATH", saved)
