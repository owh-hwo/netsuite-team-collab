#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Install netsuite-team-collab from this master folder into the user's skill folders.

  python3 install.py                 install for Claude Code and Codex (Codex skipped when not present)
  python3 install.py --target claude
  python3 install.py --dry-run       show what would happen, change nothing
  python3 install.py --packs core,consult   choose skill packs (default all; core always)
  python3 install.py --deps          also pip-install the Python packages the packs need
  python3 install.py --no-dependencies      only netsuite-team-collab

First install on a new machine (the master copy is the GitHub repo):
  git clone https://github.com/owh-hwo/netsuite-team-collab.git
  python3 netsuite-team-collab/install.py
then open Claude Code or Codex in the shared project folder and type: เริ่มงาน

Standard library only. Records the master path so `nsteam.py start` can warn when the
installed copy is older than the master. Dependency skills and packs are listed in
dependencies.json and installed by deps.py (GitHub skills via git, with a fallback to the
copies in the shared iCE/AI/SKILL folder).
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

NAME = "netsuite-team-collab"
MASTER = Path(__file__).resolve().parent
SKIP = shutil.ignore_patterns("__pycache__", ".DS_Store", "*.pyc", "tests", ".install.json",
                              "desktop.ini", "*.nsteam-tmp*")


def default_dirs() -> dict:
    home = Path.home()
    claude = Path(os.environ["CLAUDE_CONFIG_DIR"]) if os.environ.get("CLAUDE_CONFIG_DIR") else home / ".claude"
    codex = Path(os.environ["CODEX_HOME"]) if os.environ.get("CODEX_HOME") else home / ".codex"
    return {"claude": claude / "skills", "codex": codex / "skills"}


def git_info(path: Path) -> dict:
    """Remote and commit of the clone this installer runs from, when it is a git clone."""
    def git(*args):
        try:
            r = subprocess.run(["git", "-C", str(path)] + list(args), capture_output=True, text=True, timeout=30)
        except (OSError, subprocess.TimeoutExpired):
            return ""
        return r.stdout.strip() if r.returncode == 0 else ""
    commit = git("rev-parse", "--short", "HEAD")
    if not commit:
        return {}
    return {"repo": git("config", "--get", "remote.origin.url"), "commit": commit}


