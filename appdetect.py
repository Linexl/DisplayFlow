"""
DisplayFlow — App-Aware Detection Engine
Detects running games and mapped applications to auto-switch profiles.

Detection layers (GPU-vendor independent):
1. Windows GameConfigStore — OS-level game registry (auto-populated)
2. Steam/Epic/GOG library scan — identifies installed game executables
3. Fullscreen + borderless detection — catches unknown games
4. DirectX/Vulkan DLL check — confirms rendering API usage
5. User-defined app rules — manual exe-to-profile mapping
"""

import os
import ctypes
import ctypes.wintypes
import threading
import time
import winreg

import psutil


# ============================================================
# Known Games Database (built from multiple sources)
# ============================================================

_known_game_exes = set()  # lowercase full paths
_known_games_lock = threading.Lock()
_games_scanned = False


def _scan_gameconfigstore():
    """Read Windows GameConfigStore — the OS already knows what's a game."""
    games = set()
    base = r"System\GameConfigStore\Children"
    try:
        root = winreg.OpenKey(winreg.HKEY_CURRENT_USER, base)
        i = 0
        while True:
            try:
                child_name = winreg.EnumKey(root, i)
                child = winreg.OpenKey(root, child_name)
                try:
                    path, _ = winreg.QueryValueEx(child, "MatchedExeFullPath")
                    games.add(path.lower())
                except FileNotFoundError:
                    pass
                winreg.CloseKey(child)
                i += 1
            except OSError:
                break
        winreg.CloseKey(root)
    except (FileNotFoundError, OSError):
        pass
    return games


def _scan_steam_library():
    """Parse Steam library for installed game executables."""
    games = set()
    try:
        import vdf
        key = winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam")
        steam_path, _ = winreg.QueryValueEx(key, "SteamPath")
        winreg.CloseKey(key)

        vdf_path = os.path.join(steam_path, "steamapps", "libraryfolders.vdf")
        if not os.path.exists(vdf_path):
            return games
        with open(vdf_path, "r") as f:
            data = vdf.load(f)

        folders = []
        for k, v in data.get("libraryfolders", {}).items():
            if k.isdigit() and "path" in v:
                folders.append(v["path"])

        for folder in folders:
            steamapps = os.path.join(folder, "steamapps")
            if not os.path.isdir(steamapps):
                continue
            for filename in os.listdir(steamapps):
                if filename.startswith("appmanifest_") and filename.endswith(".acf"):
                    try:
                        acf_path = os.path.join(steamapps, filename)
                        with open(acf_path, "r", encoding="utf-8", errors="ignore") as f:
                            manifest = vdf.load(f)
                        app_state = manifest.get("AppState", {})
                        installdir = app_state.get("installdir", "")
                        if installdir:
                            game_dir = os.path.join(steamapps, "common", installdir)
                            if os.path.isdir(game_dir):
                                # Add all exe files in the game directory (top level)
                                for item in os.listdir(game_dir):
                                    if item.lower().endswith(".exe"):
                                        games.add(os.path.join(game_dir, item).lower())
                    except Exception:
                        pass
    except Exception:
        pass
    return games


def _scan_epic_library():
    """Parse Epic Games Store manifests for installed games."""
    games = set()
    import json
    manifest_dir = os.path.join(
        os.environ.get("ProgramData", r"C:\ProgramData"),
        "Epic", "EpicGamesLauncher", "Data", "Manifests"
    )
    if not os.path.isdir(manifest_dir):
        return games
    try:
        for filename in os.listdir(manifest_dir):
            if filename.endswith(".item"):
                filepath = os.path.join(manifest_dir, filename)
                with open(filepath, "r", encoding="utf-8") as f:
                    data = json.load(f)
                install_loc = data.get("InstallLocation", "")
                exe = data.get("LaunchExecutable", "")
                if install_loc and exe:
                    full_path = os.path.join(install_loc, exe)
                    games.add(full_path.lower())
    except Exception:
        pass
    return games


