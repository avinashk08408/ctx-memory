"""Helpers for connecting an AI app to CTX: setup text, config checks, and a launch test.

Three different things can be true, and CTX can only check the first two:
  1. Configured          - the app's settings file lists CTX.
  2. Running             - CTX starts and answers when launched (we can test this).
  3. Enabled in a chat   - only the AI app knows; CTX cannot see it.
"""

from __future__ import annotations

import argparse
import json
import os
import queue
import re
import shutil
import subprocess
import sys
import threading
import time
import tomllib
from pathlib import Path
from typing import Any

from . import service
from .paths import DB_ENV_VAR

SERVER_MODULE = "ctx_memory.server"


def _packaged_server_command() -> list[str] | None:
    if not getattr(sys, "frozen", False):
        return None
    here = Path(sys.executable).resolve().parent
    name = "ctx-server.exe" if sys.platform == "win32" else "ctx-server"
    candidates = (
        here / name,
        here / "ctx-server" / name,
        here / "server" / name,
        here.parent / "Resources" / name,
        here.parent / "Resources" / "ctx-server" / name,
    )
    for candidate in candidates:
        if candidate.is_file():
            return [str(candidate.resolve())]
    return [sys.executable, "--mcp"]


def server_command() -> list[str]:
    packaged = _packaged_server_command()
    if packaged:
        return packaged
    return [sys.executable, "-m", SERVER_MODULE]


def _server_parts() -> tuple[str, list[str]]:
    command = server_command()
    return command[0], command[1:]


def _env_block(db_path: str | Path | None = None) -> dict[str, str]:
    value = str(db_path).strip() if db_path else os.environ.get(DB_ENV_VAR, "").strip()
    return {DB_ENV_VAR: value} if value else {}


def vscode_config(workspace: str | None = None, db_path: str | Path | None = None) -> dict[str, Any]:
    command, args = _server_parts()
    entry: dict[str, Any] = {"type": "stdio", "command": command, "args": args}
    if workspace:
        entry["cwd"] = workspace
    if _env_block(db_path):
        entry["env"] = _env_block(db_path)
    return {"servers": {"ctx": entry}}


def generic_config(db_path: str | Path | None = None) -> dict[str, Any]:
    command, args = _server_parts()
    entry: dict[str, Any] = {"command": command, "args": args}
    if _env_block(db_path):
        entry["env"] = _env_block(db_path)
    return {"mcpServers": {"ctx": entry}}


def claude_config(db_path: str | Path | None = None) -> dict[str, Any]:
    """Local MCP server entry for Claude Desktop."""
    command, args = _server_parts()
    entry: dict[str, Any] = {"command": command, "args": args}
    if _env_block(db_path):
        entry["env"] = _env_block(db_path)
    return {"mcpServers": {"ctx": entry}}


def opencode_config(db_path: str | Path | None = None) -> dict[str, Any]:
    """Global OpenCode MCP server entry (V2 config shape)."""
    entry: dict[str, Any] = {
        "type": "local",
        "command": server_command(),
        "codemode": False,
    }
    if _env_block(db_path):
        entry["environment"] = _env_block(db_path)
    return {"$schema": "https://opencode.ai/config.json", "mcp": {"servers": {"ctx": entry}}}