def install_one(label: str, skills_dir: Path, dry: bool, explicit: bool) -> bool:
    dest = skills_dir / NAME
    if dest.resolve() == MASTER:
        print("%s: ข้าม ปลายทางคือโฟลเดอร์ต้นฉบับเอง" % label)
        return True
    if not skills_dir.parent.exists() and not explicit:
        print("%s: ข้าม ไม่พบ %s (เครื่องนี้ยังไม่ได้ติดตั้ง %s)" % (label, skills_dir.parent, label))
        return True
    version = (MASTER / "VERSION").read_text(encoding="utf-8").strip()
    old = "-"
    if (dest / "VERSION").exists():
        old = (dest / "VERSION").read_text(encoding="utf-8").strip()
    print("%s: %s -> %s | รุ่น %s -> %s%s" % (label, MASTER, dest, old, version, " (dry-run ไม่เขียนจริง)" if dry else ""))
    if dry:
        return True
    skills_dir.mkdir(parents=True, exist_ok=True)
    staging = skills_dir / (".%s.installing" % NAME)
    backup = skills_dir / (".%s.previous" % NAME)
    for d in (staging, backup):
        if d.exists():
            shutil.rmtree(d)
    shutil.copytree(MASTER, staging, ignore=SKIP)
    (staging / ".install.json").write_text(json.dumps({
        "master_path": str(MASTER), "version": version, "target": label,
        "installed_at": dt.datetime.now().strftime("%Y-%m-%d %H:%M"), **git_info(MASTER)},
        ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8")
    if dest.exists():
        os.replace(dest, backup)
    try:
        os.replace(staging, dest)
    except OSError:
        if backup.exists():
            os.replace(backup, dest)
        raise
    if backup.exists():
        shutil.rmtree(backup, ignore_errors=True)
    return True


def codex_note() -> list:
    """The one-time Codex setup (see nsteam.codex_setup_lines), with the real state folder of this machine.
    Only text: config.toml is the user's own sandbox policy and is never edited by the installer."""
    try:
        import importlib.util
        spec = importlib.util.spec_from_file_location("nsteam_install", MASTER / "scripts" / "nsteam.py")
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod.codex_setup_lines([mod.state_dir()], None)
    except Exception:   # noqa: BLE001 - a note that cannot be made never stops an install
        return []


def main(argv=None) -> int:
    for s in (sys.stdout, sys.stderr):
        try:
            s.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass
    d = default_dirs()
    ap = argparse.ArgumentParser(description="ติดตั้ง Skill netsuite-team-collab")
    ap.add_argument("--target", choices=("claude", "codex", "both"), default="both")
    ap.add_argument("--claude-dir", help="โฟลเดอร์ skills ของ Claude Code (ค่าเริ่มต้น %s)" % d["claude"])
    ap.add_argument("--codex-dir", help="โฟลเดอร์ skills ของ Codex (ค่าเริ่มต้น %s)" % d["codex"])
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--packs", default="all",
                    help="ชุด Skill ที่จะติดตั้งพร้อมกัน: core, dev, consult หรือ all (ค่าเริ่มต้น all, core ติดตั้งเสมอ)")
    ap.add_argument("--no-dependencies", action="store_true",
                    help="ติดตั้งเฉพาะ netsuite-team-collab ไม่ติดตั้ง Skill อื่นในชุด")
    ap.add_argument("--deps", action="store_true",
                    help="ติดตั้งแพ็กเกจ Python ที่ Skill ในชุดต้องใช้ด้วย pip --user (ต้องมีอินเทอร์เน็ต)")
    ap.add_argument("--source-dir",
                    help="โฟลเดอร์ที่มีสำเนา Repository ของ Skill ภายนอก (ใช้แทนการดึงจาก GitHub)")
    a = ap.parse_args(argv)
    if not (MASTER / "SKILL.md").exists() or not (MASTER / "VERSION").exists():
        print("ERROR: ไม่พบ SKILL.md หรือ VERSION ข้าง install.py", file=sys.stderr)
        return 1
    sys.path.insert(0, str(MASTER))
    import deps
    manifest = deps.load_manifest(MASTER)
    names = [] if a.no_dependencies else deps.resolve_packs(manifest, a.packs)
    fetcher = deps.Fetcher(Path(a.source_dir).expanduser().resolve() if a.source_dir else None)
    claude_home = Path(os.environ["CLAUDE_CONFIG_DIR"]) if os.environ.get("CLAUDE_CONFIG_DIR") else Path.home() / ".claude"
    failures = 0
    targets = ("claude", "codex") if a.target == "both" else (a.target,)
    codex_installed = False
    try:
        for t in targets:
            custom = a.claude_dir if t == "claude" else a.codex_dir
            path = Path(custom).expanduser() if custom else d[t]
            explicit = bool(custom) or a.target == t
            install_one(t, path, a.dry_run, explicit=explicit)
            if t == "codex" and (path.parent.exists() or explicit):
                codex_installed = True
            if names and (path.parent.exists() or explicit):
                failures += deps.install_deps(names, manifest, MASTER, t, path, claude_home, a.dry_run, fetcher)
    finally:
        fetcher.cleanup()
    if names:
        deps.check_runtime(names, manifest, install=a.deps and not a.dry_run)
    if failures:
        print("มี Skill ที่ติดตั้งไม่สำเร็จ %d รายการ ดูข้อความด้านบน แล้วรันใหม่ได้" % failures)
    if not a.dry_run:
        print("เสร็จ ขั้นต่อไป: เปิด Claude Code หรือ Codex ในโฟลเดอร์โครงการที่แชร์ (หรือโฟลเดอร์ว่างที่จะเป็นโครงการ) "
              "แล้วพิมพ์ว่า เริ่มงาน ถ้ายังไม่ได้ตั้งค่าโครงการ AI จะถามทีละข้อเพื่อสร้างโครงสร้างโฟลเดอร์ "
              "คัดลอก Skill ลงโครงการ และเติม PROJECT.md")
        print("ถ้า Claude Code หรือ Codex เปิดอยู่ ให้ปิดแล้วเปิดใหม่ เพื่อให้เห็น Skill ที่ติดตั้ง")
        if "codex" in targets and codex_installed:
            for line in codex_note():
                print(line)
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
