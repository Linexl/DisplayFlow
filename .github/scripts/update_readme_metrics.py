"""Measure DisplayFlow idle tray memory (Task Manager Private Working Set)
and update README metrics markers."""

import argparse
import ctypes
import ctypes.wintypes as wt
import os
import re
import subprocess
import sys
import tempfile
import time
from pathlib import Path


_ZH_RE = re.compile(r"(<!-- METRICS_ZH_START -->)(.*?)(<!-- METRICS_ZH_END -->)", re.S)
_EN_RE = re.compile(r"(<!-- METRICS_EN_START -->)(.*?)(<!-- METRICS_EN_END -->)", re.S)


class _PROCESS_MEMORY_COUNTERS_EX2(ctypes.Structure):
    _fields_ = [
        ("cb", wt.DWORD),
        ("PageFaultCount", wt.DWORD),
        ("PeakWorkingSetSize", ctypes.c_size_t),
        ("WorkingSetSize", ctypes.c_size_t),
        ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
        ("QuotaPagedPoolUsage", ctypes.c_size_t),
        ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
        ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
        ("PagefileUsage", ctypes.c_size_t),
        ("PeakPagefileUsage", ctypes.c_size_t),
        ("PrivateUsage", ctypes.c_size_t),
        ("PrivateWorkingSetSize", ctypes.c_size_t),
        ("SharedCommitUsage", ctypes.c_uint64),
    ]


def _get_private_working_set_bytes(pid: int):
    """Query Windows Task Manager 'Memory' column (PrivateWorkingSetSize) via EX2."""
    if sys.platform != "win32":
        return None
    try:
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.OpenProcess.argtypes = [wt.DWORD, wt.BOOL, wt.DWORD]
        k32.OpenProcess.restype = wt.HANDLE
        k32.CloseHandle.argtypes = [wt.HANDLE]
        k32.CloseHandle.restype = wt.BOOL
        k32.K32GetProcessMemoryInfo.argtypes = [
            wt.HANDLE,
            ctypes.POINTER(_PROCESS_MEMORY_COUNTERS_EX2),
            wt.DWORD,
        ]
        k32.K32GetProcessMemoryInfo.restype = wt.BOOL

        # PROCESS_QUERY_LIMITED_INFORMATION | PROCESS_VM_READ
        handle = k32.OpenProcess(0x1000 | 0x0010, False, int(pid))
        if not handle:
            handle = k32.OpenProcess(0x1000, False, int(pid))
        if not handle:
            return None
        try:
            pmc = _PROCESS_MEMORY_COUNTERS_EX2()
            pmc.cb = ctypes.sizeof(pmc)
            if k32.K32GetProcessMemoryInfo(handle, ctypes.byref(pmc), pmc.cb):
                return int(pmc.PrivateWorkingSetSize)
            return None
        finally:
            k32.CloseHandle(handle)
    except Exception:
        return None


def _sample_process_bytes(proc):
    """Return (bytes, method_label) preferring Task Manager PrivateWorkingSetSize."""
    pws = _get_private_working_set_bytes(proc.pid)
    if pws is not None and pws > 0:
        return pws, "EX2"
    try:
        if hasattr(proc, "memory_full_info"):
            return int(proc.memory_full_info().uss), "uss"
    except Exception:
        pass
    mi = proc.memory_info()
    priv = getattr(mi, "private", None)
    if priv is not None and priv > 0:
        return int(priv), "private"
    return int(mi.rss), "rss"