def app_config_path(app: str, workspace: str | None = None) -> Path:
    """Return the user-level (or workspace-level) MCP config path for a coding client."""
    app = app.lower()
    home = Path.home()
    if app in ("codex", "chatgpt"):
        return home / ".codex" / "config.toml"
    if app == "vscode":
        if not workspace or not workspace.strip():
            raise ValueError("Enter the workspace folder you open in VS Code.")
        return Path(workspace.strip().strip('"')).expanduser() / ".vscode" / "mcp.json"
    if app == "claude-code":
        return home / ".claude.json"
    if app == "antigravity":
        candidates = (
            home / ".gemini" / "config" / "mcp_config.json",
            home / ".gemini" / "antigravity" / "mcp_config.json",
            home / ".gemini" / "antigravity-cli" / "mcp_config.json",
        )
        for candidate in candidates:
            if candidate.exists():
                return candidate
        return candidates[0]
    if app == "cursor":
        return home / ".cursor" / "mcp.json"
    if app == "zed":
        if sys.platform == "win32":
            base = Path(os.environ.get("APPDATA") or home / "AppData" / "Roaming")
            return base / "Zed" / "settings.json"
        if sys.platform == "darwin":
            return home / "Library" / "Application Support" / "Zed" / "settings.json"
        return Path(os.environ.get("XDG_CONFIG_HOME") or home / ".config") / "zed" / "settings.json"
    if app == "claude":
        if sys.platform == "win32":
            return Path(os.environ.get("APPDATA") or home / "AppData" / "Roaming") / "Claude" / "claude_desktop_config.json"
        if sys.platform == "darwin":
            return home / "Library" / "Application Support" / "Claude" / "claude_desktop_config.json"
        return Path(os.environ.get("XDG_CONFIG_HOME") or home / ".config") / "Claude" / "claude_desktop_config.json"
    if app == "opencode":
        base = Path(os.environ.get("APPDATA") or home / "AppData" / "Roaming") if sys.platform == "win32" else Path(os.environ.get("XDG_CONFIG_HOME") or home / ".config")
        directory = base / "opencode"
        for filename in ("opencode.json", "opencode.jsonc"):
            candidate = directory / filename
            if candidate.exists():
                return candidate
        return directory / "opencode.json"
    raise ValueError("Choose a supported coding client.")


def _client_entry(app: str, db_path: str | Path | None = None) -> tuple[str, dict[str, Any]]:
    env = _env_block(db_path)
    command, args = _server_parts()
    entry: dict[str, Any] = {"command": command, "args": args}
    if env:
        entry["env"] = env
    if app in ("claude", "claude-code", "cursor", "antigravity"):
        if app == "cursor":
            entry["type"] = "stdio"
        return "mcpServers", entry
    if app == "vscode":
        return "servers", {"type": "stdio", **entry}
    if app == "zed":
        return "context_servers", entry
    if app == "opencode":
        opencode_entry: dict[str, Any] = {"type": "local", "command": server_command(), "codemode": False}
        if env:
            opencode_entry["environment"] = env
        return "opencode", opencode_entry
    raise ValueError("This client uses its own MCP command.")


