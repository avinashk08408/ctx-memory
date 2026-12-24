"""Check for CTX releases and install a standalone Linux update from the dashboard."""

from __future__ import annotations

import hashlib
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tarfile
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from pathlib import Path
from typing import Any

from . import __version__, paths
from .errors import CTXError

UPDATE_URL_ENV = "CTX_UPDATE_URL"
UPDATE_REPO_ENV = "CTX_UPDATE_REPO"
DEFAULT_UPDATE_URL = "https://avinashk08408.github.io/ctx-website/downloads/manifest.json"
CACHE_SECONDS = 300
MAX_MANIFEST_BYTES = 2 * 1024 * 1024
MAX_ASSET_BYTES = 600 * 1024 * 1024

_cache: dict[tuple[str, str, str], tuple[float, dict[str, Any]]] = {}
_apply_lock = threading.Lock()


class UpdateError(CTXError):
    """An update could not be checked, downloaded, verified, or staged."""


def platform_key() -> str:
    machine = (os.uname().machine if hasattr(os, "uname") else "").lower()
    arch = "arm64" if machine in ("arm64", "aarch64") else "x86_64"
    if sys.platform.startswith("linux"):
        return f"linux-{arch}"
    if sys.platform == "darwin":
        return f"macos-{arch}"
    if sys.platform == "win32":
        return f"windows-{arch}"
    return f"{sys.platform}-{arch}"


def platform_os() -> str:
    if sys.platform.startswith("linux"):
        return "linux"
    if sys.platform == "darwin":
        return "macos"
    if sys.platform == "win32":
        return "windows"
    return sys.platform


def version_key(value: str) -> tuple[tuple[int, ...], int, str]:
    text = str(value or "").strip().lstrip("vV")
    main, _, pre = text.partition("-")
    main = main.split("+", 1)[0]
    numbers: list[int] = []
    for part in main.split("."):
        match = re.match(r"\d+", part)
        numbers.append(int(match.group()) if match else 0)
    numbers = (numbers + [0, 0, 0, 0])[:4]
    return (tuple(numbers), 0 if pre else 1, pre)


def is_newer(latest: str, current: str = __version__) -> bool:
    return version_key(latest) > version_key(current)


def manifest_url() -> str:
    explicit = os.environ.get(UPDATE_URL_ENV, "").strip()
    if explicit:
        return explicit
    repo = os.environ.get(UPDATE_REPO_ENV, "").strip().strip("/")
    if repo:
        return f"https://api.github.com/repos/{repo}/releases/latest"
    if getattr(sys, "frozen", False):
        return DEFAULT_UPDATE_URL
    return ""


def _safe_url(url: str) -> str:
    parts = urllib.parse.urlsplit(url)
    if parts.scheme == "https":
        return url
    if parts.scheme == "http" and parts.hostname in ("127.0.0.1", "localhost", "::1"):
        return url
    raise UpdateError("Update files must use HTTPS.")


def _open_url(url: str, timeout: float = 8.0):
    request = urllib.request.Request(
        _safe_url(url),
        headers={"Accept": "application/json, application/octet-stream;q=0.9, */*;q=0.8", "User-Agent": f"CTX-Memory/{__version__}"},
    )
    try:
        return urllib.request.urlopen(request, timeout=timeout)
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            raise UpdateError("No release information was found at the update address.") from None
        raise UpdateError(f"The update server answered with HTTP {exc.code}.") from None
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        reason = getattr(exc, "reason", exc)
        raise UpdateError(f"Could not reach the update server: {reason}") from None


def _read_manifest(url: str) -> dict[str, Any]:
    with _open_url(url) as response:
        raw = response.read(MAX_MANIFEST_BYTES + 1)
    if len(raw) > MAX_MANIFEST_BYTES:
        raise UpdateError("The update manifest is too large.")
    try:
        data = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        raise UpdateError("The update server did not return valid JSON.") from None
    if not isinstance(data, dict):
        raise UpdateError("The update manifest is not a JSON object.")
    return data


