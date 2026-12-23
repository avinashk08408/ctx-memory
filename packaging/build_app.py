"""Build the CTX desktop application for the current operating system."""

from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def run(*args: str) -> None:
    print("+", " ".join(args))
    subprocess.check_call(args, cwd=ROOT)


def main() -> int:
    parser = argparse.ArgumentParser(description="Build the CTX desktop app and bundled MCP server.")
    parser.add_argument("--webview", action="store_true", help="also bundle pywebview for an in-app window")
    args = parser.parse_args()
    run(sys.executable, "-m", "pip", "install", "-e", str(ROOT))
    packages = ["pyinstaller"]
    if args.webview:
        packages.append("pywebview")
    run(sys.executable, "-m", "pip", "install", *packages)
    run(sys.executable, "-m", "PyInstaller", "--clean", "--noconfirm", str(ROOT / "packaging" / "ctx_app.spec"))
    app_dist = ROOT / "dist" / ("CTX Memory.app" if sys.platform == "darwin" else "CTX Memory")
    run(
        sys.executable, "-m", "PyInstaller", "--noconfirm",
        "--distpath", str(app_dist),
        "--workpath", str(ROOT / "build" / "ctx-server"),
        str(ROOT / "packaging" / "ctx_server.spec"),
    )
    print(f"\nBuilt: {app_dist}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
