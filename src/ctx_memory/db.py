"""SQLite storage with FTS5 keyword search.

Tables:
  conversations  one row per saved conversation or transcript
  messages       the saved passages (chat messages, or chunks of a transcript)
  messages_fts   the search index; its rowid is messages.id
"""

from __future__ import annotations

import contextlib
import os
import re
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator, Sequence

from .errors import CTXError, NotFoundError
from .paths import database_path, default_data_dir

SCHEMA_VERSION = 3
MARK_START = "\x01"
MARK_END = "\x02"

SCHEMA = """
CREATE TABLE IF NOT EXISTS conversations (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id  TEXT NOT NULL,
    source      TEXT NOT NULL,
    external_id TEXT NOT NULL,
    title       TEXT NOT NULL,
    kind        TEXT NOT NULL DEFAULT 'messages',
    created_at  TEXT NOT NULL,
    updated_at  TEXT NOT NULL,
    UNIQUE (project_id, source, external_id)
);
CREATE INDEX IF NOT EXISTS idx_conversations_project
    ON conversations (project_id, updated_at DESC);
CREATE TABLE IF NOT EXISTS messages (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    conversation_id INTEGER NOT NULL REFERENCES conversations (id) ON DELETE CASCADE,
    position        INTEGER NOT NULL,
    role            TEXT NOT NULL,
    content         TEXT NOT NULL,
    interrupted     INTEGER NOT NULL DEFAULT 0,
    important       INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_messages_conversation
    ON messages (conversation_id, position);
CREATE TABLE IF NOT EXISTS apps (
    name       TEXT PRIMARY KEY,
    status     TEXT NOT NULL DEFAULT 'pending',
    first_seen TEXT NOT NULL,
    last_seen  TEXT NOT NULL,
    last_tool  TEXT NOT NULL DEFAULT ''
);
CREATE VIRTUAL TABLE IF NOT EXISTS messages_fts USING fts5(
    content, title, tokenize = 'unicode61 remove_diacritics 2'
);
"""

_STOP_WORDS = frozenset(
    "a an and are as at be but by for from how i in is it its me my of on or so "
    "that the this to was we what when where which who why with you your".split()
)
_TOKEN = re.compile(r"[^\W_]+", re.UNICODE)


def utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def connect(path: str | Path | None = None) -> sqlite3.Connection:
    db = Path(path) if path else database_path()
    try:
        db.parent.mkdir(parents=True, exist_ok=True)
        if os.name != "nt" and db.parent == default_data_dir():
            db.parent.chmod(0o700)
        conn = sqlite3.connect(str(db), timeout=15, isolation_level=None)
    except (OSError, sqlite3.Error) as exc:
        raise CTXError(f"CTX could not open its database at {db}. Details: {exc}") from exc
    conn.row_factory = sqlite3.Row
    try:
        conn.execute("PRAGMA foreign_keys = ON")
        try:
            conn.execute("PRAGMA journal_mode = WAL")
        except sqlite3.DatabaseError:
            pass  # some folders (network drives) do not allow it; the default mode works
        _init_schema(conn)
        if os.name != "nt":
            for private_file in (db, Path(str(db) + "-wal"), Path(str(db) + "-shm")):
                if private_file.exists():
                    private_file.chmod(0o600)
    except CTXError:
        conn.close()
        raise
    except sqlite3.Error as exc:
        conn.close()
        raise CTXError(f"CTX could not prepare its database at {db}. Details: {exc}") from exc
    return conn


def _init_schema(conn: sqlite3.Connection) -> None:
    version = conn.execute("PRAGMA user_version").fetchone()[0]
    if version > SCHEMA_VERSION:
        raise CTXError(
            "This database was created by a newer version of CTX. "
            "Update CTX (python -m pip install -e .) before using it."
        )
    if version < SCHEMA_VERSION:
        try:
            conn.executescript(SCHEMA)
        except sqlite3.OperationalError as exc:
            if "fts5" in str(exc).lower():
                raise CTXError(
                    "This copy of Python's SQLite does not include FTS5 search, which CTX needs. "
                    "Install the official Python from python.org (3.11 or newer) and try again."
                ) from exc
            raise
        columns = {r[1] for r in conn.execute("PRAGMA table_info(messages)")}
        if "interrupted" not in columns:
            conn.execute("ALTER TABLE messages ADD COLUMN interrupted INTEGER NOT NULL DEFAULT 0")
        if "important" not in columns:
            conn.execute("ALTER TABLE messages ADD COLUMN important INTEGER NOT NULL DEFAULT 0")
        conn.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")


@contextlib.contextmanager
def transaction(conn: sqlite3.Connection) -> Iterator[None]:
    conn.execute("BEGIN IMMEDIATE")
    try:
        yield
    except BaseException:
        conn.execute("ROLLBACK")
        raise
    else:
        conn.execute("COMMIT")