def _sha256(value: Any) -> str:
    text = str(value or "").strip().lower()
    if text.startswith("sha256:"):
        text = text[7:]
    return text if re.fullmatch(r"[0-9a-f]{64}", text) else ""


def _asset_from_entry(entry: Any, base_url: str) -> dict[str, Any] | None:
    if isinstance(entry, str):
        url = urllib.parse.urljoin(base_url, entry)
        return {"url": url, "sha256": "", "size": 0, "name": Path(urllib.parse.urlsplit(url).path).name}
    if not isinstance(entry, dict):
        return None
    raw_url = entry.get("url") or entry.get("browser_download_url") or entry.get("file")
    if not raw_url:
        return None
    url = urllib.parse.urljoin(base_url, str(raw_url))
    name = str(entry.get("name") or Path(urllib.parse.urlsplit(url).path).name)
    try:
        size = int(entry.get("size") or 0)
    except (TypeError, ValueError):
        size = 0
    return {"url": url, "sha256": _sha256(entry.get("sha256") or entry.get("digest")), "size": size, "name": name}


def _pick_asset(data: dict[str, Any], manifest_url: str) -> dict[str, Any] | None:
    key = platform_key()
    os_name = platform_os()
    for collection_name in ("assets", "platforms"):
        collection = data.get(collection_name)
        if isinstance(collection, dict):
            for name in (key, os_name):
                asset = _asset_from_entry(collection.get(name), manifest_url)
                if asset:
                    return asset
        if isinstance(collection, list):
            matches: list[tuple[int, dict[str, Any]]] = []
            for item in collection:
                if not isinstance(item, dict):
                    continue
                asset = _asset_from_entry(item, manifest_url)
                if not asset:
                    continue
                lowered = asset["name"].lower()
                score = 0
                if os_name in lowered:
                    score += 2
                arch = key.split("-", 1)[1]
                if arch in lowered or (arch == "arm64" and "aarch64" in lowered) or (arch == "x86_64" and "amd64" in lowered):
                    score += 2
                if score:
                    matches.append((score, asset))
            if matches:
                matches.sort(key=lambda pair: pair[0], reverse=True)
                return matches[0][1]
    return _asset_from_entry(data, manifest_url)


def install_info() -> dict[str, Any]:
    frozen = bool(getattr(sys, "frozen", False))
    if not frozen:
        return {
            "install_kind": "source",
            "can_install": False,
            "install_reason": "This CTX is running from source. Update the source checkout and restart it; the dashboard can only install updates for the standalone app.",
            "install_dir": None,
        }
    target = Path(sys.executable).resolve().parent
    if sys.platform.startswith("linux"):
        return {
            "install_kind": "standalone-linux",
            "can_install": True,
            "install_reason": None,
            "install_dir": target,
        }
    return {
        "install_kind": "standalone",
        "can_install": False,
        "install_reason": "In-app updates are currently available for the standalone Linux app only.",
        "install_dir": target,
    }


def _public(info: dict[str, Any]) -> dict[str, Any]:
    return {key: value for key, value in info.items() if not key.startswith("_")}


def public_update_info(info: dict[str, Any]) -> dict[str, Any]:
    return _public(info)


