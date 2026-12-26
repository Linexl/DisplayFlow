"""
DisplayFlow — Update Checker & In-App Overwrite Updater
Checks GitHub releases for new versions, downloads DisplayFlow_Setup.exe
with progress reporting, and launches it with Windows UAC confirmation
for seamless overwrite installation.
"""

import ctypes
import json
import re
import sys
import tempfile
import threading
import urllib.error
import urllib.request
from pathlib import Path
from urllib.parse import unquote

CURRENT_VERSION = "2.0.12"
GITHUB_REPO = "Linexl/DisplayFlow"
RELEASES_URL = f"https://api.github.com/repos/{GITHUB_REPO}/releases/latest"
LATEST_WEB_URL = f"https://github.com/{GITHUB_REPO}/releases/latest"
DOWNLOAD_URL_TMPL = f"https://github.com/{GITHUB_REPO}/releases/download/{{tag}}/DisplayFlow_{{tag}}_Setup.exe"
EXPANDED_ASSETS_URL_TMPL = f"https://github.com/{GITHUB_REPO}/releases/expanded_assets/{{tag}}"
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


def _resolve_installer_url_web(tag):
    """Resolve the Windows setup executable URL via GitHub web endpoints (no API rate limit)."""
    direct_url = DOWNLOAD_URL_TMPL.format(tag=tag)
    try:
        head_req = urllib.request.Request(
            direct_url,
            method="HEAD",
            headers={"User-Agent": "DisplayFlow-UpdateCheck"},
        )
        with urllib.request.urlopen(head_req, timeout=8) as resp:
            if getattr(resp, "status", 200) == 200:
                return direct_url
    except Exception:
        pass

    try:
        assets_req = urllib.request.Request(
            EXPANDED_ASSETS_URL_TMPL.format(tag=tag),
            headers={"User-Agent": "DisplayFlow-UpdateCheck"},
        )
        with urllib.request.urlopen(assets_req, timeout=8) as resp:
            html = resp.read().decode("utf-8", errors="ignore")
        matches = re.findall(r'href="(/[^"]+/releases/download/[^"]+\.exe)"', html, flags=re.IGNORECASE)
        fallback = None
        for rel_path in matches:
            fname = rel_path.rsplit("/", 1)[-1].lower()
            full_url = f"https://github.com{rel_path}"
            if fname.startswith("displayflow") and "setup" in fname:
                return full_url
            if fallback is None:
                fallback = full_url
        return fallback
    except Exception:
        return None


def _fetch_latest_via_web():
    """Fetch latest release tag via github.com/releases/latest 302 redirect (no 60 req/hr limit)."""
    try:
        req = urllib.request.Request(
            LATEST_WEB_URL,
            method="HEAD",
            headers={"User-Agent": "DisplayFlow-UpdateCheck"},
        )
        with urllib.request.urlopen(req, timeout=10) as response:
            final_url = response.geturl()
    except urllib.error.HTTPError as exc:
        if exc.code != 405:
            raise
        req = urllib.request.Request(
            LATEST_WEB_URL,
            headers={"User-Agent": "DisplayFlow-UpdateCheck"},
        )
        with urllib.request.urlopen(req, timeout=10) as response:
            final_url = response.geturl()

    if "/releases/tag/" not in final_url:
        return "", RELEASES_PAGE_URL, None
    latest_tag = unquote(
        final_url.rsplit("/releases/tag/", 1)[1].split("?")[0].split("#")[0].strip("/")
    )
    release_url = f"https://github.com/{GITHUB_REPO}/releases/tag/{latest_tag}"
    installer_url = None
    if latest_tag and _parse_version(latest_tag) > _parse_version(CURRENT_VERSION):
        installer_url = _resolve_installer_url_web(latest_tag)
    return latest_tag, release_url, installer_url


def _fetch_latest_via_api():
    """Fallback release lookup via GitHub REST API."""
    req = urllib.request.Request(
        RELEASES_URL,
        headers={"User-Agent": "DisplayFlow-UpdateCheck"},
    )
    with urllib.request.urlopen(req, timeout=10) as response:
        data = json.loads(response.read().decode("utf-8"))
    latest_tag = data.get("tag_name", "")
    release_url = data.get("html_url", RELEASES_PAGE_URL)
    installer_url = _find_installer_url(data.get("assets", []))
    return latest_tag, release_url, installer_url


def check_for_update(callback, on_error=None):
    """Check GitHub for a newer release in a background thread.
    Prefers the web redirect endpoint to bypass the unauthenticated 60 req/hr API limit.
    Calls callback(version, release_url, installer_url) if an update is available,
    callback(None, None, None) if already up to date, or on_error(msg) on failure."""

    def do_check():
        last_err = None
        result = None
        for fetcher in (_fetch_latest_via_web, _fetch_latest_via_api):
            try:
                result = fetcher()
                break
            except Exception as exc:
                last_err = exc

        if result is None:
            if on_error is not None:
                on_error(str(last_err or "network_error"))
            else:
                _invoke_check_callback(callback, None, None, None)
            return

        latest_tag, release_url, installer_url = result
        latest_version = _parse_version(latest_tag) if latest_tag else (0,)
        current_version = _parse_version(CURRENT_VERSION)

        if latest_tag and latest_version > current_version:
            _invoke_check_callback(callback, latest_tag, release_url, installer_url)
        else:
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
