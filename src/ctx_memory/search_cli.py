"""Command-line search: ctx-search --project my-app "why did we pick sqlite" """

from __future__ import annotations

import argparse
import json
import sys
import textwrap

from . import db, service
from .errors import CTXError


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="ctx-search", description="Search text you saved in CTX. Shows excerpts, not full transcripts."
    )
    parser.add_argument("query", nargs="*", help="words to look for")
    parser.add_argument("--project", "-p", help="project to search")
    parser.add_argument("--limit", "-n", type=int, default=5, help="how many excerpts (default 5)")
    parser.add_argument("--json", action="store_true", help="print results as JSON")
    parser.add_argument("--list-projects", action="store_true", help="show saved projects and exit")
    parser.add_argument("--db", help="use this database file instead of the default")
    args = parser.parse_args(argv)
    try:
        if args.list_projects:
            conn = db.connect(args.db)
            try:
                projects = db.list_projects(conn)
            finally:
                conn.close()
            if not projects:
                print("Nothing is saved yet. Save a chat with: ctx-import FILE --project NAME")
            for p in projects:
                print(f"{p['project_id']}: {p['conversation_count']} conversation(s), last saved {p['last_saved']}")
            return 0
        if not args.project:
            print("Tell CTX which project to search with --project NAME (see: ctx-search --list-projects).", file=sys.stderr)
            return 1
        result = service.search_saved(args.project, " ".join(args.query), args.limit, db_path=args.db)
    except CTXError as exc:
        print(f"Search failed: {exc.message}", file=sys.stderr)
        return 1
    if args.json:
        print(json.dumps(result, indent=2, ensure_ascii=False))
        return 0
    if not result["results"]:
        print(result.get("hint", "No matches."))
        return 0
    if result["used_any_word_fallback"]:
        print("No saved text contained all your words, so these match some of them.\n")
    print(f"{result['result_count']} excerpt(s) from project '{result['project_id']}'. Historical excerpts, not full transcripts.\n")
    for i, r in enumerate(result["results"], 1):
        print(f"[{i}] {r['title']}  ({r['source']}, saved {r['saved_at']})")
        print(textwrap.indent(textwrap.fill(" ".join(r["excerpt"].split()), 88), "    "))
        print()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