def _check(refresh: bool = False) -> dict[str, Any]:
    current = __version__
    url = manifest_url()
    install = install_info()
    base: dict[str, Any] = {
        "current_version": current,
        "latest_version": None,
        "update_available": False,
        "configured": bool(url),
        "can_install": install["can_install"],
        "install_kind": install["install_kind"],
        "install_reason": install["install_reason"],
        "message": "",
        "release_notes": "",
        "published_at": None,
        "asset": None,
        "error": None,
    }
    if not url:
        base["message"] = "Automatic update checks are not configured for this build."
        return base
    cache_key = (url, current, platform_key())
    if not refresh:
        cached = _cache.get(cache_key)
        if cached and time.time() - cached[0] < CACHE_SECONDS:
            return dict(cached[1])
    try:
        data = _read_manifest(url)
        latest = str(data.get("version") or data.get("tag_name") or "").strip()
        if latest.lower().startswith("v"):
            latest = latest[1:]
        if not latest:
            raise UpdateError("The update manifest is missing a version.")
        asset = _pick_asset(data, url)
        notes = str(data.get("notes") or data.get("body") or data.get("release_notes") or "").strip()
        base.update({
            "latest_version": latest,
            "update_available": is_newer(latest, current),
            "release_notes": notes,
            "published_at": data.get("published_at") or data.get("generated") or None,
            "_asset": asset,
        })
        if not base["update_available"]:
            base["message"] = f"CTX {current} is up to date."
        elif not asset:
            base["update_available"] = False
            base["error"] = "This release does not include an update package for this computer."
        else:
            base["asset"] = {
                "name": asset.get("name") or "update",
                "size": int(asset.get("size") or 0),
                "sha256": asset.get("sha256") or "",
            }
    except UpdateError as exc:
        base["error"] = exc.message
        base["message"] = exc.message
    except Exception as exc:  # keep the dashboard usable when a feed is malformed
        base["error"] = f"Could not check for updates: {exc}"
        base["message"] = base["error"]
    _cache[cache_key] = (time.time(), dict(base))
    return base


def check_for_update(refresh: bool = False) -> dict[str, Any]:
    return _public(_check(refresh=refresh))


def _download(asset: dict[str, Any], destination: Path) -> None:
    expected = _sha256(asset.get("sha256"))
    if not expected:
        raise UpdateError("The release is missing a SHA-256 checksum, so CTX will not install it.")
    url = _safe_url(str(asset.get("url") or ""))
    declared_size = int(asset.get("size") or 0)
    if declared_size > MAX_ASSET_BYTES:
        raise UpdateError("The update package is larger than CTX allows.")
    digest = hashlib.sha256()
    total = 0
    with _open_url(url, timeout=30.0) as response, destination.open("wb") as handle:
        while True:
            chunk = response.read(1024 * 1024)
            if not chunk:
                break
            total += len(chunk)
            if total > MAX_ASSET_BYTES:
                raise UpdateError("The update package is larger than CTX allows.")
            digest.update(chunk)
            handle.write(chunk)
    if total == 0:
        raise UpdateError("The update package was empty.")
    if declared_size and total != declared_size:
        raise UpdateError("The downloaded update size did not match the release manifest.")
    if digest.hexdigest().lower() != expected:
        raise UpdateError("The downloaded update failed its SHA-256 checksum. It was not installed.")


def _extract_archive(archive: Path, extract_dir: Path) -> None:
    extract_dir.mkdir(parents=True, exist_ok=True)
    root = extract_dir.resolve()
    with tarfile.open(archive, "r:*") as bundle:
        members = bundle.getmembers()
        for member in members:
            candidate = (extract_dir / member.name).resolve()
            if candidate != root and root not in candidate.parents:
                raise UpdateError("The update package contains an unsafe file path.")
            if member.issym() or member.islnk() or member.isdev() or member.isfifo():
                raise UpdateError("The update package contains unsupported special files.")
        if hasattr(tarfile, "data_filter"):
            bundle.extractall(extract_dir, filter="data")
        else:
            bundle.extractall(extract_dir)


def _find_linux_app(extract_dir: Path) -> Path:
    matches: list[Path] = []
    for candidate in extract_dir.rglob("CTX Memory"):
        if candidate.is_file() and (candidate.parent / "_internal").is_dir():
            matches.append(candidate.parent)
    unique = sorted({path.resolve() for path in matches})
    if len(unique) != 1:
        raise UpdateError("The update package does not contain a CTX Memory application folder.")
    return unique[0]


