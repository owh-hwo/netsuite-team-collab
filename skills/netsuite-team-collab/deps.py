# -*- coding: utf-8 -*-
"""Install the skills that netsuite-team-collab depends on, grouped in packs.

Used by install.py. Standard library only. Sources (see dependencies.json):
  self    this master folder (installed by install.py itself)
  master  a sibling folder in the shared iCE/AI/SKILL folder
  github  fetched at install time with a sparse, shallow git clone; falls back to a
          sibling folder in iCE/AI/SKILL when git or the network is not available
"""
from __future__ import annotations

import datetime as dt
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

MANAGED = ".nsteam-source.json"
COPY_SKIP = shutil.ignore_patterns(".git", ".gitignore", ".github", "__pycache__", ".DS_Store", "*.pyc", "desktop.ini", MANAGED,
                                   ".install.json")
CHROME_PATHS = [
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    "/Applications/Chromium.app/Contents/MacOS/Chromium",
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
]


class FetchError(Exception):
    pass


def load_manifest(master: Path) -> dict:
    return json.loads((master / "dependencies.json").read_text(encoding="utf-8"))


def resolve_packs(manifest: dict, packs_arg: str) -> list:
    packs = manifest["packs"]
    wanted = [p.strip().lower() for p in packs_arg.split(",") if p.strip()]
    if "all" in wanted:
        wanted = list(packs)
    unknown = [p for p in wanted if p not in packs]
    if unknown:
        raise SystemExit("ERROR: ไม่รู้จักชุด %s (มี: %s, all)" % (", ".join(unknown), ", ".join(packs)))
    if "core" not in wanted:
        wanted.insert(0, "core")
    names = []
    for p in packs:
        if p in wanted:
            for n in packs[p]["skills"]:
                if n not in names:
                    names.append(n)
    return names


