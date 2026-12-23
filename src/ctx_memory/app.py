"""Desktop launcher for the local CTX dashboard.

The dashboard still runs on 127.0.0.1. This launcher starts it, opens it in an
app-style window, and stops the server when the window closes. A packaged build
uses the same code, so the user only sees a normal application.
"""

from __future__ import annotations

import argparse
import http.client
import json
import os
import shutil
import subprocess
import sys
import threading
import time
import webbrowser
from pathlib import Path
from urllib.parse import urlsplit

from . import __version__, dashboard, paths

APP_NAME = "CTX Memory"
APP_STATE_FILENAME = "app.json"
APP_BROWSER_PROFILE = "app-browser"


def state_path() -> Path:
    return paths.default_data_dir() / APP_STATE_FILENAME


def read_state(path: Path | None = None) -> dict[str, object]:
    path = path or state_path()
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def write_state(url: str, path: Path | None = None) -> None:
    path = path or state_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps({"url": url, "version": __version__, "pid": os.getpid()}), encoding="utf-8")
    os.replace(temp, path)


def clear_state(url: str = "", path: Path | None = None) -> None:
    path = path or state_path()
    if url and read_state(path).get("url") != url:
        return
    try:
        path.unlink()
    except FileNotFoundError:
        pass


def server_ready(url: str, timeout: float = 0.6) -> bool:
    parts = urlsplit(url)
    if parts.hostname not in ("127.0.0.1", "localhost"):
        return False
    port = parts.port or 80
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=timeout)
    try:
        conn.request("GET", "/api/status")
        response = conn.getresponse()
        payload = response.read()
        if response.status != 200:
            return False
        return json.loads(payload.decode("utf-8")).get("ok") is True
    except (OSError, ValueError):
        return False
    finally:
        conn.close()


def wait_until_ready(url: str, timeout: float = 6.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if server_ready(url):
            return True
        time.sleep(0.05)
    return False


def find_app_browser() -> str | None:
    override = os.environ.get("CTX_APP_BROWSER", "").strip()
    if override:
        return override if Path(override).exists() else None

    if sys.platform == "win32":
        bases = [os.environ.get("PROGRAMFILES"), os.environ.get("PROGRAMFILES(X86)"), os.environ.get("LOCALAPPDATA")]
        relative = [
            Path("Microsoft/Edge/Application/msedge.exe"),
            Path("Google/Chrome/Application/chrome.exe"),
            Path("BraveSoftware/Brave-Browser/Application/brave.exe"),
        ]
        for base in bases:
            if not base:
                continue
            for name in relative:
                candidate = Path(base) / name
                if candidate.exists():
                    return str(candidate)
        return None

    if sys.platform == "darwin":
        candidates = [
            "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
            "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
            "/Applications/Brave Browser.app/Contents/MacOS/Brave Browser",
            "/Applications/Chromium.app/Contents/MacOS/Chromium",
        ]
        return next((path for path in candidates if Path(path).exists()), None)

    for name in ("google-chrome", "google-chrome-stable", "chromium", "chromium-browser", "microsoft-edge", "brave-browser"):
        found = shutil.which(name)
        if found:
            return found
    return None


def browser_args(executable: str, url: str, profile_dir: Path) -> list[str]:
    args = [
        executable,
        f"--app={url}",
        f"--user-data-dir={profile_dir}",
        "--no-first-run",
        "--no-default-browser-check",
        "--disable-features=Translate",
    ]
    if sys.platform.startswith("linux"):
        args.append("--class=CTXMemory")
    return args


def open_window(url: str, *, prefer_webview: bool = True) -> str:
    if prefer_webview:
        try:
            import webview  # type: ignore[import-not-found]
        except Exception:
            webview = None  # type: ignore[assignment]
        if webview is not None:
            try:
                webview.create_window(APP_NAME, url, width=1280, height=860, min_size=(960, 640))
                webview.start()
                return "webview"
            except Exception as exc:
                print(f"CTX could not open its app window: {exc}", file=sys.stderr)

    executable = find_app_browser()
    if executable:
        profile = paths.default_data_dir() / APP_BROWSER_PROFILE
        profile.mkdir(parents=True, exist_ok=True)
        process = subprocess.Popen(
            browser_args(executable, url, profile),
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        process.wait()
        return "browser-app"

    webbrowser.open(url)
    return "browser"


def main(argv: list[str] | None = None) -> int:
    raw_args = list(sys.argv[1:] if argv is None else argv)
    if raw_args[:1] == ["--mcp"]:
        from . import server
        server.main()
        return 0
    parser = argparse.ArgumentParser(prog="ctx-app", description="Open CTX as a desktop application.")
    parser.add_argument("--port", type=int, default=8765, help="dashboard port (default: 8765; use 0 for any free port)")
    parser.add_argument("--db", help="use this database file instead of the default")
    parser.add_argument("--browser", action="store_true", help="use an app-style browser window instead of a built-in webview")
    parser.add_argument("--no-window", action="store_true", help="run the local server without opening a window")
    args = parser.parse_args(raw_args)

    existing = read_state()
    existing_url = str(existing.get("url") or "")
    if existing_url and server_ready(existing_url):
        if args.no_window:
            print(f"CTX is already running at {existing_url}")
            return 0
        open_window(existing_url, prefer_webview=not args.browser)
        return 0

    if args.port and server_ready(f"http://127.0.0.1:{args.port}/"):
        url = f"http://127.0.0.1:{args.port}/"
        if args.no_window:
            print(f"CTX is already running at {url}")
            return 0
        open_window(url, prefer_webview=not args.browser)
        return 0

    try:
        server = dashboard.make_server("127.0.0.1", args.port, args.db)
    except OSError as exc:
        if args.port == 0:
            print(f"CTX could not start: {exc}", file=sys.stderr)
            return 1
        try:
            server = dashboard.make_server("127.0.0.1", 0, args.db)
        except (OSError, ValueError) as fallback_exc:
            print(f"CTX could not start: {fallback_exc}", file=sys.stderr)
            return 1
        print(f"Port {args.port} is busy; using port {server.server_address[1]}.", file=sys.stderr)
    except ValueError as exc:
        print(f"CTX could not start: {exc}", file=sys.stderr)
        return 1

    url = f"http://127.0.0.1:{server.server_address[1]}/"
    thread = threading.Thread(target=server.serve_forever, name="ctx-dashboard", daemon=True)
    thread.start()
    try:
        if not wait_until_ready(url):
            print("CTX started but its dashboard did not answer.", file=sys.stderr)
            return 1
        write_state(url)
        if args.no_window:
            print(f"CTX is running at {url}\nPress Ctrl+C to stop.")
            try:
                thread.join()
            except KeyboardInterrupt:
                pass
        else:
            mode = open_window(url, prefer_webview=not args.browser)
            if mode == "browser":
                print(f"CTX is running at {url}\nClose the browser tab or press Ctrl+C to stop.")
                try:
                    thread.join()
                except KeyboardInterrupt:
                    pass
    finally:
        clear_state(url)
        server.shutdown()
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
