import contextlib
import io
import json
import os

from ctx_memory import db, importer, search_cli, service
from ctx_memory.errors import CTXError
from helpers import TempDBCase


def run(main, argv):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = main(argv)
    return code, out.getvalue(), err.getvalue()


class ImporterTests(TempDBCase):
    def write(self, name, data, mode="w", **kw):
        path = os.path.join(self.tmp, name)
        with open(path, mode, **kw) as f:
            f.write(data)
        return path

    def test_text_and_markdown_become_transcripts(self):
        for name in ("chat.txt", "notes.md"):
            path = self.write(name, f"We decided to use FTS5 for search in {name}.\nIt is fast.")
            [r] = importer.import_file(path, project_id="p", source="file", db_path=self.db)
            self.assertEqual((r["record_kind"], r["title"]), ("transcript", os.path.splitext(name)[0]))
        self.assertEqual(service.search_saved("p", "fts5", db_path=self.db)["result_count"], 2)

    def test_importing_identical_text_twice_replaces_instead_of_duplicating(self):
        path = self.write("same.txt", "Identical words about kittens.")
        [a] = importer.import_file(path, project_id="p", source="file", db_path=self.db)
        [b] = importer.import_file(path, project_id="p", source="file", db_path=self.db)
        self.assertEqual((a["status"], b["status"]), ("created", "updated"))
        self.assertEqual(service.search_saved("p", "kittens", db_path=self.db)["result_count"], 1)

    def test_ctx_json_keeps_messages_separate(self):
        data = {"title": "Planning", "source": "claude", "conversation_id": "abc",
                "messages": [{"role": "user", "content": "hello planning"}, {"role": "assistant", "content": "plan it"}]}
        [r] = importer.import_file(self.write("c.json", json.dumps(data)), project_id="p", source="x", db_path=self.db)
        self.assertEqual((r["record_kind"], r["saved_count"], r["source"], r["conversation_id"]), ("messages", 2, "claude", "abc"))

    def test_json_variants(self):
        many = {"conversations": [{"title": "A", "messages": [{"role": "user", "content": "one"}]},
                                   {"title": "B", "messages": [{"role": "user", "content": "two"}]}]}
        res = importer.import_file(self.write("m.json", json.dumps(many)), project_id="p", source="x", db_path=self.db)
        self.assertEqual([r["title"] for r in res], ["A", "B"])
        bare = [{"role": "user", "content": "just a list"}]
        [r] = importer.import_file(self.write("l.json", json.dumps(bare)), project_id="p", source="x", db_path=self.db)
        self.assertEqual(r["saved_count"], 1)

    def test_errors_are_specific_and_save_nothing(self):
        cases = {
            "pic.png": b"\x89PNG\r\n",
            "bad.json": b"{not json",
            "shape.json": b'{"hello": 1}',
            "empty.txt": b"   ",
            "binary.txt": b"abc\x00def",
            "noext": b"text",
        }
        for name, raw in cases.items():
            with self.subTest(name=name):
                path = self.write(name, raw, mode="wb")
                with self.assertRaises(CTXError):
                    importer.import_file(path, project_id="p", source="x", db_path=self.db)
        with self.assertRaises(CTXError):
            importer.import_file(os.path.join(self.tmp, "missing.txt"), project_id="p", source="x", db_path=self.db)
        conn = db.connect(self.db)
        self.assertEqual(db.totals(conn)["conversation_count"], 0)

    def test_encodings(self):
        self.assertEqual(importer.decode_bytes("héllo".encode("utf-8-sig")), "héllo")
        self.assertEqual(importer.decode_bytes("héllo".encode("utf-16")), "héllo")
        self.assertEqual(importer.decode_bytes("café".encode("cp1252")), "café")


class CliTests(TempDBCase):
    def test_import_then_search_end_to_end(self):
        path = os.path.join(self.tmp, "talk.txt")
        with open(path, "w", encoding="utf-8") as f:
            f.write("We picked PostgreSQL later but kept SQLite for the local tool.")
        code, out, err = run(importer.main, [path, "-p", "demo", "--db", self.db])
        self.assertEqual(code, 0, err)
        self.assertIn("Saved 'talk' in project 'demo'", out)
        self.assertIn(self.db, out)
        code, out, err = run(search_cli.main, ["sqlite", "local", "-p", "demo", "--db", self.db])
        self.assertEqual(code, 0, err)
        self.assertIn("not full transcripts", out)
        self.assertIn("talk", out)
        code, out, _ = run(search_cli.main, ["sqlite", "-p", "demo", "--db", self.db, "--json"])
        self.assertEqual(json.loads(out)["result_count"], 1)

    def test_failures_exit_nonzero_with_message(self):
        code, out, err = run(importer.main, [os.path.join(self.tmp, "nope.txt"), "-p", "demo", "--db", self.db])
        self.assertEqual(code, 1)
        self.assertIn("Not saved", err)
        self.assertEqual(out, "")
        code, _, err = run(search_cli.main, ["words", "--db", self.db])
        self.assertEqual(code, 1)
        self.assertIn("--project", err)
        code, out, _ = run(search_cli.main, ["--list-projects", "--db", self.db])
        self.assertEqual(code, 0)
        self.assertIn("Nothing is saved yet", out)

    def test_no_results_message(self):
        service.import_transcript("demo", "s", "", "T", "alpha beta", db_path=self.db)
        code, out, _ = run(search_cli.main, ["zzz", "-p", "demo", "--db", self.db])
        self.assertEqual(code, 0)
        self.assertIn("Nothing in this project matched", out)