def measure_exe(exe_path: str, wait_s: float = 5.0) -> int:
    """Launch frozen exe in debug mode with isolated APPDATA, assert it stays alive,
    and return total idle memory usage in MB (Task Manager PrivateWorkingSetSize)."""
    import psutil

    target = Path(exe_path).resolve()
    if not target.exists():
        raise FileNotFoundError(f"Executable not found: {target}")

    with tempfile.TemporaryDirectory() as td:
        cfg_dir = Path(td) / "DisplayFlow"
        cfg_dir.mkdir(parents=True, exist_ok=True)
        (cfg_dir / "config.json").write_text(
            '{"version": 5, "first_run_complete": true}',
            encoding="utf-8",
        )
        env = dict(os.environ, APPDATA=td)
        proc = subprocess.Popen([str(target), "--debug"], env=env)
        try:
            time.sleep(wait_s)
            if proc.poll() is not None:
                raise RuntimeError(
                    f"{target.name} exited prematurely with code {proc.returncode}"
                )
            root = psutil.Process(proc.pid)
            procs = [root] + root.children(recursive=True)
            total_bytes = 0
            total_rss = 0
            methods = set()
            for p in procs:
                try:
                    val, method = _sample_process_bytes(p)
                    rss = int(p.memory_info().rss)
                    total_bytes += val
                    total_rss += rss
                    methods.add(method)
                except Exception:
                    pass
            mem_mb = max(1, round(total_bytes / (1024 * 1024)))
            rss_mb = round(total_rss / (1024 * 1024), 1)
            print(
                f"Measured idle memory: PrivateWS={mem_mb} MB (method={','.join(sorted(methods))}), RSS={rss_mb} MB"
            )
            return mem_mb
        finally:
            try:
                root = psutil.Process(proc.pid)
                for c in root.children(recursive=True):
                    try:
                        c.terminate()
                    except Exception:
                        pass
                root.terminate()
                root.wait(timeout=5)
            except Exception:
                try:
                    proc.kill()
                except Exception:
                    pass


def update_readme(readme_path: str, setup_mb: float, mem_mb: int) -> bool:
    """Update the auto-maintained installer size & memory markers in README.md.
    Returns True if the file changed."""
    path = Path(readme_path)
    original = path.read_text(encoding="utf-8")

    zh_text = f"安装包约 **{setup_mb:.1f} MB**，后台托盘常驻内存约 **{mem_mb} MB**"
    en_text = f"**{setup_mb:.1f} MB** installer, **~{mem_mb} MB** idle tray memory"

    updated, n_zh = _ZH_RE.subn(rf"\1{zh_text}\3", original, count=1)
    if n_zh != 1:
        raise ValueError("Missing METRICS_ZH_START/END markers in README.md")
    updated, n_en = _EN_RE.subn(rf"\1{en_text}\3", updated, count=1)
    if n_en != 1:
        raise ValueError("Missing METRICS_EN_START/END markers in README.md")

    if updated == original:
        return False
    path.write_text(updated, encoding="utf-8")
    return True


def main() -> None:
    parser = argparse.ArgumentParser(description="Measure exe memory and update README metrics.")
    parser.add_argument("--measure-exe", default="", help="Path to frozen DisplayFlow.exe to smoke-test and measure.")
    parser.add_argument("--wait", type=float, default=5.0, help="Seconds to wait before sampling idle memory.")
    parser.add_argument("--github-output", default="", help="Optional GITHUB_OUTPUT file path.")
    parser.add_argument("--update-readme", default="", help="Path to README.md to update.")
    parser.add_argument("--setup-mb", type=float, default=None, help="Installer size in MB.")
    parser.add_argument("--mem-mb", type=int, default=None, help="Idle tray memory in MB.")
    args = parser.parse_args()

    if args.measure_exe:
        mem_mb = measure_exe(args.measure_exe, wait_s=args.wait)
        print(f"MEM_MB={mem_mb}")
        if args.github_output:
            with open(args.github_output, "a", encoding="utf-8") as fh:
                fh.write(f"mem_mb={mem_mb}\n")

    if args.update_readme:
        if args.setup_mb is None or args.mem_mb is None:
            raise SystemExit("--setup-mb and --mem-mb are required with --update-readme")
        changed = update_readme(args.update_readme, args.setup_mb, args.mem_mb)
        print(f"README_UPDATED={changed}")


if __name__ == "__main__":
    main()
