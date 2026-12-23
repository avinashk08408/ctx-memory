"""Which AI apps may use CTX.

An app that calls a CTX tool for the first time is recorded as "pending" and refused until you
allow it (dashboard -> Connected apps, or `ctx-apps allow NAME`).

Honest limit: an app tells CTX its own name, and CTX cannot prove it is telling the truth.
This stops accidental use by an app you did not mean to connect; it is not protection against
hostile software already running on your computer.
Turn the check off with the environment variable CTX_APP_APPROVAL=off.
"""

from __future__ import annotations

import argparse
import os
import re
import sys
from pathlib import Path

from . import db
from .errors import CTXError
from .paths import database_path

ENV_VAR = "CTX_APP_APPROVAL"
UNKNOWN_APP = "unknown app"


def approval_required() -> bool:
    return os.environ.get(ENV_VAR, "on").strip().lower() not in ("off", "0", "no", "false")


def normalize_app_name(raw: object) -> str:
    if not isinstance(raw, str):
        return UNKNOWN_APP
    name = " ".join(re.sub(r"[\x00-\x1f]", "", raw).split())[:80]
    return name or UNKNOWN_APP


def require(app_name: object, tool: str, db_path: str | Path | None = None) -> str:
    """Raise a CTXError unless this app is allowed. Returns the app's name."""
    name = normalize_app_name(app_name)
    if not approval_required():
        return name
    conn = db.connect(db_path)
    try:
        status = db.record_app_request(conn, name, tool)
    finally:
        conn.close()
    if status == "allowed":
        return name
    if status == "denied":
        raise CTXError(
            f"'{name}' is blocked from using CTX. You can change this in the CTX dashboard under Connected apps. "
            "Nothing was saved or read."
        )
    raise CTXError(
        f"Waiting for your approval. CTX has not been told that '{name}' may use your saved context. "
        f"Run ctx-dashboard, open Connected apps, press Allow next to '{name}', then ask again. "
        "Nothing was saved or read."
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="ctx-apps", description="See and change which AI apps may use CTX.")
    parser.add_argument("action", choices=["list", "allow", "deny", "forget"])
    parser.add_argument("name", nargs="*", help="the app's name, as shown by 'ctx-apps list'")
    parser.add_argument("--db", help="use this database file instead of the default")
    args = parser.parse_args(argv)
    try:
        conn = db.connect(args.db)
        try:
            if args.action == "list":
                apps = db.list_apps(conn)
                if not apps:
                    print("No app has called CTX yet. Approval is " + ("ON." if approval_required() else "OFF."))
                for a in apps:
                    print(f"{a['status']:8} {a['name']}  (last seen {a['last_seen']}, last tool {a['last_tool'] or '-'})")
                return 0
            name = normalize_app_name(" ".join(args.name))
            if name == UNKNOWN_APP and not args.name:
                print("Give the app's name.", file=sys.stderr)
                return 1
            if args.action == "forget":
                db.delete_app(conn, name)
            else:
                db.set_app_status(conn, name, "allowed" if args.action == "allow" else "denied")
            print(f"Done: {args.action} '{name}'.")
            return 0
        finally:
            conn.close()
    except CTXError as exc:
        print(exc.message, file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
