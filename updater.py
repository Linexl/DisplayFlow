"""
DisplayFlow — Update Checker & In-App Overwrite Updater
Checks GitHub releases for new versions, downloads DisplayFlow_Setup.exe
with progress reporting, and launches it with Windows UAC confirmation
for seamless overwrite installation.
"""

import ctypes
import json
import sys
import tempfile
import threading
import urllib.request
from pathlib import Path

CURRENT_VERSION = "2.0.10"
GITHUB_REPO = "Linexl/DisplayFlow"
RELEASES_URL = f"https://api.github.com/repos/{GITHUB_REPO}/releases/latest"
RELEASES_PAGE_URL = f"https://github.com/{GITHUB_REPO}/releases"


def _parse_version(version_str):
    """Parse version string like '1.0' or 'v1.2.3' into a tuple of ints."""
    v = version_str.strip().lstrip("v")
    try:
        return tuple(int(x) for x in v.split("."))
    except ValueError:
        return (0,)


def _find_installer_url(assets):
    """Pick DisplayFlow_Setup.exe (or fallback .exe) browser_download_url from release assets."""
    if not isinstance(assets, list):
        return None
    fallback = None
    for asset in assets:
        if not isinstance(asset, dict):
            continue
        name = str(asset.get("name", "")).strip().lower()
        dl_url = asset.get("browser_download_url")
        if not dl_url:
            continue
        if name.startswith("displayflow") and "setup" in name and name.endswith(".exe"):
            return dl_url
        if name.endswith(".exe") and fallback is None:
            fallback = dl_url
    return fallback


def _invoke_check_callback(callback, version, release_url, installer_url):
    try:
        callback(version, release_url, installer_url)
    except TypeError:
        # Backward compatibility if a 2-arg callback is supplied
        callback(version, release_url)


def format_size(num_bytes):
    """Format a byte count cleanly for UI progress text."""
    try:
        n = float(max(0, int(num_bytes)))
    except (TypeError, ValueError):
        return "0 B"
    if n < 1024:
        return f"{int(n)} B"
    if n < 1024 * 1024:
        return f"{n / 1024:.0f} KB"
    return f"{n / (1024 * 1024):.1f} MB"


def check_for_update(callback):
    """Check GitHub for a newer release in a background thread.
    Calls callback(version, release_url, installer_url) if an update is available,
    or callback(None, None, None) otherwise."""

    def do_check():
        try:
            req = urllib.request.Request(
                RELEASES_URL,
                headers={"User-Agent": "DisplayFlow-UpdateCheck"},
            )
            with urllib.request.urlopen(req, timeout=10) as response:
                data = json.loads(response.read().decode("utf-8"))

            latest_tag = data.get("tag_name", "")
            latest_version = _parse_version(latest_tag)
            current_version = _parse_version(CURRENT_VERSION)

            if latest_version > current_version:
                release_url = data.get("html_url", RELEASES_PAGE_URL)
                installer_url = _find_installer_url(data.get("assets", []))
                _invoke_check_callback(callback, latest_tag, release_url, installer_url)
            else:
                _invoke_check_callback(callback, None, None, None)
        except Exception:
            # Network error, private repo 404, etc. — fail silently
            _invoke_check_callback(callback, None, None, None)

    threading.Thread(target=do_check, daemon=True).start()


def download_installer(url, version, on_progress=None, cancel_event=None):
    """Stream-download the Windows setup executable to %TEMP% and return its path.
    Raises RuntimeError if cancelled."""
    clean_ver = "".join(c for c in str(version).strip().lstrip("v") if c.isalnum() or c in "._-") or "latest"
    dest_path = Path(tempfile.gettempdir()) / f"DisplayFlow_Setup_{clean_ver}.exe"
    part_path = dest_path.with_suffix(".exe.part")

    req = urllib.request.Request(url, headers={"User-Agent": "DisplayFlow-Updater"})
    try:
        with urllib.request.urlopen(req, timeout=30) as response:
            headers = getattr(response, "headers", None)
            raw_len = headers.get("Content-Length") if headers else None
            total_bytes = int(raw_len) if (raw_len and str(raw_len).isdigit()) else 0
            downloaded = 0

            with open(part_path, "wb") as out_f:
                while True:
                    if cancel_event is not None and cancel_event.is_set():
                        raise RuntimeError("cancelled")
                    chunk = response.read(65536)
                    if not chunk:
                        break
                    out_f.write(chunk)
                    downloaded += len(chunk)
                    if on_progress is not None:
                        try:
                            on_progress(downloaded, total_bytes)
                        except Exception:
                            pass

        if cancel_event is not None and cancel_event.is_set():
            raise RuntimeError("cancelled")
        part_path.replace(dest_path)
        return str(dest_path)
    except Exception:
        try:
            if part_path.exists():
                part_path.unlink()
        except OSError:
            pass
        raise


def launch_installer_overwrite(installer_path):
    """Launch DisplayFlow_Setup.exe in silent overwrite mode via Windows ShellExecute.
    Using verb 'open' lets Windows trigger the installer's built-in UAC prompt while
    preserving runasoriginaluser for automatic relaunch. Returns True if launched."""
    if sys.platform != "win32":
        return False
    try:
        ret = ctypes.windll.shell32.ShellExecuteW(
            None,
            "open",
            str(installer_path),
            "/SILENT /NORESTART",
            None,
            1,  # SW_SHOWNORMAL
        )
        return int(ret) > 32
    except Exception:
        return False