def install_app_config(app: str, db_path: str | Path | None = None, workspace: str | None = None) -> dict[str, str]:
    """Install CTX for a supported coding client, preserving existing JSON settings."""
    app = app.lower()
    if app in ("codex", "chatgpt"):
        path = Path.home() / ".codex" / "config.toml"
        path.parent.mkdir(parents=True, exist_ok=True)
        text = path.read_text(encoding="utf-8") if path.exists() else ""
        command, args = _server_parts()
        block = f'[mcp_servers.ctx]\ncommand = {json.dumps(command)}\nargs = {json.dumps(args)}\ncwd = {json.dumps(str(Path.home()))}\n'
        env = _env_block(db_path)
        if env:
            block += "\n[mcp_servers.ctx.env]\n" + "".join(f"{k} = {json.dumps(v)}\n" for k, v in env.items())
        if path.exists():
            backup = path.with_suffix(path.suffix + ".bak")
            n = 1
            while backup.exists():
                backup = path.with_suffix(path.suffix + f".bak{n}")
                n += 1
            backup.write_bytes(path.read_bytes())
        pattern = re.compile(r"(?ms)^\[mcp_servers\.ctx\]\s*.*?(?=^\[(?!mcp_servers\.ctx\b)|\Z)")
        if pattern.search(text):
            updated = pattern.sub(block.rstrip() + "\n", text).rstrip() + "\n"
        else:
            updated = (text.rstrip() + "\n\n" + block) if text.strip() else block
        path.write_text(updated, encoding="utf-8")
        restart = (
            "Restart ChatGPT desktop to load CTX. Use Codex or Work with 'Work locally'; standard Chat and cloud Work do not load local MCP servers."
            if app == "chatgpt"
            else "Restart Codex (app or CLI) to load CTX."
        )
        return {"app": app, "config_path": str(path), "restart": restart}

    path = app_config_path(app, workspace)
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        try:
            raw = path.read_text(encoding="utf-8-sig")
            current = json.loads(strip_jsonc(raw)) if raw.strip() else {}
        except (OSError, ValueError) as exc:
            raise ValueError(f"Could not read {path} as JSON/JSONC, so CTX left it unchanged: {exc}") from exc
        if not isinstance(current, dict):
            raise ValueError(f"{path} must contain a JSON object. CTX left it unchanged.")
    else:
        current = {}

    section, server = _client_entry(app, db_path)
    if app == "vscode" and workspace:
        server["cwd"] = str(Path(workspace).expanduser())
    if app == "opencode":
        current.setdefault("$schema", "https://opencode.ai/config.json")
        mcp = current.setdefault("mcp", {})
        if not isinstance(mcp, dict):
            raise ValueError(f"The mcp setting in {path} must be an object. CTX left it unchanged.")
        block = mcp.setdefault("servers", {})
    else:
        block = current.setdefault(section, {})
    if not isinstance(block, dict):
        raise ValueError(f"The {section} setting in {path} must be an object. CTX left it unchanged.")
    block["ctx"] = server

    if path.exists():
        backup = path.with_suffix(path.suffix + ".bak")
        n = 1
        while backup.exists():
            backup = path.with_suffix(path.suffix + f".bak{n}")
            n += 1
        backup.write_bytes(path.read_bytes())
    temp = path.with_suffix(path.suffix + ".tmp")
    temp.write_text(json.dumps(current, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    temp.replace(path)
    names = {"claude": "Claude Desktop", "claude-code": "Claude Code", "antigravity": "Antigravity",
             "opencode": "OpenCode", "vscode": "VS Code", "cursor": "Cursor", "zed": "Zed"}
    return {"app": app, "config_path": str(path), "restart": f"Restart {names.get(app, app)} to load CTX; then call a CTX tool once."}


def install_custom_config(app_name: str, config_path: str, db_path: str | Path | None = None) -> dict[str, str]:
    """Write a generic mcpServers CTX entry into a local MCP config file chosen by the user."""
    name = (app_name or "").strip()
    if not name:
        raise ValueError("Enter the app name first.")
    if not config_path or not config_path.strip():
        raise ValueError("Enter the path to the app's MCP config file.")
    path = Path(config_path.strip().strip('"')).expanduser()
    if path.exists() and path.is_dir():
        raise ValueError(f"{path} is a folder. Enter the path of the app's MCP config file.")
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        try:
            raw = path.read_text(encoding="utf-8-sig")
            current = json.loads(strip_jsonc(raw)) if raw.strip() else {}
        except (OSError, ValueError) as exc:
            raise ValueError(f"Could not read {path} as JSON/JSONC, so CTX left it unchanged: {exc}") from exc
        if not isinstance(current, dict):
            raise ValueError(f"{path} must contain a JSON object. CTX left it unchanged.")
        backup = path.with_suffix(path.suffix + ".bak")
        n = 1
        while backup.exists():
            backup = path.with_suffix(path.suffix + f".bak{n}")
            n += 1
        backup.write_bytes(path.read_bytes())
    else:
        current = {}
    servers = current.setdefault("mcpServers", {})
    if not isinstance(servers, dict):
        raise ValueError(f"The mcpServers setting in {path} must be an object. CTX left it unchanged.")
    command, args = _server_parts()
    entry: dict[str, Any] = {"command": command, "args": args}
    env = _env_block(db_path)
    if env:
        entry["env"] = env
    servers["ctx"] = entry
    temp = path.with_suffix(path.suffix + ".tmp")
    temp.write_text(json.dumps(current, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    temp.replace(path)
    return {"app": name, "config_path": str(path), "restart": f"Restart {name} or reload its MCP connections to load CTX."}


CLIENTS = {
    "claude": ("Claude Desktop", "claude"),
    "claude-code": ("Claude Code", "claude"),
    "chatgpt": ("ChatGPT desktop (Work locally / Codex)", "chatgpt"),
    "codex": ("Codex (app or CLI)", "codex"),
    "antigravity": ("Antigravity", "antigravity"),
    "opencode": ("OpenCode", "opencode"),
    "vscode": ("VS Code · Copilot Chat", "code"),
    "cursor": ("Cursor", "cursor"),
    "zed": ("Zed", "zed"),
}


def _app_bundle_installed(app: str) -> bool:
    """Best-effort app-bundle detection for clients without a reliable CLI."""
    home = Path.home()
    mac_names = {
        "claude": "Claude.app", "vscode": "Visual Studio Code.app", "cursor": "Cursor.app",
        "zed": "Zed.app", "antigravity": "Antigravity.app", "chatgpt": "ChatGPT.app", "codex": "Codex.app",
    }
    windows_names = {
        "claude": [("Claude", "Claude.exe"), ("AnthropicClaude", "Claude.exe")],
        "vscode": [("Microsoft VS Code", "Code.exe")], "cursor": [("Cursor", "Cursor.exe")],
        "zed": [("Zed", "Zed.exe")], "antigravity": [("Antigravity", "Antigravity.exe")],
        "chatgpt": [("ChatGPT", "ChatGPT.exe"), ("OpenAI ChatGPT", "ChatGPT.exe")],
        "codex": [("Codex", "Codex.exe"), ("OpenAI Codex", "Codex.exe")],
    }
    if sys.platform == "darwin" and app in mac_names:
        name = mac_names[app]
        return any((base / name).exists() for base in (Path("/Applications"), home / "Applications"))
    if sys.platform == "win32" and app in windows_names:
        local = Path(os.environ.get("LOCALAPPDATA") or home / "AppData" / "Local")
        program_files = Path(os.environ.get("ProgramFiles") or "C:/Program Files")
        return any((base / folder / exe).exists() for base in (local / "Programs", program_files) for folder, exe in windows_names[app])
    if sys.platform.startswith("linux") and app in ("claude", "vscode", "cursor", "zed", "antigravity", "chatgpt", "codex"):
        tokens = {"claude": {"claude"}, "vscode": {"code", "vscode", "visual-studio-code"}, "cursor": {"cursor"},
                  "zed": {"zed"}, "antigravity": {"antigravity"}, "chatgpt": {"chatgpt"}, "codex": {"codex"}}[app]
        roots = (home / ".local/share/applications", Path("/usr/share/applications"), Path("/var/lib/flatpak/exports/share/applications"))
        for root in roots:
            if not root.exists():
                continue
            for file in root.glob("*.desktop"):
                words = set(re.split(r"[^a-z0-9]+", file.stem.lower()))
                if words & tokens:
                    return True
        return False
    return False


def _entry_has_ctx(entry: Any) -> bool:
    if not isinstance(entry, dict):
        return False
    command = entry.get("command") or ""
    command_parts = command if isinstance(command, list) else [command]
    args = entry.get("args") or []
    joined = " ".join(str(part) for part in [*command_parts, *args])
    return SERVER_MODULE in joined or "ctx-server" in joined


def client_states(workspace: str | None = None) -> list[dict[str, Any]]:
    """Return best-effort installed/configured states for the dashboard setup cards."""
    states = []
    for app, (label, executable) in CLIENTS.items():
        modes: list[str] = []
        if app == "claude":
            installed = _app_bundle_installed("claude")
        elif app == "claude-code":
            installed = bool(shutil.which("claude") or shutil.which("claude-code"))
        elif app == "chatgpt":
            if shutil.which("chatgpt") or _app_bundle_installed("chatgpt"):
                modes.append("desktop")
            installed = bool(modes)
        elif app == "codex":
            if shutil.which("codex"):
                modes.append("cli")
            if _app_bundle_installed("codex"):
                modes.append("desktop")
            installed = bool(modes)
        elif app == "antigravity":
            installed = bool(shutil.which("agy")) or bool(shutil.which("antigravity")) or _app_bundle_installed("antigravity")
        else:
            installed = bool(shutil.which(executable)) or _app_bundle_installed(app)
        path = None
        configured = False
        error = None
        try:
            if app in ("codex", "chatgpt"):
                path = Path.home() / ".codex" / "config.toml"
                if path.is_file():
                    data = tomllib.loads(path.read_text(encoding="utf-8"))
                    configured = _entry_has_ctx(data.get("mcp_servers", {}).get("ctx"))
            elif app != "vscode" or workspace:
                path = app_config_path(app, workspace)
                if path.is_file():
                    raw = path.read_text(encoding="utf-8-sig")
                    data = json.loads(strip_jsonc(raw)) if raw.strip() else {}
                    section, _ = _client_entry(app)
                    if app == "opencode":
                        entry = data.get("mcp", {}).get("servers", {}).get("ctx")
                    else:
                        entry = data.get(section, {}).get("ctx")
                    configured = _entry_has_ctx(entry)
        except (OSError, ValueError, KeyError, TypeError) as exc:
            error = str(exc)
        states.append({"app": app, "label": label, "installed": installed, "configured": configured,
                       "config_path": str(path) if path else None, "error": error, "modes": modes})
    return states


def vscode_config_path(workspace: str | None) -> str:
    folder = workspace or "<your workspace folder>"
    sep = "\\" if (sys.platform == "win32" or "\\" in folder) else "/"
    trimmed = folder.rstrip("/\\")
    return trimmed + sep + ".vscode" + sep + "mcp.json"


def setup_instructions(workspace: str | None = None) -> str:
    """Plain-language text for the 'Copy setup instructions' button."""
    snippet = json.dumps(vscode_config(workspace), indent=2)
    return (
        "Connect CTX to VS Code (Copilot Chat)\n"
        "=====================================\n"
        "CTX only saves and finds text that an AI app gives it. This connects VS Code only;\n"
        "other AI apps need their own connection to the same CTX.\n\n"
        f"1. Open your workspace folder in VS Code.\n"
        f"2. Create this file (the folder name starts with a dot): {vscode_config_path(workspace)}\n"
        f"3. Put this inside it:\n\n{snippet}\n\n"
        "4. Start (or restart) the 'ctx' server from VS Code's MCP server list.\n"
        "5. Open Copilot Chat in Agent mode and make sure the CTX tools are switched on for that chat.\n"
        "   Button names can differ between VS Code versions.\n\n"
        f"CTX provides these tools: {', '.join(service.TOOL_NAMES)}.\n"
        "Setting up the file, starting the server, and switching tools on in a chat are three separate steps."
    )


def strip_jsonc(text: str) -> str:
    """Remove // and /* */ comments (VS Code allows them in mcp.json), leaving strings alone."""
    out: list[str] = []
    i, n, in_str = 0, len(text), False
    while i < n:
        ch = text[i]
        if in_str:
            out.append(ch)
            if ch == "\\" and i + 1 < n:
                out.append(text[i + 1])
                i += 1
            elif ch == '"':
                in_str = False
        elif ch == '"':
            in_str = True
            out.append(ch)
        elif text.startswith("//", i):
            while i < n and text[i] != "\n":
                i += 1
            continue
        elif text.startswith("/*", i):
            end = text.find("*/", i + 2)
            i = n if end == -1 else end + 2
            continue
        elif ch == ",":
            look = i + 1
            while look < n and text[look].isspace():
                look += 1
            if look < n and text[look] in "}]":
                i += 1
                continue
            out.append(ch)
        else:
            out.append(ch)
        i += 1
    return "".join(out)


def _looks_like_ctx(entry: Any) -> bool:
    if not isinstance(entry, dict):
        return False
    args = entry.get("args") or []
    command = str(entry.get("command") or "")
    return SERVER_MODULE in [str(a) for a in args] or Path(command).name.lower().startswith("ctx-server")


def check_configured(workspace: str | None) -> dict[str, Any]:
    """Look for CTX in <workspace>/.vscode/mcp.json."""
    if not workspace or not workspace.strip():
        return {"checked": False, "configured": False, "detail": "Enter your workspace folder to check its VS Code setup."}
    path = Path(workspace.strip().strip('"')).expanduser() / ".vscode" / "mcp.json"
    base = {"checked": True, "config_path": str(path)}
    if not path.is_file():
        return {**base, "configured": False, "detail": f"No file was found at {path}. Create it (the folder is called .vscode, with a dot)."}
    try:
        raw = path.read_text(encoding="utf-8-sig")
        data = json.loads(strip_jsonc(raw)) if raw.strip() else {}
    except (OSError, ValueError) as exc:
        return {**base, "configured": False, "detail": f"The file exists but could not be read as JSON: {exc}"}
    servers = {}
    if isinstance(data, dict):
        for key in ("servers", "mcpServers"):
            if isinstance(data.get(key), dict):
                servers.update(data[key])
    for name, entry in servers.items():
        if _looks_like_ctx(entry):
            command = str(entry.get("command", ""))
            warn = None
            if os.path.isabs(command) and not Path(command).exists():
                warn = f"The 'command' path does not exist on this computer: {command}"
            return {
                **base, "configured": True, "server_name": name, "command_warning": warn,
                "detail": "CTX is listed in this file." + (f" Problem: {warn}" if warn else " That says nothing yet about whether it is running."),
            }
    return {**base, "configured": False, "detail": "The file exists, but no server in it starts CTX (python -m ctx_memory.server)."}


def probe_server(command: list[str] | None = None, timeout: float = 20.0) -> dict[str, Any]:
    """Start the CTX server, do the MCP handshake, and list its tools. Proves it can run."""
    cmd = command or server_command()
    result: dict[str, Any] = {"started": False, "tools": [], "error": None, "stderr": "", "command": cmd}
    try:
        proc = subprocess.Popen(
            cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            text=True, encoding="utf-8", errors="replace", bufsize=1,
        )
    except OSError as exc:
        result["error"] = f"CTX could not be launched with this command: {exc}"
        return result

    lines: queue.Queue[str | None] = queue.Queue()
    err_chunks: list[str] = []

    def read_out() -> None:
        assert proc.stdout is not None
        for line in proc.stdout:
            lines.put(line)
        lines.put(None)

    def read_err() -> None:
        assert proc.stderr is not None
        for line in proc.stderr:
            if sum(len(c) for c in err_chunks) < 8000:
                err_chunks.append(line)

    threading.Thread(target=read_out, daemon=True).start()
    threading.Thread(target=read_err, daemon=True).start()
    deadline = time.monotonic() + timeout

    def send(message: dict[str, Any]) -> None:
        assert proc.stdin is not None
        proc.stdin.write(json.dumps(message) + "\n")
        proc.stdin.flush()

    def receive(msg_id: int) -> dict[str, Any] | None:
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return None
            try:
                line = lines.get(timeout=remaining)
            except queue.Empty:
                return None
            if line is None:
                return None
            try:
                message = json.loads(line)
            except ValueError:
                continue
            if isinstance(message, dict) and message.get("id") == msg_id:
                return message

    try:
        send({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {
            "protocolVersion": "2024-11-05", "capabilities": {},
            "clientInfo": {"name": "ctx-launch-test", "version": "1"}}})
        init = receive(1)
        if init is None:
            time.sleep(0.2)  # let a crashing process finish so its exit code is known
            code = proc.poll()
            if code is not None:
                result["error"] = f"CTX stopped right after it was launched (exit code {code}). The message it printed is shown below."
            else:
                result["error"] = "CTX did not answer within %d seconds." % int(timeout)
        elif "error" in init:
            result["error"] = f"CTX answered with an error: {init['error']}"
        else:
            result["started"] = True
            info = (init.get("result") or {}).get("serverInfo") or {}
            result["server_name"] = info.get("name")
            send({"jsonrpc": "2.0", "method": "notifications/initialized"})
            send({"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}})
            listed = receive(2)
            if listed is None or "result" not in listed:
                result["error"] = "CTX started but did not list its tools."
            else:
                result["tools"] = [t.get("name") for t in listed["result"].get("tools", []) if isinstance(t, dict)]
    except (BrokenPipeError, OSError) as exc:
        result["error"] = f"CTX stopped while it was being tested: {exc}"
    finally:
        try:
            if proc.stdin:
                proc.stdin.close()
        except OSError:
            pass
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()
    time.sleep(0.05)
    for stream in (proc.stdout, proc.stderr):
        try:
            if stream:
                stream.close()
        except (OSError, ValueError):
            pass
    result["stderr"] = "".join(err_chunks).strip()
    missing = [t for t in service.TOOL_NAMES if t not in result["tools"]]
    result["missing_tools"] = missing if result["started"] else []
    if result["started"] and not result["error"] and missing:
        result["error"] = "CTX started but is missing tools: " + ", ".join(missing)
    return result


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="ctx-connect", description="Print copy-and-paste setup text for connecting an AI app to CTX.")
    parser.add_argument("--workspace", help="your VS Code workspace folder, e.g. C:\\CTX")
    parser.add_argument("--test", action="store_true", help="also test that CTX can start")
    args = parser.parse_args(argv)
    print(setup_instructions(args.workspace))
    if args.test:
        res = probe_server()
        print("\nLaunch test:", "OK, tools: " + ", ".join(res["tools"]) if res["started"] and not res["error"] else "FAILED - " + str(res["error"]))
        if res["stderr"]:
            print(res["stderr"])
        return 0 if res["started"] and not res["error"] else 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