def build_known_games():
    """Scan all sources and build the known games database."""
    global _known_game_exes, _games_scanned
    with _known_games_lock:
        all_games = set()
        all_games.update(_scan_gameconfigstore())
        all_games.update(_scan_steam_library())
        all_games.update(_scan_epic_library())
        _known_game_exes = all_games
        _games_scanned = True
    return len(all_games)


def is_known_game(exe_path):
    """Check if an exe path is a known game."""
    if not _games_scanned:
        build_known_games()
    with _known_games_lock:
        return exe_path.lower() in _known_game_exes


def get_detected_games():
    """Return (scanned, [(exe_basename, full_path), ...]) sorted by basename."""
    with _known_games_lock:
        scanned = _games_scanned
        paths = list(_known_game_exes)
    items = sorted(((os.path.basename(p), p) for p in paths), key=lambda x: x[0].lower())
    return scanned, items


def get_detected_productivity_apps():
    """Return (running_exes, all_known_exes) for productivity apps."""
    known = sorted(AppDetector.PRODUCTIVITY_APPS)
    known_set = AppDetector.PRODUCTIVITY_APPS
    running = set()
    try:
        for proc in psutil.process_iter(["name"]):
            try:
                name = (proc.info.get("name") or "").lower()
                if name and name in known_set:
                    running.add(name)
            except (psutil.AccessDenied, psutil.NoSuchProcess, psutil.ZombieProcess):
                pass
    except Exception:
        pass
    return sorted(running), known


# ============================================================
# Fullscreen Detection (GPU-independent)
# ============================================================

_user32 = ctypes.WinDLL("user32", use_last_error=True)


class MONITORINFO(ctypes.Structure):
    _fields_ = [
        ("cbSize", ctypes.wintypes.DWORD),
        ("rcMonitor", ctypes.wintypes.RECT),
        ("rcWork", ctypes.wintypes.RECT),
        ("dwFlags", ctypes.wintypes.DWORD),
    ]


def is_foreground_fullscreen():
    """Check if the foreground window is fullscreen and borderless.
    Returns (is_fullscreen, pid) or (False, None)."""
    hwnd = _user32.GetForegroundWindow()
    if not hwnd:
        return False, None

    rect = ctypes.wintypes.RECT()
    _user32.GetWindowRect(hwnd, ctypes.byref(rect))

    monitor = _user32.MonitorFromWindow(hwnd, 2)  # MONITOR_DEFAULTTONEAREST
    mi = MONITORINFO()
    mi.cbSize = ctypes.sizeof(MONITORINFO)
    _user32.GetMonitorInfoW(monitor, ctypes.byref(mi))

    screen = mi.rcMonitor
    is_fs = (rect.left <= screen.left and
             rect.top <= screen.top and
             rect.right >= screen.right and
             rect.bottom >= screen.bottom)

    # Check if window lacks title bar (not just maximised)
    GWL_STYLE = -16
    WS_CAPTION = 0x00C00000
    style = _user32.GetWindowLongW(hwnd, GWL_STYLE)
    no_border = not (style & WS_CAPTION)

    if is_fs and no_border:
        pid = ctypes.wintypes.DWORD()
        _user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        return True, pid.value

    return False, None


# ============================================================
# DirectX/Vulkan DLL Detection
# ============================================================

GAME_RENDER_DLLS = {"d3d9.dll", "d3d11.dll", "d3d12.dll", "vulkan-1.dll"}
# dxgi.dll excluded — too many non-game apps load it (browsers, etc.)


def process_uses_game_rendering(pid):
    """Check if a process has game rendering DLLs loaded."""
    try:
        proc = psutil.Process(pid)
        for mmap in proc.memory_maps(grouped=False):
            dll_name = os.path.basename(mmap.path).lower()
            if dll_name in GAME_RENDER_DLLS:
                return True
    except (psutil.AccessDenied, psutil.NoSuchProcess, psutil.ZombieProcess):
        pass
    return False