def save_conversation(
    conn: sqlite3.Connection,
    *,
    project_id: str,
    source: str,
    external_id: str,
    title: str,
    kind: str,
    rows: Sequence[tuple[Any, ...]],
) -> dict[str, Any]:
    """Create or replace one conversation.

    `rows` holds (role, content) or (role, content, interrupted, important) entries.
    """
    now = utc_now()
    with transaction(conn):
        existing = conn.execute(
            "SELECT id FROM conversations WHERE project_id=? AND source=? AND external_id=?",
            (project_id, source, external_id),
        ).fetchone()
        if existing:
            record_id = existing["id"]
            status = "updated"
            _remove_messages(conn, record_id)
            conn.execute(
                "UPDATE conversations SET title=?, kind=?, updated_at=? WHERE id=?",
                (title, kind, now, record_id),
            )
        else:
            status = "created"
            cur = conn.execute(
                "INSERT INTO conversations (project_id, source, external_id, title, kind, "
                "created_at, updated_at) VALUES (?,?,?,?,?,?,?)",
                (project_id, source, external_id, title, kind, now, now),
            )
            record_id = cur.lastrowid
        for position, row in enumerate(rows):
            role, content = row[0], row[1]
            interrupted = bool(row[2]) if len(row) > 2 else False
            important = bool(row[3]) if len(row) > 3 else False
            cur = conn.execute(
                "INSERT INTO messages (conversation_id, position, role, content, interrupted, important) "
                "VALUES (?,?,?,?,?,?)",
                (record_id, position, role, content, int(interrupted), int(important)),
            )
            conn.execute(
                "INSERT INTO messages_fts (rowid, content, title) VALUES (?,?,?)",
                (cur.lastrowid, content, title),
            )
    return {"record_id": record_id, "status": status, "saved_at": now}


def _remove_messages(conn: sqlite3.Connection, record_id: int) -> None:
    conn.execute(
        "DELETE FROM messages_fts WHERE rowid IN (SELECT id FROM messages WHERE conversation_id=?)",
        (record_id,),
    )
    conn.execute("DELETE FROM messages WHERE conversation_id=?", (record_id,))


def delete_conversation(conn: sqlite3.Connection, record_id: int) -> None:
    with transaction(conn):
        row = conn.execute("SELECT id FROM conversations WHERE id=?", (record_id,)).fetchone()
        if not row:
            raise NotFoundError("That saved conversation no longer exists.")
        _remove_messages(conn, record_id)
        conn.execute("DELETE FROM conversations WHERE id=?", (record_id,))


def delete_project(conn: sqlite3.Connection, project_id: str) -> int:
    with transaction(conn):
        ids = [
            r["id"]
            for r in conn.execute("SELECT id FROM conversations WHERE project_id=?", (project_id,))
        ]
        if not ids:
            raise NotFoundError(f"There is no saved project named '{project_id}'.")
        for record_id in ids:
            _remove_messages(conn, record_id)
        conn.execute("DELETE FROM conversations WHERE project_id=?", (project_id,))
    return len(ids)


