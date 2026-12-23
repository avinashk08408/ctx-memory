"""Import chat text from files: .txt and .md (transcript) or CTX-format .json."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from . import service
from .errors import CTXError

MAX_FILE_BYTES = 25 * 1024 * 1024
TEXT_SUFFIXES = {".txt", ".md", ".markdown"}


def decode_bytes(raw: bytes, name: str = "the file") -> str:
    if b"\x00" in raw and not raw.startswith((b"\xff\xfe", b"\xfe\xff")):
        raise CTXError(f"{name} does not look like a text file, so nothing was saved.")
    if raw.startswith((b"\xff\xfe", b"\xfe\xff")):
        return raw.decode("utf-16")
    try:
        return raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        return raw.decode("cp1252", errors="replace")


def _conversations_from_json(data: Any) -> list[dict[str, Any]]:
    if isinstance(data, dict) and isinstance(data.get("conversations"), list):
        items = data["conversations"]
    elif isinstance(data, dict) and "messages" in data:
        items = [data]
    elif isinstance(data, list) and data and all(isinstance(x, dict) and "content" in x for x in data):
        items = [{"messages": data}]
    else:
        raise CTXError(
            "This JSON file is not in CTX format. Expected an object with a 'messages' list "
            "(each message having 'role' and 'content'), or a 'conversations' list of those."
        )
    if not items or not all(isinstance(i, dict) for i in items):
        raise CTXError("The JSON file has no conversations in it, so nothing was saved.")
    return items


def import_content(
    name: str,
    text: str,
    *,
    project_id: Any,
    source: Any,
    title: Any = None,
    conversation_id: Any = None,
    db_path: str | Path | None = None,
) -> list[dict[str, Any]]:
    """Save the text of a file. Returns one result per conversation saved."""
    suffix = Path(name).suffix.lower()
    stem = Path(name).stem or "Imported chat"
    if suffix in TEXT_SUFFIXES:
        result = service.import_transcript(
            project_id, source, conversation_id, title or stem, text, db_path=db_path
        )
        return [result]
    if suffix == ".json":
        try:
            data = json.loads(text)
        except json.JSONDecodeError as exc:
            raise CTXError(f"{name} is not valid JSON ({exc.msg} at line {exc.lineno}).") from exc
        items = _conversations_from_json(data)
        results = []
        for number, item in enumerate(items, 1):
            if len(items) > 1 and conversation_id:
                raise CTXError("A conversation ID cannot be set when a file holds several conversations.")
            results.append(
                service.import_messages(
                    project_id or item.get("project_id"),
                    item.get("source") or source,
                    item.get("conversation_id") or conversation_id,
                    item.get("title") or title or (stem if len(items) == 1 else f"{stem} {number}"),
                    item.get("messages"),
                    db_path=db_path,
                )
            )
        return results
    shown = suffix or "with no extension"
    raise CTXError(
        f"Files {shown} are not supported. Use .txt, .md or CTX-format .json, "
        "or paste the text into the dashboard."
    )


def import_file(path: str | Path, **kwargs: Any) -> list[dict[str, Any]]:
    file = Path(path)
    if not file.is_file():
        raise CTXError(f"No file was found at {file}.")
    if file.stat().st_size > MAX_FILE_BYTES:
        raise CTXError("That file is larger than 25 MB, which is more than CTX imports at once.")
    try:
        raw = file.read_bytes()
    except OSError as exc:
        raise CTXError(f"CTX could not read {file}: {exc}") from exc
    return import_content(file.name, decode_bytes(raw, file.name), **kwargs)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="ctx-import",
        description="Save a chat file into CTX. CTX saves only what is in the file you give it.",
    )
    parser.add_argument("file", help="a .txt, .md or CTX-format .json file")
    parser.add_argument("--project", "-p", required=True, help="project name, e.g. my-app")
    parser.add_argument("--source", "-s", default="file import", help="where the chat came from")
    parser.add_argument("--title", "-t", help="a title (default: the file name)")
    parser.add_argument("--conversation-id", help="re-importing the same ID replaces the earlier copy")
    parser.add_argument("--db", help="use this database file instead of the default")
    args = parser.parse_args(argv)
    try:
        results = import_file(
            args.file, project_id=args.project, source=args.source, title=args.title,
            conversation_id=args.conversation_id, db_path=args.db,
        )
    except CTXError as exc:
        print(f"Not saved: {exc.message}", file=sys.stderr)
        return 1
    for r in results:
        verb = "Replaced" if r["status"] == "updated" else "Saved"
        print(f"{verb} '{r['title']}' in project '{r['project_id']}' ({r['saved_count']} {r['record_kind']} item(s)).")
    print(f"Stored in: {results[0]['database_path']}")
    print("Only the text in the file was saved. Search it with: ctx-search --project NAME your words")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