# ============================================================
# Foreground App Detection
# ============================================================

_kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
_PROCESS_QUERY_LIMITED_INFORMATION = 0x1000


def _query_process_image_path(pid):
    """Low-privilege read-only exe path query (no memory access, ACE-friendly)."""
    handle = _kernel32.OpenProcess(_PROCESS_QUERY_LIMITED_INFORMATION, False, int(pid))
    if not handle:
        return None
    try:
        buf_len = ctypes.wintypes.DWORD(1024)
        buf = ctypes.create_unicode_buffer(buf_len.value)
        if _kernel32.QueryFullProcessImageNameW(handle, 0, buf, ctypes.byref(buf_len)):
            return buf.value
        return None
    finally:
        _kernel32.CloseHandle(handle)


def get_foreground_exe():
    """Get the executable path of the current foreground window process."""
    hwnd = _user32.GetForegroundWindow()
    if not hwnd:
        return None
    pid = ctypes.wintypes.DWORD()
    _user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    if pid.value == 0:
        return None
    try:
        proc = psutil.Process(pid.value)
        return proc.exe()
    except psutil.AccessDenied:
        return _query_process_image_path(pid.value)
    except psutil.NoSuchProcess:
        return None


# ============================================================
# App Detection Manager
# ============================================================

def format_app_rule(priority, exe_path, profile_name):
    """Build a canonical activity log rule string for an app-aware match."""
    exe_name = os.path.basename(exe_path) if exe_path else ""
    if priority == 3:
        return f"custom:{exe_name}->{profile_name}" if exe_name else f"custom:{profile_name}"
    if priority == 2:
        return f"game:{exe_name}->{profile_name}" if exe_name else f"game:{profile_name}"
    if priority == 1:
        return f"office:{exe_name}->{profile_name}" if exe_name else f"office:{profile_name}"
    return f"revert:{profile_name}"