def list_projects(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    rows = conn.execute(
        """
        SELECT c.project_id AS project_id,
               COUNT(*) AS conversation_count,
               COALESCE(SUM(mc.n), 0) AS passage_count,
               MAX(c.updated_at) AS last_saved
        FROM conversations c
        LEFT JOIN (SELECT conversation_id, COUNT(*) AS n FROM messages GROUP BY conversation_id) mc
               ON mc.conversation_id = c.id
        GROUP BY c.project_id
        ORDER BY last_saved DESC, c.project_id
        """
    ).fetchall()
    return [dict(r) for r in rows]


def list_conversations(
    conn: sqlite3.Connection, project_id: str | None = None, limit: int = 100, offset: int = 0
) -> list[dict[str, Any]]:
    sql = (
        "SELECT c.id AS record_id, c.project_id, c.source, c.external_id AS conversation_id, "
        "c.title, c.kind, c.created_at, c.updated_at, "
        "(SELECT COUNT(*) FROM messages m WHERE m.conversation_id=c.id) AS passage_count "
        "FROM conversations c"
    )
    args: list[Any] = []
    if project_id:
        sql += " WHERE c.project_id=?"
        args.append(project_id)
    sql += " ORDER BY c.updated_at DESC, c.id DESC LIMIT ? OFFSET ?"
    args += [limit, offset]
    return [dict(r) for r in conn.execute(sql, args)]


def get_conversation(conn: sqlite3.Connection, record_id: int) -> dict[str, Any]:
    row = conn.execute(
        "SELECT c.id AS record_id, c.project_id, c.source, c.external_id AS conversation_id, "
        "c.title, c.kind, c.created_at, c.updated_at FROM conversations c WHERE c.id=?",
        (record_id,),
    ).fetchone()
    if not row:
        raise NotFoundError("That saved conversation no longer exists.")
    data = dict(row)
    data["messages"] = []
    for m in conn.execute(
        "SELECT position, role, content, interrupted, important FROM messages "
        "WHERE conversation_id=? ORDER BY position",
        (record_id,),
    ):
        item = dict(m)
        item["interrupted"] = bool(item["interrupted"])
        item["important"] = bool(item["important"])
        data["messages"].append(item)
    return data


def totals(conn: sqlite3.Connection) -> dict[str, int]:
    return {
        "project_count": conn.execute("SELECT COUNT(DISTINCT project_id) FROM conversations").fetchone()[0],
        "conversation_count": conn.execute("SELECT COUNT(*) FROM conversations").fetchone()[0],
        "passage_count": conn.execute("SELECT COUNT(*) FROM messages").fetchone()[0],
    }


def query_tokens(query: str) -> list[str]:
    words = [w.lower() for w in _TOKEN.findall(query)]
    kept = [w for w in words if w not in _STOP_WORDS]
    return (kept or words)[:20]


def _match_expression(tokens: Sequence[str], joiner: str) -> str:
    return f" {joiner} ".join(f'"{t}"*' for t in tokens)


def search(
    conn: sqlite3.Connection, project_id: str, query: str, limit: int = 5
) -> tuple[list[dict[str, Any]], bool]:
    """Return (rows, used_any_word_fallback). Plain words only; no search syntax is honoured."""
    tokens = query_tokens(query)
    if not tokens:
        return [], False
    rows = _run_search(conn, project_id, _match_expression(tokens, "AND"), limit)
    if rows or len(tokens) == 1:
        return rows, False
    return _run_search(conn, project_id, _match_expression(tokens, "OR"), limit), True


def _run_search(conn: sqlite3.Connection, project_id: str, match: str, limit: int) -> list[dict[str, Any]]:
    sql = f"""
        SELECT m.id AS message_id, m.conversation_id AS record_id, m.position, m.role,
               snippet(messages_fts, 0, char(1), char(2), '…', 48) AS marked_excerpt,
               c.title, c.source, c.external_id AS conversation_id, c.kind, c.updated_at,
               bm25(messages_fts, 1.0, 2.0) AS score
        FROM messages_fts
        JOIN messages m ON m.id = messages_fts.rowid
        JOIN conversations c ON c.id = m.conversation_id
        WHERE messages_fts MATCH ? AND c.project_id = ?
        ORDER BY score
        LIMIT ?
    """
    return [dict(r) for r in conn.execute(sql, (match, project_id, limit))]


def split_marked(marked: str) -> list[dict[str, Any]]:
    """Turn an FTS5 snippet with marker characters into [{text, match}] parts."""
    parts: list[dict[str, Any]] = []
    buf: list[str] = []
    inside = False

    def flush() -> None:
        if buf:
            parts.append({"text": "".join(buf), "match": inside})
            buf.clear()

    for ch in marked:
        if ch == MARK_START:
            flush()
            inside = True
        elif ch == MARK_END:
            flush()
            inside = False
        else:
            buf.append(ch)
    flush()
    return parts


# ---- connected apps (permission list) ---------------------------------------
APP_STATUSES = ("pending", "allowed", "denied")


def record_app_request(conn: sqlite3.Connection, name: str, tool: str) -> str:
    """Note that an app called a tool. New apps start as 'pending'. Returns the current status."""
    now = utc_now()
    with transaction(conn):
        row = conn.execute("SELECT status FROM apps WHERE name=?", (name,)).fetchone()
        if row:
            conn.execute("UPDATE apps SET last_seen=?, last_tool=? WHERE name=?", (now, tool, name))
            return row["status"]
        conn.execute(
            "INSERT INTO apps (name, status, first_seen, last_seen, last_tool) VALUES (?, 'pending', ?, ?, ?)",
            (name, now, now, tool),
        )
    return "pending"


def list_apps(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    rows = conn.execute(
        "SELECT name, status, first_seen, last_seen, last_tool FROM apps "
        "ORDER BY CASE status WHEN 'pending' THEN 0 WHEN 'allowed' THEN 1 ELSE 2 END, last_seen DESC"
    )
    return [dict(r) for r in rows]


def set_app_status(conn: sqlite3.Connection, name: str, status: str) -> None:
    if status not in ("allowed", "denied"):
        raise CTXError("An app can be set to 'allowed' or 'denied'.")
    now = utc_now()
    with transaction(conn):
        conn.execute(
            "INSERT INTO apps (name, status, first_seen, last_seen) VALUES (?, ?, ?, ?) "
            "ON CONFLICT(name) DO UPDATE SET status=excluded.status",
            (name, status, now, now),
        )


def delete_app(conn: sqlite3.Connection, name: str) -> None:
    with transaction(conn):
        if conn.execute("DELETE FROM apps WHERE name=?", (name,)).rowcount == 0:
            raise NotFoundError(f"CTX has no record of an app named '{name}'.")


def find_conversation(
    conn: sqlite3.Connection, project_id: str, conversation_id: str = "", title: str = ""
) -> int | None:
    """Pick one saved item: by conversation ID, else by part of the title, else the newest."""
    if conversation_id:
        sql, args = "WHERE project_id=? AND external_id=?", (project_id, conversation_id)
    elif title:
        sql, args = "WHERE project_id=? AND instr(lower(title), lower(?)) > 0", (project_id, title)
    else:
        sql, args = "WHERE project_id=?", (project_id,)
    row = conn.execute(f"SELECT id FROM conversations {sql} ORDER BY updated_at DESC, id DESC LIMIT 1", args).fetchone()
    return row["id"] if row else None
