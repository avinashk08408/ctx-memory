"""Where CTX keeps its data.

Default on Windows: %LOCALAPPDATA%\\CTX\\ctx.sqlite3
Override with the CTX_DB_PATH environment variable (use a full path).
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

DB_ENV_VAR = "CTX_DB_PATH"
DB_FILENAME = "ctx.sqlite3"


def default_data_dir() -> Path:
    if sys.platform == "win32":
        base = os.environ.get("LOCALAPPDATA")
        if base:
            return Path(base) / "CTX"
        return Path.home() / "AppData" / "Local" / "CTX"
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / "CTX"
    xdg = os.environ.get("XDG_DATA_HOME")
    base_path = Path(xdg) if xdg else Path.home() / ".local" / "share"
    return base_path / "ctx"


def database_path() -> Path:
    override = os.environ.get(DB_ENV_VAR, "").strip()
    if override:
        return Path(os.path.expandvars(override)).expanduser().absolute()
    return default_data_dir() / DB_FILENAME


def database_path_source() -> str:
    if os.environ.get(DB_ENV_VAR, "").strip():
        return f"the {DB_ENV_VAR} setting"
    return "the default location"
