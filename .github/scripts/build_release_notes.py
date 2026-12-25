"""Generate bilingual (简体中文 / English) GitHub Release notes for DisplayFlow.

Optional What's New notes are sourced from:
  1. Environment variables WHATS_NEW_ZH / WHATS_NEW_EN (e.g., workflow_dispatch inputs)
  2. Annotated Git tag message for TAG_NAME (if both env vars are empty):
     - If the tag body contains a standalone '---' line, the first part is ZH
       and the second part is EN.
     - Otherwise CJK text goes into ZH, non-CJK text goes into EN.
"""

import argparse
import os
import re
import subprocess
from pathlib import Path


_CJK_RE = re.compile(r"[\u4e00-\u9fff]")


def _normalize_bullets(raw_text: str) -> list[str]:
    """Convert raw text (allowing literal '\\n' escapes) into clean Markdown lines."""
    if not raw_text:
        return []
    text = raw_text.replace("\\r\\n", "\n").replace("\\n", "\n").replace("\r\n", "\n")
    lines = []
    for line in text.split("\n"):
        stripped = line.strip()
        if not stripped:
            continue
        if stripped.startswith(("- ", "* ", "#")) or re.match(r"^\d+\.\s", stripped):
            lines.append(stripped)
        else:
            lines.append(f"- {stripped}")
    return lines


def _read_tag_message(tag_name: str) -> str:
    """Return the message body of an annotated Git tag, or '' for lightweight/missing tags."""
    if not tag_name:
        return ""
    ref = f"refs/tags/{tag_name}"
    try:
        type_proc = subprocess.run(
            ["git", "for-each-ref", "--format=%(objecttype)", ref],
            capture_output=True,
            text=True,
            encoding="utf-8",
            check=False,
        )
        if type_proc.returncode != 0 or type_proc.stdout.strip() != "tag":
            return ""

        proc = subprocess.run(
            ["git", "for-each-ref", "--format=%(contents)", ref],
            capture_output=True,
            text=True,
            encoding="utf-8",
            check=False,
        )
        if proc.returncode != 0:
            return ""
        return proc.stdout.strip()
    except OSError:
        return ""


def _resolve_whats_new(zh_env: str, en_env: str, tag_name: str) -> tuple[list[str], list[str]]:
    zh_lines = _normalize_bullets(zh_env)
    en_lines = _normalize_bullets(en_env)
    if zh_lines or en_lines:
        return zh_lines, en_lines

    tag_msg = _read_tag_message(tag_name)
    if not tag_msg:
        return [], []

    # Split annotated tag body on a standalone '---' line if present
    parts = re.split(r"(?m)^\s*---\s*$", tag_msg, maxsplit=1)
    if len(parts) == 2:
        p0, p1 = parts[0].strip(), parts[1].strip()
        if _CJK_RE.search(p0) or not _CJK_RE.search(p1):
            return _normalize_bullets(p0), _normalize_bullets(p1)
        return _normalize_bullets(p1), _normalize_bullets(p0)

    if _CJK_RE.search(tag_msg):
        return _normalize_bullets(tag_msg), []
    return [], _normalize_bullets(tag_msg)


def build_release_notes(zh_env: str = "", en_env: str = "", tag_name: str = "") -> str:
    zh_notes, en_notes = _resolve_whats_new(zh_env, en_env, tag_name)
    tag = str(tag_name or "").strip()
    setup_name = f"DisplayFlow_{tag}_Setup.exe" if tag else "DisplayFlow_Setup.exe"
    portable_name = f"DisplayFlow_{tag}_Portable.zip" if tag else "DisplayFlow_Portable.zip"

    sections = ["## 简体中文"]
    if zh_notes:
        sections.append("")
        sections.append("### 更新内容")
        sections.extend(zh_notes)

    sections.extend([
        "",
        "### 下载",
        f"- **{setup_name}** — Windows 安装程序（推荐）",
        f"- **{portable_name}** — 绿色便携版，解压即用，无需安装",
        "",
        "### 系统要求",
        "- Windows 10 或 Windows 11",
        "- 无需额外软件（外接显示器需在显示器 OSD 菜单中开启 DDC/CI）",
        "",
        "---",
        "",
        "## English",
    ])

    if en_notes:
        sections.append("")
        sections.append("### What's New")
        sections.extend(en_notes)

    sections.extend([
        "",
        "### Downloads",
        f"- **{setup_name}** — Windows installer (recommended)",
        f"- **{portable_name}** — Portable version, no install needed",
        "",
        "### Requirements",
        "- Windows 10 or 11",
        "- No additional software needed (external monitors require DDC/CI enabled in OSD settings)",
        "",
    ])

    return "\n".join(sections)


def main() -> None:
    parser = argparse.ArgumentParser(description="Build bilingual DisplayFlow release notes.")
    parser.add_argument("--output", default="release_notes.md", help="Output Markdown file path.")
    parser.add_argument("--tag", default=os.environ.get("TAG_NAME", ""), help="Git tag name.")
    parser.add_argument("--zh", default=os.environ.get("WHATS_NEW_ZH", ""), help="Optional Chinese What's New text.")
    parser.add_argument("--en", default=os.environ.get("WHATS_NEW_EN", ""), help="Optional English What's New text.")
    args = parser.parse_args()

    notes = build_release_notes(zh_env=args.zh, en_env=args.en, tag_name=args.tag)
    out_path = Path(args.output)
    out_path.write_text(notes, encoding="utf-8")
    print(f"Wrote release notes to {out_path} ({len(notes)} chars)")


if __name__ == "__main__":
    main()
