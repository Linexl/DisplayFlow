"""Measure DisplayFlow idle tray memory and update README metrics markers."""

import argparse
import os
import re
import subprocess
import tempfile
import time
from pathlib import Path


_ZH_RE = re.compile(r"(<!-- METRICS_ZH_START -->)(.*?)(<!-- METRICS_ZH_END -->)", re.S)
_EN_RE = re.compile(r"(<!-- METRICS_EN_START -->)(.*?)(<!-- METRICS_EN_END -->)", re.S)


def measure_exe(exe_path: str, wait_s: float = 5.0) -> int:
    """Launch frozen exe in debug mode with isolated APPDATA, assert it stays alive,
    and return total idle memory usage in MB (USS preferred, RSS fallback)."""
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
            for p in procs:
                try:
                    if hasattr(p, "memory_full_info"):
                        total_bytes += p.memory_full_info().uss
                    else:
                        total_bytes += p.memory_info().rss
                except Exception:
                    try:
                        total_bytes += p.memory_info().rss
                    except Exception:
                        pass
            mem_mb = max(1, round(total_bytes / (1024 * 1024)))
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