class AppDetector:
    """Monitors the foreground app and triggers profile switches."""

    def __init__(self, config, profile_manager):
        self.config = config
        self.pm = profile_manager
        self._stop_event = threading.Event()
        self._thread = None
        self._previous_exe = None
        self._pre_app_profile = None  # profile before app-aware switched
        self._pre_app_ambient = False # ambient_mode before app-aware switched
        self._active_app_exe = None   # exe path of the app we switched for
        self._active_app_pid = None   # PID to monitor for exit
        self._active_priority = 0     # 3=custom rule, 2=game, 1=productivity, 0=none
        self._game_dll_cache = {}     # (pid, exe_lower) -> (is_game: bool, timestamp: float)
        self.on_high_priority_exit = None  # callback(fallback_profile) to reconcile after app exit
        self.on_ambient_override = None    # callback(enabled: bool) for UI-only sync
        self.on_apply_failed = None        # callback() to schedule brightness retry on failure

    def is_high_priority_active(self):
        """Return True when any app-aware rule (custom/game/productivity) currently holds override."""
        return bool(self._active_app_pid is not None and self._active_priority > 0)

    is_app_override_active = is_high_priority_active

    def get_expected_match(self):
        """Read-only evaluation of (priority, profile_name, exe_path) that should be active now."""
        if not self.config.get("app_aware_enabled", False):
            return 0, None, None

        tr_prio, tr_prof, tr_exe = 0, None, None
        if self._active_app_pid is not None and psutil.pid_exists(self._active_app_pid):
            tr_exe = self._active_app_exe
            tr_prio, tr_prof = self._classify_foreground(tr_exe)

        fg_exe = get_foreground_exe()
        fg_prio, fg_prof = self._classify_foreground(fg_exe)

        if fg_prio > tr_prio and fg_prof:
            return fg_prio, fg_prof, fg_exe
        if tr_prio > 0 and tr_prof:
            return tr_prio, tr_prof, tr_exe
        if fg_prio > 0 and fg_prof:
            return fg_prio, fg_prof, fg_exe
        return 0, None, None

    def get_expected_profile(self):
        """Read-only evaluation of which (priority, profile_name) should be active right now."""
        prio, prof, _exe = self.get_expected_match()
        return prio, prof

    def start(self):
        """Start the detection thread."""
        self._stop_event.clear()
        self._thread = threading.Thread(target=self._start_with_scan, daemon=True)
        self._thread.start()

    def _start_with_scan(self):
        """Build game database first, then run detection loop."""
        build_known_games()
        self._run_loop()

    def stop(self):
        self._stop_event.set()
        if self._pre_app_ambient:
            self.config.set("ambient_mode", True)
            self._pre_app_ambient = False

    def reload(self):
        """Rebuild game database (e.g., after new game installed)."""
        threading.Thread(target=build_known_games, daemon=True).start()

    def _get_app_rules(self):
        """Get user-defined app-to-profile rules from config."""
        return self.config.get("app_rules", [])

    def _check_user_rules(self, exe_path):
        """Check if the foreground exe matches a user-defined rule.
        Returns profile name or None."""
        if not exe_path:
            return None
        exe_lower = exe_path.lower()
        exe_name = os.path.basename(exe_lower)
        for rule in self._get_app_rules():
            match = rule.get("exe", "").lower()
            profile = rule.get("profile", "")
            if match and profile:
                # Match by full path or just exe name
                if match in exe_lower or match == exe_name:
                    return profile
        return None

    # Known productivity app executables
    PRODUCTIVITY_APPS = {
        # Microsoft Office
        "winword.exe", "excel.exe", "powerpnt.exe", "outlook.exe",
        "onenote.exe", "mspub.exe", "msaccess.exe", "visio.exe", "msteams.exe",
        # Microsoft 365 / Teams
        "teams.exe", "ms-teams.exe",
        # Browsers
        "chrome.exe", "msedge.exe", "firefox.exe", "brave.exe", "opera.exe", "vivaldi.exe", "arc.exe",
        # Communication
        "slack.exe", "discord.exe", "zoom.exe", "webex.exe", "signal.exe", "telegram.exe",
        # Code editors / IDEs
        "code.exe", "devenv.exe", "idea64.exe", "pycharm64.exe", "webstorm64.exe",
        "rider64.exe", "clion64.exe", "goland64.exe", "sublime_text.exe", "atom.exe",
        # Text editors
        "notepad.exe", "notepad++.exe", "wordpad.exe",
        # Terminal / shell
        "windowsterminal.exe", "cmd.exe", "powershell.exe", "pwsh.exe",
        "wt.exe", "conhost.exe", "mintty.exe",
        # File managers / productivity
        "explorer.exe", "dopus.exe", "totalcmd64.exe", "totalcmd.exe",
        # Note taking / docs
        "notion.exe", "obsidian.exe", "evernote.exe", "todoist.exe",
        # PDF / reading
        "acrobat.exe", "acrord32.exe", "foxitreader.exe", "sumatrapdf.exe",
        # Design / creative
        "photoshop.exe", "illustrator.exe", "figma.exe", "gimp-2.10.exe",
        # Remote / admin
        "mstsc.exe", "putty.exe", "winscp.exe", "filezilla.exe",
    }

    def _detect_productivity(self, exe_path):
        """Detect if the foreground app is a known productivity app."""
        if not exe_path:
            return False
        exe_name = os.path.basename(exe_path).lower()
        return exe_name in self.PRODUCTIVITY_APPS

    def _detect_game(self, exe_path):
        """Detect if the foreground app is a game using layered detection.
        Returns True if it's a game."""
        if not exe_path:
            return False

        # Layer 1: Known game database (fastest check)
        if is_known_game(exe_path):
            return True

        # Layer 2: Fullscreen + borderless + rendering DLLs (cached to avoid repeating memory_maps)
        is_fs, pid = is_foreground_fullscreen()
        if is_fs and pid:
            cache_key = (pid, exe_path.lower())
            now = time.monotonic()
            cached = self._game_dll_cache.get(cache_key)
            if cached is not None:
                is_game, ts = cached
                if is_game or (now - ts) < 30.0:
                    return is_game
            result = process_uses_game_rendering(pid)
            if len(self._game_dll_cache) > 64:
                cutoff = now - 30.0
                self._game_dll_cache = {
                    k: v for k, v in self._game_dll_cache.items() if v[0] or v[1] >= cutoff
                }
            self._game_dll_cache[cache_key] = (result, now)
            return result

        return False

    def _classify_foreground(self, exe_path):
        """Classify foreground exe by strict priority: custom (3) > game (2) > productivity (1)."""
        if not exe_path:
            return 0, None

        user_profile = self._check_user_rules(exe_path)
        if user_profile:
            return 3, user_profile

        if self.config.get("game_detect_enabled", True) and self._detect_game(exe_path):
            return 2, self.config.get("game_detect_profile", "Game")

        if self.config.get("productivity_detect_enabled", False) and self._detect_productivity(exe_path):
            return 1, self.config.get("productivity_detect_profile", "Work")

        return 0, None

    def _enter_app_override(self, exe_path, fg_pid, prio, target_profile):
        """Activate or escalate an app-aware rule, temporarily overriding Ambient Mode."""
        if self._active_app_pid is None:
            self._pre_app_profile = self.pm.get_active()
            self._pre_app_ambient = bool(self.config.get("ambient_mode", False))

        had_ambient = bool(self.config.get("ambient_mode", False))
        if had_ambient:
            self.config.set("ambient_mode", False)
            if self.on_ambient_override:
                try:
                    self.on_ambient_override(False)
                except Exception:
                    pass

        self._active_app_exe = exe_path
        self._active_app_pid = fg_pid
        self._active_priority = prio
        if self.pm.get_active() != target_profile or had_ambient:
            self._app_switch(target_profile, priority=prio, exe_path=exe_path)

    def _exit_app_override(self):
        """Exit an active app-aware rule, restoring original Ambient Mode & reconciling expected state."""
        self._active_app_exe = None
        self._active_app_pid = None
        self._active_priority = 0

        revert_to = self._pre_app_profile
        self._pre_app_profile = None
        restore_ambient = self._pre_app_ambient
        self._pre_app_ambient = False

        if restore_ambient:
            self.config.set("ambient_mode", True)
            if self.on_ambient_override:
                try:
                    self.on_ambient_override(True)
                except Exception:
                    pass

        if self.on_high_priority_exit:
            try:
                self.on_high_priority_exit(revert_to)
            except Exception:
                pass
        elif revert_to is not None:
            self._app_switch(revert_to, priority=0, exe_path=None)

    def _run_loop(self):
        """Poll foreground app every 3 seconds with priority & anti-flicker latching."""
        while not self._stop_event.is_set():
            self._stop_event.wait(3)
            if self._stop_event.is_set():
                break

            if not self.config.get("app_aware_enabled", False):
                if self._active_app_pid is not None:
                    self._exit_app_override()
                else:
                    self._active_app_exe = None
                    self._active_app_pid = None
                    self._active_priority = 0
                continue

            # If the tracked app exited, check foreground or reconcile to current rules
            if self._active_app_pid is not None and not psutil.pid_exists(self._active_app_pid):
                exe_now = get_foreground_exe()
                prio_now, profile_now = self._classify_foreground(exe_now)
                if prio_now > 0 and profile_now:
                    # Stay in app override, preserving _pre_app_profile and _pre_app_ambient
                    self._active_app_exe = exe_now
                    self._active_app_pid = self._get_foreground_pid()
                    self._active_priority = prio_now
                    had_ambient = bool(self.config.get("ambient_mode", False))
                    if had_ambient:
                        self.config.set("ambient_mode", False)
                        if self.on_ambient_override:
                            try:
                                self.on_ambient_override(False)
                            except Exception:
                                pass
                    if self.pm.get_active() != profile_now or had_ambient:
                        self._app_switch(profile_now, priority=prio_now, exe_path=exe_now)
                else:
                    self._exit_app_override()
                continue

            exe_path = get_foreground_exe()
            if not exe_path:
                continue
            fg_pid = self._get_foreground_pid()
            prio, target_profile = self._classify_foreground(exe_path)

            if self._active_app_pid is not None:
                # Only preempt when a strictly higher-priority app comes to foreground
                # (prevents brightness flickering when Alt-Tabbing between game and office apps)
                if prio > self._active_priority and target_profile:
                    self._enter_app_override(exe_path, fg_pid, prio, target_profile)
                continue

            # No tracked app active — latch onto any matched foreground app
            if prio > 0 and target_profile and (
                self.pm.get_active() != target_profile
                or bool(self.config.get("ambient_mode", False))
            ):
                self._enter_app_override(exe_path, fg_pid, prio, target_profile)

    def _get_foreground_pid(self):
        """Get PID of the foreground window process."""
        hwnd = _user32.GetForegroundWindow()
        if not hwnd:
            return None
        pid = ctypes.wintypes.DWORD()
        _user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        return pid.value if pid.value else None

    def _app_switch(self, profile_name, priority=0, exe_path=None):
        """Switch profile for app detection — bypasses lock without setting lock.
        All app-aware rules (priority > 0) apply full profile colour temp."""
        profile = self.pm.config.get_profile(profile_name)
        if profile is None:
            return
        import activity_log
        import display
        brightness = int(profile.get("brightness", 70))
        colour_temp = int(profile.get("colour_temp", 6500))
        refresh_rate = profile.get("refresh_rate", 0)
        transition_ms = int(self.pm.config.get("transition_ms", 400))

        if display.is_dimmed():
            display.clear_dim_state()
            if self.pm.on_dim_change:
                try:
                    self.pm.on_dim_change(False)
                except Exception:
                    pass

        apply_colour = (priority > 0) or (not bool(self.pm.config.get("ambient_mode", False)))
        if self.pm.on_switch_start:
            try:
                self.pm.on_switch_start(
                    profile_name,
                    brightness,
                    colour_temp if apply_colour else None,
                    bool(self.pm.config.get("profile_lock", False)),
                )
            except Exception:
                pass

        res = display.apply_profile(brightness, colour_temp, transition_ms, apply_colour=apply_colour)
        if res is None:
            # Cancelled by a newer manual switch
            return
        ok = bool(res)
        rule_str = format_app_rule(priority, exe_path, profile_name)
        logged_colour = colour_temp if apply_colour else int(display.get_colour_temperature())
        detail = "debug" if display.is_debug_mode() else ("" if ok else "ddc_write_failed")
        activity_log.log_event(
            source="app_aware",
            rule=rule_str,
            profile=profile_name,
            brightness=brightness,
            colour_temp=logged_colour,
            status="success" if ok else "failed",
            detail=detail,
        )
        if not ok and self.on_apply_failed:
            try:
                self.on_apply_failed()
            except Exception:
                pass

        target_rate = refresh_rate if refresh_rate > 0 else display.get_max_refresh_rate()
        if target_rate and target_rate > 0:
            current_rate = display.get_refresh_rate()
            if current_rate != target_rate:
                display.set_refresh_rate(target_rate)

        self.pm.config.set_active_profile(profile_name)
        if self.pm.on_switch:
            try:
                self.pm.on_switch(profile_name)
            except Exception:
                pass