def _installer_script(target: Path, new_dir: Path, backup: Path, staging: Path, script: Path, log_path: Path) -> None:
    args = " ".join(shlex.quote(arg) for arg in sys.argv[1:])
    script.write_text(
        "#!/bin/sh\n"
        "set -eu\n"
        f"PID={os.getpid()}\n"
        f"TARGET={shlex.quote(str(target))}\n"
        f"NEW={shlex.quote(str(new_dir))}\n"
        f"BACKUP={shlex.quote(str(backup))}\n"
        f"STAGING={shlex.quote(str(staging))}\n"
        f"LOG={shlex.quote(str(log_path))}\n"
        "i=0\n"
        'while kill -0 "$PID" 2>/dev/null; do\n'
        "  i=$((i + 1))\n"
        "  if [ $i -ge 600 ]; then exit 1; fi\n"
        "  sleep 0.2\n"
        "done\n"
        'rm -rf "$BACKUP"\n'
        'if [ -e "$TARGET" ]; then mv "$TARGET" "$BACKUP"; fi\n'
        'if ! mv "$NEW" "$TARGET"; then\n'
        '  if [ -e "$BACKUP" ]; then rm -rf "$TARGET"; mv "$BACKUP" "$TARGET"; fi\n'
        "  exit 1\n"
        "fi\n"
        'rm -rf "$BACKUP"\n'
        'rm -rf "$STAGING"\n'
        'chmod +x "$TARGET/CTX Memory" 2>/dev/null || true\n'
        'cd "$TARGET"\n'
        f'nohup "$TARGET/CTX Memory" {args} >>"$LOG" 2>&1 &\n',
        encoding="utf-8",
    )
    script.chmod(0o700)


def _stage_linux_update(asset: dict[str, Any], target: Path) -> dict[str, Any]:
    target.parent.mkdir(parents=True, exist_ok=True)
    staging = Path(tempfile.mkdtemp(prefix=".ctx-memory-update-", dir=str(target.parent)))
    new_dir = target.parent / f".ctx-memory-update-new-{uuid.uuid4().hex}"
    script_path = target.parent / f".ctx-memory-update-{uuid.uuid4().hex}.sh"
    try:
        archive = staging / "update.tar.gz"
        _download(asset, archive)
        extract_dir = staging / "extract"
        _extract_archive(archive, extract_dir)
        staged_app = _find_linux_app(extract_dir)
        shutil.move(str(staged_app), str(new_dir))
        log_dir = paths.default_data_dir()
        log_dir.mkdir(parents=True, exist_ok=True)
        log_path = log_dir / "update.log"
        backup = target.parent / f".ctx-memory-update-backup-{uuid.uuid4().hex}"
        _installer_script(target, new_dir, backup, staging, script_path, log_path)
        return {"new_dir": new_dir, "script": script_path, "staging": staging}
    except Exception:
        shutil.rmtree(staging, ignore_errors=True)
        shutil.rmtree(new_dir, ignore_errors=True)
        try:
            script_path.unlink()
        except OSError:
            pass
        raise


def apply_update() -> dict[str, Any]:
    if not _apply_lock.acquire(blocking=False):
        raise UpdateError("An update is already being prepared.")
    try:
        info = _check(refresh=True)
        if not info.get("configured"):
            raise UpdateError(info.get("message") or "Automatic updates are not configured for this build.")
        if info.get("error"):
            raise UpdateError(str(info["error"]))
        if not info.get("update_available"):
            raise UpdateError("CTX is already up to date.")
        if not info.get("can_install"):
            raise UpdateError(info.get("install_reason") or "This CTX installation cannot update itself.")
        asset = info.get("_asset")
        if not isinstance(asset, dict) or not asset.get("url"):
            raise UpdateError("This release does not include an update package for this computer.")
        target = Path(sys.executable).resolve().parent
        if not (target / "CTX Memory").is_file():
            raise UpdateError("CTX could not find its installed application folder.")
        staged = _stage_linux_update(asset, target)
        try:
            subprocess.Popen(
                ["/bin/sh", str(staged["script"])],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                start_new_session=True,
                close_fds=True,
            )
        except OSError as exc:
            shutil.rmtree(staged["staging"], ignore_errors=True)
            shutil.rmtree(staged["new_dir"], ignore_errors=True)
            try:
                staged["script"].unlink()
            except OSError:
                pass
            raise UpdateError(f"Could not start the update installer: {exc}") from None
        return {"latest_version": info["latest_version"], "restarting": True}
    finally:
        _apply_lock.release()