def installed_plugins(claude_home: Path) -> set:
    f = claude_home / "plugins" / "installed_plugins.json"
    try:
        data = json.loads(f.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return set()
    plugins = data.get("plugins", data) if isinstance(data, dict) else {}
    return {str(k).split("@", 1)[0].lower() for k in plugins}


class Fetcher:
    """Fetch each GitHub repo at most once per run."""

    def __init__(self, source_dir: Path | None):
        self.source_dir = source_dir
        self.cache = {}
        self.tmp = None
        self.wanted = {}

    def get(self, repo: str, path: str):
        if repo not in self.cache:
            self.cache[repo] = self._fetch(repo)
        root, commit = self.cache[repo]
        src = root / path
        if not (src / "SKILL.md").exists():
            raise FetchError("ไม่พบ %s/SKILL.md ใน %s" % (path, repo))
        return root, src, commit

    def _fetch(self, repo: str):
        if self.source_dir:
            root = self.source_dir / repo.split("/")[-1]
            if not root.is_dir():
                raise FetchError("ไม่พบ %s ใน --source-dir" % root)
            commit = _git(["rev-parse", "--short", "HEAD"], cwd=root, check=False) or "local"
            return root, commit
        if not shutil.which("git"):
            raise FetchError("ไม่พบคำสั่ง git")
        if self.tmp is None:
            self.tmp = Path(tempfile.mkdtemp(prefix="nsteam-deps-"))
        root = self.tmp / repo.replace("/", "__")
        url = "https://github.com/%s.git" % repo
        paths = sorted({p.strip("/") for p in self._paths_for(repo)})
        if any(p in ("", ".") for p in paths):
            _git(["clone", "-q", "--depth", "1", url, str(root)])
        else:
            _git(["clone", "-q", "--depth", "1", "--filter=blob:none", "--sparse", url, str(root)])
            _git(["sparse-checkout", "set", "--no-cone"] + ["/" + p + "/" for p in paths] + ["/LICENSE*"],
                 cwd=root)
        return root, _git(["rev-parse", "--short", "HEAD"], cwd=root)

    def _paths_for(self, repo):
        return [s["path"] for s in self.wanted.values() if s.get("repo") == repo]

    def cleanup(self):
        if self.tmp:
            shutil.rmtree(self.tmp, ignore_errors=True)


def _git(args, cwd=None, check=True) -> str:
    try:
        r = subprocess.run(["git"] + args, cwd=str(cwd) if cwd else None, capture_output=True, text=True,
                           timeout=300)
    except (OSError, subprocess.TimeoutExpired) as e:
        if check:
            raise FetchError("git %s: %s" % (args[0], e))
        return ""
    if r.returncode != 0:
        if check:
            raise FetchError("git %s: %s" % (args[0], (r.stderr or r.stdout).strip().splitlines()[-1:]))
        return ""
    return r.stdout.strip()


def _read_managed(dest: Path) -> dict:
    try:
        return json.loads((dest / MANAGED).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _place(name: str, src: Path, dest: Path, info: dict, license_from: Path | None, backup_root: Path) -> str:
    """Copy src to dest via staging. Unmanaged existing installs are moved to backup_root, never deleted."""
    parent = dest.parent
    parent.mkdir(parents=True, exist_ok=True)
    staging = parent / (".%s.installing" % name)
    if staging.exists():
        shutil.rmtree(staging)
    shutil.copytree(src, staging, ignore=COPY_SKIP)
    if license_from and license_from.exists() and not any(staging.glob("LICENSE*")):
        shutil.copy2(license_from, staging / license_from.name)
    (staging / MANAGED).write_text(json.dumps(info, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    note = ""
    if dest.exists():
        if _read_managed(dest):
            old = parent / (".%s.previous" % name)
            if old.exists():
                shutil.rmtree(old)
            os.replace(dest, old)
            try:
                os.replace(staging, dest)
            except OSError:
                os.replace(old, dest)
                raise
            shutil.rmtree(old, ignore_errors=True)
            return note
        backup_root.mkdir(parents=True, exist_ok=True)
        bak = backup_root / ("%s-%s" % (name, dt.datetime.now().strftime("%Y%m%d-%H%M%S")))
        os.replace(dest, bak)
        note = " (ของเดิมย้ายไป %s)" % bak
    os.replace(staging, dest)
    return note


def install_deps(names, manifest, master: Path, label: str, skills_dir: Path, claude_home: Path,
                 dry: bool, fetcher: Fetcher) -> int:
    """Install every dependency in names (except self) into skills_dir. Returns the number of failures."""
    specs = manifest["skills"]
    fetcher.wanted = {n: specs[n] for n in names}
    plugins = installed_plugins(claude_home) if label == "claude" else set()
    backup_root = skills_dir.parent / "skills-backup"
    failures = 0
    for name in names:
        spec = specs[name]
        if spec["source"] == "self":
            continue
        dest = skills_dir / name
        tag = "%s: %-40s" % (label, name)
        plugin = spec.get("skip_if_plugin")
        if plugin and plugin.lower() in plugins:
            print("%s ข้าม มีเป็น Plugin ของ Claude Code อยู่แล้ว" % tag)
            continue
        if dest.is_symlink():
            print("%s ข้าม ปลายทางเป็นลิงก์ที่ผู้ใช้ตั้งเอง (%s)" % (tag, os.readlink(dest)))
            continue
        will_backup = " ของเดิมจะย้ายไป %s" % backup_root if dest.exists() and not _read_managed(dest) else ""
        try:
            license_from = None
            if spec["source"] == "master":
                src = (master / spec["path"]).resolve()
                if not (src / "SKILL.md").exists():
                    raise FetchError("ไม่พบต้นฉบับ %s" % src)
                ver_file = src / "VERSION"
                ref = ver_file.read_text(encoding="utf-8").strip() if ver_file.exists() else "master"
                info = {"source": "master", "path": str(src), "ref": ref}
            else:
                if dry:
                    print("%s จะดึงจาก github.com/%s/%s (dry-run)%s" % (tag, spec["repo"], spec["path"], will_backup))
                    continue
                try:
                    root, src, commit = fetcher.get(spec["repo"], spec["path"])
                    info = {"source": "github", "repo": spec["repo"], "path": spec["path"], "ref": commit}
                    if spec.get("license"):
                        license_from = root / spec["license"]
                except FetchError as e:
                    fb = (master / spec["fallback"]).resolve() if spec.get("fallback") else None
                    if not (fb and (fb / "SKILL.md").exists()):
                        raise
                    print("%s ดึงจาก GitHub ไม่ได้ (%s) ใช้สำเนาใน iCE/AI/SKILL แทน" % (tag, e))
                    src = fb
                    info = {"source": "fallback", "path": str(fb), "ref": "fallback"}
            if dry:
                print("%s จะติดตั้งจาก %s (dry-run)%s" % (tag, src, will_backup))
                continue
            current = _read_managed(dest) if dest.exists() else {}
            if current and current.get("ref") == info["ref"] and current.get("source") == info["source"] \
                    and info["source"] == "github":
                print("%s ล่าสุดแล้ว (%s)" % (tag, info["ref"]))
                continue
            info["installed_at"] = dt.datetime.now().strftime("%Y-%m-%d %H:%M")
            note = _place(name, src, dest, info, license_from, backup_root)
            print("%s ติดตั้งแล้ว [%s %s]%s" % (tag, info["source"], info["ref"], note))
        except (FetchError, OSError) as e:
            failures += 1
            print("%s ติดตั้งไม่สำเร็จ: %s" % (tag, e))
    for old, why in manifest.get("replaced", {}).items():
        if (skills_dir / old).exists():
            print("%s: คำเตือน พบ %s ใน %s: %s" % (label, old, skills_dir, why))
    return failures


def _chrome_found() -> bool:
    if any(shutil.which(c) for c in ("google-chrome", "chromium", "chromium-browser", "chrome")):
        return True
    return any(Path(p).exists() for p in CHROME_PATHS)


def _externally_managed() -> bool:
    import sysconfig
    stdlib = sysconfig.get_path("stdlib")
    return bool(stdlib) and (Path(stdlib) / "EXTERNALLY-MANAGED").exists() and sys.prefix == sys.base_prefix


def check_runtime(names, manifest, install: bool) -> int:
    """Report (and with install=True, pip-install) Python packages and Chrome the chosen skills need."""
    specs = manifest["skills"]
    need, optional, chrome, hints = {}, {}, False, []
    for n in names:
        s = specs[n]
        need.update(s.get("python", {}))
        optional.update(s.get("python_optional", {}))
        chrome = chrome or bool(s.get("chrome"))
        if s.get("post_install_hint"):
            hints.append(s["post_install_hint"])
    missing = [pkg for mod, pkg in need.items() if importlib.util.find_spec(mod) is None]
    missing_opt = [pkg for mod, pkg in optional.items() if importlib.util.find_spec(mod) is None]
    if not need and not optional and not chrome:
        return 0
    print("ตรวจโปรแกรมประกอบ (Python %s)" % sys.version.split()[0])
    if missing:
        cmd = [sys.executable, "-m", "pip", "install", "--user"] + missing
        if _externally_managed():
            manual = ["python3", "-m", "pip", "install", "--user", "--break-system-packages"] + missing
            print("  ขาดแพ็กเกจ: %s" % ", ".join(missing))
            print("  Python เครื่องนี้ (เช่น Homebrew) ห้าม pip ติดตั้งตรง (PEP 668) ตัวติดตั้งจึงไม่ติดตั้งให้")
            print("  ถ้ายอมรับ ให้รันเอง (ติดตั้งเฉพาะโฟลเดอร์ผู้ใช้ ไม่แตะแพ็กเกจของ Homebrew): %s" % " ".join(manual))
        elif install:
            print("  ติดตั้ง: %s" % " ".join(missing))
            r = subprocess.run(cmd)
            if r.returncode != 0:
                print("  pip ไม่สำเร็จ ให้ติดตั้งเองด้วย: %s" % " ".join(cmd[:-len(missing)] + missing))
                return 1
        else:
            print("  ขาดแพ็กเกจ: %s" % ", ".join(missing))
            print("  ติดตั้งด้วย: python3 install.py --deps  หรือ  %s" % " ".join(["python3", "-m", "pip", "install", "--user"] + missing))
    else:
        print("  แพ็กเกจ Python ที่จำเป็นครบ")
    if missing_opt:
        print("  ไม่บังคับ: %s (ช่วยนับคำภาษาไทยใน thai-humanizer)" % ", ".join(missing_opt))
    if chrome and not _chrome_found():
        print("  ไม่พบ Google Chrome: slide-studio ใช้ Chrome ตรวจและ Export สไลด์ ให้ติดตั้ง Chrome เอง")
    for h in hints:
        print("  หลังติดตั้ง playwright ให้รันครั้งเดียว: %s" % h)
    return 0
