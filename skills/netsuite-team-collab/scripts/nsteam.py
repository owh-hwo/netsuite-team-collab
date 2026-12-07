#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""nsteam - helper of the netsuite-team-collab skill.

Python 3 standard library only. No network calls. Works on macOS and Windows.
All writes are atomic (temp file + rename) and never touch another person's file.

Environment overrides (tests, API-key logins):
  NSTEAM_EMAIL      identity email (wins over account files)
  NSTEAM_NAME       display name to go with NSTEAM_EMAIL
  NSTEAM_AGENT      claude | codex (which account file to read first)
  NSTEAM_HOME       home directory to read account files from
  NSTEAM_NOW        fixed "now", ISO format, e.g. 2026-12-04T09:30 (with or without a UTC offset)
  NSTEAM_TZ         UTC offset of this machine, e.g. +07:00, used instead of the system time zone
  NSTEAM_MACHINE_ID id of this machine (6 to 8 of a-z 2-7) instead of the one kept in <state folder>/machine-id
  NSTEAM_STATE_DIR  the ONE local state folder (machine-id, locks) instead of ~/.nsteam, or of
                    %LOCALAPPDATA%\\nsteam on Windows: a folder of this machine that is NOT synced
  NSTEAM_HOST_CONFIRM  1 = this IS the computer machine-id was made on (its hardware fingerprint or, where
                    that cannot be read, its name changed): keep machine-id. Set it for one command only
  NSTEAM_HOSTNAME   name of this computer instead of the one the system reports (tests)
  NSTEAM_FINGERPRINT  hardware identifier of this computer instead of the one the system reports; empty =
                    "cannot be read" (tests). Only a hash of it is ever stored
  NSTEAM_DRAFT_DIR  where handoff drafts are kept before sending
  NSTEAM_LOCK_DIR   where the lock files of this machine are kept: an absolute path outside the project and
                    outside every synced folder (default: <state folder>/locks)
  NSTEAM_LOCK_WAIT  seconds to wait for a lock before giving up (default 15)
"""
from __future__ import annotations

import argparse
import base64
import contextlib
import datetime as dt
import errno
import hashlib
import io
import json
import os
import re
import shutil
import sys
import tempfile
import time
import unicodedata
import uuid
from pathlib import Path

SKILL_DIR = Path(__file__).resolve().parent.parent
TEMPLATES = SKILL_DIR / "templates"
SKILL_NAME = "netsuite-team-collab"

ROLES = ("FC", "TC", "DEV", "PM")
ALL = "ALL"
ST_WAIT, ST_ACK, ST_CLOSED = "รอรับ", "รับแล้ว", "ปิด"
STATUSES = (ST_WAIT, ST_ACK, ST_CLOSED)
EFF_DONE = "เสร็จ รอผู้เขียนปิด"
STALE_DAYS = 3

LAYOUT = {
    "10-Planning": ["Project Plan", "Meeting", "Minute", "_working"],
    "20-Analysis": ["Requirement", "As-Is", "_working"],
    "30-Design": ["Functional Spec", "Gap Analysis", "_working"],
    "40-Build": ["Tech Design", "Object Inventory", "Release Snapshot", "_working"],
    "50-Test": ["SIT", "UAT", "Evidence", "_working"],
    "60-Deploy": ["Release", "Cutover", "Data Migration", "_working"],
    "70-Support": ["Hypercare", "_working"],
    "90-Admin": ["_archive"],
    "99-Tools": [],
}
ROOT_FILES_OK = {"CLAUDE.md", "AGENTS.md"}

# Skill copies inside the project: Claude Code reads <project>/.claude/skills, Codex <project>/.agents/skills.
PROJECT_SKILL_DIRS = {"claude": Path(".claude") / "skills", "codex": Path(".agents") / "skills"}
PROJECT_SKILL_MARK = ".nsteam-project.json"
SKILL_COPY_IGNORE = shutil.ignore_patterns("__pycache__", "*.pyc", ".DS_Store", "desktop.ini", "Thumbs.db",
                                           ".install.json", "tests", ".git", ".github", "*.nsteam-tmp*",
                                           ".*.installing", ".*.previous", PROJECT_SKILL_MARK)
# Folders that a sync client keeps in step with other machines, told by the NAME OF A PATH PART (never by a word
# somewhere in the path), without regard to case, on the path as written and on the real path behind symlinks.
# (what the whole part is, or what it starts with) -> label
SYNC_PARTS = (("google drive", "Google Drive"), ("my drive", "Google Drive"), ("shared drives", "Google Drive"),
              ("ไดรฟ์ของฉัน", "Google Drive"), ("ไดรฟ์ที่แชร์", "Google Drive"),
              ("cloudstorage", "Cloud Storage"), ("dropbox", "Dropbox"), ("icloud drive", "iCloud Drive"),
              ("mobile documents", "iCloud Drive"), ("com~apple~clouddocs", "iCloud Drive"), ("sharepoint", "SharePoint"))
SYNC_PREFIXES = (("googledrive", "Google Drive"), ("google drive", "Google Drive"), ("onedrive", "OneDrive"),
                 ("dropbox", "Dropbox"), ("sharepoint", "SharePoint"), ("iclouddrive", "iCloud Drive"))
IS_WINDOWS = os.name == "nt"

TYPES = {
    "FC-TC": ("FC", "TC", "Functional Spec พร้อมออกแบบ", "Gate 1 Change Request และ Requirement | DoR"),
    "TC-DEV": ("TC", "DEV", "Technical Design พร้อมพัฒนา", "Gate 2 Solution Design | DoR"),
    "DEV-TC": ("DEV", "TC", "ขอ Review", "Gate 4 Peer Review"),
    "DEV-FC": ("DEV", "FC", "พร้อมทดสอบ", "Gate 5 Testing"),
    "FC-DEV": ("FC", "DEV", "แจ้ง Issue หรือ Bug", "Gate 5 Testing (ผลทดสอบไม่ผ่าน)"),
    "FC-PM": ("FC", "PM", "UAT Sign-off และขอ Release", "Gate 6 Release Approval"),
    "PM-TC": ("PM", "TC", "คำสั่ง Deploy", "Gate 7 Deployment และ Hypercare"),
    "GENERAL": (None, None, "ทั่วไป คำถาม หรือแจ้งข้อมูล", "-"),
    "REPLY": (None, None, "ตอบกลับ", "-"),
}

MEMORY_OWNERS = {
    "PROJECT.md": ("PM",),
    "DECISIONS-FUNC.md": ("FC",),
    "DECISIONS-TECH.md": ("TC", "DEV"),
}

BEGIN, END = "<!-- nsteam:begin -->", "<!-- nsteam:end -->"
CK_BEGIN, CK_END = "<!-- nsteam:checklist:begin -->", "<!-- nsteam:checklist:end -->"
MS_BEGIN, MS_END = "<!-- nsteam:missing:begin -->", "<!-- nsteam:missing:end -->"

FN_RE = re.compile(r"^(\d{8})-(\d{4})_(.+?)ถึง([^_]+)_([^_]+)_(.+)\.md$")
HDR_RE = re.compile(r"^- \*\*(.+?):\*\*\s*(.*)$")
STATUS_LINE_RE = re.compile(r"^- \*\*สถานะ:\*\*.*$", re.M)
DATE_LINE_RE = re.compile(r"^- \*\*วันที่:\*\*[^\r\n]*", re.M)
CLOSED_LINE_RE = re.compile(r"^- \*\*ปิดเมื่อ:\*\*[^\r\n]*(\r?\n)?", re.M)
CONFLICT_RE = re.compile(
    r"(conflict|ขัดแย้ง| \(\d+\)(\.[^.]+)?$|-(DESKTOP|LAPTOP)-[A-Z0-9]+)", re.I)
VER_RE = re.compile(r"V(\d{2})R(\d{2})")
SKIP_DIRS = {".git", "node_modules", "__pycache__", "_claude"}
SKIP_FILES = {".DS_Store", "desktop.ini", "Thumbs.db", "Icon\r"}
IMG_EXT = {".png", ".jpg", ".jpeg", ".gif", ".bmp", ".heic", ".webp"}


# ---------------------------------------------------------------- basics

class Fail(Exception):
    """User-facing error. Exit code 1."""


def out(*lines):
    for line in lines:
        print(line)


def now() -> dt.datetime:
    v = os.environ.get("NSTEAM_NOW")
    if v:
        try:
            return dt.datetime.fromisoformat(v)
        except ValueError:
            raise Fail("NSTEAM_NOW ต้องเป็นรูปแบบ ISO เช่น 2026-12-04T09:30")
    return dt.datetime.now()


def home() -> Path:
    v = os.environ.get("NSTEAM_HOME")
    return Path(v) if v else Path.home()


def nfc(s: str) -> str:
    return unicodedata.normalize("NFC", s)


def read_text(p: Path) -> str:
    """Read UTF-8 without newline translation (keeps CRLF as is)."""
    return p.read_bytes().decode("utf-8-sig")


STALE_TMP_SECONDS = 600


def clear_stale_temps(p: Path) -> None:
    """Remove temp files of earlier writes of p that never finished (a process killed between writing its temp
    file and the rename). Only siblings named .<p.name>.nsteam-tmp*, and only when older than 10 minutes: a write
    takes milliseconds, so a temp file that old belongs to no running process on any machine. The file's time is
    the time of the machine that wrote it (sync keeps it). Never fails the caller."""
    prefix = ".%s.nsteam-tmp" % p.name
    try:
        entries = list(os.scandir(p.parent))
    except OSError:
        return
    limit = time.time() - STALE_TMP_SECONDS
    for e in entries:
        if not e.name.startswith(prefix):
            continue
        try:
            if e.is_file(follow_symlinks=False) and e.stat(follow_symlinks=False).st_mtime < limit:
                os.unlink(e.path)
        except OSError:
            pass


def atomic_write(p: Path, text: str, keep_bom_of: bytes | None = None) -> None:
    """Write through a temp file in the same folder, then rename over the target."""
    data = text.encode("utf-8")
    if keep_bom_of is not None and keep_bom_of.startswith(b"\xef\xbb\xbf"):
        data = b"\xef\xbb\xbf" + data
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(".%s.nsteam-tmp%d" % (p.name, os.getpid()))
    try:
        with open(tmp, "wb") as f:
            f.write(data)
            f.flush()
            try:
                os.fsync(f.fileno())
            except OSError:
                pass
        os.replace(tmp, p)
        clear_stale_temps(p)
    finally:
        if tmp.exists():
            try:
                tmp.unlink()
            except OSError:
                pass


def create_only(p: Path, text: str) -> bool:
    """Create a file only when it does not exist. Never overwrites."""
    if p.exists():
        return False
    atomic_write(p, text)
    return True


def _write_all(p: Path, data: bytes) -> None:
    with open(p, "wb") as f:
        f.write(data)
        f.flush()
        try:
            os.fsync(f.fileno())
        except OSError:
            pass


# ---------------------------------------------------------------- locks
#
# A lock is the lock of the operating system on an open file (flock on macOS and Linux, msvcrt.locking on
# Windows). The system gives it back the moment the process that holds it ends, however it ends. So there is no
# owner record to judge, no age, and nothing to break: a lock is held exactly as long as its holder runs. The
# lock FILES are empty and stay in the lock folder; taking one away while another process looks at it would give
# two holders.

LOCK_WAIT = 15.0        # seconds
_LOCKS = {}             # lock file -> [how many times this process holds it, the open file that carries the lock]


def _secs(name: str, default: float) -> float:
    try:
        return max(0.0, float(os.environ.get(name, "")))
    except ValueError:
        return default


def sync_root(p: Path):
    """The outermost folder above p (or p itself) that a sync client keeps in step, or None."""
    hit = None
    for a in [p] + list(p.parents):
        if is_synced_folder(a):
            hit = a
    return hit


def default_lock_dir() -> Path:
    """ONE folder per user of this machine, the same for every program that user runs: <state folder>/locks
    (see state_dir: ~/.nsteam/locks, %LOCALAPPDATA%\\nsteam\\locks on Windows, or under NSTEAM_STATE_DIR).
    It must not come from TMPDIR or the temp folder: Claude and Codex of one person are started with different
    temp folders, and two lock folders are no lock at all."""
    return state_dir() / "locks"


def lock_dir(proj: Path) -> Path:
    """Lock files are for commands on ONE machine. They live in one fixed local folder of this user (see
    default_lock_dir; NSTEAM_LOCK_DIR names another one): a lock inside a synced folder would travel to the
    other members. The folder must be absolute (every command on this machine uses the same one whatever
    folder or program it was started from), outside the project, and outside the whole synced folder the
    project lives in, a sibling folder of the project included."""
    v = os.environ.get("NSTEAM_LOCK_DIR")
    if v:
        d = Path(v)
        if not d.is_absolute():
            raise Fail("NSTEAM_LOCK_DIR ต้องเป็นทางเต็ม (absolute path) ของโฟลเดอร์ในเครื่องนี้ที่ไม่ถูกซิงก์ พบ: %s" % v)
    else:
        d = default_lock_dir()
    try:
        rd, rp = d.resolve(), proj.resolve()
    except OSError:
        rd, rp = d, proj
    if rd == rp or rp in rd.parents:
        raise Fail("โฟลเดอร์ล็อกอยู่ในโฟลเดอร์โครงการ (%s) ซึ่งถูกซิงก์ไปเครื่องอื่น จึงไม่ใช้ ให้ตั้ง NSTEAM_LOCK_DIR "
                   "เป็นโฟลเดอร์ในเครื่องนี้ที่อยู่นอกโครงการและไม่ถูกซิงก์" % d)
    root = sync_root(rp)
    if root is not None and (rd == root or root in rd.parents):
        raise Fail("โฟลเดอร์ล็อก (%s) อยู่ในโฟลเดอร์ที่ถูกซิงก์ชุดเดียวกับโครงการ (%s) จึงไม่ใช้ ให้ตั้ง NSTEAM_LOCK_DIR "
                   "เป็นทางเต็มของโฟลเดอร์ในเครื่องนี้ที่ไม่ถูกซิงก์ (ทุกโปรแกรมของผู้ใช้คนเดียวกันในเครื่องนี้ต้องตั้งค่าเดียวกัน)" % (d, root))
    label = is_synced_folder(d)     # the path as given AND the real path behind symlinks, default folder included
    if label:
        raise Fail("โฟลเดอร์ล็อก (%s) อยู่ในโฟลเดอร์ที่ถูกซิงก์ (%s) จึงไม่ใช้ ให้ตั้ง NSTEAM_LOCK_DIR "
                   "เป็นทางเต็มของโฟลเดอร์ในเครื่องนี้ที่ไม่ถูกซิงก์ (ทุกโปรแกรมของผู้ใช้คนเดียวกันในเครื่องนี้ต้องตั้งค่าเดียวกัน)" % (d, label))
    return d


def lock_path(proj: Path, key: str) -> Path:
    h = hashlib.sha1((nfc(str(proj)).casefold() + "\n" + nfc(key).casefold()).encode("utf-8")).hexdigest()[:20]
    return lock_dir(proj) / (h + ".lock")


def _os_lock(f) -> bool:
    """Take the exclusive lock of the operating system on an open file, without waiting. False = held elsewhere."""
    if IS_WINDOWS:
        import msvcrt
        try:
            f.seek(0)
            msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
            return True
        except OSError:
            return False
    import fcntl
    try:
        fcntl.flock(f.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        return True
    except OSError as e:
        if e.errno in (errno.EWOULDBLOCK, errno.EAGAIN, errno.EACCES):
            return False
        raise


def _os_unlock(f) -> None:
    try:
        if IS_WINDOWS:
            import msvcrt
            f.seek(0)
            msvcrt.locking(f.fileno(), msvcrt.LK_UNLCK, 1)
        else:
            import fcntl
            fcntl.flock(f.fileno(), fcntl.LOCK_UN)
    except (OSError, ValueError):
        pass
    try:
        f.close()       # closing gives the lock back as well, also where the call above failed
    except OSError:
        pass


def lock_acquire(proj: Path, key: str) -> Path:
    p = lock_path(proj, key)
    if p in _LOCKS:
        _LOCKS[p][0] += 1
        return p
    wait = _secs("NSTEAM_LOCK_WAIT", LOCK_WAIT)
    end = time.monotonic() + wait
    try:
        p.parent.mkdir(parents=True, exist_ok=True)
        f = open(p, "a+b")
    except OSError as e:
        raise Fail("เปิดไฟล์ล็อกไม่ได้ (%s): %s%s" % (p, e, codex_hint(e, p.parent)))
    while True:
        try:
            got = _os_lock(f)
        except (OSError, ImportError) as e:
            f.close()
            raise Fail("ขอล็อกจากระบบปฏิบัติการไม่ได้ (%s): %s" % (p, e))
        if got:
            _LOCKS[p] = [1, f]
            return p
        if time.monotonic() >= end:
            f.close()
            raise Fail("%s กำลังถูกใช้โดยอีกคำสั่งหนึ่งในเครื่องนี้ รอ %g วินาทีแล้วยังไม่เสร็จ ให้รันคำสั่งเดิมอีกครั้ง "
                       "(ล็อกคืนเองทันทีเมื่อคำสั่งที่ถืออยู่จบการทำงาน | ไฟล์ล็อก: %s)" % (" ".join(key.split()), wait, p))
        time.sleep(0.02)


def lock_held(p: Path) -> bool:
    """Does this process hold the lock? While it does, the operating system lets nobody else have it."""
    return p in _LOCKS


def lock_release(p: Path) -> None:
    held = _LOCKS.get(p)
    if not held:
        return
    held[0] -= 1
    if held[0] > 0:
        return
    del _LOCKS[p]
    _os_unlock(held[1])


@contextlib.contextmanager
def local_lock(proj: Path, key: str):
    p = lock_acquire(proj, key)
    try:
        yield p
    finally:
        lock_release(p)


# ---------------------------------------------------------------- this machine

MACHINE_RE = re.compile(r"^[a-z2-7]{6,8}$")


def state_dir() -> Path:
    """The ONE folder where this machine keeps what must never travel to another machine (machine-id, lock
    files): NSTEAM_STATE_DIR, else %LOCALAPPDATA%\\nsteam on Windows (it does not roam with the profile), else
    ~/.nsteam. NSTEAM_HOME (tests) moves the home folder and turns the Windows folder off."""
    v = os.environ.get("NSTEAM_STATE_DIR")
    if v:
        d = Path(v).expanduser()
        if not d.is_absolute():
            raise Fail("NSTEAM_STATE_DIR ต้องเป็นทางเต็ม (absolute path) ของโฟลเดอร์ในเครื่องนี้ที่ไม่ถูกซิงก์ พบ: %s" % v)
        return d
    local = os.environ.get("LOCALAPPDATA")
    if IS_WINDOWS and local and not os.environ.get("NSTEAM_HOME") and Path(local).is_absolute():
        return Path(local) / "nsteam"
    return home() / ".nsteam"


def toml_string(v) -> str:
    """A path as a TOML string: a literal string ('...', nothing is escaped, so Windows paths stay readable)
    unless it holds a quote or a control character, then a basic string with escapes."""
    v = str(v)
    if re.search(r"[\x00-\x1f\x7f]", v):
        return json.dumps(v, ensure_ascii=False)
    if '"' not in v and "\\" not in v:
        return '"%s"' % v
    if "'" not in v:
        return "'%s'" % v
    return json.dumps(v, ensure_ascii=False)


def codex_config_block(roots) -> str:
    """The exact text for ~/.codex/config.toml that lets Codex (sandbox workspace-write) write in these folders."""
    return "[sandbox_workspace_write]\nwritable_roots = [%s]" % ", ".join(toml_string(r) for r in roots)


def write_problem(d: Path) -> str:
    """'' when this process can create the folder and a file in it, else why not. Leaves nothing but the folder."""
    probe = d / (".nsteam-write-test-%d-%s" % (os.getpid(), uuid.uuid4().hex[:8]))
    try:
        d.mkdir(parents=True, exist_ok=True)
        os.close(os.open(str(probe), os.O_CREAT | os.O_EXCL | os.O_WRONLY))
    except OSError as e:
        return e.strerror or type(e).__name__
    try:
        probe.unlink()
    except OSError:
        pass
    return ""


def codex_setup_lines(roots, why: str | None = "") -> list:
    """What the user has to do, once per machine, so that Codex may write the local state folder. The tool only
    prints this: config.toml is the user's own sandbox policy, and it is never edited from here.
    why None = said ahead of time (install), before any write was refused."""
    roots = [Path(r) for r in roots]
    cfg = Path(os.environ.get("CODEX_HOME") or (home() / ".codex")) / "config.toml"
    if IS_WINDOWS:
        make = "; ".join("New-Item -ItemType Directory -Force -Path '%s'" % str(r).replace("'", "''") for r in roots) + "   (PowerShell)"
    else:
        make = "mkdir -p " + " ".join('"%s"' % r for r in roots)
    head = ["Codex เขียนโฟลเดอร์เก็บสถานะของเครื่องนี้ไม่ได้: %s%s" % (" , ".join(str(r) for r in roots), " (%s)" % why if why else ""),
            "สาเหตุ: Codex ในโหมด workspace-write เขียนได้เฉพาะโฟลเดอร์โครงการ แต่รหัสเครื่องและไฟล์ล็อกต้องอยู่นอกโฟลเดอร์ที่ซิงก์ "
            "ทุกคำสั่งที่บันทึกข้อมูลจึงหยุดจนกว่าจะตั้งค่า ให้ผู้ใช้ทำ 3 ขั้นนี้เอง ครั้งเดียวต่อเครื่อง (AI ห้ามแก้ไฟล์ config.toml เอง):"]
    if why is None:
        head = ["ผู้ที่ใช้ Codex: ตั้งค่าครั้งเดียวต่อเครื่องก่อนใช้งานครั้งแรก เพราะ Codex ในโหมด workspace-write เขียนได้เฉพาะโฟลเดอร์โครงการ "
                "แต่รหัสเครื่องและไฟล์ล็อกอยู่ที่ %s (นอกโฟลเดอร์ที่ซิงก์) ถ้าไม่ตั้ง ทุกคำสั่งที่บันทึกข้อมูลจะหยุด (ผู้ที่ใช้เฉพาะ Claude Code ข้ามได้):"
                % " , ".join(str(r) for r in roots)]
    return [
        *head,
        "1) สร้างโฟลเดอร์จาก Terminal ปกติ (นอก Codex): %s" % make,
        "2) เปิดไฟล์ %s แล้วเพิ่มบล็อกข้างล่างนี้ตามตัวอักษร ถ้าไฟล์มีหัวข้อ [sandbox_workspace_write] อยู่แล้ว "
        "ให้เพิ่มพาธเข้าในรายการ writable_roots เดิม ห้ามสร้างหัวข้อซ้ำ" % cfg,
        *codex_config_block(roots).split("\n"),
        "3) ปิด Codex แล้วเริ่มเซสชันใหม่ (ค่านี้อ่านตอนเริ่มเซสชันเท่านั้น) จากนั้นพิมพ์ว่า เริ่มงาน อีกครั้ง",
    ]


def codex_hint(e, d: Path) -> str:
    """Text to put after an error about a local state folder that could not be written, when the program is
    Codex and the system refused the write: the setup Codex needs. '' otherwise."""
    if getattr(e, "errno", None) not in (errno.EACCES, errno.EPERM, errno.EROFS) or detect_agent(None) != "codex":
        return ""
    try:
        root = state_dir() if d == default_lock_dir() else d
    except Fail:
        root = d
    return " | " + " | ".join(codex_setup_lines([root]))


def codex_state_problem(proj: Path | None):
    """(folders Codex must be allowed to write, why the first one that failed could not be written) or None
    when every local state folder can be written: the state folder, and the lock folder when it lies elsewhere."""
    try:
        dirs = [state_dir()]
    except Fail:
        return None         # a state folder that is refused has a message of its own at the first write
    try:
        lock = lock_dir(proj) if proj is not None else default_lock_dir()
    except Fail:
        lock = None
    if lock is not None and lock != dirs[0] and dirs[0] not in lock.parents:
        dirs.append(lock)
    # a folder inside a synced folder is refused elsewhere, and nothing may be created in it
    bad = [(d, write_problem(d)) for d in dirs if not is_synced_folder(d)]
    bad = [(d, why) for d, why in bad if why]
    if not bad:
        return None
    return [d for d, _ in bad], bad[0][1]


def host_name() -> str:
    """The FULL name of this computer as the system gives it, case-folded. Nothing is cut off or added:
    OFFICE-01 and OFFICE-02 are two computers. '' when the system gives none."""
    v = os.environ.get("NSTEAM_HOSTNAME")
    if v is None:
        try:
            import socket
            v = socket.gethostname()
        except Exception:   # noqa: BLE001 - no name is no reason to fail
            v = ""
    return nfc(v or "").strip().casefold()


_FINGERPRINT = {}
_WARNED = set()


def _read_fingerprint() -> str:
    """The identifier the hardware or the installed system carries, '' when it cannot be read. Standard library
    only. Windows: MachineGuid in HKLM\\SOFTWARE\\Microsoft\\Cryptography. macOS: IOPlatformUUID of
    IOPlatformExpertDevice. Linux: /etc/machine-id. The value never leaves this function except as a hash."""
    try:
        if IS_WINDOWS:
            import winreg
            access = winreg.KEY_READ | getattr(winreg, "KEY_WOW64_64KEY", 0)
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Cryptography", 0, access) as k:
                return str(winreg.QueryValueEx(k, "MachineGuid")[0]).strip()
        if sys.platform == "darwin":
            import subprocess
            r = subprocess.run(["/usr/sbin/ioreg", "-rd1", "-c", "IOPlatformExpertDevice"], capture_output=True, timeout=10)
            m = re.search(rb'"IOPlatformUUID"\s*=\s*"([^"]+)"', r.stdout or b"")
            return m.group(1).decode("ascii", "replace").strip() if m else ""
        for f in ("/etc/machine-id", "/var/lib/dbus/machine-id"):
            try:
                v = Path(f).read_text(encoding="ascii", errors="replace").strip()
            except OSError:
                continue
            if v:
                return v
    except Exception:   # noqa: BLE001 - a machine without it falls back to the computer name
        pass
    return ""


def machine_fingerprint() -> str:
    """A hash of the hardware identifier of this computer (see _read_fingerprint), '' when it cannot be read.
    Only the hash is ever stored or shown. NSTEAM_FINGERPRINT (tests) stands in for the identifier; set to
    nothing it means "cannot be read"."""
    raw = os.environ.get("NSTEAM_FINGERPRINT")
    if raw is None:
        if "raw" not in _FINGERPRINT:
            _FINGERPRINT["raw"] = _read_fingerprint()
        raw = _FINGERPRINT["raw"]
    raw = nfc(raw).strip().casefold()
    return hashlib.sha256(("nsteam machine fingerprint\n" + raw).encode("utf-8")).hexdigest()[:32] if raw else ""


def _machine_file_text(mid: str) -> bytes:
    fp = machine_fingerprint()
    return ("%s\nhost=%s\n%s" % (mid, host_name(), "fp=%s\n" % fp if fp else "")).encode("utf-8")


def _read_machine_file(p: Path):
    """(id or None when the content cannot be used, host recorded with it or None, fingerprint hash recorded
    with it or '', True when the file exists)."""
    try:
        raw = p.read_bytes()
    except FileNotFoundError:
        return None, None, "", False
    except OSError as e:
        raise Fail("อ่านรหัสเครื่องจาก %s ไม่ได้ (%s) จึงยังไม่บันทึก" % (p, e))
    try:
        lines = raw.decode("utf-8").splitlines()
    except UnicodeDecodeError:
        return None, None, "", True
    mid = lines[0].strip() if lines else ""
    host = next((x[5:].strip() for x in lines[1:] if x.startswith("host=")), None)
    fp = next((x[3:].strip() for x in lines[1:] if x.startswith("fp=")), "")
    return (mid if MACHINE_RE.match(mid) else None), host, (fp if re.fullmatch(r"[0-9a-f]{32}", fp) else ""), True


def _create_machine_file(p: Path, mid: str | None = None) -> None:
    """First creation, all or nothing: the complete content goes to a temp file, is flushed to disk and is then
    given the real name WITHOUT replacing a file that is there (hard link; where the file system has none, a
    create-only open). A process that dies on the way leaves no half-written machine-id; two first commands at
    once end up with the id of whichever came first. mid = the id to keep (moved from an older place)."""
    new = mid or base64.b32encode(os.urandom(5)).decode("ascii").lower()
    tmp = p.with_name(".machine-id.nsteam-tmp%d-%s" % (os.getpid(), uuid.uuid4().hex[:8]))
    try:
        p.parent.mkdir(parents=True, exist_ok=True)
        _write_all(tmp, _machine_file_text(new))
        try:
            os.link(str(tmp), str(p))
        except FileExistsError:
            return                      # somebody else was first: the caller reads that one
        except (OSError, NotImplementedError, AttributeError):
            try:
                fd = os.open(str(p), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            except FileExistsError:
                return
            with os.fdopen(fd, "wb") as f:
                f.write(_machine_file_text(new))
                f.flush()
                try:
                    os.fsync(f.fileno())
                except OSError:
                    pass
    except OSError as e:
        raise Fail("สร้างไฟล์รหัสเครื่อง %s ไม่ได้ (%s) จึงยังไม่บันทึก%s" % (p, e, codex_hint(e, p.parent)))
    finally:
        try:
            tmp.unlink()
        except OSError:
            pass


def _adopt_old_machine_file(p: Path) -> None:
    """Windows, once: 0.6.3 kept machine-id in %USERPROFILE%\\.nsteam, which may roam with the profile. When the
    state folder has none yet and the old file holds a usable id, the id is kept (the event files this machine
    wrote stay its own) and the old file is renamed, with a note."""
    old = home() / ".nsteam" / "machine-id"
    if not IS_WINDOWS or os.environ.get("NSTEAM_STATE_DIR") or old == p or not old.is_file():
        return
    try:
        mid = _read_machine_file(old)[0]
    except Fail:
        return
    if mid is None:
        return
    _create_machine_file(p, mid)
    moved = old.with_name("machine-id.moved-to-localappdata")
    try:
        os.replace(str(old), str(moved))
        note = "ไฟล์เดิมถูกเปลี่ยนชื่อเป็น %s (ลบได้)" % moved
    except OSError as e:
        note = "เปลี่ยนชื่อไฟล์เดิมไม่ได้ (%s) ให้ลบไฟล์ %s เอง" % (e.strerror or type(e).__name__, old)
    out("หมายเหตุ: ย้ายรหัสเครื่องของรุ่น 0.6.3 จาก %s ไปที่ %s แล้ว รหัสเครื่องคงเดิม (%s) %s" % (old, p, mid, note))


def machine_id() -> str:
    """Short id of this machine for this user: 8 characters of a-z and 2-7, made once at random and kept in
    <state folder>/machine-id (see state_dir) together with a hash of the hardware identifier of the computer
    (see machine_fingerprint) and its name. It names the event files this machine writes, so two machines of
    one person never write the same file.

    - The file is refused when it lies in a synced folder: two machines would then read the same id.
    - A file that is empty or holds something else was left by a command that died while making it. No event
      was ever written with it, so it is put aside and a new id is made; a warning says so.
    - The file belongs to ONE computer. The hardware fingerprint decides: when the one recorded in the file is
      not that of this computer, the state folder was copied from another machine, and nothing is written
      until the user says which it is: delete the file (copied: this machine gets its own id) or run once with
      NSTEAM_HOST_CONFIRM=1 (the same computer after a repair or a new system: the id stays). The name of the
      computer does not matter then: "mac", "mac.local" and "mac-2" with one fingerprint are one computer.
    - Only when the fingerprint cannot be read, or the file has none (0.6.3 and older), the full computer name
      stands in, compared EXACTLY after case-folding, with a warning that the stronger check is not there."""
    v = os.environ.get("NSTEAM_MACHINE_ID")
    if v:
        if not MACHINE_RE.match(v):
            raise Fail("NSTEAM_MACHINE_ID ต้องเป็นตัวอักษร a-z หรือเลข 2-7 ยาว 6 ถึง 8 ตัว พบ: %s" % v)
        return v
    d = state_dir()
    p = d / "machine-id"
    label = is_synced_folder(d)
    if label:
        raise Fail("โฟลเดอร์เก็บรหัสเครื่อง (%s) อยู่ในโฟลเดอร์ที่ถูกซิงก์ (%s) เครื่องอื่นจะได้รหัสเดียวกันและเขียนทับไฟล์ของกัน จึงยังไม่บันทึก "
                   "ให้ตั้งตัวแปร NSTEAM_STATE_DIR เป็นทางเต็มของโฟลเดอร์ในเครื่องนี้ที่ไม่ถูกซิงก์ (เช่น C:\\nsteam-state หรือ /Users/<ชื่อ>/nsteam-state) "
                   "แล้วรันคำสั่งเดิมอีกครั้ง" % (d, label))
    for _ in range(5):
        got, host, fp, exists = _read_machine_file(p)
        if not exists:
            _adopt_old_machine_file(p)
            if not os.path.lexists(str(p)):
                _create_machine_file(p)
            continue
        if got is None:
            # put the unusable file aside under a name of its own: of several commands only one can do that
            aside = p.with_name("machine-id.unusable-%s" % uuid.uuid4().hex[:8])
            try:
                os.rename(str(p), str(aside))
                out("คำเตือน: ไฟล์รหัสเครื่อง %s ว่างหรือมีค่าที่ใช้ไม่ได้ (คำสั่งก่อนหน้าหยุดกลางคันขณะสร้าง) ยังไม่เคยมีรายการใดถูกบันทึกด้วยไฟล์นี้ "
                    "จึงสร้างรหัสเครื่องใหม่ให้ ไฟล์เดิมถูกย้ายไปเป็น %s" % (p, aside.name))
            except FileNotFoundError:
                pass
            except OSError as e:
                raise Fail("ไฟล์รหัสเครื่อง %s มีค่าที่ใช้ไม่ได้และย้ายออกไม่ได้ (%s) ให้ลบไฟล์นี้แล้วรันคำสั่งเดิมอีกครั้ง" % (p, e))
            continue
        here, fp_here = host_name(), machine_fingerprint()

        def record():       # this computer is recorded now; a file that cannot be rewritten is no reason to stop
            try:
                replace_file(p, _machine_file_text(got))
            except OSError:
                pass
        if fp and fp_here:
            if fp == fp_here:
                if host != here:
                    record()            # the same computer under another name: nothing to ask
                return got
            what = "ถูกสร้างบนคอมพิวเตอร์อีกเครื่องหนึ่ง (รหัสฮาร์ดแวร์ของเครื่องที่บันทึกไว้ไม่ตรงกับเครื่องนี้ ชื่อเครื่องที่บันทึกไว้คือ %s เครื่องนี้ชื่อ %s)" % (
                host or "-", here or "-")
        else:
            if not fp_here and "fingerprint" not in _WARNED:
                _WARNED.add("fingerprint")
                out("คำเตือน: อ่านรหัสฮาร์ดแวร์ของเครื่องนี้ไม่ได้ จึงตรวจว่าเป็นเครื่องเดิมด้วยชื่อเครื่องเต็ม (%s) แทน ซึ่งกันได้น้อยกว่า: "
                    "เครื่องที่คัดลอกโฟลเดอร์ %s ไปและตั้งชื่อเครื่องเหมือนกันทุกตัวอักษรจะไม่ถูกจับได้" % (here or "-", d))
            if host is None or not host or not here or host == here:
                if fp_here or host is None:
                    record()            # a file of 0.6.3 or older: the fingerprint (or the name) is recorded now
                return got
            what = "ถูกสร้างบนเครื่องชื่อ %s แต่เครื่องนี้ชื่อ %s" % (host, here)
        if os.environ.get("NSTEAM_HOST_CONFIRM", "").strip().lower() in ("1", "yes", "true"):
            try:
                replace_file(p, _machine_file_text(got))
            except OSError as e:
                raise Fail("ปรับข้อมูลเครื่องในไฟล์รหัสเครื่อง %s ไม่ได้ (%s)" % (p, e))
            out("คำเตือน: ยืนยันแล้วว่าเครื่องนี้ (%s) คือเครื่องเดิมของรหัสเครื่องนี้ (เดิมบันทึกชื่อ %s) รหัสเครื่องคงเดิม" % (here or "-", host or "-"))
            return got
        raise Fail("รหัสเครื่องใน %s %s จึงยังไม่บันทึก เพราะถ้าโฟลเดอร์นี้ถูกคัดลอกมาจากอีกเครื่อง "
                   "สองเครื่องจะเขียนไฟล์ชื่อเดียวกันและข้อมูลฝั่งหนึ่งจะหาย | ถ้าเครื่องนี้คัดลอก Home หรือโฟลเดอร์นี้มาจากเครื่องอื่น ให้ลบไฟล์ %s แล้วรันคำสั่งเดิมอีกครั้ง "
                   "(ระบบจะสร้างรหัสใหม่ให้เครื่องนี้) | ถ้าเป็นเครื่องเดิมจริง (เปลี่ยนชื่อเครื่อง ซ่อมเปลี่ยนชิ้นส่วน หรือลงระบบใหม่) "
                   "ให้รันคำสั่งเดิมอีกครั้งหนึ่งรอบโดยตั้งตัวแปร NSTEAM_HOST_CONFIRM=1"
                   % (p, what, p))
    raise Fail("อ่านรหัสเครื่องจาก %s ไม่ได้ ให้รันคำสั่งเดิมอีกครั้ง" % p)


# Names that Windows keeps for devices. A file or folder with such a name cannot be made there, whatever follows
# the first dot, so a person code or a work ID like this would break the project for every Windows member.
WIN_RESERVED = {"CON", "PRN", "AUX", "NUL"} | {"COM%d" % n for n in range(1, 10)} | {"LPT%d" % n for n in range(1, 10)}


def name_problem(s: str) -> str | None:
    """Why this text cannot be a file or folder name on Windows. None when it can."""
    if not s or s != s.rstrip(" ."):
        return "ห้ามลงท้ายด้วยจุดหรือช่องว่าง (Windows สร้างไฟล์ชื่อแบบนี้ไม่ได้)"
    bad = sorted({ch for ch in s if ch in '<>:"/\\|?*' or ord(ch) < 32})
    if bad:
        return "ห้ามมีอักขระ %s (ใช้เป็นชื่อไฟล์บน Windows ไม่ได้)" % " ".join(c if ord(c) >= 32 else "ควบคุม" for c in bad)
    if s.split(".")[0].strip().upper() in WIN_RESERVED:
        return "ห้ามใช้ชื่อที่ Windows สงวนไว้ (CON PRN AUX NUL COM1 ถึง COM9 LPT1 ถึง LPT9)"
    return None


def mask_email(email: str) -> str:
    if "@" not in email:
        return "***"
    local, dom = email.split("@", 1)
    return local[:2] + "***@" + dom


def render(template: str, values: dict) -> str:
    for k, v in values.items():
        template = template.replace("{{%s}}" % k, v)
    return template


def template(name: str) -> str:
    p = TEMPLATES / name
    if not p.exists():
        raise Fail("ไม่พบแม่แบบ %s ใน Skill (ติดตั้งไม่ครบ ให้รัน install.py ใหม่)" % name)
    # A checkout with CRLF line ends (git on Windows with core.autocrlf) must give the same text as one with LF;
    # otherwise every init rewrites the CLAUDE.md and AGENTS.md blocks.
    return read_text(p).replace("\r\n", "\n")


def version_tuple(s: str):
    return tuple(int(x) for x in re.findall(r"\d+", s)[:3])


def skill_version(d: Path = SKILL_DIR) -> str:
    try:
        return read_text(d / "VERSION").strip()
    except OSError:
        return "0.0.0"


# ---------------------------------------------------------------- identity

def _jwt_payload(token: str) -> dict:
    try:
        part = token.split(".")[1]
        part += "=" * (-len(part) % 4)
        return json.loads(base64.urlsafe_b64decode(part.encode("ascii")).decode("utf-8"))
    except Exception:
        return {}


def _claude_identity():
    cfg = os.environ.get("CLAUDE_CONFIG_DIR")
    for p in ([Path(cfg) / ".claude.json"] if cfg else []) + [home() / ".claude.json"]:
        try:
            acc = json.loads(read_text(p)).get("oauthAccount") or {}
        except (OSError, ValueError):
            continue
        if acc.get("emailAddress"):
            return acc["emailAddress"], acc.get("displayName") or acc.get("fullName") or ""
    return None


def _codex_identity():
    base = os.environ.get("CODEX_HOME")
    p = (Path(base) if base else home() / ".codex") / "auth.json"
    try:
        data = json.loads(read_text(p))
    except (OSError, ValueError):
        return None
    payload = _jwt_payload(((data.get("tokens") or {}).get("id_token")) or "")
    if payload.get("email"):
        return payload["email"], payload.get("name") or ""
    return None


def detect_agent(explicit: str | None) -> str | None:
    if explicit:
        return explicit
    v = os.environ.get("NSTEAM_AGENT", "").lower()
    if v in ("claude", "codex"):
        return v
    if os.environ.get("CLAUDECODE") or os.environ.get("CLAUDE_CODE_ENTRYPOINT"):
        return "claude"
    if any(k.startswith("CODEX_") and k != "CODEX_HOME" for k in os.environ):
        return "codex"
    return None


def get_identity(agent: str | None = None):
    """Return dict(email, name, source) or None. Email is lower-cased."""
    env = os.environ.get("NSTEAM_EMAIL", "").strip()
    if env:
        return {"email": env.lower(), "name": os.environ.get("NSTEAM_NAME", ""),
                "source": "env NSTEAM_EMAIL"}
    first = detect_agent(agent) or "claude"
    order = [first, "codex" if first == "claude" else "claude"]
    for i, a in enumerate(order):
        got = _claude_identity() if a == "claude" else _codex_identity()
        if got:
            src = "บัญชี " + ("Claude Code" if a == "claude" else "Codex")
            if i == 1:
                src += " (ไม่พบบัญชีของ %s จึงใช้บัญชีนี้แทน)" % order[0]
            return {"email": got[0].strip().lower(), "name": got[1], "source": src}
    return None


# ---------------------------------------------------------------- project

def find_project(start: str | None) -> Path | None:
    p = Path(start).expanduser() if start else Path.cwd()
    try:
        p = p.resolve()
    except OSError:
        pass
    for d in [p] + list(p.parents):
        c = d / "_claude"
        if (c / "nsteam.json").exists() or (c / "TEAM.md").exists():
            return d
    return None


def require_project(args) -> Path:
    proj = find_project(args.project)
    if not proj:
        raise Fail("ไม่พบโครงการ (ไม่มี _claude/TEAM.md ในโฟลเดอร์นี้หรือโฟลเดอร์แม่) "
                   "ให้รัน init --new หรือ init --adopt ก่อน")
    return proj


def project_config(proj: Path) -> dict:
    try:
        return json.loads(read_text(proj / "_claude" / "nsteam.json"))
    except (OSError, ValueError):
        return {}


def handoff_dir(proj: Path) -> Path:
    return proj / "_claude" / "handoff"


def draft_dir(proj: Path) -> Path:
    v = os.environ.get("NSTEAM_DRAFT_DIR")
    if v:
        return Path(v)
    h = hashlib.sha1(str(proj).encode("utf-8")).hexdigest()[:8]
    return Path(tempfile.gettempdir()) / "nsteam-drafts" / ("%s-%s" % (proj.name[:30], h))


# ---------------------------------------------------------------- team

TEAM_HEADER = "| อีเมล | ชื่อ | รหัส | บทบาท | ลงทะเบียน | ปรับล่าสุด |"
TEAM_SEP = "|---|---|---|---|---|---|"


def parse_team(text: str) -> list[dict]:
    members = []
    for i, line in enumerate(text.splitlines()):
        s = line.strip()
        if not s.startswith("|"):
            continue
        cells = [c.strip() for c in s.strip("|").split("|")]
        if len(cells) < 4 or "@" not in cells[0] or " " in cells[0]:
            continue
        cells += [""] * (6 - len(cells))
        members.append({
            "line": i, "email": cells[0].lower(), "name": cells[1], "code": nfc(cells[2]),
            "roles": [r for r in re.split(r"[,\s/]+", cells[3].upper()) if r in ROLES],
            "since": cells[4], "updated": cells[5]})
    return members


# Membership since 0.6.2. The record is the register events that each person writes into a file of their own,
# _claude/team-log/<CODE>@<machine>.jsonl (the same rule as the tracker: nobody writes another person's file, so
# two people who register at the same moment cannot lose each other). TEAM.md is a VIEW of that record and
# carries a copy of the events in a comment block, so a TEAM.md that syncs in before the log files still says
# who registered, who left and when each role was given.
#
# The rule since 0.6.3 (see team_state and role_lookup):
# - A person code belongs for ever to the FIRST email that registered it, after that person left as well. A
#   register event of another email for the same code is ignored and reported.
# - For a code that has register events, membership and roles come ONLY from the events, as they stood at the
#   moment in question. A row of TEAM.md never overrides them, and a leave event wins over any row.
# - The rows of TEAM.md and of its sync copies count only for a code without any register event (people who
#   registered with an older version, or were put in by hand).
# - A copy of TEAM.md or a log file that cannot be read means membership is not confirmed.
TEAM_LOG_BEGIN = "<!-- nsteam:team-log:begin (สำเนาประวัติการลงทะเบียนจาก _claude/team-log/ สร้างอัตโนมัติ ห้ามแก้ด้วยมือ) -->"
TEAM_LOG_END = "<!-- nsteam:team-log:end -->"
TEAM_LOG_RE = re.compile(r"\r?\n?<!-- nsteam:team-log:begin[^\r\n]*-->.*?<!-- nsteam:team-log:end -->[ \t]*(\r?\n)?", re.S)
TEAM_LOG_LINE_RE = re.compile(r"^<!-- nsteam:reg (\{.*\}) -->\s*$")
TEAM_COPY_RE = re.compile(r"TEAM(?: \(\d{1,4}\)|-(?:DESKTOP|LAPTOP)-[A-Z0-9]{1,15})+\.md", re.I)


def _stat_sig(p: Path):
    try:
        st = p.stat()
        return (st.st_size, st.st_mtime_ns)
    except OSError as e:
        return type(e).__name__


def who_of(email: str) -> str:
    """A person as the copy of the register events inside TEAM.md names them: not the address, a mark made
    from it. The same address always gives the same mark, so the copy can say WHO registered a code or left
    without showing the address of somebody who is no longer in the table."""
    return hashlib.sha256(email.strip().lower().encode("utf-8")).hexdigest()[:16]


def reg_event(e, owner: str | None = None):
    """A line of a team-log file (or of the copy inside TEAM.md) as a register event, None when it cannot be
    used. owner = person code the file belongs to: a line about somebody else does not count."""
    if not isinstance(e, dict) or not isinstance(e.get("code"), str) or not e["code"].strip():
        return None
    code = nfc(e["code"].strip())
    if owner is not None and not same(code, owner):
        return None
    t, roles, prev = parse_at(e.get("at")), e.get("roles"), e.get("prev")
    if t is None or not isinstance(roles, list) or not isinstance(prev, list):
        return None
    email = e.get("email", "")
    name = e.get("name", "")
    since = e.get("since", "")
    who = e.get("who", "")
    if not all(isinstance(x, str) for x in (email, name, since, who)):
        return None
    email = email.strip().lower()
    who = who_of(email) if email else (who if re.fullmatch(r"[0-9a-f]{16}", who) else "")
    return {"t": t, "at": e["at"], "code": code, "email": email, "name": re.sub(r"[|\r\n]", " ", name).strip(),
            "roles": [r for r in ROLES if r in roles], "prev": [r for r in ROLES if r in prev],
            "since": since.strip()[:10], "left": e.get("left") is True, "who": who}


def reg_line(ev: dict) -> str:
    d = {"v": 1, "at": ev["at"], "code": ev["code"]}
    if ev["email"]:
        d.update({"email": ev["email"], "name": ev["name"], "since": ev["since"]})
    elif ev.get("who"):
        d["who"] = ev["who"]
    d.update({"roles": ev["roles"], "prev": ev["prev"]})
    if ev["left"]:
        d["left"] = True
    return json.dumps(d, ensure_ascii=False, separators=(",", ":"))


def reg_order(ev: dict):
    return (ev["t"].astimezone(dt.timezone.utc), ev["code"].casefold(), reg_line(ev))


def team_state(proj: Path) -> dict:
    """Who is in the team, folded from the register events and the rows of TEAM.md. Never writes.
    {"members": [...], "log": {code in lower case: [(moment, roles from then on, roles before)]},
     "events": [register events in time order], "warnings": [...],
     "problem": why membership could not be confirmed ('' when it could), "missing": TEAM.md is not there,
     "raw": bytes of TEAM.md or None,
     "owner": {code in lower case: mark (who_of) of the person the code belongs to, the first who registered it},
     "spans": {code in lower case: [(moment, roles from then on, or None = not a member from then on)]},
     "first_prev": {code in lower case: roles its owner had before the first register event},
     "contested": {code in lower case: the code as written} for every code that more than one email claimed
                  (a second registration in the log, or a row of TEAM.md of another person),
     "unlisted": _claude/ itself could not be listed}
    Events that do not count (a code claimed by a second email) are not in "events" and are named in "warnings".
    When _claude/ cannot be listed, nobody can say whether a copy of TEAM.md (made by a sync client) with more
    members lies there: that is a "problem" like a copy that cannot be read."""
    c = proj / "_claude"
    names_problem = ""
    try:
        names = sorted(nfc(e.name) for e in os.scandir(c) if nfc(e.name) == "TEAM.md" or TEAM_COPY_RE.fullmatch(nfc(e.name)))
    except (FileNotFoundError, NotADirectoryError):
        names = []          # no _claude at all: TEAM.md is reported missing below
    except OSError as e:
        names = []
        names_problem = ("อ่านรายชื่อไฟล์ใน _claude/ ไม่ได้ (%s) จึงยืนยันไม่ได้ว่ามีสำเนาของ TEAM.md ที่มีสมาชิกเพิ่มอยู่หรือไม่"
                         % (e.strerror or type(e).__name__))
    try:
        logs = sorted((nfc(e.name), e.path) for e in os.scandir(team_log_dir(proj)) if is_event_file(nfc(e.name)))
        log_problem = ""
    except FileNotFoundError:
        logs, log_problem = [], ""
    except OSError as e:
        logs, log_problem = [], "อ่านรายชื่อใน _claude/team-log/ ไม่ได้ (%s)" % (e.strerror or type(e).__name__)
    sig = (tuple((n, _stat_sig(c / n)) for n in names), tuple((n, _stat_sig(Path(q))) for n, q in logs), log_problem,
           names_problem, _stat_sig(c / "TEAM.md") if names_problem else None)
    key = (str(proj), "team")
    hit = _CACHE.get(key)
    if hit and hit[0] == sig:
        return hit[1]
    st = {"members": [], "log": {}, "events": [], "warnings": [], "problem": names_problem or log_problem, "missing": False,
          "raw": None, "owner": {}, "spans": {}, "first_prev": {}, "contested": {}, "unlisted": bool(names_problem)}
    events, marks = [], set()

    def take(ev):
        if ev is not None:
            mark = reg_line(ev)
            if mark not in marks:
                marks.add(mark)
                events.append(ev)

    def embedded(text):
        for line in text.splitlines():
            m = TEAM_LOG_LINE_RE.match(line.strip())
            if m:
                try:
                    take(reg_event(json.loads(m.group(1))))
                except (ValueError, RecursionError):
                    pass
    rows = []
    try:
        st["raw"] = (c / "TEAM.md").read_bytes()
        text = st["raw"].decode("utf-8-sig")
        rows = parse_team(text)
        embedded(text)
    except FileNotFoundError:
        st["missing"] = True
        st["problem"] = st["problem"] or "ไม่พบ _claude/TEAM.md (อาจยังซิงก์มาไม่ถึง หรือถูกย้ายชั่วคราว)"
    except (OSError, UnicodeDecodeError) as e:
        st["raw"] = None
        st["problem"] = st["problem"] or "อ่าน _claude/TEAM.md ไม่ได้ (%s)" % (getattr(e, "strerror", None) or type(e).__name__)
    for n in names:         # a copy a sync client made of TEAM.md: its rows are rows nobody may lose
        if n == "TEAM.md":
            continue
        try:
            text = read_text(c / n)
        except (OSError, UnicodeDecodeError) as e:
            # what the copy says is not known: a member who is only in it cannot be confirmed
            st["problem"] = st["problem"] or "อ่านสำเนาของ TEAM.md ไม่ได้: _claude/%s (%s)" % (
                n, getattr(e, "strerror", None) or type(e).__name__)
            continue
        embedded(text)
        have = {r["email"] for r in rows}
        rows += [dict(r, line=None) for r in parse_team(text) if r["email"] not in have]
    for name, path in logs:
        owner = file_code(Path(name).stem)
        try:
            raw = Path(path).read_bytes()
        except OSError as e:
            st["problem"] = st["problem"] or "อ่านไฟล์ _claude/team-log/%s ไม่ได้ (%s)" % (name, e.strerror or type(e).__name__)
            continue
        for line in raw.split(b"\n"):
            if not line.strip():
                continue
            try:
                take(reg_event(json.loads(line.decode("utf-8-sig")), owner))
            except (ValueError, UnicodeDecodeError, RecursionError):
                continue
    events.sort(key=reg_order)

    def mark_of(ev):
        return (ev["code"].casefold(), ev["t"], tuple(ev["roles"]), tuple(ev["prev"]), ev["left"])
    # a line of the copy inside TEAM.md whose event is also there from the log itself says nothing new
    named = {mark_of(ev) for ev in events if ev["email"]}
    # owner: code -> mark of the person (who_of) the code belongs to. person: mark -> who that is now.
    owner, person, first, spans, anon_left, refused, used = st["owner"], {}, {}, st["spans"], {}, {}, []
    for ev in events:
        k, who = ev["code"].casefold(), ev["who"]
        if not ev["email"] and mark_of(ev) in named:
            continue
        if not who:
            p = person.get(owner.get(k))
            if p is not None and p["code"].casefold() == k:
                # a later change of this code that names nobody (written by 0.6.1, or copied by 0.6.2). It may
                # change the roles of the owner or say that the owner left; it never brings anybody back.
                if p["left"] and not ev["left"]:
                    continue
                p.update(roles=ev["roles"], left=ev["left"], t=ev["t"], at=ev["at"])
                spans[k].append((ev["t"], None if ev["left"] else ev["roles"]))
            elif k not in owner:
                anon_left[k] = ev["left"]
        else:
            if owner.setdefault(k, who) != who:
                # the code belongs to the first person who registered it, for ever: this claim does not count
                refused.setdefault((k, who), ev)
                continue
            p = person.get(who)
            if p is not None and p["code"].casefold() != k and not p["left"]:
                spans[p["code"].casefold()].append((ev["t"], None))     # that person now writes under the new code
            first.setdefault(who, ev)
            st["first_prev"].setdefault(k, ev["prev"])
            person[who] = {"code": ev["code"], "name": ev["name"] or (p or {}).get("name", ""), "roles": ev["roles"],
                           "left": ev["left"], "t": ev["t"], "at": ev["at"], "email": ev["email"] or (p or {}).get("email", ""),
                           "since": (p or {}).get("since") or ev["since"] or ev["at"][:10]}
            spans.setdefault(k, []).append((ev["t"], None if ev["left"] else ev["roles"]))
        used.append(ev)
        row = (ev["t"], ev["roles"], ev["prev"])
        if row not in st["log"].setdefault(k, []):
            st["log"][k].append(row)
    st["events"] = used

    def shown_who(who):
        e = (person.get(who) or {}).get("email") or next((x["email"] for x in events if x["who"] == who and x["email"]), "")
        return mask_email(e) if e else "ผู้ที่ลงทะเบียนไว้ก่อน"
    for (k, who), ev in sorted(refused.items()):
        st["contested"].setdefault(k, ev["code"])
        st["warnings"].append("รหัส %s ผูกกับผู้ที่ลงทะเบียนรหัสนี้เป็นคนแรก (%s) ตลอดไป แม้เจ้าของออกจากทีมแล้ว การลงทะเบียนของ %s ด้วยรหัสนี้เมื่อ %s จึงไม่ถูกนับ "
                              "ให้ผู้นั้นรัน register อีกครั้งด้วยรหัสอื่น" % (ev["code"], shown_who(owner[k]), shown_who(who), shown(ev["at"])))
    logged = {}
    for who, p in person.items():
        if not p["left"]:
            logged[who] = {"line": None, "email": p["email"], "name": p["name"], "code": p["code"], "roles": p["roles"],
                           "since": p["since"], "updated": p["at"][:10], "logged": True, "t": p["t"]}
    members, taken = [], {}

    def add(m):
        k = m["code"].casefold()
        if k in taken and taken[k] != m["email"]:
            st["contested"].setdefault(k, m["code"])
            st["warnings"].append("รหัส %s ถูกลงทะเบียนโดยสองคน (%s และ %s) ระบบใช้ของคนแรก ให้คนหลังรัน register อีกครั้งด้วยรหัสอื่น"
                                  % (m["code"], mask_email(taken[k]), mask_email(m["email"])))
            return
        taken.setdefault(k, m["email"])
        members.append(m)
    for r in rows:
        k, who = r["code"].casefold(), who_of(r["email"])
        if who in person:
            m = logged.pop(who, None)       # the events say who this person is; the row only gives the place
            if m:                           # (and the address and name while only the copy in TEAM.md has arrived)
                add(dict(m, line=r["line"], since=r["since"] or m["since"], email=r["email"], name=m["name"] or r["name"]))
        elif k in owner:
            if owner[k] != who:
                st["contested"].setdefault(k, r["code"])
                st["warnings"].append("แถวของ %s ใน TEAM.md ใช้รหัส %s ซึ่งผูกกับผู้ลงทะเบียนอีกคนหนึ่ง (%s) แล้ว แถวนี้จึงไม่ถูกนับ ให้ผู้นั้นรัน register ด้วยรหัสอื่น"
                                      % (mask_email(r["email"]), r["code"], shown_who(owner[k])))
        elif not anon_left.get(k):          # a leave event wins over any row
            add(dict(r, logged=False))
    for m in sorted(logged.values(), key=lambda m: (m["t"].astimezone(dt.timezone.utc), m["code"])):
        if m["email"]:                      # known only from the copy in TEAM.md, without a row: wait for the log
            add(m)
    st["members"] = members
    _CACHE[key] = (sig, st)
    return st


def load_team(proj: Path) -> list[dict]:
    return team_state(proj)["members"]


def team_established(proj: Path) -> bool:
    """Is there anything that says this project already had a team (handoffs, tracker data, register events)?"""
    for d, suffix in ((handoff_dir(proj), ".md"), (team_log_dir(proj), ".jsonl")):
        if dir_sig(d, suffix):
            return True
    try:
        return any(True for _ in os.scandir(tracker_dir(proj)))
    except OSError:
        return False


def team_view_text(st: dict, text: str) -> str:
    """TEAM.md as it should be: the text that is there with the row of everybody who registered through the
    command brought up to date, the row of somebody who left taken out, every other line kept as it is, and the
    copy of the register events at the end."""
    if not st["events"]:
        return text
    nl = "\r\n" if "\r\n" in text else "\n"
    body = TEAM_LOG_RE.sub(lambda m: "", text)
    lines = body.split(nl)
    rows = {r["email"]: r["line"] for r in parse_team(body)}
    known = {ev["who"] for ev in st["events"] if ev["who"]}
    gone = {e for e in rows if who_of(e) in known} - {m["email"] for m in st["members"]}
    drop = sorted((rows[e] for e in gone), reverse=True)
    add = []
    for m in st["members"]:
        if not m.get("logged"):
            continue
        row = "| %s | %s | %s | %s | %s | %s |" % (m["email"], m["name"], m["code"], ", ".join(m["roles"]), m["since"], m["updated"])
        if m["email"] in rows:
            lines[rows[m["email"]]] = row
        else:
            add.append(row)
    for i in drop:
        del lines[i]
    if add:
        table = [i for i, l in enumerate(lines) if l.strip().startswith("|")]
        if table:
            lines[table[-1] + 1:table[-1] + 1] = add
        else:
            while lines and not lines[-1].strip():
                lines.pop()
            lines += ["", TEAM_HEADER, TEAM_SEP] + add + [""]
    while lines and not lines[-1].strip():
        lines.pop()
    out_ = nl.join(lines) + nl
    # the copy holds what the rules need and no address: code, a mark of the person (who_of), moment, roles
    # after and before, left. So a TEAM.md that arrives before the logs says the same as the logs will: who
    # owns a code, who left, and when each role was given
    hist = []
    for ev in st["events"]:
        line = "<!-- nsteam:reg %s -->" % reg_line(dict(ev, email="")).replace(">", "\\u003e")
        if line not in hist:
            hist.append(line)
    return out_ + nl + TEAM_LOG_BEGIN + nl + nl.join(hist) + nl + TEAM_LOG_END + nl


def rewrite_team_md(proj: Path):
    """Bring TEAM.md in line with the register events. Under the TEAM.md lock of this machine everything is
    read again, the view is built and put in place. Returns (written, why it was not written or '').
    Nothing is written when membership cannot be confirmed (a log file or TEAM.md cannot be read, or TEAM.md
    is missing in a project that already has a team): a view built from half the record would drop people."""
    try:
        lock = lock_acquire(proj, "TEAM.md")
    except Fail as e:
        return False, str(e)
    try:
        _CACHE.pop((str(proj), "team"), None)
        st = team_state(proj)
        if st["problem"] and (not st["missing"] or st["unlisted"]):
            return False, st["problem"]
        if st["missing"]:
            if team_established(proj):
                return False, st["problem"]
            text, raw = render(template("TEAM.md"), {"PROJECT_NAME": project_config(proj).get("name") or proj.name}), b""
        else:
            raw = st["raw"]
            text = raw.decode("utf-8-sig")
        new = team_view_text(st, text)
        if new == text:
            return False, ""
        try:
            atomic_write(proj / "_claude" / "TEAM.md", new, keep_bom_of=raw)
        except OSError as e:
            return False, "เขียน _claude/TEAM.md ไม่สำเร็จ (%s)" % (e.strerror or type(e).__name__)
        _CACHE.pop((str(proj), "team"), None)
        return True, ""
    finally:
        lock_release(lock)


def used_codes(proj: Path, team) -> list:
    """Codes nobody else may register: those of the members, and every code that has register events (it
    stays bound to its first owner, also after that person left or changed code)."""
    codes = {m["code"].casefold(): m["code"] for m in team}
    st = team_state(proj)
    for ev in st["events"]:
        if ev["code"].casefold() in st["owner"]:
            codes.setdefault(ev["code"].casefold(), ev["code"])
    return [codes[k] for k in sorted(codes)]


def member_by_email(team, email):
    return next((m for m in team if m["email"] == email), None)


def member_by_code(team, code):
    c = nfc(code).casefold()
    return next((m for m in team if m["code"].casefold() == c), None)


def valid_code(code: str) -> str | None:
    """Return an error text, or None when the code is usable."""
    if not (1 <= len(code) <= 12):
        return "รหัสต้องยาว 1 ถึง 12 ตัวอักษร"
    if code.upper() in ROLES + (ALL,):
        return "รหัสห้ามซ้ำกับชื่อบทบาท (FC TC DEV PM ALL)"
    if "ถึง" in code:
        return "รหัสห้ามมีคำว่า ถึง"
    if not all(ch.isalnum() or unicodedata.category(ch) in ("Mn", "Mc") for ch in code):
        return "รหัสใช้ได้เฉพาะตัวอักษรและตัวเลข ไม่มีช่องว่างหรือเครื่องหมาย"
    bad = name_problem(code)
    if bad:
        return "รหัส %s ใช้ไม่ได้: %s" % (code, bad)
    return None


def require_member(args):
    proj = require_project(args)
    ident = get_identity(args.agent)
    if not ident:
        raise Fail("ระบุตัวผู้ใช้ไม่ได้ (ไม่พบบัญชี Claude Code หรือ Codex) "
                   "ให้ถามอีเมลจากผู้ใช้ แล้วตั้งค่า NSTEAM_EMAIL ก่อนรันอีกครั้ง")
    me = member_by_email(load_team(proj), ident["email"])
    if not me:
        raise Fail("ผู้ใช้ %s ยังไม่ได้ลงทะเบียนในโครงการนี้ ให้ทำ Onboarding แล้วรัน register ก่อน"
                   % mask_email(ident["email"]))
    return proj, me


def cmd_register(args) -> int:
    proj = require_project(args)
    ident = get_identity(args.agent)
    if not ident:
        raise Fail("ระบุตัวผู้ใช้ไม่ได้ ให้ถามอีเมลจากผู้ใช้ แล้วตั้งค่า NSTEAM_EMAIL ก่อนรันอีกครั้ง")
    code = roles = name = None
    if not args.leave:
        if not (args.name and args.code and args.roles):
            raise Fail("ต้องระบุ --name --code และ --roles")
        raw = nfc(args.code)
        bad = name_problem(raw) or ("ห้ามขึ้นต้นด้วยช่องว่าง" if raw != raw.lstrip() else None)
        if bad:         # the value as typed is judged: nothing is cut off first
            raise Fail("รหัส %s ใช้ไม่ได้: %s" % (raw, bad))
        code = raw
        err = valid_code(code)
        if err:
            raise Fail(err)
        roles = [r for r in re.split(r"[,\s/]+", args.roles.upper()) if r]
        bad = [r for r in roles if r not in ROLES]
        if bad or not roles:
            raise Fail("บทบาทต้องเป็น FC TC DEV PM คั่นด้วยจุลภาค (พบ: %s)" % (", ".join(bad) or "ว่าง"))
        roles = [r for r in ROLES if r in roles]
        name = re.sub(r"[|\r\n]", " ", args.name).strip()
        if not name:
            raise Fail("ต้องระบุชื่อที่ใช้แสดง (--name)")
    saved = "จึงยังไม่ได้ลงทะเบียน ไม่มีไฟล์ใดถูกแก้ ให้รัน register อีกครั้ง (การรันซ้ำจะบันทึกให้ครบ)"
    # one register at a time on this machine; across machines each person writes only a file of their own
    with local_lock(proj, "TEAM.md"):
        forget(proj)
        team = load_team(proj)
        mine = member_by_email(team, ident["email"])
        today = now().strftime("%Y-%m-%d")
        if args.leave:
            if not mine:
                raise Fail("ผู้ใช้ %s ไม่ได้อยู่ในทีมของโครงการนี้" % mask_email(ident["email"]))
            try:
                record_role_change(proj, mine["code"], [], mine["roles"], email=ident["email"], name=mine["name"],
                                   since=mine["since"] or today, left=True)
            except (Fail, OSError) as e:
                raise Fail("บันทึกการออกจากทีมใน _claude/team-log/ ไม่ได้ (%s) ไม่มีไฟล์ใดถูกแก้ ให้รัน register --leave อีกครั้ง" % e)
        else:
            other = member_by_code(team, code)
            if other and other["email"] != ident["email"]:
                raise Fail("รหัส %s มีผู้ใช้แล้ว (%s) ให้เลือกรหัสอื่น" % (code, other["name"]))
            bound = team_state(proj)["owner"].get(code.casefold())
            if bound and bound != who_of(ident["email"]):
                raise Fail("รหัส %s เคยลงทะเบียนโดยผู้ใช้อีกคนหนึ่ง รหัสบุคคลผูกกับผู้ที่ลงทะเบียนเป็นคนแรกตลอดไป แม้เจ้าของออกจากทีมแล้ว "
                           "เพื่อให้หลักฐานของงานเดิม (เช่น คำสั่ง Deploy ของ PM) ยังชี้ถึงคนเดิม ให้เลือกรหัสอื่น" % code)
            if not mine or not mine.get("logged") or mine["roles"] != roles or nfc(mine["code"]) != code or mine["name"] != name:
                # the register event IS the registration: when it cannot be written, nobody has been registered
                try:
                    record_role_change(proj, code, roles, mine["roles"] if mine else [], email=ident["email"], name=name,
                                       since=(mine["since"] if mine else "") or today)
                except (Fail, OSError) as e:
                    raise Fail("บันทึกการลงทะเบียนใน _claude/team-log/ ไม่ได้ (%s) %s" % (e, saved))
        forget(proj)
        written, why = rewrite_team_md(proj)
    if args.leave:
        out("ออกจากทีมแล้ว: %s (%s) | %s | ไฟล์ที่เคยเขียนไม่ถูกลบ" % (mine["name"], mine["code"], mask_email(ident["email"])))
    else:
        out("%s: %s (%s) | บทบาท: %s | %s" % (
            "ปรับข้อมูลแล้ว" if mine else "ลงทะเบียนแล้ว", name, code, ", ".join(roles),
            mask_email(ident["email"])))
    if why:
        out("คำเตือน: บันทึกการลงทะเบียนแล้ว (ใช้งานได้ทันที) แต่ยังไม่ได้ปรับไฟล์ _claude/TEAM.md เพราะ%s ไฟล์เดิมไม่ถูกแตะ "
            "ระบบจะปรับให้เองเมื่อรัน start หรือ register ครั้งถัดไป" % why)
    if not args.leave and mine and nfc(mine["code"]) != code:
        out("คำเตือน: เปลี่ยนรหัสจาก %s เป็น %s ไฟล์ Handoff เดิมยังใช้รหัสเก่า จะไม่ขึ้นใน Inbox ของรหัสใหม่ "
            "รายการติดตามงานที่เขียนด้วยรหัสเก่าก่อนเปลี่ยนยังถูกนับตามเดิม (รหัสเก่ายังผูกกับคุณ ผู้อื่นใช้ไม่ได้)"
            % (mine["code"], code))
    for w in team_state(proj)["warnings"]:
        out("คำเตือน: " + w)
    for w in conflict_copies(proj / "_claude"):
        out("คำเตือน: พบสำเนาที่ซิงก์ชนกัน: %s" % w)
    if not args.leave and mine and mine["roles"] != roles and not os.environ.get("NSTEAM_NOW"):
        # a role counts for what is written AFTER the moment it was given: let that moment pass
        time.sleep(1.05)
    return 0


def cmd_team(args) -> int:
    proj = require_project(args)
    team = load_team(proj)
    if not team:
        out("ยังไม่มีสมาชิกลงทะเบียน")
        return 0
    out("| รหัส | ชื่อ | บทบาท | อีเมล |", "|---|---|---|---|")
    for m in team:
        out("| %s | %s | %s | %s |" % (m["code"], m["name"], ", ".join(m["roles"]),
                                      m["email"] if args.full else mask_email(m["email"])))
    return 0


def cmd_whoami(args) -> int:
    ident = get_identity(args.agent)
    if not ident:
        out("STATE: NO_IDENTITY",
            "ไม่พบบัญชี Claude Code (~/.claude.json) หรือ Codex (~/.codex/auth.json)",
            "ให้ถามอีเมลจากผู้ใช้ แล้วตั้งค่าตัวแปร NSTEAM_EMAIL ก่อนรันอีกครั้ง")
        return 0
    out("อีเมล: %s" % (ident["email"] if args.full else mask_email(ident["email"])),
        "ชื่อในบัญชี: %s" % (ident["name"] or "-"), "ที่มา: %s" % ident["source"])
    proj = find_project(args.project)
    if proj:
        me = member_by_email(load_team(proj), ident["email"])
        out("โครงการ: %s | %s" % (proj.name, ("%s (%s) บทบาท %s" % (
            me["name"], me["code"], ", ".join(me["roles"]))) if me else "ยังไม่ได้ลงทะเบียน"))
    return 0


# ---------------------------------------------------------------- scan

SECRET_PATTERNS = [
    ("password", r"(?i)\b(pass(word|wd)?|pwd)\b\s*[=:]\s*\S+"),
    ("รหัสผ่าน", r"รหัสผ่าน\s*(คือ|[=:])\s*\S+"),
    ("token", r"(?i)\b((access|refresh|id|auth|api)[_-]?)?token\b\s*[=:]\s*\S{6,}"),
    ("secret", r"(?i)\b((client|consumer|token)[_-]?)?secret\b\s*[=:]\s*\S{4,}"),
    ("api key", r"(?i)\b(api|consumer|client)[_-]?key\b\s*[=:]\s*\S{6,}"),
    ("Bearer", r"(?i)\bBearer\s+[A-Za-z0-9._~+/=-]{12,}"),
    ("private key", r"BEGIN [A-Z ]*PRIVATE KEY"),
    ("JWT", r"\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\."),
    ("key literal", r"\b(sk-[A-Za-z0-9_-]{20,}|AKIA[0-9A-Z]{16}|ghp_[A-Za-z0-9]{30,})"),
]
WARN_PATTERNS = [
    ("จำนวนเงิน", r"(\d[\d,]*(\.\d+)?\s*(ล้าน|แสน|หมื่น|พัน)?\s*(บาท|THB\b|USD\b)|฿\s*\d)"),
    ("ราคาสัญญา", r"((ราคา|มูลค่า)\s*(สัญญา|โครงการ|ที่เสนอ)|(?i:contract\s+(price|value)))"),
    ("man-day", r"((?i:\bman[\s-]?days?\b)|แมนเดย์|\d+(\.\d+)?\s*(?i:md)\b)"),
    ("ไฟล์ .env", r"(?<![\w/])\.env\b"),
    ("เอ่ยถึง secret", r"(?i)\b(client|consumer|token)[_-]secret\b"),
]
SECRET_RX = [(n, re.compile(p)) for n, p in SECRET_PATTERNS]
WARN_RX = [(n, re.compile(p)) for n, p in WARN_PATTERNS]


def scan_text(text: str) -> list[dict]:
    """Return hits: dict(level 'SECRET'|'WARN', line, name, excerpt). Never echoes the match."""
    hits = []
    for no, line in enumerate(text.splitlines(), 1):
        done = False
        for name, rx in SECRET_RX:
            m = rx.search(line)
            if m:
                hits.append({"level": "SECRET", "line": no, "name": name,
                             "excerpt": (line[:m.start()] + "***")[-60:].strip()})
                done = True
                break
        if done:
            continue
        for name, rx in WARN_RX:
            m = rx.search(line)
            if m:
                hits.append({"level": "WARN", "line": no, "name": name,
                             "excerpt": line.strip()[:70]})
                break
    return hits


def print_hits(hits) -> None:
    for h in hits:
        tag = "ห้ามเขียน" if h["level"] == "SECRET" else "ควรตรวจ"
        out("  [%s] บรรทัด %d | %s | %s" % (tag, h["line"], h["name"], h["excerpt"]))


def cmd_scan(args) -> int:
    if args.text is not None:
        text = args.text
    elif args.file:
        p = Path(args.file).expanduser()
        if not p.exists():
            raise Fail("ไม่พบไฟล์ %s" % p)
        text = read_text(p)
    else:
        raise Fail("ระบุไฟล์ หรือใช้ --text \"ข้อความ\"")
    hits = scan_text(text)
    secrets = [h for h in hits if h["level"] == "SECRET"]
    if not hits:
        out("SCAN: สะอาด ไม่พบเนื้อหาต้องห้าม")
        return 0
    out("SCAN: พบ %d จุด (ห้ามเขียน %d | ควรตรวจ %d)" % (len(hits), len(secrets), len(hits) - len(secrets)))
    print_hits(hits)
    if secrets:
        out("บรรทัดที่ขึ้น ห้ามเขียน ต้องลบออกก่อนบันทึกลง _claude/ เว้นแต่ผู้ใช้ยืนยันเองว่าไม่ใช่ความลับ")
        return 2
    out("เรื่องเงิน ราคา และ Man-day ห้ามอยู่ใน _claude/ ยกเว้นเป็นข้อมูลทดสอบ ให้ถามผู้ใช้ถ้าไม่แน่ใจ")
    return 1


# ---------------------------------------------------------------- handoff model

def parse_handoff_name(name: str) -> dict | None:
    m = FN_RE.match(nfc(name))
    if not m:
        return None
    d, t, frm, to, work, topic = m.groups()
    try:
        ts = dt.datetime.strptime(d + t, "%Y%m%d%H%M")
    except ValueError:
        return None
    return {"name": nfc(name), "ts": ts, "from": frm, "to": to, "work": work, "topic": topic}


DEFAULT_TZ = "+07:00"


def parse_offset(v):
    """'+07:00', '-0530' or 'Z' as a time zone. None when it is anything else."""
    if not isinstance(v, str):
        return None
    v = v.strip()
    if v in ("Z", "z"):
        return dt.timezone.utc
    m = re.match(r"^([+-])(\d{2}):?(\d{2})$", v)
    if not m or int(m.group(2)) > 14 or int(m.group(3)) > 59:
        return None
    d = dt.timedelta(hours=int(m.group(2)), minutes=int(m.group(3)))
    return dt.timezone(-d if m.group(1) == "-" else d)


def project_tz_state(proj: Path):
    """(time zone of the project, why it is not certain or ''). The zone is "timezone" in _claude/nsteam.json,
    +07:00 when the file does not exist or does not set it. Handoff files written before 0.6.1 carry a time
    without a UTC offset; they are read as being in this zone. When nsteam.json is there but cannot be read, or
    its timezone is not a UTC offset, the zone is a guess: the default is used and the reason is returned, so
    that nothing is certified on the strength of a stamp without an offset."""
    p = proj / "_claude" / "nsteam.json"
    default = parse_offset(DEFAULT_TZ)
    if not os.path.lexists(str(p)):
        return default, ""
    try:
        cfg = json.loads(read_text(p))
    except (OSError, ValueError, UnicodeDecodeError) as e:
        return default, "อ่านเขตเวลาของโครงการจาก _claude/nsteam.json ไม่ได้ (%s)" % (getattr(e, "strerror", None) or type(e).__name__)
    if not isinstance(cfg, dict):
        return default, "อ่านเขตเวลาของโครงการจาก _claude/nsteam.json ไม่ได้ (รูปแบบไฟล์ไม่ถูกต้อง)"
    v = cfg.get("timezone", DEFAULT_TZ)
    tz = parse_offset(v)
    if tz is None:
        return default, "ค่า timezone ใน _claude/nsteam.json (%s) ไม่ใช่ UTC offset เช่น +07:00" % clean_line(str(v), 20)
    return tz, ""


def project_tz(proj: Path):
    return project_tz_state(proj)[0]


def in_range(t) -> bool:
    """Can this moment be turned into UTC and compared? A stamp such as year 1 at +14:00 cannot."""
    try:
        return 1900 <= t.astimezone(dt.timezone.utc).year <= 9000
    except (OverflowError, ValueError, OSError):
        return False


def parse_when(v: str | None):
    """Time written in a header line: 'YYYY-MM-DD HH:MM[:SS]', since 0.6.1 followed by a UTC offset such as
    ' +07:00'. Returns (the time as written, its offset as a time zone or None when the line has none);
    (None, None) when the text is not a time."""
    m = re.match(r"\s*(\d{4}-\d{2}-\d{2})[ T](\d{2}:\d{2}(?::\d{2})?)(?:\s+([+-]\d{2}:?\d{2})(?!\d)|\s*(Z)\b)?", v or "")
    if not m:
        return None, None
    off = None
    if m.group(3) or m.group(4):
        off = parse_offset(m.group(3) or m.group(4))
        if off is None:
            return None, None       # an offset that is no offset (+99:99): the stamp says nothing certain
    try:
        return dt.datetime.fromisoformat(m.group(1) + "T" + m.group(2)), off
    except ValueError:
        return None, None


def when(t: dt.datetime) -> str:
    return t.strftime("%Y-%m-%d %H:%M:%S")


def when_tz(t: dt.datetime) -> str:
    """The stamp written into handoff files: local time of the writer and its UTC offset, so that two members
    in different time zones can be put in the order things really happened."""
    z = t.strftime("%z")
    return when(t) + (" %s:%s" % (z[:3], z[3:5]) if z else "")


KIND_ORDER = {"FC-TC": 1, "TC-DEV": 2, "DEV-TC": 3, "DEV-FC": 4, "FC-DEV": 5, "FC-PM": 6, "PM-TC": 7, "GENERAL": 8,
              "REPLY": 9}


def event_key(h: dict):
    """Order of handoff files by what really happened, the same on every machine:
    1. the moment sent (date line of the file, to the second since 0.5.1 and with its UTC offset since 0.6.1; a
       line without an offset is read in the time zone of the project; the time in the file name only for old
       files that carry no time in the date line),
    2. within one second, the kind of event: gate handoffs in the order of the pipeline (FC-TC first, PM-TC
       last), then GENERAL, then REPLY, so that a reply never sorts before what it answers,
    3. a stable key: sender, receiver, work ID and topic without regard to case, then the exact file name."""
    return (h["sent_at"], KIND_ORDER.get(h.get("type"), 8), nfc(h["from"]).casefold(), nfc(h["to"]).casefold(),
            nfc(h["work"]).casefold(), nfc(h["topic"]).casefold(), h["name"])


def stamp_sent(text: str, ts: dt.datetime) -> str:
    """Put the moment of sending in the date line, with the UTC offset of the sender. A draft may wait for days
    before it is sent."""
    head, sep, rest = text.partition("\n## ")
    stamp_ = when_tz(ts) if ts.tzinfo is not None else when(ts)
    return DATE_LINE_RE.sub(lambda _: "- **วันที่:** " + stamp_, head, count=1) + sep + rest


def norm_status(v: str | None) -> str | None:
    if not v:
        return None
    v = nfc(v.strip())
    alias = {"ack": ST_ACK, "accept": ST_ACK, "accepted": ST_ACK, "done": ST_CLOSED,
             "close": ST_CLOSED, "closed": ST_CLOSED, "wait": ST_WAIT}
    if v.lower() in alias:
        return alias[v.lower()]
    for s in (ST_ACK, ST_WAIT, ST_CLOSED):
        if v.startswith(s):
            return s
    return None


def norm_type(v: str) -> str:
    t = re.sub(r"\s*(->|=>|>|ถึง|_|2(?=[A-Z])|\s)\s*", "-", v.strip().upper())
    t = re.sub(r"-+", "-", t)
    if t not in TYPES or t == "REPLY":
        raise Fail("ไม่รู้จักประเภท %s ใช้ได้: %s" % (v, ", ".join(k for k in TYPES if k != "REPLY")))
    return t


def parse_header(text: str) -> dict:
    h = {}
    for line in text.splitlines()[:40]:
        m = HDR_RE.match(line.strip())
        if m and m.group(1) not in h:
            h[m.group(1)] = m.group(2).strip()
    return h


def checklist_state(text: str):
    """Return (total, [labels of unticked items]) inside the checklist markers."""
    m = re.search(re.escape(CK_BEGIN) + r"(.*?)" + re.escape(CK_END), text, re.S)
    if not m:
        return 0, []
    total, missing = 0, []
    for line in m.group(1).splitlines():
        mm = re.match(r"\s*- \[( |x|X)\]\s*(.*)$", line)
        if not mm:
            continue
        total += 1
        if mm.group(1) == " ":
            lab = re.match(r"\*\*(.+?):?\*\*", mm.group(2))
            missing.append((lab.group(1) if lab else mm.group(2)).rstrip(":").strip()[:80])
    return total, missing


def refresh_missing(text: str) -> str:
    """Rewrite the auto section that lists unticked checklist items for the receiver."""
    if MS_BEGIN not in text or MS_END not in text:
        return text
    total, missing = checklist_state(text)
    nl = "\r\n" if "\r\n" in text else "\n"
    if total == 0:
        body = ["- ประเภทนี้ไม่มีเช็กลิสต์"]
    elif not missing:
        body = ["- ครบทุกข้อ (%d ข้อ)" % total]
    else:
        body = ["- ยังขาด %d จาก %d ข้อ ผู้รับเริ่มงานได้ถ้าเห็นว่าพอ หรือตอบกลับขอข้อมูลเพิ่ม" % (len(missing), total)]
        body += ["- ขาด: %s" % x for x in missing]
    block = MS_BEGIN + nl + nl.join(body) + nl + MS_END
    return re.sub(re.escape(MS_BEGIN) + r".*?" + re.escape(MS_END), lambda _: block, text, flags=re.S)


def load_handoffs(proj: Path):
    """Read every handoff file, once per command. Returns (list, [unparseable names])."""
    key = (str(proj), "handoffs")
    if key not in _CACHE:
        _CACHE[(str(proj), "handoffs-sig")] = dir_sig(handoff_dir(proj), ".md")
        _CACHE[key] = _read_handoffs(proj)
    return _CACHE[key]


def dir_sig(d: Path, suffix: str) -> dict:
    """{file name: (size, time changed)} from one listing. No file is opened."""
    sig = {}
    try:
        with os.scandir(d) as it:
            for e in it:
                if e.name.lower().endswith(suffix) and not e.name.startswith(".") and ".nsteam-tmp" not in e.name \
                        and e.is_file():
                    st = e.stat()
                    sig[nfc(e.name)] = (st.st_size, st.st_mtime_ns)
    except OSError:
        pass
    return sig


def handoff_problem(proj: Path) -> str:
    """Why the handoffs could not be confirmed: _claude/handoff/ is missing or cannot be listed. '' when the
    folder was listed. init creates the folder, so a project without it has lost it for the moment (moved by
    the sync client, not arrived yet)."""
    load_handoffs(proj)
    return _CACHE.get((str(proj), "handoffs-problem"), "")


def _read_handoffs(proj: Path):
    d = handoff_dir(proj)
    items, bad = [], []
    try:
        paths = sorted(d.iterdir(), key=lambda x: nfc(x.name))
        _CACHE[(str(proj), "handoffs-problem")] = ""
    except (FileNotFoundError, NotADirectoryError):
        _CACHE[(str(proj), "handoffs-problem")] = "ไม่พบโฟลเดอร์ _claude/handoff/ (อาจยังซิงก์มาไม่ถึง หรือถูกย้ายชั่วคราว)"
        return items, bad
    except OSError as e:
        _CACHE[(str(proj), "handoffs-problem")] = "อ่านรายชื่อไฟล์ใน _claude/handoff/ ไม่ได้ (%s)" % (e.strerror or type(e).__name__)
        return items, bad
    tz = project_tz(proj)
    utc = dt.timezone.utc
    for p in paths:
        if not p.is_file() or p.suffix.lower() != ".md" or p.name.startswith(("_", ".")):
            continue
        h = parse_handoff_name(p.name)
        if not h:
            bad.append(p.name)
            continue
        try:
            text = read_text(p)
        except (OSError, UnicodeDecodeError):
            bad.append(p.name)
            continue
        hdr = parse_header(text)
        h["path"] = p
        h["status"] = norm_status(hdr.get("สถานะ")) or ST_WAIT
        h["type"] = header_type(text)
        h["reply_to"] = nfc(hdr.get("ตอบไฟล์", "-").strip().strip("`").strip())
        h["ack"] = norm_status(hdr.get("ตอบว่า"))
        h["total"], h["missing"] = checklist_state(text)
        # sent = the time as the sender's clock showed it (what people read); sent_at = the same moment with its
        # UTC offset (what the order goes by). A line without an offset is taken to be in the project time zone.
        line = hdr.get("วันที่")
        wall, off = parse_when(line)
        # a date line that is there but is not a time (cut off, or with an offset that is none) is not known;
        # a line with a date only, or no line at all, is an old file: the time in the file name stands in
        stamp_bad = wall is None and bool((line or "").strip()) and not re.fullmatch(r"\d{4}-\d{2}-\d{2}", line.strip())
        if wall is None:
            wall, off = h["ts"], None
        h["sent"], h["sent_at"], h["sent_tz"] = wall, wall.replace(tzinfo=off or tz), off is not None
        if not in_range(h["sent_at"]):
            bad.append(p.name)      # a time that cannot be compared with any other: the file is not counted
            continue
        # only a close time that the file itself records counts; the time the file was last changed proves nothing
        cw, coff = parse_when(hdr.get("ปิดเมื่อ"))
        if cw is not None and not in_range(cw.replace(tzinfo=coff or tz)):
            cw = None
        h["closed_at"], h["closed_tz"] = cw, coff is not None
        h["closed_abs"] = cw.replace(tzinfo=coff or tz) if cw is not None else None
        # who closed it, as the close line says ("... โดย CODE"); '' in files closed before the line carried it
        m = re.search(r"โดย\s+(\S+)", nfc(hdr.get("ปิดเมื่อ") or ""))
        h["closer"] = m.group(1).strip("`*") if m else ""
        # a file whose type line is missing, cut off ("PM-") or unknown was not written by this tool or has not
        # arrived completely: what it is cannot be said, so it may be the latest round of its work ID
        kind = hdr.get("ประเภท")
        known = kind is not None and kind.split("|")[0].strip().upper().replace("->", "-") in TYPES
        h["partial"] = not known or stamp_bad
        items.append(h)
    by_name = {h["name"]: h for h in items}
    for h in items:
        h["replies"] = []
    for h in items:
        tgt = by_name.get(h["reply_to"])
        if tgt is not None and tgt is not h:
            tgt["replies"].append(h)
    for h in items:
        h["replies"].sort(key=event_key)
        to_all = h["to"].upper() == ALL
        # A handoff to ALL is information for everyone: a reply acknowledges, it does not claim.
        acks = [] if to_all else [r for r in h["replies"] if r["ack"] in (ST_ACK, ST_CLOSED)]
        h["claimer"] = acks[0]["from"] if acks else None
        h["accepted_at"] = acks[0]["sent"] if acks else None
        if h["status"] != ST_CLOSED:
            h["closed_at"] = h["closed_abs"] = None
            h["closer"] = ""
        h["claims"] = sorted({r["from"] for r in acks})
        done = any(r["ack"] == ST_CLOSED for r in acks)
        if h["status"] == ST_CLOSED:
            h["eff"] = ST_CLOSED
        elif done:
            h["eff"] = EFF_DONE
        elif h["status"] == ST_ACK or h["claimer"]:
            h["eff"] = ST_ACK
        else:
            h["eff"] = ST_WAIT
        to_is_role = h["to"].upper() in ROLES + (ALL,)
        h["to_role"] = h["to"].upper() if to_is_role else None
        if h["eff"] == ST_CLOSED:
            h["holder"] = None
        elif h["eff"] == EFF_DONE:
            h["holder"] = h["from"]
        elif h["eff"] == ST_ACK:
            h["holder"] = h["claimer"] or h["to"]
        else:
            h["holder"] = h["to_role"] or h["to"]
    return items, bad


def age_days(h) -> int:
    """Whole days (24 hours) since the handoff was sent, counted between the two moments themselves: the
    stamp with its UTC offset against the clock of this machine with its own. Ten seconds are 0 days, whatever
    the calendars of the sender and the reader say. The time in the file name is when the draft was made, which
    may be days earlier: it is used only for old files without a time in the date line."""
    try:
        return max(0, (now_aware() - h["sent_at"]).days)
    except (OverflowError, ValueError, OSError, KeyError):
        return 0


def same(a: str, b: str) -> bool:
    return nfc(a).casefold() == nfc(b).casefold()


def inbox_for(items, me):
    """(handoffs waiting for me or held by me, my own files that got an answer)."""
    mine, answered = [], []
    for h in items:
        if h["eff"] == ST_CLOSED:
            continue
        own = same(h["from"], me["code"])
        if own:
            if h["replies"]:
                answered.append(h)
            continue
        if h["eff"] == ST_WAIT:
            if h["to_role"] == ALL:
                if not any(same(r["from"], me["code"]) for r in h["replies"]):
                    mine.append(h)
            elif h["to_role"]:
                if h["to_role"] in me["roles"]:
                    mine.append(h)
            elif same(h["to"], me["code"]):
                mine.append(h)
        elif h["eff"] == ST_ACK and h["holder"] and same(h["holder"], me["code"]):
            mine.append(h)
    return mine, answered


def fmt_line(h) -> str:
    miss = " | ขาด %d/%d" % (len(h["missing"]), h["total"]) if h["missing"] else ""
    return "[%s | %d วัน] %s | %s%s" % (h["eff"], age_days(h), h["name"], h["type"], miss)


def resolve_handoff(proj: Path, ref: str) -> Path:
    name = nfc(Path(ref).name)
    for p in handoff_dir(proj).iterdir() if handoff_dir(proj).is_dir() else []:
        if nfc(p.name) == name:
            return p
    raise Fail("ไม่พบไฟล์ %s ใน _claude/handoff/" % name)


def clean_topic(topic: str) -> str:
    t = nfc(topic)
    t = re.sub(r'[\\/:*?"<>|#%\r\n\t]', " ", t)
    t = re.sub(r"\s+", " ", t).strip(" .")
    return t[:60].rstrip(" .") or "ไม่ระบุเรื่อง"


def check_raw_id(v: str | None, label: str = "รหัสงาน") -> None:
    """Refuse a work ID or issue ID as it was typed, before anything is cut out of it. "REQ?-ALIAS" is not
    another spelling of REQ-ALIAS: it is a mistake, and a name Windows cannot store."""
    if v is None or v == "-":
        return
    raw = nfc(v)
    bad = name_problem(raw)
    if not bad and raw != raw.lstrip():
        bad = "ห้ามขึ้นต้นด้วยช่องว่าง"
    if not bad and any(ch in "#%" for ch in raw):
        bad = "ห้ามมีอักขระ # หรือ %"
    if bad:
        raise Fail("%s %s ใช้ไม่ได้: %s ให้ใช้รหัสตาม Requirement Log เช่น REQ-012" % (label, raw, bad))


def clean_work(work: str | None) -> str:
    w = re.sub(r"[\s_]+", "-", nfc(work or "-").strip())
    w = re.sub(r'[\\/:*?"<>|#%]', "", w)
    return w or "-"


def unique_name(proj: Path, ts: dt.datetime, frm: str, to: str, work: str, topic: str):
    for _ in range(600):
        name = "%s_%sถึง%s_%s_%s.md" % (ts.strftime("%Y%m%d-%H%M"), frm, to, work, topic)
        if not (handoff_dir(proj) / name).exists() and not (draft_dir(proj) / name).exists():
            return name
        ts += dt.timedelta(minutes=1)
    raise Fail("ตั้งชื่อไฟล์ไม่ซ้ำไม่ได้")


def resolve_to(team, to: str) -> str:
    if to.upper() in ROLES + (ALL,):
        return to.upper()
    m = member_by_code(team, to)
    if not m:
        raise Fail("ไม่พบผู้รับ %s ใน TEAM.md ใช้รหัสบุคคล (%s) หรือบทบาท FC TC DEV PM ALL"
                   % (to, ", ".join(x["code"] for x in team) or "ยังไม่มี"))
    return m["code"]


# ---------------------------------------------------------------- handoff commands

PM_ONLY = ("Handoff ประเภท PM-TC (คำสั่ง Deploy) %sได้เฉพาะผู้ที่มีบทบาท PM ใน TEAM.md บทบาทของคุณคือ %s "
           "ถ้าต้องการขอ Deploy ให้ส่ง FC-PM (ขอ Release) หรือ GENERAL ถึง PM")


def header_type(text: str) -> str:
    return parse_header(text).get("ประเภท", "GENERAL").split("|")[0].strip().upper().replace("->", "-") or "GENERAL"

def cmd_handoff_new(args) -> int:
    proj, me = require_member(args)
    t = norm_type(args.type)
    frm_role, to_role, title, gate = TYPES[t]
    to = args.to or to_role
    if not to:
        raise Fail("ประเภท GENERAL ต้องระบุ --to (รหัสบุคคล หรือบทบาท FC TC DEV PM ALL)")
    if t == "PM-TC" and "PM" not in me["roles"]:
        raise Fail(PM_ONLY % ("สร้าง", ", ".join(me["roles"]) or "-"))
    to = resolve_to(load_team(proj), to)
    check_raw_id(args.work)
    topic, work = clean_topic(args.topic), clean_work(args.work)
    if any(h["level"] == "SECRET" for h in scan_text(args.topic)):
        raise Fail("ชื่อเรื่องมีข้อความคล้ายความลับ ให้เปลี่ยนชื่อเรื่อง")
    ts = now()
    name = unique_name(proj, ts, me["code"], to, work, topic)
    text = render(template("handoff/%s.md" % t), {
        "TOPIC": topic, "STATUS": ST_WAIT, "TYPE": t.replace("-", "->") if t != "GENERAL" else t,
        "TYPE_TITLE": title, "GATE": gate, "DATE": ts.strftime("%Y-%m-%d %H:%M"),
        "FROM_NAME": me["name"], "FROM_CODE": me["code"], "TO": to, "WORK": work,
        "REPLY_TO": "-", "ACK": "-", "NOTE": "<ระบุ>"})
    draft = draft_dir(proj) / name
    atomic_write(draft, refresh_missing(text))
    out("DRAFT: %s" % draft,
        "ร่างอยู่นอกโฟลเดอร์ที่ซิงก์ ให้กรอกเนื้อหาในไฟล์ร่างนี้ ติ๊ก [x] ข้อที่มีข้อมูลแล้ว",
        "จากนั้นส่งด้วย: handoff send \"%s\"" % name)
    if frm_role and frm_role not in me["roles"]:
        out("คำเตือน: ประเภท %s ปกติส่งโดย %s แต่บทบาทของคุณคือ %s" % (t, frm_role, ", ".join(me["roles"])))
    if work == "-" and t != "GENERAL":
        out("คำเตือน: ไม่ได้ระบุรหัสงาน (--work เช่น REQ-012) BOARD จะผูกงานนี้กับรายการใน Requirement Log ไม่ได้")
    return 0


def _resolve_draft(proj: Path, ref: str) -> Path:
    p = Path(ref).expanduser()
    if p.is_file():
        return p
    d = draft_dir(proj)
    if d.is_dir():
        for q in d.iterdir():
            if nfc(q.name) == nfc(Path(ref).name):
                return q
    raise Fail("ไม่พบไฟล์ร่าง %s (ร่างอยู่ที่ %s)" % (ref, d))


def _report_content(text: str, hits) -> None:
    total, missing = checklist_state(text)
    if total:
        out("เช็กลิสต์: มี %d จาก %d ข้อ%s" % (total - len(missing), total,
            "" if not missing else " | ขาด: " + "; ".join(missing)))
    blanks = len(re.findall(r"<ระบุ", text))
    if blanks:
        out("คำเตือน: ยังมีช่อง <ระบุ ...> ที่ไม่ได้กรอก %d จุด" % blanks)
    if hits:
        out("ผลตรวจเนื้อหาต้องห้าม:")
        print_hits(hits)


def cmd_handoff_send(args) -> int:
    proj, me = require_member(args)
    draft = _resolve_draft(proj, args.draft)
    info = parse_handoff_name(draft.name)
    if not info:
        raise Fail("ชื่อไฟล์ร่างไม่ตรงรูปแบบ YYYYMMDD-HHMM_<จาก>ถึง<ถึง>_<รหัสงาน>_<เรื่อง>.md")
    if not same(info["from"], me["code"]):
        raise Fail("ไฟล์ร่างนี้เป็นของ %s ส่งได้เฉพาะเจ้าของ" % info["from"])
    text = refresh_missing(read_text(draft))
    if header_type(text) == "PM-TC" and "PM" not in me["roles"]:
        raise Fail(PM_ONLY % ("ส่ง", ", ".join(me["roles"]) or "-"))
    hits = scan_text(text)
    secrets = [h for h in hits if h["level"] == "SECRET"]
    if secrets and not args.confirm_sensitive:
        atomic_write(draft, text)
        out("ยังไม่ส่ง: พบข้อความคล้ายความลับ %d จุด" % len(secrets))
        print_hits(secrets)
        out("ให้ลบบรรทัดเหล่านี้ออกจากไฟล์ร่าง แล้วส่งใหม่",
            "ถ้าผู้ใช้ตรวจแล้วยืนยันว่าไม่ใช่ความลับ ให้ส่งด้วย --confirm-sensitive (ต้องถามผู้ใช้ก่อนทุกครั้ง)")
        return 2
    dest = handoff_dir(proj) / info["name"]
    if dest.exists():
        raise Fail("มีไฟล์ชื่อนี้ใน _claude/handoff/ แล้ว ไม่เขียนทับ ให้สร้าง Handoff ใหม่")
    text = stamp_sent(text, now_aware())
    atomic_write(dest, text)
    try:
        draft.unlink()
    except OSError:
        pass
    out("SENT: %s" % dest)
    _report_content(text, hits)
    if secrets:
        out("คำเตือน: ส่งทั้งที่มีข้อความคล้ายความลับ ตามที่ผู้ใช้ยืนยัน")
    out("รายการที่ขาดถูกบันทึกไว้ในไฟล์ให้ผู้รับเห็นแล้ว (เตือนเท่านั้น ไม่กันการส่ง)")
    after_handoff_change(proj, me, info["work"])
    return 0


def cmd_handoff_check(args) -> int:
    proj, me = require_member(args)
    try:
        p = _resolve_draft(proj, args.file)
    except Fail:
        p = resolve_handoff(proj, args.file)
    info = parse_handoff_name(p.name)
    text = read_text(p)
    new = refresh_missing(text)
    if new != text and info and same(info["from"], me["code"]):
        atomic_write(p, new)
        out("ปรับหัวข้อรายการที่ยังขาดแล้ว: %s" % p.name)
    elif new != text:
        out("ไฟล์นี้ไม่ใช่ของคุณ จึงรายงานอย่างเดียว ไม่แก้ไฟล์")
    hits = scan_text(new)
    _report_content(new, hits)
    if not hits:
        out("ผลตรวจเนื้อหาต้องห้าม: สะอาด")
    return 2 if any(h["level"] == "SECRET" for h in hits) else 0


def cmd_handoff_reply(args) -> int:
    proj, me = require_member(args)
    items, _ = load_handoffs(proj)
    tpath = resolve_handoff(proj, args.to_file)
    target = next((h for h in items if h["name"] == nfc(tpath.name)), None)
    if not target:
        raise Fail("ไฟล์ %s ชื่อไม่ตรงรูปแบบ Handoff จึงตอบผ่านคำสั่งนี้ไม่ได้" % tpath.name)
    ack = norm_status(args.status)
    if args.status and ack not in (ST_ACK, ST_CLOSED):
        raise Fail("--status ใช้ได้เฉพาะ รับแล้ว หรือ ปิด")
    if args.send and not (ack or args.note):
        raise Fail("--send ต้องมี --status หรือ --note")
    note = (args.note or "").strip()
    note_hits = scan_text(note)
    if any(h["level"] == "SECRET" for h in note_hits) and not args.confirm_sensitive:
        out("ยังไม่เขียน: ข้อความตอบมีข้อความคล้ายความลับ")
        print_hits(note_hits)
        return 2
    own_status = ST_CLOSED if (ack and not args.needs_answer) else ST_WAIT
    ts = now()
    topic = clean_topic(args.topic or ("ตอบ " + target["topic"]))
    name = unique_name(proj, ts, me["code"], target["from"], target["work"], topic)
    text = render(template("handoff/REPLY.md"), {
        "TOPIC": topic, "STATUS": own_status, "TYPE": "REPLY", "TYPE_TITLE": TYPES["REPLY"][2],
        "GATE": "-", "DATE": when_tz(now_aware()) if args.send else ts.strftime("%Y-%m-%d %H:%M"), "FROM_NAME": me["name"],
        "FROM_CODE": me["code"], "TO": target["from"], "WORK": target["work"],
        "REPLY_TO": "`%s`" % target["name"], "ACK": ack or "-", "NOTE": note or "<ระบุ>"})
    warns = []
    if ack and same(target["from"], me["code"]):
        warns.append("คุณกำลังตอบรับไฟล์ของตัวเอง ตามหลักแยกหน้าที่ ผู้รับหรือผู้ตรวจต้องไม่ใช่ผู้ส่ง")
    claimed_by_other = bool(target["claimer"]) and not same(target["claimer"], me["code"])
    if ack == ST_ACK and claimed_by_other:
        warns.append("งานนี้ %s ตอบรับไปก่อนแล้ว ผู้รับคนแรกเป็นเจ้าของงาน ให้คุยกันก่อนทำซ้ำ" % target["claimer"])
    if ack == ST_ACK and target["to_role"] and target["to_role"] != "ALL" and target["to_role"] not in me["roles"]:
        warns.append("งานนี้ส่งถึงบทบาท %s แต่บทบาทของคุณคือ %s" % (target["to_role"], ", ".join(me["roles"])))
    if target["eff"] == ST_CLOSED:
        warns.append("ไฟล์ต้นทางปิดแล้ว")
    if args.send:
        dest = handoff_dir(proj) / name
        atomic_write(dest, text)
        out("SENT: %s" % dest)
        if ack == ST_ACK and target["to_role"] and target["to_role"] != "ALL" and not claimed_by_other:
            out("คุณเป็นผู้ถืองานนี้แล้ว (ส่งถึงบทบาท %s ผู้ตอบรับคนแรกเป็นเจ้าของ)" % target["to_role"])
    else:
        draft = draft_dir(proj) / name
        atomic_write(draft, text)
        out("DRAFT: %s" % draft, "กรอกคำตอบในไฟล์ร่าง แล้วส่งด้วย: handoff send \"%s\"" % name)
    out("ไม่แก้ไฟล์ต้นทาง ผู้เขียนไฟล์ต้นทาง (%s) จะปรับสถานะเอง" % target["from"])
    for w in warns:
        out("คำเตือน: " + w)
    if args.send:
        after_handoff_change(proj, me, target["work"])
    return 0


def _set_status(p: Path, status: str, by: str = "") -> bool:
    """Set the status line. Closing also records when and by whom, in a line of its own: that line is the
    close event the tracker dates DONE from. Leaving the closed state removes it."""
    raw = p.read_bytes()  # re-read immediately before writing
    text = raw.decode("utf-8-sig")
    nl = "\r\n" if "\r\n" in text else "\n"
    line = "- **สถานะ:** %s" % status
    if STATUS_LINE_RE.search(text):
        new = re.sub(r"^- \*\*สถานะ:\*\*[^\r\n]*", lambda _: line, text, count=1, flags=re.M)
    else:
        parts = text.split(nl, 1)
        new = parts[0] + nl + nl + line + nl + (parts[1] if len(parts) > 1 else "")
    if new != text:
        new = CLOSED_LINE_RE.sub("", new, count=1)
        if status == ST_CLOSED:
            new = new.replace(line, line + nl + "- **ปิดเมื่อ:** %s%s" % (when_tz(now_aware()), " โดย " + by if by else ""), 1)
    if new == text:
        return False
    atomic_write(p, new, keep_bom_of=raw)
    return True


def cmd_handoff_close(args) -> int:
    proj, me = require_member(args)
    p = resolve_handoff(proj, args.file)
    info = parse_handoff_name(p.name)
    if not info or not same(info["from"], me["code"]):
        raise Fail("แก้สถานะได้เฉพาะไฟล์ที่ตัวเองเขียน ไฟล์นี้เป็นของ %s ถ้าต้องการแจ้งผล ให้ใช้ handoff reply"
                   % (info["from"] if info else "ผู้อื่น"))
    status = norm_status(args.status) or ST_CLOSED
    try:
        kind = header_type(read_text(p))
    except (OSError, UnicodeDecodeError) as e:
        raise Fail("อ่านไฟล์ %s ไม่ได้ (%s) จึงยังไม่แก้สถานะ" % (p.name, e))
    if kind == "PM-TC" and "PM" not in me["roles"]:
        # closing a PM-TC is what makes the work DONE: it takes the PM role, also for the author of the file
        raise Fail(PM_ONLY % ("ปิดหรือแก้สถานะ", ", ".join(me["roles"]) or "-"))
    changed = _set_status(p, status, me["code"])
    out("%s: %s -> %s" % ("ปรับสถานะแล้ว" if changed else "สถานะเดิมอยู่แล้ว", p.name, status))
    after_handoff_change(proj, me, info["work"])
    return 0


def cmd_handoff_sync(args) -> int:
    proj, me = require_member(args)
    items, _ = load_handoffs(proj)
    n = 0
    for h in items:
        if not same(h["from"], me["code"]) or h["status"] == ST_CLOSED:
            continue
        if h["eff"] == ST_ACK and h["status"] != ST_ACK:
            _set_status(h["path"], ST_ACK)
            out("ปรับเป็น รับแล้ว: %s (ผู้รับ: %s)" % (h["name"], h["claimer"] or h["to"]))
            n += 1
        elif h["eff"] == EFF_DONE:
            out("อีกฝ่ายแจ้งว่าเสร็จ: %s | ตรวจผลแล้วปิดด้วย handoff close \"%s\"" % (h["name"], h["name"]))
            n += 1
    if not n:
        out("ไม่มีไฟล์ของคุณที่ต้องปรับสถานะ")
    after_handoff_change(proj, me)
    return 0


def cmd_inbox(args) -> int:
    proj, me = require_member(args)
    items, _ = load_handoffs(proj)
    mine, answered = inbox_for(items, me)
    out("Inbox ของ %s (%s) บทบาท %s" % (me["name"], me["code"], ", ".join(me["roles"])))
    out("ถึงคุณหรือบทบาทของคุณ (%d):" % len(mine))
    for h in mine:
        out(" - " + fmt_line(h) + " | จาก %s ถึง %s" % (h["from"], h["to"]))
    out("ไฟล์ของคุณที่มีคำตอบ (%d):" % len(answered))
    for h in answered:
        out(" - " + fmt_line(h))
        for r in h["replies"]:
            out("     ตอบโดย %s: %s | %s" % (r["from"], r["ack"] or "ข้อความ", r["name"]))
    return 0


# ---------------------------------------------------------------- board

def write_generated(p: Path, text: str) -> bool:
    """Write a generated file only when its content (ignoring the date line) changed."""
    def strip(t):
        return re.sub(r"^> สร้างเมื่อ.*$", "", t, flags=re.M)
    if p.exists():
        try:
            if strip(read_text(p)) == strip(text):
                return False
        except (OSError, UnicodeDecodeError):
            pass
    atomic_write(p, text)
    return True


def build_board(proj: Path):
    items, bad = load_handoffs(proj)
    team = load_team(proj)
    names = {m["code"].casefold(): m for m in team}
    open_items = [h for h in items if h["eff"] != ST_CLOSED]
    stale = [h for h in open_items if h["eff"] == ST_WAIT and age_days(h) > STALE_DAYS]
    L = ["# BOARD สถานะงานของทีม",
         "",
         "> สร้างอัตโนมัติจากไฟล์ใน `_claude/handoff/` ห้ามแก้ไฟล์นี้ด้วยมือ สร้างใหม่ด้วยคำสั่ง `board`",
         "> สร้างเมื่อ %s" % now().strftime("%Y-%m-%d"),
         "",
         "สรุป: เปิดอยู่ %d | รอรับ %d | รับแล้ว %d | เสร็จรอปิด %d | รอรับเกิน %d วัน %d | ปิดแล้ว %d" % (
             len(open_items), sum(h["eff"] == ST_WAIT for h in open_items),
             sum(h["eff"] == ST_ACK for h in open_items), sum(h["eff"] == EFF_DONE for h in open_items),
             STALE_DAYS, len(stale), len(items) - len(open_items)),
         "", "## 1. งานที่เปิดอยู่ แยกตามผู้ถือ", ""]
    holders = {}
    for h in open_items:
        holders.setdefault(h["holder"], []).append(h)

    def hkey(k):
        return (0 if k.upper() in ROLES + (ALL,) else 1, k.casefold())
    for k in sorted(holders, key=hkey):
        if k.upper() in ROLES + (ALL,):
            L.append("### บทบาท %s (ยังไม่มีผู้รับ)" % k)
        else:
            m = names.get(k.casefold())
            L.append("### %s%s" % (k, " (%s | %s)" % (m["name"], ", ".join(m["roles"])) if m else " (ไม่อยู่ใน TEAM.md)"))
        L += ["", "| ไฟล์ | ประเภท | จาก | ถึง | รหัสงาน | สถานะ | อายุ (วัน) | เช็กลิสต์ขาด |", "|---|---|---|---|---|---|---|---|"]
        for h in sorted(holders[k], key=event_key):
            L.append("| %s | %s | %s | %s | %s | %s | %d | %s |" % (
                h["name"], h["type"], h["from"], h["to"], h["work"], h["eff"], age_days(h),
                "%d/%d" % (len(h["missing"]), h["total"]) if h["total"] else "-"))
        L.append("")
    if not open_items:
        L += ["ไม่มีงานเปิดอยู่", ""]
    L += ["## 2. สถานะล่าสุดต่อรหัสงาน", ""]
    works = {}
    for h in items:
        if h["work"] != "-":
            works.setdefault(h["work"], []).append(h)
    if works:
        L += ["| รหัสงาน | ขั้นล่าสุด | จาก -> ถึง | ผู้ถือ | สถานะ | วันที่ | จำนวนไฟล์ | ไฟล์ล่าสุด |", "|---|---|---|---|---|---|---|---|"]
        for w in sorted(works):
            hs = sorted(works[w], key=event_key)
            main = [h for h in hs if h["type"] != "REPLY"] or hs
            h = main[-1]
            L.append("| %s | %s | %s -> %s | %s | %s | %s | %d | %s |" % (
                w, "%s %s" % (h["type"], TYPES.get(h["type"], ("", "", "", ""))[2]), h["from"], h["to"],
                h["holder"] or "-", h["eff"], h["sent"].strftime("%Y-%m-%d"), len(hs), h["name"]))
    else:
        L.append("ยังไม่มี Handoff ที่ระบุรหัสงาน")
    L += ["", "## 3. คำเตือน", ""]
    warns = []
    for h in stale:
        warns.append("รอรับเกิน %d วัน: %s (ถึง %s | %d วัน)" % (STALE_DAYS, h["name"], h["to"], age_days(h)))
    for h in open_items:
        if len(h["claims"]) > 1:
            warns.append("มีผู้ตอบรับมากกว่า 1 คน: %s (%s) ผู้ตอบรับคนแรกเป็นเจ้าของ" % (h["name"], ", ".join(h["claims"])))
    for b in bad:
        warns.append("ชื่อไฟล์ไม่ตรงรูปแบบ จึงไม่ถูกนับ: %s" % b)
    for c in conflict_copies(proj / "_claude"):
        warns.append("สำเนาที่ซิงก์ชนกัน: %s" % c)
    L += ["- " + w for w in warns] or ["ไม่มี"]
    L.append("")
    summary = {"open": len(open_items), "wait": sum(h["eff"] == ST_WAIT for h in open_items),
               "ack": sum(h["eff"] == ST_ACK for h in open_items),
               "done": sum(h["eff"] == EFF_DONE for h in open_items), "stale": len(stale),
               "bad": len(bad)}
    return "\n".join(L), summary, items


def cmd_board(args) -> int:
    proj = require_project(args)
    text, s, _ = build_board(proj)
    p = proj / "_claude" / "BOARD.md"
    changed = write_generated(p, text)
    out("BOARD: %s (%s)" % (p, "เขียนใหม่" if changed else "ไม่เปลี่ยน"),
        "เปิดอยู่ %d | รอรับ %d | รับแล้ว %d | เสร็จรอปิด %d | รอรับเกิน %d วัน %d" % (
            s["open"], s["wait"], s["ack"], s["done"], STALE_DAYS, s["stale"]))
    return 0


# ---------------------------------------------------------------- warnings and docs

def conflict_copies(root: Path, limit: int = 20) -> list[str]:
    """Sync-conflict copies that somebody has to look at. Copies inside _claude/tracker/ and _claude/team-log/
    are not among them: they are folded in by themselves (see load_tracker and load_role_log)."""
    found = []
    if not root.is_dir():
        return found
    for dp, dns, fns in os.walk(root):
        dns[:] = [d for d in dns if d not in (".git", "node_modules", "_backup")
                  and not (d in ("tracker", "team-log") and Path(dp) == root)]
        for fn in fns:
            if ".nsteam-tmp" in fn:
                continue
            if CONFLICT_RE.search(nfc(fn)):
                found.append(str((Path(dp) / fn).relative_to(root.parent)))
                if len(found) >= limit:
                    return found
    return sorted(found)


def find_git(proj: Path, depth: int = 3, cap: int = 20000) -> list[str]:
    found, seen = [], 0
    stack = [(proj, 0)]
    while stack:
        d, lvl = stack.pop()
        try:
            entries = list(os.scandir(d))
        except OSError:
            continue
        for e in entries:
            seen += 1
            if seen > cap:
                return found
            if e.name == ".git":
                found.append(str(Path(e.path).relative_to(proj)))
            elif lvl < depth and e.is_dir(follow_symlinks=False) and not e.name.startswith(".") \
                    and e.name != "node_modules":
                stack.append((Path(e.path), lvl + 1))
    return sorted(found)


def family_key(rel: Path):
    stem = VER_RE.sub("V__R__", rel.stem)
    stem = re.sub(r"[_ -]?20\d{6}", "", stem)
    return (str(rel.parent), stem, rel.suffix.lower())


def build_docs(proj: Path, max_rows: int = 1500):
    mode = project_config(proj).get("mode", "adopt")
    groups, conflicts, outside = {}, [], []
    for e in sorted(os.scandir(proj), key=lambda x: nfc(x.name)):
        if e.name.startswith(".") or e.name in SKIP_FILES:
            continue
        if e.is_file():
            if e.name not in ROOT_FILES_OK:
                outside.append(e.name)
            continue
        if e.name in SKIP_DIRS:
            continue
        if mode == "new" and e.name not in LAYOUT:
            outside.append(e.name + "/")
        files, images = [], {}
        if e.name == "99-Tools":
            n = sum(len(f) for _, _, f in os.walk(e.path))
            groups[e.name] = {"files": [], "images": {}, "note": "เครื่องมือและสคริปต์ %d ไฟล์ (ไม่ลงทะเบียนรายไฟล์)" % n}
            continue
        for dp, dns, fns in os.walk(e.path):
            dns[:] = sorted(d for d in dns if d not in SKIP_DIRS and not d.startswith("."))
            for fn in sorted(fns):
                if fn in SKIP_FILES or fn.startswith((".", "~$")):
                    continue
                full = Path(dp) / fn
                rel = full.relative_to(proj)
                if CONFLICT_RE.search(nfc(fn)):
                    conflicts.append(str(rel))
                if full.suffix.lower() in IMG_EXT:
                    images[str(rel.parent)] = images.get(str(rel.parent), 0) + 1
                    continue
                try:
                    mt = dt.date.fromtimestamp(full.stat().st_mtime).isoformat()
                except OSError:
                    mt = "-"
                files.append((rel, mt))
        groups[e.name] = {"files": files, "images": images, "note": ""}

    L = ["# DOCS ทะเบียนเอกสารของโครงการ", "",
         "> สร้างอัตโนมัติจากไฟล์จริงในโฟลเดอร์ ห้ามแก้ไฟล์นี้ด้วยมือ สร้างใหม่ด้วยคำสั่ง `docs`",
         "> สร้างเมื่อ %s" % now().strftime("%Y-%m-%d"), "",
         "ไฟล์งานจริง (Word, Excel, PDF, PPT, ภาพ) คือฐานข้อมูลร่วมของทีม ทะเบียนนี้ช่วยให้ AI หาไฟล์รุ่นล่าสุดได้เร็ว",
         "เมื่อทะเบียนนี้ขัดกับไฟล์จริง ให้เชื่อไฟล์จริง", ""]
    rows = 0
    truncated = False
    for g in sorted(groups):
        info = groups[g]
        L += ["## %s" % g, ""]
        if info["note"]:
            L += [info["note"], ""]
            continue
        fams = {}
        for rel, mt in info["files"]:
            fams.setdefault(family_key(rel), []).append((rel, mt))
        if not fams and not info["images"]:
            L += ["ยังไม่มีไฟล์", ""]
            continue
        if fams:
            L += ["| ไฟล์ | รุ่น | แก้ล่าสุด | หมายเหตุ |", "|---|---|---|---|"]
        for key in sorted(fams):
            members = fams[key]

            def vkey(x):
                m = VER_RE.search(x[0].name)
                return ((int(m.group(1)), int(m.group(2))) if m else (-1, -1), x[0].name)
            members.sort(key=vkey)
            versioned = VER_RE.search(members[-1][0].name)
            show = [members[-1]] if versioned else members
            for rel, mt in show:
                if rows >= max_rows:
                    truncated = True
                    break
                notes = []
                if versioned:
                    notes.append("ล่าสุด" + (" (มีรุ่นก่อนหน้า %d ไฟล์)" % (len(members) - 1) if len(members) > 1 else ""))
                if "_working" in rel.parts:
                    notes.append("ภายใน")
                if CONFLICT_RE.search(nfc(rel.name)):
                    notes.append("สำเนาชนกัน")
                L.append("| %s | %s | %s | %s |" % (
                    rel.as_posix(), versioned.group(0) if versioned else "-", mt, " ; ".join(notes) or "-"))
                rows += 1
        for d in sorted(info["images"]):
            L.append("")
            L.append("- ภาพใน `%s`: %d ไฟล์" % (Path(d).as_posix(), info["images"][d]))
        L.append("")
    if truncated:
        L += ["หมายเหตุ: ทะเบียนถูกตัดที่ %d แถว ไฟล์ที่เหลือไม่แสดง" % max_rows, ""]
    L += ["## สำเนาที่ซิงก์ชนกัน", ""]
    L += ["- " + Path(c).as_posix() for c in sorted(conflicts)] or ["ไม่มี"]
    L += ["", "## ไฟล์หรือโฟลเดอร์นอกโครงสร้าง", ""]
    L += ["- " + o for o in outside] or ["ไม่มี"]
    L.append("")
    return "\n".join(L), {"rows": rows, "conflicts": len(conflicts), "outside": len(outside)}


def cmd_docs(args) -> int:
    proj = require_project(args)
    text, s = build_docs(proj)
    p = proj / "_claude" / "DOCS.md"
    changed = write_generated(p, text)
    out("DOCS: %s (%s)" % (p, "เขียนใหม่" if changed else "ไม่เปลี่ยน"),
        "เอกสาร %d แถว | สำเนาชนกัน %d | นอกโครงสร้าง %d" % (s["rows"], s["conflicts"], s["outside"]))
    return 0


# ---------------------------------------------------------------- tracker: model

# Storage since 0.6.0: one folder per work ID, one append-only event file per person.
#   _claude/tracker/<WORKID>/<CODE>@<machine>.jsonl      one JSON object per line, never changed after it is written
# (<machine> = machine_id(); a file named <CODE>.jsonl is one that 0.6.0 wrote: it is read, never written again.)
# Nobody writes another person's file. Every reader folds all files of the folder, sync-conflict copies
# included, removes duplicate events by id, sorts by (at, by, id) and applies them in that order. The stage is
# not stored anywhere: it is worked out from the handoff files on every read.
EVENT_V = 1
EVENT_KINDS = ("work.create", "work.set", "work.note", "issue.add", "issue.update", "issue.note", "issue.close",
               "issue.reopen", "doc.add", "doc.rm", "object.add", "object.rm", "stage.set")
STAGE_SET = ("HOLD", "CANCELLED", "RESUME")
DASH_SCHEMA = 3
TREND_WEEKS = 8
# A line that starts with this is information about how sync went (nothing is missing), not a coverage warning:
# the page shows it apart, under its own calm heading.
SYNC_NOTE = "หมายเหตุการซิงก์: "
# key, position in the pipeline (0 = outside), label, role that does the work
STAGES = [
    ("FC_SPEC", 1, "Functional Spec", "FC"),
    ("TC_DESIGN", 2, "Technical Design", "TC"),
    ("DEV_BUILD", 3, "พัฒนา", "DEV"),
    ("TC_REVIEW", 4, "Review", "TC"),
    ("FC_TEST", 5, "ทดสอบ", "FC"),
    ("DEV_FIX", 5, "แก้ไขจากผลทดสอบ", "DEV"),
    ("RELEASE", 6, "อนุมัติ Release", "PM"),
    ("DEPLOY", 7, "Deploy", "TC"),
    ("DONE", 8, "เสร็จ", ""),
    ("HOLD", 0, "พักงาน", ""),
    ("CANCELLED", 0, "ยกเลิก", ""),
]
STAGE_INFO = {s[0]: s for s in STAGES}
# Position 5 holds two stages (FC tests, DEV fixes), so the position has a name of its own.
STEP_NAMES = {5: ("ทดสอบและแก้ไข", "FC / DEV")}
STAGE_END = ("DONE", "CANCELLED")
TYPE_STAGE = {"FC-TC": "TC_DESIGN", "TC-DEV": "DEV_BUILD", "DEV-TC": "TC_REVIEW", "DEV-FC": "FC_TEST",
              "FC-DEV": "DEV_FIX", "FC-PM": "RELEASE", "PM-TC": "DEPLOY"}
ISSUE_TYPES = {"bug": "Bug", "question": "คำถาม", "task": "งาน", "risk": "ความเสี่ยง"}
ISSUE_OPEN = {"open": "เปิด", "doing": "กำลังทำ", "blocked": "ติดขัด"}
ISSUE_CLOSED = "closed"
SEVERITIES = ("low", "medium", "high", "critical")
DOC_KINDS = ("FS", "TD", "TEST", "REQ", "OTHER")
OBJ_KINDS = ("script", "deployment", "field", "record", "list", "role", "workflow", "search", "form", "file", "other")
DASH_NAME = "DASHBOARD.html"
DASH_STAMP_RE = re.compile(r'<meta name="nsteam-generated" content="[^"]*">')
# Names a sync client gives to a second copy of DASHBOARD.html, and nothing else: "DASHBOARD (1).html",
# "DASHBOARD (1) (2).html" (digits only between the brackets) and "DASHBOARD-DESKTOP-AB12CD.html", always with
# the extension .html. These files get DELETED, so nothing looser may match: "DASHBOARD (1).htm",
# "DASHBOARD (conflict budget).html", "DASHBOARD-budget (1).html" and "DASHBOARD_old.html" are somebody's own
# files and are never touched.
DASH_COPY_RE = re.compile(r"DASHBOARD(?: \(\d{1,4}\)|-(?:DESKTOP|LAPTOP)-[A-Z0-9]{1,15})+\.html", re.I)
WORK_CAPS = {"title": 200, "module": 40, "type": 40, "priority": 20, "owner": 60, "due": 10}
ISSUE_CAPS = {"title": 200, "detail": 600, "type": 20, "severity": 20, "assignee": 20, "due": 10, "source": 160,
              "status": 20}
ISSUE_ID_RE = re.compile(r"^(.+)-([^-\s]+)-(\d+)([a-z]*)$")
SUFFIX_LETTERS = "bcdefghjkmnpqrstuvwxyz"       # no a (reads like "the first"), no i l o (read like digits)
CLOCK_SLACK = 300       # seconds an event may be ahead of this machine's clock, or its order ahead of its time
DUP_WINDOW = 120        # seconds within which the same issue from the same machine is taken for a repeated command
# One command reads the tracker and handoff folders once. The folder is synced, so every read costs.
_CACHE = {}


def forget(proj: Path, what: str | None = None) -> None:
    """Drop what was read from the project folder, after files changed on disk."""
    for k in [k for k in _CACHE if k[0] == str(proj) and (what is None or k[1] == what or k[1].startswith(what + "-"))]:
        del _CACHE[k]


def tracker_dir(proj: Path) -> Path:
    return proj / "_claude" / "tracker"


def stamp() -> str:
    return now().strftime("%Y-%m-%d %H:%M")


def now_aware() -> dt.datetime:
    """Now, with the UTC offset of this machine (NSTEAM_TZ when it is set), to the second."""
    t = now()
    if t.tzinfo is None:
        v = os.environ.get("NSTEAM_TZ")
        if v:
            tz = parse_offset(v)
            if tz is None:
                raise Fail("NSTEAM_TZ ต้องเป็น UTC offset เช่น +07:00 พบ: %s" % v)
            t = t.replace(tzinfo=tz)
        else:
            t = t.astimezone()
    return t.replace(microsecond=0)


def parse_at(v):
    """Event time: ISO date and time with a UTC offset. None when it is anything else."""
    if not isinstance(v, str):
        return None
    try:
        t = dt.datetime.fromisoformat(v)
    except ValueError:
        return None
    # a time that cannot be turned into UTC (year 1 at +14:00) cannot be put in order with anything
    return t if t.tzinfo is not None and in_range(t) else None


def shown(at: str) -> str:
    """Event time as the author's clock showed it, 'YYYY-MM-DD HH:MM'. The same text on every machine."""
    return at[:16].replace("T", " ")


def natural_key(s: str):
    return [int(x) if x.isdigit() else x.casefold() for x in re.split(r"(\d+)", s)]


def clean_line(s: str | None, cap: int = 200) -> str:
    return re.sub(r"\s+", " ", nfc(s or "")).strip()[:cap].strip()


def valid_work_id(wid: str) -> str | None:
    if wid in ("", "-") or len(wid) > 40:
        return "ต้องระบุรหัสงานจาก Requirement Log เช่น REQ-012 (ยาวไม่เกิน 40 ตัวอักษร)"
    if wid.startswith(".") or wid.endswith(".") or CONFLICT_RE.search(wid):
        return "รหัสงาน %s มีรูปแบบคล้ายชื่อสำเนาที่ซิงก์ชนกัน ให้ใช้รหัสตาม Requirement Log" % wid
    bad = name_problem(wid)
    if bad:
        return "รหัสงาน %s ใช้ไม่ได้: %s" % (wid, bad)
    return None


def valid_date(v) -> bool:
    if v == "":
        return True
    if not isinstance(v, str) or not re.match(r"^\d{4}-\d{2}-\d{2}$", v):
        return False
    try:
        dt.date.fromisoformat(v)
    except ValueError:
        return False
    return True


def file_code(stem: str) -> str:
    """Person code a file belongs to: the leading letters and digits of its name. 'SRP@k3m7qa2x', 'SRP' (a file
    of 0.6.0), 'SRP@k3m7qa2x (1)' and 'SRP-DESKTOP-AB12CD' are all files of SRP."""
    s, n = nfc(stem), 0
    for ch in s:
        if ch.isalnum() or unicodedata.category(ch) in ("Mn", "Mc"):
            n += 1
        else:
            break
    return s[:n]


def split_event_name(stem: str):
    """(person code, machine id or '', what a sync client added to the name or '') of an event file name
    without its extension. 'SRP@k3m7qa2x (1) (2)' -> ('SRP', 'k3m7qa2x', ' (1) (2)'); 'SRP' -> ('SRP', '', '')."""
    s = nfc(stem)
    code = file_code(s)
    rest, machine = s[len(code):], ""
    m = re.match(r"@([a-z2-7]{6,8})(?![A-Za-z0-9])", rest)
    if m:
        machine, rest = m.group(1), rest[m.end():]
    return code, machine, rest


def collision_suffixes():
    """b, c ... z, then bb, bc ...: letters only, so that every ID the page shows is one ISSUE_ID_RE reads."""
    import itertools
    n = 1
    while True:
        for t in itertools.product(SUFFIX_LETTERS, repeat=n):
            yield "".join(t)
        n += 1


def dir_work_id(name: str) -> str:
    """Work ID a folder belongs to. Two machines that create the same folder while offline can end up with
    'REQ-001' and 'REQ-001 (1)', and a copy of a copy with 'REQ-001 (1) (1)': all hold events of REQ-001."""
    s = nfc(name)
    while True:
        t = re.sub(r"(\s*\(\d+\)|[\s_-]*\(?[^()]*(conflict|ขัดแย้ง).*|-(DESKTOP|LAPTOP)-[A-Z0-9]+)$", "", s,
                   flags=re.I).strip()
        if not t or t == s:
            return s
        s = t


def is_event_file(name: str) -> bool:
    return name.lower().endswith(".jsonl") and not name.startswith(".") and ".nsteam-tmp" not in name


def scan_tracker(proj: Path) -> dict:
    """One listing of _claude/tracker/. Returns {"dirs": {work id in lower case: [folder paths]}, "old": [names of
    0.5.x files], "warnings": [...], "fatal": reason}. fatal is set only when the folder itself cannot be listed:
    then nothing is known, and the page that exists must not be replaced by an empty one."""
    res = {"dirs": {}, "old": [], "warnings": [], "fatal": "", "missing": False, "unreadable": {}}
    root = tracker_dir(proj)
    try:
        entries = sorted(os.scandir(root), key=lambda e: nfc(e.name))
    except FileNotFoundError:
        res["missing"] = True       # no folder is not the same as an empty folder: it may not have arrived yet
        return res
    except OSError as e:
        res["fatal"] = "อ่านรายชื่อใน _claude/tracker/ ไม่ได้ (%s)" % (e.strerror or type(e).__name__)
        return res
    for e in entries:
        name = nfc(e.name)
        if name.startswith(".") or ".nsteam-tmp" in name:
            continue
        try:
            is_dir = e.is_dir()
        except OSError as x:
            why = "ตรวจ _claude/tracker/%s ไม่ได้ (%s)" % (name, x.strerror or type(x).__name__)
            res["warnings"].append(why + " จึงยังอ่านข้อมูลติดตามของรายการนี้ไม่ได้ รายการอื่นยังถูกนับตามปกติ")
            if not name.lower().endswith((".json", ".jsonl")):
                # it is there but cannot be looked at: unreadable, never "not tracked yet"
                res["unreadable"].setdefault(dir_work_id(name).casefold(), (dir_work_id(name), name, why))
            continue
        if is_dir:
            res["dirs"].setdefault(dir_work_id(name).casefold(), []).append(Path(e.path))
        elif name.lower().endswith(".json"):
            res["old"].append(name)
    for paths in res["dirs"].values():       # the folder that carries the plain work ID comes first
        paths.sort(key=lambda p: (dir_work_id(p.name) != nfc(p.name), nfc(p.name)))
    return res


def check_event(ev) -> str | None:
    """Why this line cannot be used as an event. None when its envelope is well formed."""
    if not isinstance(ev, dict):
        return "ไม่ใช่ JSON object"
    if type(ev.get("v")) is not int or ev["v"] != EVENT_V:
        return "v ต้องเป็น %d (รุ่นของ Skill ในเครื่องนี้อ่านรูปแบบอื่นไม่ได้)" % EVENT_V
    if not isinstance(ev.get("id"), str) or not ev["id"]:
        return "ไม่มี id"
    if parse_at(ev.get("at")) is None:
        return "at ต้องเป็นวันเวลาแบบ ISO พร้อม offset และอยู่ในช่วงเวลาที่แปลงเป็น UTC ได้"
    if "seq" in ev and parse_at(ev["seq"]) is None:
        return "seq ต้องเป็นวันเวลาแบบ ISO พร้อม offset และอยู่ในช่วงเวลาที่แปลงเป็น UTC ได้"
    if not isinstance(ev.get("by"), str) or not ev["by"].strip():
        return "ไม่มี by"
    if ev.get("kind") not in EVENT_KINDS:
        return "ไม่รู้จัก kind %s" % clean_line(str(ev.get("kind")), 30)
    return None


def parse_events(raw: bytes, rel: str):
    """([(line number, event)], warnings) of the content of one file. A line that cannot be used is skipped and
    named with its line number."""
    events, warns = [], []
    if raw.startswith(b"\xef\xbb\xbf"):
        raw = raw[3:]
    for no, line in enumerate(raw.split(b"\n"), 1):
        if not line.strip():
            continue
        try:
            ev = json.loads(line.decode("utf-8"))
            why = check_event(ev)
        except (ValueError, UnicodeDecodeError, RecursionError):
            why = "อ่านเป็น JSON ไม่ได้ (เขียนไม่จบ หรือยังซิงก์มาไม่ครบ)"
        if why:
            warns.append("%s บรรทัด %d ใช้ไม่ได้ จึงข้ามบรรทัดนี้: %s" % (rel, no, why))
            continue
        events.append((no, ev))
    return events, warns


def read_event_file(p: Path, rel: str):
    """([(line number, event)], warnings) of one file. Returns (None, [warning]) when the file itself cannot be
    read; the caller goes on with the other files."""
    try:
        raw = p.read_bytes()
    except OSError as e:
        return None, ["อ่านไฟล์ %s ไม่ได้ (%s) จึงข้ามไฟล์นี้ ไฟล์อื่นยังถูกนับตามปกติ" % (rel, e.strerror or type(e).__name__)]
    return parse_events(raw, rel)


def event_order(ev: dict):
    """What the fold sorts by. seq is the time of the event moved forward, when needed, so that it comes after
    everything its writer had seen; an event without seq is ordered by its own time."""
    return (parse_at(ev.get("seq") or ev["at"]).astimezone(dt.timezone.utc), nfc(ev["by"]).casefold(), ev["id"])


def canon(ev: dict) -> str:
    return json.dumps(ev, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _in(v, known) -> bool:
    return isinstance(v, str) and v in known


def _s(ev: dict, key: str, cap: int = 200):
    """A text field of an event payload: '' when absent, None when it is not text."""
    v = ev.get(key, "")
    return clean_line(v, cap) if isinstance(v, str) else None


def may_close(issue: dict, by: str, roles) -> bool:
    who = issue.get("assignee", "")
    return "PM" in roles or same(issue.get("raised_by", ""), by) or (bool(who) and (same(who, by) or who.upper() in roles))


def well_formed(ev: dict, wid: str) -> bool:
    """Does the payload of this event have the shape its kind needs? Used to choose between two lines that
    carry the same id with different content: a line that could never be applied must not win over one that
    can. (apply() in fold_work stays the judge of what is counted.)"""
    kind = ev.get("kind")
    try:
        if kind == "work.create":
            f = {k: _s(ev, k, cap) for k, cap in WORK_CAPS.items()}
            return None not in f.values() and valid_date(f["due"])
        if kind == "work.set":
            ch = ev.get("set")
            return isinstance(ch, dict) and bool(ch) and all(k in WORK_CAPS and isinstance(v, str) for k, v in ch.items()) \
                and valid_date(ch.get("due", "")) and not ("title" in ch and not clean_line(ch["title"]))
        if kind in ("work.note", "issue.note"):
            return bool(_s(ev, "text", 400)) and (kind == "work.note" or isinstance(ev.get("ref"), str))
        if kind == "issue.add":
            m = ISSUE_ID_RE.match(nfc(ev["issue"])) if isinstance(ev.get("issue"), str) else None
            f = {k: _s(ev, k, ISSUE_CAPS[k]) for k in ("title", "detail", "assignee", "due", "source")}
            return bool(m) and not m.group(4) and same(m.group(1), wid) and same(m.group(2), ev["by"].strip()) \
                and None not in f.values() and bool(f["title"]) and _in(ev.get("type"), ISSUE_TYPES) \
                and _in(ev.get("severity", "medium"), SEVERITIES) and valid_date(f["due"])
        if kind == "issue.update":
            ch = ev.get("set")
            return isinstance(ev.get("ref"), str) and isinstance(ch, dict) and bool(ch) \
                and all(k in ISSUE_CAPS and isinstance(v, str) for k, v in ch.items()) \
                and ch.get("type", "bug") in ISSUE_TYPES and ch.get("severity", "low") in SEVERITIES \
                and ch.get("status", "open") in ISSUE_OPEN and valid_date(ch.get("due", "")) \
                and not ("title" in ch and not clean_line(ch["title"]))
        if kind == "issue.close":
            return isinstance(ev.get("ref"), str) and bool(_s(ev, "resolution", 400))
        if kind == "issue.reopen":
            return isinstance(ev.get("ref"), str) and _s(ev, "text", 400) is not None
        if kind in ("doc.add", "doc.rm"):
            path = _s(ev, "path", 400)
            return bool(path) and _s(ev, "label", 120) is not None and not path.startswith("/") and ".." not in path.split("/") \
                and (kind == "doc.rm" or _in(ev.get("dtype"), DOC_KINDS))
        if kind in ("object.add", "object.rm"):
            return bool(_s(ev, "object", 120)) and _s(ev, "name", 120) is not None and _s(ev, "note", 200) is not None \
                and (kind == "object.rm" or _in(ev.get("otype"), OBJ_KINDS))
        if kind == "stage.set":
            return _in(ev.get("value"), STAGE_SET)
    except Exception:   # noqa: BLE001 - whatever is wrong with it, it is not well formed
        return False
    return False


def fold_work(wid: str, dirs: list, team: list, roles_at=None) -> dict:
    """Fold every event file of one work ID into its present state. Never writes, never fails on bad data:
    what cannot be used or is not allowed is left out and named in w["warnings"].
    roles_at(code, moment) gives the roles a person had at that moment, None for somebody who is not in TEAM.md
    (see role_lookup); without it the roles of TEAM.md as it is now are used."""
    if roles_at is None:
        cur = {m["code"].casefold(): m["roles"] for m in team}

        def roles_at(code, t):
            return cur.get(nfc(code).casefold())
    w = {"id": wid, "title": "", "module": "", "type": "", "priority": "", "owner": "", "due": "", "note": "",
         "created": {}, "updated": {}, "issues": [], "objects": [], "docs": [], "history": [], "stage_set": None,
         "stage_sets": [],
         "files": [], "copies": [], "unread": [], "warnings": [], "last_at": None, "listed": True, "left_out": 0}
    warns = w["warnings"]
    seen = {}       # event id -> [(canonical text, event, file, line)], one entry per DIFFERENT content
    for d in dirs:
        base = "_claude/tracker/%s/" % nfc(d.name)
        try:
            names = sorted((nfc(e.name), e.path) for e in os.scandir(d) if is_event_file(nfc(e.name)))
        except OSError as e:
            warns.append("อ่านรายชื่อไฟล์ใน %s ไม่ได้ (%s) จึงข้ามโฟลเดอร์นี้" % (base, e.strerror or type(e).__name__))
            w["listed"] = False
            continue
        if dir_work_id(d.name) != nfc(d.name):
            w["copies"].append(base)
        # the file of a person before its copies, so the copy is the one reported as holding duplicates
        names.sort(key=lambda x: (bool(split_event_name(Path(x[0]).stem)[2]), x[0]))
        for name, path in names:
            rel = base + name
            code, _, extra = split_event_name(Path(name).stem)
            if extra:
                w["copies"].append(rel)
            got, ws = read_event_file(Path(path), rel)
            warns += ws
            if got is None:
                w["unread"].append(rel)
                continue
            w["files"].append(rel)
            for no, ev in got:
                if not same(ev["by"], code):
                    warns.append("%s มีรายการที่ระบุผู้เขียนเป็น %s ซึ่งไม่ใช่เจ้าของไฟล์ จึงไม่นับ (แต่ละคนเขียนได้เฉพาะไฟล์ของตัวเอง)"
                                 % (rel, clean_line(ev["by"], 20)))
                    continue
                if "work" in ev and not (isinstance(ev["work"], str) and same(ev["work"], wid)):
                    warns.append("%s มีรายการของรหัสงานอื่น (%s) จึงไม่นับ" % (rel, clean_line(str(ev["work"]), 40)))
                    continue
                # the same event in two files (a file and its sync copy) counts once, but only when it IS the
                # same: an id that comes with different content is kept apart and reported
                text = canon(ev)
                kept = seen.setdefault(ev["id"], [])
                if not any(k[0] == text for k in kept):
                    kept.append((text, ev, rel, no))
    events = []     # (event, file, line, True when it lost against another content of the same id)
    for kept in seen.values():
        if len(kept) > 1:
            # the same on every machine: a copy that can be applied before one that cannot, then the oldest
            # time, then the text. A malformed copy never hides a good one.
            kept.sort(key=lambda k: (not well_formed(k[1], wid), event_order(k[1]), k[0]))
            warns.append("รายการ id %s มี %d ฉบับที่เนื้อหาไม่ตรงกัน ทุกฉบับยังอยู่ในไฟล์ ไม่มีฉบับใดถูกลบ ระบบใช้ฉบับใน %s บรรทัด %d "
                         "(ฉบับที่ข้อมูลครบรูปก่อน แล้วจึงฉบับที่เวลาเก่าที่สุด ถ้าเวลาเท่ากันใช้ฉบับที่ข้อความเรียงก่อน) ฉบับที่ไม่ถูกใช้: %s ให้เจ้าของไฟล์ตรวจว่าฉบับใดถูก"
                         % (clean_line(kept[0][1]["id"], 40), len(kept), kept[0][2], kept[0][3],
                            ", ".join("%s บรรทัด %d" % (k[2], k[3]) for k in kept[1:])))
        events += [(k[1], k[2], k[3], n > 0) for n, k in enumerate(kept)]
    events.sort(key=lambda x: (event_order(x[0]), x[3], canon(x[0]) if x[3] else ""))
    issues, used = {}, {}       # issue key (id of its issue.add event) -> issue | shown ID in lower case -> key
    src = ["", 0]               # file and line of the event being applied
    outsiders = {}              # person code that is not in TEAM.md -> number of events left out

    def hist(ev, action, detail):
        w["history"].append({"at": shown(ev["at"]), "by": ev["by"], "action": action, "detail": detail})
        w["updated"] = {"at": shown(ev["at"]), "by": ev["by"]}

    def skip(ev, why):
        warns.append("ไม่นับรายการ %s ของ %s เมื่อ %s (%s บรรทัด %d): %s" % (
            ev["kind"], clean_line(ev["by"], 20), shown(ev["at"]), src[0], src[1], why))

    def target(ev):
        i = issues.get(ev.get("ref")) if isinstance(ev.get("ref"), str) else None
        if i is None:
            skip(ev, "อ้างถึง Issue %s ที่ไม่พบในไฟล์ที่อ่านได้ (รายการเพิ่ม Issue นั้นอาจยังซิงก์มาไม่ถึงหรือหายไป)"
                 % clean_line(str(ev.get("issue", "?")), 60))
        return i

    def apply(ev, dup):
        """Apply one event. Times shown and compared with the roles are the real time of the event (at); the
        order they are applied in is event_order (seq)."""
        kind, by, at = ev["kind"], nfc(ev["by"].strip()), shown(ev["at"])
        t = parse_at(ev["at"])
        order = parse_at(ev.get("seq") or ev["at"])
        if w["last_at"] is None or order > w["last_at"]:
            w["last_at"] = order
        if dup:
            w["history"].append({"at": at, "by": by, "action": "duplicate-id",
                                 "detail": "%s | id ซ้ำกับรายการอื่นแต่เนื้อหาต่าง ไม่ถูกใช้ (%s บรรทัด %d)" % (kind, src[0], src[1])})
            return
        roles = roles_at(by, t)
        if roles is None:
            # the same rule as the commands: somebody who is not in TEAM.md writes nothing that counts
            outsiders[by] = outsiders.get(by, 0) + 1
            return
        if kind == "work.create":
            f = {k: _s(ev, k, cap) for k, cap in WORK_CAPS.items()}
            if None in f.values() or not valid_date(f["due"]):
                skip(ev, "ข้อมูลผิดรูป")
                return
            if not w["created"]:
                w["created"] = {"at": at, "by": by}
                w.update(f)
                hist(ev, "create", "สร้างจาก Requirement Log: %s" % (f["title"] or "-"))
            else:       # created on two machines before they synced: the first one stands, the second fills gaps
                fill = {k: v for k, v in f.items() if v and not w[k]}
                w.update(fill)
                hist(ev, "create", "สร้างซ้ำ (มีอยู่แล้วตั้งแต่ %s) เติมช่องที่ว่าง: %s" % (
                    w["created"]["at"], ", ".join(sorted(fill)) or "ไม่มี"))
        elif kind == "work.set":
            if "PM" not in roles:
                skip(ev, "การแก้ข้อมูลของงานทำได้เฉพาะ PM (บทบาทใน TEAM.md: %s)" % (", ".join(roles) or "ไม่มี"))
                return
            ch = ev.get("set")
            if not isinstance(ch, dict) or not ch or any(k not in WORK_CAPS or not isinstance(v, str) for k, v in ch.items()) \
                    or not valid_date(ch.get("due", "")) or ("title" in ch and not clean_line(ch["title"])):
                skip(ev, "ข้อมูลผิดรูป")
                return
            ch = {k: clean_line(v, WORK_CAPS[k]) for k, v in ch.items()}
            hist(ev, "set", " | ".join("%s: %s -> %s" % (k, w[k] or "-", v or "-") for k, v in sorted(ch.items())))
            w.update(ch)
        elif kind == "work.note":
            text = _s(ev, "text", 400)
            if not text:
                skip(ev, "ข้อมูลผิดรูป")
                return
            w["note"] = text
            hist(ev, "note", text)
        elif kind == "issue.add":
            m = ISSUE_ID_RE.match(nfc(ev["issue"])) if isinstance(ev.get("issue"), str) else None
            sev = ev.get("severity", "medium")
            f = {k: _s(ev, k, ISSUE_CAPS[k]) for k in ("title", "detail", "assignee", "due", "source")}
            if not m or m.group(4) or not same(m.group(1), wid) or not same(m.group(2), by) or None in f.values() \
                    or not f["title"] or not _in(ev.get("type"), ISSUE_TYPES) or not _in(sev, SEVERITIES) \
                    or not valid_date(f["due"]):
                skip(ev, "ข้อมูลผิดรูป")
                return
            want = "%s-%s-%s" % (wid, by, m.group(3))
            iid = want
            if iid.casefold() in used:
                # the same person added issues on two machines that had not synced: both stay, the later one
                # gets a letter after its number
                iid = next(want + s for s in collision_suffixes() if (want + s).casefold() not in used)
                warns.append(SYNC_NOTE + "รหัส Issue %s ถูกใช้สองครั้ง (ผู้แจ้ง %s เพิ่ม Issue จากสองเครื่องที่ยังไม่ซิงก์กัน) ทั้งสองรายการยังอยู่ครบ "
                             "รายการที่เพิ่มทีหลังแสดงเป็น %s | %s" % (want, by, iid, f["title"]))
            used[iid.casefold()] = ev["id"]
            i = dict(f, key=ev["id"], id=iid, type=ev["type"], status="open", severity=sev,
                     raised_by=by, raised_at=at, notes=[], closed_at="", closed_by="", resolution="", closes=[])
            issues[ev["id"]] = i
            w["issues"].append(i)
            hist(ev, "issue-add", "%s | %s | %s" % (iid, i["type"], i["title"]))
        elif kind == "issue.update":
            i = target(ev)
            if i is None:
                return
            ch = ev.get("set")
            if not isinstance(ch, dict) or not ch or any(k not in ISSUE_CAPS or not isinstance(v, str) for k, v in ch.items()) \
                    or ch.get("type", "bug") not in ISSUE_TYPES or ch.get("severity", "low") not in SEVERITIES \
                    or ch.get("status", "open") not in ISSUE_OPEN or not valid_date(ch.get("due", "")) \
                    or ("title" in ch and not clean_line(ch["title"])):
                skip(ev, "ข้อมูลผิดรูป")
                return
            ch = {k: clean_line(v, ISSUE_CAPS[k]) for k, v in ch.items()}
            late = i["status"] == ISSUE_CLOSED and ch.pop("status", None)
            hist(ev, "issue-update", "%s | %s%s" % (i["id"], " | ".join(
                "%s: %s -> %s" % (k, i.get(k) or "-", v or "-") for k, v in sorted(ch.items())) or "-",
                " | status %s ไม่ถูกใช้เพราะ Issue ปิดอยู่" % late if late else ""))
            i.update(ch)
        elif kind == "issue.note":
            i = target(ev)
            if i is None:
                return
            text = _s(ev, "text", 400)
            if not text:
                skip(ev, "ข้อมูลผิดรูป")
                return
            i["notes"].append({"at": at, "by": by, "text": text})
            hist(ev, "issue-note", "%s | %s" % (i["id"], text))
        elif kind in ("issue.close", "issue.reopen"):
            i = target(ev)
            if i is None:
                return
            text = _s(ev, "resolution" if kind == "issue.close" else "text", 400)
            if text is None or (kind == "issue.close" and not text):
                skip(ev, "ข้อมูลผิดรูป")
                return
            if not may_close(i, by, roles):
                skip(ev, "%s Issue %s ได้เฉพาะผู้รับผิดชอบ (%s) ผู้แจ้ง (%s) หรือ PM" % (
                    "ปิด" if kind == "issue.close" else "เปิดใหม่", i["id"], i["assignee"] or "-", i["raised_by"]))
                return
            if kind == "issue.close":
                if i["status"] == ISSUE_CLOSED:
                    hist(ev, "issue-close", "%s | ปิดอยู่แล้วโดย %s จึงคงผลเดิม | %s" % (i["id"], i["closed_by"], text))
                    return
                i.update({"status": ISSUE_CLOSED, "closed_at": at, "closed_by": by, "resolution": text})
                # every close that took effect, with the time it was opened again ("" = it still stands): what
                # the weekly figures and the count of 7 days ago are read from. Nothing else reads it.
                i["closes"].append([at, ""])
                hist(ev, "issue-close", "%s | %s" % (i["id"], text))
            else:
                if i["status"] != ISSUE_CLOSED:
                    hist(ev, "issue-reopen", "%s | เปิดอยู่แล้ว" % i["id"])
                    return
                i.update({"status": "open", "closed_at": "", "closed_by": ""})
                if i["closes"]:
                    i["closes"][-1][1] = at
                if text:
                    i["notes"].append({"at": at, "by": by, "text": "เปิดใหม่: " + text})
                hist(ev, "issue-reopen", "%s%s" % (i["id"], " | " + text if text else ""))
        elif kind in ("doc.add", "doc.rm"):
            path = _s(ev, "path", 400)
            label = _s(ev, "label", 120)
            if not path or label is None or path.startswith("/") or ".." in path.split("/") \
                    or (kind == "doc.add" and not _in(ev.get("dtype"), DOC_KINDS)):
                skip(ev, "ข้อมูลผิดรูป")
                return
            old = next((d for d in w["docs"] if d["path"] == path), None)
            if kind == "doc.add":
                rec = {"kind": ev["dtype"], "path": path, "label": label, "added": {"at": at, "by": by}}
                if old:
                    w["docs"][w["docs"].index(old)] = rec
                else:
                    w["docs"].append(rec)
                hist(ev, "doc-add", "%s | %s" % (ev["dtype"], path))
            elif old:
                w["docs"].remove(old)
                hist(ev, "doc-rm", path)
        elif kind in ("object.add", "object.rm"):
            oid, name, note = _s(ev, "object", 120), _s(ev, "name", 120), _s(ev, "note", 200)
            if not oid or name is None or note is None or (kind == "object.add" and not _in(ev.get("otype"), OBJ_KINDS)):
                skip(ev, "ข้อมูลผิดรูป")
                return
            old = next((o for o in w["objects"] if same(o["id"], oid)), None)
            if kind == "object.add":
                rec = {"kind": ev["otype"], "id": oid, "name": name, "note": note, "added": {"at": at, "by": by}}
                if old:
                    w["objects"][w["objects"].index(old)] = rec
                else:
                    w["objects"].append(rec)
                hist(ev, "object-add", "%s | %s" % (ev["otype"], oid))
            elif old:
                w["objects"].remove(old)
                hist(ev, "object-rm", oid)
        elif kind == "stage.set":
            if "PM" not in roles:
                skip(ev, "การพักงาน ยกเลิกงาน หรือให้งานเดินต่อ ทำได้เฉพาะ PM (บทบาทใน TEAM.md: %s)" % (", ".join(roles) or "ไม่มี"))
                return
            if not _in(ev.get("value"), STAGE_SET):
                skip(ev, "ข้อมูลผิดรูป")
                return
            w["stage_set"] = {"value": ev["value"], "at": at, "by": by}
            # every one of them in the order they were applied, with the moment: the days on hold are read from it
            w["stage_sets"].append({"value": ev["value"], "at": at, "by": by, "abs": ev["at"]})
            hist(ev, "stage-set", {"HOLD": "PM พักงาน", "CANCELLED": "PM ยกเลิกงาน", "RESUME": "PM ให้งานเดินต่อตาม Handoff"}[ev["value"]])

    for ev, rel, no, dup in events:
        src[0], src[1] = rel, no
        try:
            apply(ev, dup)
        except Exception as e:   # noqa: BLE001 - one malformed line never stops the fold of the work
            skip(ev, "ข้อมูลผิดรูป (%s)" % type(e).__name__)
    w["left_out"] = sum(outsiders.values())
    for by in sorted(outsiders):
        warns.append("ไม่นับ %d รายการของ %s ในรหัสงาน %s เพราะรหัสนี้ไม่อยู่ใน TEAM.md หรือไม่ได้เป็นสมาชิก ณ เวลาที่เขียนรายการ (เหมือนกติกาของคำสั่ง: ต้องลงทะเบียนด้วย register ก่อน) "
                     "รายการยังอยู่ในไฟล์ครบ และจะถูกนับเมื่อรหัสนี้อยู่ใน TEAM.md" % (outsiders[by], clean_line(by, 20), wid))
    # clocks: the page is only as right as the clocks of the machines that wrote the events
    limit = now_aware() + dt.timedelta(seconds=CLOCK_SLACK)
    ahead = [ev for ev, _, _, dup in events if not dup and parse_at(ev["at"]) > limit]
    if ahead:
        last = max(ahead, key=lambda ev: parse_at(ev["at"]))
        warns.append("%s: มี %d รายการที่ลงเวลาล้ำหน้านาฬิกาของเครื่องนี้เกิน 5 นาที (ล่าสุดของ %s เมื่อ %s) นาฬิกาของเครื่องที่เขียนหรือของเครื่องนี้อาจไม่ตรง "
                     "อายุ Issue และผลของการแก้ช่องเดียวกันจากสองเครื่องอาจคลาดเคลื่อน ให้ตรวจการตั้งเวลาอัตโนมัติของเครื่อง"
                     % (wid, len(ahead), clean_line(last["by"], 20), shown(last["at"])))
    moved = [ev for ev, _, _, dup in events if not dup and "seq" in ev
             and (parse_at(ev["seq"]) - parse_at(ev["at"])).total_seconds() > CLOCK_SLACK]
    if moved:
        warns.append("%s: มี %d รายการที่ลำดับ (seq) ถูกเลื่อนจากเวลาจริงเกิน 5 นาที เพราะผู้เขียนเห็นรายการที่ลงเวลาล้ำหน้าอยู่ก่อน "
                     "(เช่น ของ %s เมื่อ %s) เวลาที่แสดงยังเป็นเวลาจริงของผู้เขียน ให้ตรวจนาฬิกาของเครื่องที่ลงเวลาล้ำหน้า"
                     % (wid, len(moved), clean_line(moved[0]["by"], 20), shown(moved[0]["at"])))
    w["issues"].sort(key=lambda i: natural_key(i["id"]))
    return w


def team_log_dir(proj: Path) -> Path:
    return proj / "_claude" / "team-log"


def load_role_log(proj: Path) -> dict:
    """{person code in lower case: [(moment, roles from then on, roles before)] in time order}, from the
    register events in _claude/team-log/ and their copy inside TEAM.md (see team_state). Lines and files that
    cannot be used are left out: without history the roles of TEAM.md as it is now apply."""
    return team_state(proj)["log"]


def record_role_change(proj: Path, code: str, roles: list, prev: list, email: str = "", name: str = "",
                       since: str = "", left: bool = False) -> None:
    """One register event in this person's own file (the file of this machine). Called by register. Raises
    Fail or OSError when the line cannot be written; what was in the file stays whole."""
    bad = name_problem(code)
    if bad:
        raise Fail("รหัส %s ใช้เป็นชื่อไฟล์ไม่ได้: %s" % (code, bad))
    p = team_log_dir(proj) / ("%s@%s.jsonl" % (code, machine_id()))
    old = b""
    if os.path.lexists(str(p)):
        old = p.read_bytes()        # cannot be read: the caller reports it, nothing is overwritten
    if old and not old.endswith(b"\n"):
        old += b"\n"
    ev = {"t": None, "at": now_aware().isoformat(timespec="seconds"), "code": code, "email": email, "name": name,
          "roles": roles, "prev": prev, "since": since, "left": left}
    replace_file(p, old + (reg_line(ev) + "\n").encode("utf-8"))


def role_lookup(proj: Path, team: list):
    """roles_at(code, moment) -> the roles that person had at that moment, None when the code was not a member
    of the team then.

    A code that has register events (see team_state) is judged ONLY by them, as of the moment of the event:
    - Before a leave event the person was a member, after it not; a rejoin counts from its own moment. So what
      a member wrote while a member stays, whatever TEAM.md says and in whatever order the files sync in, and
      what was written under the code after its owner left does not count.
    - A code belongs to the first email that registered it. The events of anybody else for that code are not
      part of its history, so a PM role given to "the same code" of another person certifies nothing.
    - The roles are those in force at the moment. A role given later does not make an older event valid (no
      retroactive PM rights), and a role taken away later does not undo what its holder did while having it.
    - A role counts for what happens AFTER the moment it was given. At the very second of a change only the
      roles held both before and after it apply: nobody can say which came first. The first registration of a
      person is the exception (before it that person could not write anything at all).
    - Before the first register event of the code, the roles recorded as held before it apply (a member of an
      older version who registered again; nobody otherwise: an event dated before the registration comes from
      a clock that is behind and is judged as written by a member without roles).
    - moment None = now.
    A code without any register event with an email (registered before 0.6.2, or put into TEAM.md by hand)
    follows the old rule: membership as TEAM.md says now, roles from the recorded changes if there are any,
    else the roles in TEAM.md for all time."""
    now_roles = {m["code"].casefold(): m["roles"] for m in team if not m.get("logged")}
    st = team_state(proj)
    log, spans, first_prev = st["log"], st["spans"], st["first_prev"]

    def roles_at(code, t):
        c = nfc(code).strip().casefold()
        tl = spans.get(c)
        if tl:
            if t is None or t > tl[-1][0]:
                return tl[-1][1]
            before = [r for r in tl if r[0] < t]
            at = [r for r in tl if r[0] == t]
            prev = first_prev.get(c) or []
            was = before[-1][1] if before else prev
            if not at:
                return was
            if not before and not prev:
                return at[-1][1]
            return [r for r in (at[-1][1] or []) if r in (was or [])]
        cur = now_roles.get(c)
        if cur is None:
            return None
        rows = log.get(c)
        if not rows or t is None or t > rows[-1][0]:
            return cur
        before = [r for r in rows if r[0] < t]
        at = [r for r in rows if r[0] == t]
        was = before[-1][1] if before else rows[0][2]
        if not at:
            return was
        if not before and not rows[0][2]:
            return at[-1][1]
        return [r for r in at[-1][1] if r in was]
    return roles_at


def handoffs_by_work(items) -> dict:
    """Handoffs per work ID in the order they really happened (see event_key)."""
    by = {}
    for h in items:
        if h["work"] != "-":
            by.setdefault(h["work"].casefold(), []).append(h)
    for hs in by.values():
        hs.sort(key=event_key)
    return by


def unsure_handoffs(items, bad, wid: str) -> list:
    """Names of handoff files of this work ID whose content is not known for sure: files that could not be
    read, files that carry no type line (not arrived completely), and files whose name cannot be parsed but
    contains the work ID. While there is one, nobody can say which deploy round is the latest."""
    k, names = wid.casefold(), []
    for name in bad:
        info = parse_handoff_name(name)
        if (info and info["work"].casefold() == k) or (not info and k in nfc(name).casefold()):
            names.append(name)
    names += [h["name"] for h in items if h.get("partial") and h["work"].casefold() == k]
    return sorted(set(names))


def derive_stage(wid: str, since: str, stage_set, hs: list, is_pm, unsure=(), tz_problem: str = "", contested=None,
                 sets=None):
    """Stage, holder and dates of one work ID, worked out from its handoffs (in event order) and from what the PM
    set (HOLD, CANCELLED, resume). Nothing of this is stored. Returns (dict, [warnings]).
    is_pm(code, moment) says whether that person had the PM role then; unsure = unsure_handoffs() of the work ID.
    sets = every stage.set of the PM in the order they were applied (fold_work "stage_sets"); it only shapes
    stage_log (the days on hold), the stage itself comes from stage_set, the last of them.

    DONE is shown only when it is certain: the LATEST PM-TC handoff of the work ID is closed, it was written by
    a member with the PM role (only the author can close a handoff), and the file records when it was closed.
    The date of DONE is that close time; the time a file was last changed is never used. DONE is NOT certified,
    and a warning names the work ID, when
    - two PM-TC handoffs carry the same moment sent (nobody can say which round is the latest),
    - a PM-TC that is as new or newer was left out because its author had no PM role,
    - a handoff file of the work ID could not be read or parsed, or its type line is missing, cut off ("PM-")
      or unknown, or its date line is no time (it may be the latest round),
    - the closed latest PM-TC has no close time in the file, or one that lies before the time it was sent,
    - the author did not have the PM role at the moment of closing as well (judged from the role history: a
      PM who lost the role and then closed from a machine that had not synced certifies nothing), or
    - the time zone of the project cannot be read (tz_problem) and a handoff of the work ID, or the close
      time, carries no UTC offset of its own, or
    - the person code of the sender or of the closer was claimed by more than one email (contested(code) says
      so, from team_state): a code is all a handoff file carries, so nobody can say WHICH of the people who
      used the code sent or closed it. The warning names the work ID and the code. This holds for every
      PM-TC of that code, whenever it was sent: the way out is a new code for the real PM and a new round."""
    warns, gates, left_out = [], [], []
    for h in hs:
        if h["type"] not in TYPE_STAGE:
            continue
        if h["type"] == "PM-TC" and not is_pm(h["from"], h["sent_at"]):
            warns.append("%s: Handoff PM-TC ที่ผู้เขียน (%s) ไม่มีบทบาท PM ใน TEAM.md ไม่ถูกนับเป็นคำสั่ง Deploy และไม่ทำให้งานเป็น เสร็จ: %s"
                         % (wid, h["from"], h["name"]))
            left_out.append(h)
            continue
        gates.append(h)
    s = {"stage": "FC_SPEC", "stage_source": "auto", "holder": "FC", "stage_since": since, "holder_since": "",
         "evidence": [], "stage_note": ""}
    if gates:
        h = gates[-1]
        pos = {STAGE_INFO[TYPE_STAGE[g["type"]]][1] for g in gates}
        if any(g["type"] == "FC-TC" for g in gates):
            pos.add(1)
        holder = h["holder"] if h["eff"] != ST_CLOSED else (h["claimer"] or h["to"])
        s.update({"stage": TYPE_STAGE[h["type"]], "holder": holder or "", "stage_since": when(h["sent"])[:10]})
        if h["claimer"] and holder and same(holder, h["claimer"]) and h["accepted_at"]:
            s["holder_since"] = when(h["accepted_at"])[:16]
        if h["type"] == "PM-TC":
            tied = [g for g in gates if g is not h and g["type"] == "PM-TC" and g["sent_at"] == h["sent_at"]]
            if tied:
                s["stage_note"] = "ระบุรอบ Deploy ล่าสุดไม่ได้ จึงยังไม่รับรองว่า เสร็จ"
                warns.append("%s: มี Handoff PM-TC %d ใบที่เวลาส่งตรงกัน (%s) จึงระบุรอบ Deploy ล่าสุดไม่ได้ และยังไม่รับรองว่างานเป็น เสร็จ "
                             "ให้ PM ส่ง PM-TC รอบใหม่แล้วปิดเมื่อ Deploy เสร็จ: %s"
                             % (wid, len(tied) + 1, when(h["sent"]), " | ".join(g["name"] for g in tied + [h])))
            elif h["eff"] == ST_CLOSED:
                why = []
                newer = [g for g in left_out if g["sent_at"] >= h["sent_at"]]
                if newer:
                    why.append("มี Handoff PM-TC ที่ใหม่กว่าแต่ผู้เขียนไม่มีบทบาท PM จึงระบุรอบ Deploy ล่าสุดไม่ได้ (%s) "
                               "ให้ PM ส่ง PM-TC รอบใหม่แล้วปิดเมื่อ Deploy เสร็จ" % " | ".join(g["name"] for g in newer))
                if unsure:
                    why.append("มี Handoff ของรหัสงานนี้ที่อ่านไม่ได้หรือมาไม่ครบ ซึ่งอาจเป็นรอบ Deploy ที่ใหม่กว่า (%s) "
                               "ให้รอซิงก์เสร็จแล้วรันคำสั่ง dashboard อีกครั้ง" % " | ".join(unsure))
                reopen = "ให้ PM เปิดกลับด้วย handoff close --status รับแล้ว แล้วปิดใหม่ด้วย handoff close เพื่อบันทึกเวลาปิด"
                closed = h.get("closed_abs")
                other = ""
                if h["closed_at"] is None or closed is None:
                    why.append("Handoff PM-TC รอบล่าสุดปิดแล้วแต่ไฟล์ไม่มีเวลาปิดที่อ่านได้ (%s) %s" % (h["name"], reopen))
                elif closed < h["sent_at"]:
                    why.append("Handoff PM-TC รอบล่าสุดมีเวลาปิดอยู่ก่อนเวลาส่ง (%s) %s" % (h["name"], reopen))
                elif not is_pm(h["from"], closed):
                    other = "ผู้ปิดไม่มีบทบาท PM ณ เวลาปิด"
                    why.append("ผู้เขียน (%s) ไม่มีบทบาท PM แล้วในเวลาที่ปิด Handoff PM-TC รอบล่าสุด (%s ปิดเมื่อ %s) "
                               "ให้ผู้ที่มีบทบาท PM ส่ง PM-TC รอบใหม่แล้วปิดเมื่อ Deploy เสร็จ" % (h["from"], h["name"], when(h["closed_at"])))
                shared = []
                for code in (h["from"], h.get("closer") or ""):
                    if code and contested is not None and contested(code) and not any(same(code, x) for x in shared):
                        shared.append(code)
                if shared:
                    other = other or "รหัสบุคคล %s ถูกใช้โดยมากกว่าหนึ่งคน" % ", ".join(shared)
                    why.append("รหัสบุคคล %s ของผู้ส่งหรือผู้ปิด Handoff PM-TC รอบล่าสุด (%s) ถูกลงทะเบียนโดยมากกว่าหนึ่งอีเมล "
                               "จึงยืนยันไม่ได้ว่าคนใดเป็นผู้ส่งและผู้ปิดคำสั่ง Deploy ให้ PM ตัวจริงลงทะเบียนใหม่ด้วยรหัสที่ไม่ซ้ำใคร "
                               "(register --code <รหัสใหม่>) แล้วส่ง PM-TC รอบใหม่และปิดเมื่อ Deploy เสร็จ" % (", ".join(shared), h["name"]))
                if tz_problem and (not h.get("closed_tz") or any(not g.get("sent_tz", True) for g in hs)):
                    other = other or "อ่านเขตเวลาของโครงการไม่ได้"
                    why.append("%s และ Handoff ของรหัสงานนี้มีเวลาที่ไม่ระบุ UTC offset จึงเรียงลำดับเวลาไม่ได้แน่นอน "
                               "ให้รอซิงก์เสร็จหรือแก้ไฟล์ nsteam.json แล้วรันคำสั่ง dashboard อีกครั้ง" % tz_problem)
                if why:
                    s["stage_note"] = "ยังไม่รับรองว่า เสร็จ: " + ("ระบุรอบ Deploy ล่าสุดไม่ได้" if newer or unsure else other or "ไม่มีเวลาปิดที่ยืนยันได้")
                    warns.append("%s: ยังไม่รับรองว่างานเป็น เสร็จ จึงแสดงขั้น Deploy | %s" % (wid, " | ".join(why)))
                else:
                    pos.add(8)
                    s.update({"stage": "DONE", "holder": "", "holder_since": "", "stage_since": when(h["closed_at"])[:10]})
        s["evidence"] = sorted(pos)
    # 0.7.0, for the page only: the stages the work went through, each with the date it was entered. The dates
    # are the dates the handoffs were sent (DONE: the date the PM closed the last PM-TC; HOLD, CANCELLED and the
    # way back: the date the PM set it), never anything else.
    # Days on hold are a stay of their own. While work is on hold (or cancelled) a handoff moves no stay: the
    # stage the handoffs give is entered on the day the PM lets the work go on, so a stage never counts the
    # days the work was put aside.
    marks = [(g["sent_at"], TYPE_STAGE[g["type"]], when(g["sent"])[:10]) for g in gates]
    if s["stage"] == "DONE":
        marks.append((gates[-1].get("closed_abs"), "DONE", s["stage_since"]))
    todo = list(sets if sets is not None else ([dict(stage_set, abs="")] if stage_set else []))
    log, auto, off = [("FC_SPEC", since)], "FC_SPEC", ""

    def pm_sets(until):
        nonlocal off
        while todo:
            t = parse_at(todo[0].get("abs"))
            # a set without a moment that can be read (or after the last handoff) comes after the handoffs
            if until is not None and (t is None or t >= until):
                break
            x = todo.pop(0)
            if x["value"] in ("HOLD", "CANCELLED"):
                off = x["value"]
                log.append((off, x["at"][:10]))
            elif off:
                off = ""
                log.append((auto, x["at"][:10]))
    for t, key, day in marks:
        if t is not None:
            pm_sets(t)
        auto = key
        if not off:
            log.append((key, day))
    pm_sets(None)
    if stage_set and stage_set["value"] in ("HOLD", "CANCELLED"):
        s.update({"stage": stage_set["value"], "stage_source": "manual", "stage_since": stage_set["at"][:10]})
    s["stage_log"] = stage_log(log)
    return s, warns


def _day(v):
    """The date at the start of a stamp ('2026-12-01 09:00', '2026-12-01T09:00:00+07:00'), or None."""
    try:
        return dt.date.fromisoformat(str(v)[:10])
    except ValueError:
        return None


def stage_log(steps: list) -> list:
    """[(stage key, date entered)] in the order things happened -> [{"stage", "pos", "from", "to", "days"}].
    Two entries in a row for the same stage are one stay. "to" and "days" are empty ("" and None) for the last
    entry: the work is still there, and how long depends on the day the page is read. A stay whose dates
    cannot be read, or that ends before it starts (clocks differ), counts 0 days. Nothing here reads the clock."""
    rows = []
    for key, since in steps:
        if rows and rows[-1]["stage"] == key:
            continue
        rows.append({"stage": key, "pos": STAGE_INFO[key][1], "from": since or "", "to": "", "days": None})
    for a, b in zip(rows, rows[1:]):
        x, y = _day(a["from"]), _day(b["from"])
        a["to"] = b["from"]
        a["days"] = max(0, (y - x).days) if x and y else 0
    return rows


def issue_trend(works: list, asof: dt.date, weeks: int = TREND_WEEKS) -> dict:
    """Issues opened and closed per week, and how many were open 7 days before asof. Read from the history of
    each issue, not from its present state:
    - opened: the issue was raised in the week;
    - closed: the issue was closed in the week, whatever happened to it later. An issue that was opened again
      and closed again counts again in the week of the new close; two closes of one issue inside one week are
      one issue closed that week (the number is the number of issues the week's list shows);
    - open on a day: raised on or before that day, and not closed at the end of it (a close that was opened
      again on or before that day does not count: a reopened issue is open).
    The weeks are 7-day windows that end on asof, oldest first. The same works and the same asof always give
    the same answer. Days are the days of the writer's clock, as everywhere on the page."""
    spans = []      # (day raised, [(day closed, day opened again or None)])
    for w in works:
        for i in w["issues"]:
            r = _day(i.get("raised_at"))
            if r is None:
                continue
            closes = i.get("closes")
            if closes is None:      # an issue without its history: the close that stands is all there is
                closes = [[i.get("closed_at"), ""]] if i.get("status") == ISSUE_CLOSED else []
            spans.append((r, [(c, _day(o)) for c, o in ((_day(x[0]), x[1]) for x in closes) if c is not None]))

    def open_on(day):
        return sum(1 for r, cs in spans if r <= day and not any(c <= day and (o is None or o > day) for c, o in cs))
    out_weeks = []
    for k in range(weeks - 1, -1, -1):
        end = asof - dt.timedelta(days=7 * k)
        start = end - dt.timedelta(days=6)
        out_weeks.append({"from": start.isoformat(), "to": end.isoformat(),
                          "opened": sum(1 for r, _ in spans if start <= r <= end),
                          "closed": sum(1 for _, cs in spans if any(start <= c <= end for c, _ in cs))})
    return {"asof": asof.isoformat(), "weeks": out_weeks, "open_asof": open_on(asof),
            "open_7d_ago": open_on(asof - dt.timedelta(days=7))}


def load_tracker(proj: Path) -> dict:
    """Everything the tracker folder says, folded, once per command:
    {"works": [work items sorted by ID, each with its derived stage], "warnings": [...], "old": [0.5.x file
    names, not used], "broken": [{"id", "file", "reason"}] (work folders that could not be listed, or of which
    no event file could be read), "fatal": reason when _claude/tracker/ itself could not be listed}."""
    key = (str(proj), "tracker")
    if key in _CACHE:
        return _CACHE[key]
    team = load_team(proj)
    roles_at = role_lookup(proj, team)

    def is_pm(code, t):
        return "PM" in (roles_at(code, t) or ())
    items, bad = load_handoffs(proj)
    by_work = handoffs_by_work(items)
    sc = scan_tracker(proj)
    ts = team_state(proj)
    # dirs: what the listing showed for each work ID (a writer compares it with what it finds under its lock)
    # sure: False when something that decides what the page shows could not be read or was left out
    view = {"works": [], "warnings": list(sc["warnings"]) + list(ts["warnings"]), "old": sc["old"], "broken": [],
            "fatal": sc["fatal"], "missing": sc["missing"], "team_problem": ts["problem"], "sure": True,
            "dirs": {k: [nfc(q.name) for q in v] for k, v in sc["dirs"].items()}}
    if ts["problem"]:
        view["warnings"].append("ยืนยันรายชื่อสมาชิกไม่ได้: %s รายการของคนที่ยังยืนยันไม่ได้จะไม่ถูกนับจนกว่าจะอ่านได้ (ไฟล์ข้อมูลอยู่ครบ)" % ts["problem"])
    tz_problem = project_tz_state(proj)[1]
    if tz_problem:
        view["warnings"].append("%s จึงใช้ %s กับเวลาที่ไม่ระบุ UTC offset ไปก่อน และยังไม่รับรองว่างานเป็น เสร็จ จากเวลาเหล่านั้น"
                                % (tz_problem, DEFAULT_TZ))
    for wid, name, why in sc["unreadable"].values():
        if wid.casefold() not in sc["dirs"]:
            view["broken"].append({"id": wid, "file": name + "/", "reason": why + " ให้รอซิงก์เสร็จแล้วรันคำสั่ง dashboard อีกครั้ง"})
    for name in sc["old"]:
        view["warnings"].append("ไฟล์ติดตามรูปแบบเก่าของรุ่น 0.5.x ไม่รองรับในรุ่นนี้ จึงไม่ถูกนับ (ไม่ถูกลบและไม่ถูกแก้): _claude/tracker/%s "
                                "ให้บันทึกรหัสงานนี้ใหม่ด้วย track new" % name)
    for paths in sc["dirs"].values():
        main = next((p for p in paths if dir_work_id(p.name) == nfc(p.name)), None)
        wid = nfc(main.name) if main else dir_work_id(paths[0].name)
        w = fold_work(wid, paths, team, roles_at)
        view["warnings"] += w["warnings"]
        if not w["listed"] or w["unread"] or (w["left_out"] and ts["problem"]):
            view["sure"] = False
        if not w["files"] and (not w["listed"] or w["unread"]):
            # the tracker of this work ID is there but nothing of it could be read: it is not "untracked"
            reason = w["warnings"][-1] if not w["listed"] else \
                "อ่านไฟล์ข้อมูลของรหัสงานนี้ไม่ได้เลย (%d ไฟล์) ให้รอซิงก์เสร็จแล้วรันคำสั่ง dashboard อีกครั้ง" % len(w["unread"])
            view["broken"].append({"id": wid, "file": nfc(paths[0].name) + "/", "reason": reason})
            continue
        if not w["history"] and not w["files"]:
            continue        # an empty folder is not a work item yet
        s, ws = derive_stage(wid, w["created"].get("at", "")[:10], w["stage_set"], by_work.get(wid.casefold(), []),
                             is_pm, unsure_handoffs(items, bad, wid), tz_problem,
                             lambda code: nfc(code).strip().casefold() in ts["contested"], w["stage_sets"])
        w.update(s)
        view["warnings"] += ws
        view["works"].append(w)
    view["works"].sort(key=lambda w: natural_key(w["id"]))
    if view["fatal"] or view["broken"] or ts["problem"]:
        view["sure"] = False
    _CACHE[key] = view
    return view


def find_work(proj: Path, wid: str):
    check_raw_id(wid)
    wid = clean_work(wid)
    return next((w for w in load_tracker(proj)["works"] if same(w["id"], wid)), None)


def get_work(proj: Path, wid: str) -> dict:
    w = find_work(proj, wid)
    if w is None:
        wid = clean_work(wid)
        view = load_tracker(proj)
        if view["fatal"]:
            raise Fail("%s จึงยังไม่รู้ว่า %s มีข้อมูลติดตามหรือไม่ ให้รอซิงก์เสร็จแล้วลองใหม่" % (view["fatal"], wid))
        b = next((b for b in load_tracker(proj)["broken"] if same(b["id"], wid)), None)
        if b:
            raise Fail("อ่านโฟลเดอร์ติดตามของ %s ไม่ได้ในตอนนี้ (%s) ให้รอซิงก์เสร็จแล้วลองใหม่" % (wid, b["reason"]))
        raise Fail("ยังไม่มีข้อมูลติดตามของ %s ให้สร้างด้วย track new %s --title \"<ชื่องานจาก Requirement Log>\"" % (wid, wid))
    return w


def find_issue(proj: Path, issue_id: str):
    check_raw_id(issue_id, "รหัส Issue")
    iid = clean_work(issue_id)
    m = ISSUE_ID_RE.match(iid)
    if not m:
        raise Fail("รหัส Issue ต้องเป็น <รหัสงาน>-<รหัสผู้แจ้ง>-<เลข> เช่น REQ-001-SRP-02")
    w = get_work(proj, m.group(1))
    for i in w["issues"]:
        if same(i["id"], iid):
            return w, i
    raise Fail("ไม่พบ Issue %s ใน %s (มี: %s)" % (iid, w["id"], ", ".join(i["id"] for i in w["issues"]) or "ยังไม่มี"))


# ---------------------------------------------------------------- tracker: writing

def replace_file(path: Path, data: bytes) -> None:
    """Write the complete new content next to the file, then rename it over the file. Raises OSError; the file
    that was there stays whole until the rename."""
    tmp = path.with_name(".%s.nsteam-tmp%d" % (path.name, os.getpid()))
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        _write_all(tmp, data)
        for attempt in range(5):
            try:
                os.replace(str(tmp), str(path))
                clear_stale_temps(path)
                break
            except PermissionError:     # Windows: the sync client holds the file for a moment
                if attempt == 4:
                    raise
                time.sleep(0.2)
    finally:
        try:
            tmp.unlink()
        except OSError:
            pass


def own_paths(proj: Path, wid: str, code: str, mid: str):
    """(file this machine appends to for this person, [every event file of this person for the work ID: the
    files of all machines, a file of 0.6.0 without a machine id, and sync-conflict copies]).
    The folder and the file keep the spelling they already have on disk.

    Raises Fail when anything on the way cannot be listed. A writer that does not know what is on disk must not
    write: it would start from nothing and replace the file that is there."""
    root = tracker_dir(proj)
    keep = "จึงยังไม่บันทึก ไฟล์เดิมไม่ถูกแตะ ให้รอซิงก์เสร็จแล้วรันคำสั่งเดิมอีกครั้ง"
    try:
        entries = list(os.scandir(root))
    except FileNotFoundError:
        entries = []        # whether that means "new" is for the caller to say: it knows what was there before
    except OSError as e:
        raise Fail("อ่านรายชื่อใน _claude/tracker/ ไม่ได้ (%s) %s" % (e.strerror or type(e).__name__, keep))
    dirs = []
    for e in entries:
        name = nfc(e.name)
        if name.startswith(".") or ".nsteam-tmp" in name or not same(dir_work_id(name), wid):
            continue
        try:
            is_dir = e.is_dir()
        except OSError as x:
            raise Fail("ตรวจ _claude/tracker/%s ไม่ได้ (%s) %s" % (name, x.strerror or type(x).__name__, keep))
        if is_dir:
            dirs.append(Path(e.path))
    main_dir = next((d for d in dirs if same(d.name, wid)), None) or root / wid
    fname = "%s@%s.jsonl" % (code, mid)
    mine, main = [], None
    for d in dirs:
        try:
            names = [e.name for e in os.scandir(d) if is_event_file(nfc(e.name))]
        except OSError as e:
            raise Fail("อ่านโฟลเดอร์ _claude/tracker/%s/ ไม่ได้ (%s) %s" % (d.name, e.strerror or type(e).__name__, keep))
        for n in names:
            if same(split_event_name(Path(n).stem)[0], code):
                mine.append(d / n)
                if d == main_dir and same(n, fname):
                    main = d / n
    path = main or main_dir / fname
    if main is None and os.path.lexists(str(path)):
        raise Fail("ไฟล์ _claude/tracker/%s/%s มีอยู่แต่ไม่อยู่ในรายชื่อที่อ่านได้ %s" % (main_dir.name, fname, keep))
    return path, mine, dirs


def append_events(proj: Path, me: dict, agent: str | None, wid: str, payloads: list, guard=None) -> list:
    """Append events to the file of this person AND this machine for the work ID, and return them as written.

    Under a lock of the operating system that only this machine sees (Claude and Codex of one person, or two
    commands at once): list the folder, read the own files, add the lines, write a temp file in the same
    folder, rename it over the own file. No other person's and no other machine's file is opened for writing.
    - Nothing is written unless everything was read: a listing or a file of this person that cannot be read
      stops the command and leaves every file as it is.
    - An issue.add payload with "issue": None gets the next number of this person for this work ID, counted
      over every file of this person: all machines, files of 0.6.0 and sync-conflict copies.
    - "at" is the real time of this machine's clock. "seq" is written only when the order must differ from it:
      an event never sorts before one this command has seen for the work ID (own files under the lock,
      everybody's files from the fold), also when clocks differ or several events fall into one second.
    - Something that was there when the command started and is gone under the lock (the tracker folder, the
      folder of the work ID, a file of this person) stops the command as well: a folder that a sync client
      moved away for a moment is not a new work item. Only a work ID that had no folder and no file of this
      person in the first reading starts a new file.
    - guard(events of this machine in EVERY file of this person: own file, sync copies, a file of 0.6.0; now)
      may raise Fail under the lock, before anything is written (used to refuse a repeated command)."""
    code = me["code"]
    for label, v in (("รหัสบุคคล", code), ("รหัสงาน", wid)):
        bad = name_problem(v)
        if bad:
            raise Fail("%s %s ใช้เป็นชื่อไฟล์ไม่ได้ จึงยังไม่บันทึก: %s" % (label, v, bad))
    mid = machine_id()
    # the first reading of this command: what the fold saw says what must still be there under the lock
    view = load_tracker(proj)
    if view["fatal"]:
        raise Fail("%s จึงยังไม่บันทึก ไฟล์เดิมไม่ถูกแตะ ให้รอซิงก์เสร็จแล้วรันคำสั่งเดิมอีกครั้ง" % view["fatal"])
    w = find_work(proj, wid)
    wid = w["id"] if w else wid
    seen_at = w["last_at"] if w else None
    had_root = not view["missing"]
    had_dirs = view["dirs"].get(wid.casefold(), [])
    had_files = [f for f in (w["files"] + w["unread"] if w else []) if same(split_event_name(Path(f).stem)[0], code)]
    gone = "จึงยังไม่บันทึก เพื่อไม่ให้เริ่มไฟล์ใหม่ทับประวัติเดิม (โฟลเดอร์อาจถูกย้ายชั่วคราวหรือยังซิงก์ไม่เสร็จ) ไฟล์ที่มีอยู่ไม่ถูกแตะ ให้รอซิงก์เสร็จแล้วรันคำสั่งเดิมอีกครั้ง"
    with local_lock(proj, "track\n%s\n%s" % (wid, code)):
        path, mine, dirs = own_paths(proj, wid, code, mid)
        if had_root and not os.path.isdir(str(tracker_dir(proj))):
            raise Fail("โฟลเดอร์ _claude/tracker/ ที่มีอยู่ตอนเริ่มคำสั่งหายไประหว่างทำงาน %s" % gone)
        now_dirs = {nfc(d.name) for d in dirs}
        for name in had_dirs:
            if name not in now_dirs:
                raise Fail("โฟลเดอร์ _claude/tracker/%s/ ที่มีอยู่ตอนเริ่มคำสั่งหายไประหว่างทำงาน %s" % (name, gone))
        now_files = {"_claude/tracker/%s/%s" % (nfc(q.parent.name), nfc(q.name)) for q in mine}
        for rel in had_files:
            if rel not in now_files:
                raise Fail("ไฟล์ของคุณ %s ที่มีอยู่ตอนเริ่มคำสั่งหายไประหว่างทำงาน %s" % (rel, gone))
        old, own, nn = b"", {}, 0
        for p in mine:
            try:
                raw = p.read_bytes()
            except OSError as e:
                raise Fail("อ่านไฟล์ของคุณ _claude/tracker/%s/%s ไม่ได้ (%s) จึงยังไม่บันทึก เพื่อไม่ให้ข้อมูลเดิมหาย "
                           "ให้รอซิงก์เสร็จแล้วรันคำสั่งเดิมอีกครั้ง" % (p.parent.name, p.name, e.strerror or type(e).__name__))
            got = [ev for _, ev in parse_events(raw, p.name)[0]]
            if p == path:
                old = raw
            file_mid = split_event_name(Path(p.name).stem)[1]
            for ev in got:
                # written by this machine: the file of this machine and its sync copies, and lines that name
                # this machine or no machine at all (a file of 0.6.0)
                if file_mid == mid or ev.get("machine", mid) == mid:
                    own.setdefault(ev["id"], ev)
            for ev in got:
                t = parse_at(ev.get("seq") or ev["at"])
                if seen_at is None or t > seen_at:
                    seen_at = t
                m = ISSUE_ID_RE.match(ev["issue"]) if ev["kind"] == "issue.add" and isinstance(ev.get("issue"), str) else None
                if m:
                    nn = max(nn, int(m.group(3)))
        at = now_aware()
        if guard:
            guard(list(own.values()), at)
        seq = at
        if seen_at is not None and seq <= seen_at:
            seq = seen_at.astimezone(at.tzinfo) + dt.timedelta(seconds=1)
        moved = (seq - at).total_seconds()
        events, lines = [], []
        for n, payload in enumerate(payloads):
            ev = {"v": EVENT_V, "id": str(uuid.uuid4()), "at": at.isoformat(timespec="seconds")}
            if moved or n:
                ev["seq"] = (seq + dt.timedelta(seconds=n)).isoformat(timespec="seconds")
            ev.update({"by": code, "machine": mid, "agent": agent or "unknown", "work": wid})
            ev.update(payload)
            if ev["kind"] == "issue.add" and ev.get("issue") is None:
                nn += 1
                ev["issue"] = "%s-%s-%02d" % (wid, code, nn)
            events.append(ev)
            lines.append(json.dumps(ev, ensure_ascii=False, separators=(",", ":")))
        if old and not old.endswith(b"\n"):
            old += b"\n"        # a line that was cut off stays as it is; the new event starts on a line of its own
        try:
            replace_file(path, old + ("\n".join(lines) + "\n").encode("utf-8"))
        except OSError as e:
            raise Fail("เขียนไฟล์ _claude/tracker/%s/%s ไม่สำเร็จ (%s) ไฟล์เดิมยังอยู่ครบ ให้รันคำสั่งเดิมอีกครั้ง"
                       % (path.parent.name, path.name, e))
    forget(proj, "tracker")
    if moved > CLOCK_SLACK:
        out("คำเตือน: รายการนี้ถูกจัดลำดับหลังเวลาจริงของเครื่องนี้ %d นาที เพราะในรหัสงาน %s มีรายการที่ลงเวลาล้ำหน้านาฬิกาของเครื่องนี้ "
            "เวลาที่แสดงยังเป็นเวลาจริงของเครื่องนี้ ให้ตรวจนาฬิกาของเครื่องนี้และของเครื่องที่ลงเวลาล้ำหน้า" % (round(moved / 60), wid))
    return events


def no_repeat(w: dict, typ: str, title: str):
    """Guard for issue add: the same issue (type and title) written from this machine within the last two
    minutes is a command that was run twice, for example after an error message about the page."""
    def guard(own, at):
        for ev in sorted(own, key=event_order, reverse=True):
            if ev["kind"] == "issue.add" and ev.get("type") == typ and isinstance(ev.get("title"), str) \
                    and same(clean_line(ev["title"]), title) \
                    and abs((at - parse_at(ev["at"])).total_seconds()) <= DUP_WINDOW:
                shown_id = next((i["id"] for i in w["issues"] if i["key"] == ev["id"]), ev.get("issue"))
                raise Fail("มี Issue นี้แล้ว: %s (บันทึกจากเครื่องนี้เมื่อ %s ชื่อและประเภทเดียวกัน) จึงไม่เพิ่มซ้ำ ข้อมูลอยู่ครบ "
                           "ถ้าหน้า Dashboard ยังไม่แสดง ให้รันเฉพาะคำสั่ง dashboard | ถ้าตั้งใจเพิ่มอีกรายการที่ชื่อเดียวกันจริง ให้เพิ่ม --force"
                           % (shown_id, shown(ev["at"])))
    return guard


def text_guard(*texts) -> bool:
    """Scan user text before it is written. True = refuse (looks like a secret)."""
    hits = scan_text("\n".join(t for t in texts if t))
    if any(h["level"] == "SECRET" for h in hits):
        out("ยังไม่บันทึก: ข้อความมีส่วนที่คล้ายความลับ")
        print_hits([h for h in hits if h["level"] == "SECRET"])
        out("ให้ตัดส่วนนั้นออกแล้วรันคำสั่งอีกครั้ง ห้ามเก็บรหัสผ่าน Token หรือ Key ใน _claude/")
        return True
    if hits:
        out("คำเตือน: ข้อความมีเรื่องเงิน ราคา หรือ Man-day ซึ่งห้ามอยู่ใน _claude/ ยกเว้นเป็นข้อมูลทดสอบ ให้ถามผู้ใช้")
        print_hits(hits)
    return False


def parse_due(v: str | None):
    """None = not given, '' = clear, else ISO date."""
    if v is None:
        return None
    v = v.strip()
    if v.lower() in ("", "-", "none", "clear", "ไม่มี"):
        return ""
    try:
        return dt.date.fromisoformat(v).isoformat()
    except ValueError:
        raise Fail("วันที่ต้องเป็นรูปแบบ YYYY-MM-DD เช่น 2026-12-20 (ใช้ - เพื่อล้างค่า)")


def resolve_person(team, v: str) -> str:
    v = clean_line(v, 20)
    if v.upper() in ROLES:
        return v.upper()
    m = member_by_code(team, v)
    if not m:
        raise Fail("ไม่พบ %s ใน TEAM.md ใช้รหัสบุคคล (%s) หรือบทบาท FC TC DEV PM"
                   % (v, ", ".join(x["code"] for x in team) or "ยังไม่มี"))
    return m["code"]


def is_mine(who: str, me: dict) -> bool:
    return bool(who) and (same(who, me["code"]) or who.upper() in me["roles"])


def stage_label(key: str) -> str:
    return STAGE_INFO.get(key, (key, 0, key, ""))[2]


def is_overdue(due: str) -> bool:
    return bool(due) and due < now().date().isoformat()


def open_issues(w: dict) -> list:
    return [i for i in w["issues"] if i.get("status") != ISSUE_CLOSED]


def untracked_works(items, taken) -> list:
    """Work IDs seen in handoffs that have no tracker folder at all (taken = IDs in lower case)."""
    seen = {}
    for h in items:
        if h["work"] != "-" and h["work"].casefold() not in taken:
            seen.setdefault(h["work"].casefold(), h["work"])
    return sorted(seen.values(), key=natural_key)


def tracker_ids(view: dict) -> set:
    return {w["id"].casefold() for w in view["works"]} | {b["id"].casefold() for b in view["broken"]}


# ---------------------------------------------------------------- dashboard

def disk_rel(proj: Path, rel: str):
    """Return (path as spelled on disk, exists). Thai names may be stored NFC or NFD by the sync client."""
    cur, parts, ok = proj, [], True
    for seg in [s for s in rel.split("/") if s]:
        hit = None
        if ok:
            try:
                hit = next((e.name for e in os.scandir(cur) if nfc(e.name) == nfc(seg)), None)
            except OSError:
                hit = None
        if hit is None:
            ok = False
            parts.append(seg)
        else:
            parts.append(hit)
            cur = cur / hit
    return "/".join(parts), ok


def url_path(rel: str, up: bool = True) -> str:
    """Relative URL from _claude/DASHBOARD.html. Spaces and Thai are percent-encoded per segment."""
    from urllib.parse import quote
    return ("../" if up else "") + "/".join(quote(s, safe="") for s in rel.split("/") if s)


def newer_version(proj: Path, rel: str) -> str:
    """Name of a later VxxRyy file of the same family in the same folder, or ''."""
    p = Path(rel)
    m = VER_RE.search(p.name)
    if not m:
        return ""
    mine, best = (int(m.group(1)), int(m.group(2))), ""
    try:
        names = [nfc(e.name) for e in os.scandir(proj / p.parent) if e.is_file()]
    except OSError:
        return ""
    for n in names:
        q = Path(p.parent) / n
        mm = VER_RE.search(n)
        if mm and family_key(q) == family_key(Path(p.parent) / nfc(p.name)) and not n.startswith("~$"):
            v = (int(mm.group(1)), int(mm.group(2)))
            if v > mine:
                mine, best = v, n
    return best


def dashboard_conflicts(proj: Path) -> list:
    """Sync-conflict copies of the generated dashboard. They carry no information of their own. Only a name
    that is certainly such a copy counts (DASH_COPY_RE, the whole name): these files get deleted."""
    c = proj / "_claude"
    try:
        return sorted(p for p in c.iterdir() if DASH_COPY_RE.fullmatch(nfc(p.name)) and p.is_file())
    except OSError:
        return []


def handoff_view(h: dict) -> dict:
    return {"name": h["name"], "href": url_path("handoff/" + h["path"].name, up=False),
            "at": when(h["sent"])[:16], "ts": int(h["sent_at"].timestamp()), "type": h["type"], "from": h["from"], "to": h["to"],
            "to_role": bool(h["to_role"]), "status": h["eff"], "ack": h["ack"] or "", "topic": h["topic"],
            "accepted_by": h["claimer"] or "", "accepted_at": when(h["accepted_at"])[:16] if h["accepted_at"] else "",
            # only a close time that the file itself records is shown
            "closed_at": when(h["closed_at"])[:16] if h["closed_at"] else "",
            "missing": "%d/%d" % (len(h["missing"]), h["total"]) if h["total"] else ""}


def build_dashboard_data(proj: Path, asof: str | None = None) -> dict:
    """What the page shows. asof (YYYY-MM-DD) is the day the weekly figures end on; the default is today
    (NSTEAM_NOW). Everything else is the fold and does not read the clock."""
    day = (_day(asof) if asof else None) or now().date()
    items, bad_handoffs = load_handoffs(proj)
    view = load_tracker(proj)
    by_work = handoffs_by_work(items)
    team = [{"code": m["code"], "name": m["name"], "roles": m["roles"]} for m in load_team(proj)]
    out_works = []
    for w in view["works"]:
        hs = by_work.get(w["id"].casefold(), [])
        main = [h for h in hs if h["type"] != "REPLY"]
        d = {k: w.get(k, "") for k in ("id", "title", "module", "type", "priority", "owner", "stage", "stage_source",
                                        "holder", "stage_since", "holder_since", "due", "note", "stage_note")}
        d["created"], d["updated"] = w["created"], w["updated"]
        d["topic"] = main[-1]["topic"] if main else ""
        d["evidence"] = w["evidence"]
        d["stage_log"] = w["stage_log"]
        d["issues"] = [{k: v for k, v in i.items() if k != "key"} for i in w["issues"]]
        d["objects"] = w["objects"]
        d["docs"] = []
        for doc in w["docs"]:
            real, exists = disk_rel(proj, doc["path"])
            d["docs"].append({"kind": doc["kind"], "label": doc["label"], "path": doc["path"], "href": url_path(real),
                              "exists": exists, "newer": newer_version(proj, doc["path"]) if exists else ""})
        d["handoffs"] = [handoff_view(h) for h in hs]
        d["history"] = w["history"][-40:]
        d["conflicts"] = w["copies"]        # already counted in: shown for information only
        out_works.append(d)
    broken = []
    for b in view["broken"]:
        hs = by_work.get(b["id"].casefold(), [])
        broken.append(dict(b, handoffs=len(hs), list=[handoff_view(h) for h in hs]))
    warns = list(view["warnings"])
    warns += ["Handoff ที่อ่านไม่ได้หรือชื่อไฟล์ไม่ตรงรูปแบบ จึงไม่ถูกนับในหน้านี้: _claude/handoff/%s" % b
              for b in bad_handoffs]
    steps = []
    for k, pos, lab, role in STAGES:
        if pos and pos > len(steps):
            name = STEP_NAMES.get(pos, (lab, role))
            steps.append({"pos": pos, "label": name[0], "role": name[1]})
    return {
        "schema": DASH_SCHEMA, "kind": "nsteam-dashboard",
        "project": {"name": project_config(proj).get("name") or proj.name, "folder": proj.name},
        "stages": [{"key": k, "pos": pos, "label": lab, "role": role} for k, pos, lab, role in STAGES],
        "steps": steps,
        "issue_types": ISSUE_TYPES, "issue_status": dict(ISSUE_OPEN, closed="ปิด"),
        "team": team, "works": out_works,
        # derived for the charts, read-only (0.7.0)
        "trend": issue_trend(out_works, day),
        "untracked": [{"id": u, "handoffs": len(by_work.get(u.casefold(), [])),
                       "list": [handoff_view(h) for h in by_work.get(u.casefold(), [])]}
                      for u in untracked_works(items, tracker_ids(view))],
        # work IDs whose tracker folder exists but could not be listed: their handoffs still have to be chased
        "broken": broken,
        "problems": {"trackers": [{"name": b["file"], "reason": b["reason"]} for b in view["broken"]]
                     + [{"name": n, "reason": "รูปแบบเก่าของรุ่น 0.5.x"} for n in view["old"]],
                     "handoffs": bad_handoffs},
        "warnings": [x for x in warns if not x.startswith(SYNC_NOTE)],
        "notes": [x[len(SYNC_NOTE):] for x in warns if x.startswith(SYNC_NOTE)],
    }


def render_dashboard(data: dict) -> str:
    import html
    # "<" never appears raw inside the JSON block, so no data can close the script element.
    values = {"TITLE": html.escape(data["project"]["name"]), "GENERATED": stamp(),
              "DATA": json.dumps(data, ensure_ascii=False, indent=1).replace("<", "\\u003c")}
    # One pass over the template: text that was put in is never looked at again, so a project name that
    # contains {{DATA}} stays the literal text it is.
    return re.sub(r"\{\{(TITLE|GENERATED|DATA)\}\}", lambda m: values[m.group(1)], template("dashboard.html"))


def write_dashboard(proj: Path):
    """Rebuild _claude/DASHBOARD.html. Returns (changed, [conflict copies removed])."""
    removed = []
    for p in dashboard_conflicts(proj):
        try:
            p.unlink()
            removed.append(p.name)
        except OSError:
            pass
    text = render_dashboard(build_dashboard_data(proj))
    p = proj / "_claude" / DASH_NAME

    def strip(t):
        return DASH_STAMP_RE.sub("", t)
    if p.exists():
        try:
            if strip(read_text(p)) == strip(text):
                return False, removed
        except (OSError, UnicodeDecodeError):
            pass
    atomic_write(p, text)
    return True, removed


def page_counts(p: Path):
    """(work IDs, issues, handoffs) the page on disk shows; None when there is no page; False when a page is
    there but cannot be read (held by the sync client, not arrived completely)."""
    if not os.path.lexists(str(p)):
        return None
    try:
        m = re.search(r'<script type="application/json" id="nsteam-data">(.*?)</script>', read_text(p), re.S)
        data = json.loads(m.group(1))
        works = data["works"]
        hand = sum(len(w.get("handoffs", [])) for w in works)
        for part in ("untracked", "broken"):
            hand += sum(max(len(u.get("list") or []), int(u.get("handoffs") or 0)) for u in data.get(part) or [])
        return len(works), sum(len(w.get("issues", [])) for w in works), hand
    except (OSError, ValueError, KeyError, TypeError, AttributeError, UnicodeDecodeError):
        return False


HANDOFF_REF_RE = re.compile(r"\d{8}-\d{4}_[^\s|/\\]+ถึง[^\s|/\\]+\.md")


def had_handoffs(proj: Path, view: dict, had) -> str:
    """What says that this project has had handoffs, '' when nothing does. Asked only when _claude/handoff/
    could not be listed. Cheap signs, in this order:
    - the page on disk shows handoffs (had = page_counts of it), or is there but cannot be read (then nobody
      can say that it shows none),
    - _claude/BOARD.md names a handoff file, or is there but cannot be read,
    - the tracker names a handoff file (source or note of an issue, a document path)."""
    if had is False:
        return "อ่านหน้าเดิมไม่ได้ จึงยืนยันไม่ได้ว่าหน้าเดิมไม่มี Handoff"
    if had and had[2]:
        return "หน้าเดิมแสดง Handoff %d ใบ" % had[2]
    board = proj / "_claude" / "BOARD.md"
    if os.path.lexists(str(board)):
        try:
            if HANDOFF_REF_RE.search(nfc(read_text(board))):
                return "BOARD.md แสดง Handoff อยู่"
        except (OSError, UnicodeDecodeError):
            return "อ่าน BOARD.md ไม่ได้ จึงยืนยันไม่ได้ว่าไม่เคยมี Handoff"
    for w in view["works"]:
        texts = [d.get("path", "") for d in w["docs"]]
        for i in w["issues"]:
            texts += [i.get("source", ""), i.get("detail", "")] + [x.get("text", "") for x in i.get("notes", [])]
        if any("_claude/handoff/" in t or HANDOFF_REF_RE.search(t) for t in texts if isinstance(t, str)):
            return "ข้อมูลติดตามของ %s อ้างถึงไฟล์ Handoff" % w["id"]
    return ""


def page_work_count(p: Path):
    """How many work IDs the page that is on disk shows. None when there is no page or it cannot be read."""
    got = page_counts(p)
    return got[0] if got else None


def publish(proj: Path, accept_empty: bool = False, quiet: bool = False) -> bool:
    """Rebuild the page. Every tracker and handoff change ends here. The page has a lock of its own on this
    machine; under it everything is read again from disk, the page is built and put in place, so the page
    written last is never an older picture.
    NOTHING is written, the page that exists stays and the user is told, when
    - the lock cannot be taken,
    - the tracker folder cannot be listed,
    - membership cannot be confirmed (TEAM.md is missing or cannot be read, or a sync copy of it or a file of
      the register log cannot be read): the events of everybody who cannot be confirmed would vanish from the page,
    - the handoffs cannot be confirmed (_claude/handoff/ is missing or cannot be listed) in a project that has
      had handoffs (see had_handoffs): the waiting handoffs would vanish from the page,
    - the new page would show no work ID, or no issue, although the page on disk shows some, or
    - the new page would show no work ID, or no issue, and the page on disk cannot be read, unless everything
      was read without a gap and the tracker folder is really there.
    accept_empty says the work really is gone (or the membership really is as read).
    Returns True when the page is up to date. quiet = say nothing when nothing changed."""
    keep = "DASHBOARD: ยังไม่ได้เขียนหน้าใหม่ หน้าเดิมยังอยู่ครบ "
    try:
        lock = lock_acquire(proj, DASH_NAME)
    except Fail as e:
        out(keep + "ข้อมูลที่บันทึกแล้วไม่หาย ให้รันคำสั่ง dashboard อีกครั้งภายหลัง | สาเหตุ: %s" % e)
        return False
    try:
        forget(proj)
        view = load_tracker(proj)
        if view["fatal"]:
            out(keep + "เพราะ%s ให้รอซิงก์เสร็จแล้วรันคำสั่ง dashboard อีกครั้ง" % view["fatal"])
            return False
        page = proj / "_claude" / DASH_NAME
        if not accept_empty:
            if view["team_problem"]:
                out(keep + "เพราะยืนยันรายชื่อสมาชิกไม่ได้: %s ถ้าเขียนหน้าตอนนี้ Issue ของคนที่ยังยืนยันไม่ได้จะหายจากหน้า "
                    "ให้รอซิงก์เสร็จแล้วรันคำสั่ง dashboard อีกครั้ง (ถ้าตั้งใจให้เป็นเช่นนี้จริง ให้รัน dashboard --accept-empty)" % view["team_problem"])
                return False
            n_works, n_issues = len(view["works"]), sum(len(w["issues"]) for w in view["works"])
            had = page_counts(page)
            lost = handoff_problem(proj)
            sign = had_handoffs(proj, view, had) if lost else ""
            if sign:
                out(keep + "เพราะยืนยัน Handoff ไม่ได้: %s ทั้งที่โครงการนี้เคยมี Handoff (%s) ถ้าเขียนหน้าตอนนี้ Handoff ที่รอรับจะหายจากหน้า "
                    "ให้รอซิงก์เสร็จแล้วรันคำสั่ง dashboard อีกครั้ง (ถ้า Handoff ถูกลบออกจริงทั้งหมด ให้รัน dashboard --accept-empty)" % (lost, sign))
                return False
            retry = "ให้รอซิงก์เสร็จแล้วรันคำสั่ง dashboard อีกครั้ง ถ้างานที่ติดตามถูกลบออกจริง ให้รัน dashboard --accept-empty"
            if had and had[0] and not n_works and not view["broken"]:
                out(keep + "เพราะไม่พบข้อมูลติดตามงานใน _claude/tracker/ เลย ทั้งที่หน้าเดิมแสดง %d รหัสงาน "
                    "(โฟลเดอร์อาจยังซิงก์มาไม่ถึงหรือถูกย้ายชั่วคราว) %s" % (had[0], retry))
                return False
            if had and had[1] and not n_issues:
                out(keep + "เพราะไม่พบ Issue เลย ทั้งที่หน้าเดิมแสดง %d Issue (Issue ไม่เคยถูกลบ ไฟล์อาจยังซิงก์มาไม่ถึง) %s" % (had[1], retry))
                return False
            if had is False and (not n_works or not n_issues) and (view["missing"] or not view["sure"]):
                out(keep + "เพราะอ่านหน้าเดิมไม่ได้ และหน้าใหม่จะแสดง %d รหัสงาน %d Issue โดยที่ยังยืนยันไม่ได้ว่าข้อมูลติดตามงานว่างจริง "
                    "(%s) %s" % (n_works, n_issues, "ไม่พบโฟลเดอร์ _claude/tracker/" if view["missing"] else "มีไฟล์หรือโฟลเดอร์ที่อ่านไม่ได้", retry))
                return False
        changed, removed = write_dashboard(proj)
    finally:
        lock_release(lock)
    for r in removed:
        out("ลบสำเนาที่ซิงก์ชนกันของไฟล์ที่สร้างอัตโนมัติ: _claude/%s" % r)
    if changed or not quiet:
        out("DASHBOARD: _claude/%s (%s)" % (DASH_NAME, "เขียนใหม่" if changed else "ไม่เปลี่ยน"))
    return True


def refresh_page(proj: Path) -> list:
    """start: bring the page in line with the tracker and handoff files that are on this machine now. The page
    is a picture of the files that had arrived when it was built; files that sync in later do not change it.
    The content decides, not file times: a file that arrives late keeps the time it was written elsewhere.
    Returns the lines to show (nothing when the page was already right); never raises."""
    try:
        if not (proj / "_claude" / DASH_NAME).exists() and not tracker_dir(proj).is_dir() \
                and not dir_sig(handoff_dir(proj), ".md"):
            return []           # nothing to show yet: start does not create an empty page
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            publish(proj, quiet=True)
        return [x for x in buf.getvalue().splitlines() if x.strip()]
    except Exception as e:   # noqa: BLE001 - the page never stops a session from starting
        return ["DASHBOARD: สร้างหน้าไม่สำเร็จ (%s) หน้าเดิมยังอยู่ ให้รันคำสั่ง dashboard ภายหลัง" % (str(e) or type(e).__name__)]


def work_line(w: dict) -> str:
    oi = open_issues(w)
    od = sum(is_overdue(i.get("due", "")) for i in oi)
    return "%s | %s%s | ผู้ถือ %s | กำหนด %s%s | Issue เปิด %d%s | %s" % (
        w["id"], stage_label(w["stage"]), " (PM กำหนด)" if w["stage_source"] == "manual" else "",
        w["holder"] or "-", w["due"] or "-",
        " เกินกำหนด" if is_overdue(w["due"]) and w["stage"] not in STAGE_END else "",
        len(oi), " (เกินกำหนด %d)" % od if od else "", w["title"] or "(ยังไม่มีชื่องาน)")


def issue_line(i: dict) -> str:
    st = "ปิด" if i["status"] == ISSUE_CLOSED else ISSUE_OPEN.get(i["status"], i["status"])
    return "%s | %s | %s | %s | ผู้รับผิดชอบ %s | กำหนด %s%s | %s" % (
        i["id"], ISSUE_TYPES.get(i["type"], i["type"]), i["severity"], st, i["assignee"] or "-", i["due"] or "-",
        " เกินกำหนด" if i["status"] != ISSUE_CLOSED and is_overdue(i["due"]) else "", i["title"])


def print_warnings(lines: list, limit: int = 20) -> None:
    for x in lines[:limit]:
        out(("หมายเหตุ: " + x[len(SYNC_NOTE):]) if x.startswith(SYNC_NOTE) else ("คำเตือน: " + x))
    if len(lines) > limit:
        out("คำเตือน: และอีก %d รายการ (ดูทั้งหมดได้ในส่วนบนของ _claude/%s)" % (len(lines) - limit, DASH_NAME))


def after_handoff_change(proj: Path, me: dict, work: str | None = None) -> None:
    """Called by handoff send, reply, close and sync, after the handoff file is written. Nothing is written to
    the tracker: the stage is worked out from the handoffs on every read. Only the page is rebuilt, and a
    failure there never hides that the handoff itself went through."""
    forget(proj)
    try:
        if work and work != "-":
            w = find_work(proj, work)
            if w:
                out("TRACKER: %s | ขั้น %s | ผู้ถือ %s%s" % (w["id"], stage_label(w["stage"]), w["holder"] or "-",
                                                         " | " + w["stage_note"] if w["stage_note"] else ""))
            elif work.casefold() not in tracker_ids(load_tracker(proj)):
                out("TRACKER: ยังไม่มีข้อมูลติดตามของ %s ให้สร้างด้วย track new %s --title \"<ชื่องานจาก Requirement Log>\""
                    % (work, work))
        publish(proj)
    except Exception as e:   # noqa: BLE001 - a page problem must never undo or hide a handoff
        out("HANDOFF: บันทึกสำเร็จแล้ว ไม่ต้องส่งซ้ำ",
            "DASHBOARD: สร้างหน้าไม่สำเร็จ (%s) ให้รันคำสั่ง dashboard ภายหลัง" % (str(e) or type(e).__name__))


def cmd_dashboard(args) -> int:
    proj = require_project(args)
    ok = publish(proj, accept_empty=args.accept_empty)
    view = load_tracker(proj)
    out("งานที่ติดตาม %d รหัสงาน | Issue เปิด %d | เปิดดูโดยดับเบิลคลิกไฟล์จากโฟลเดอร์ที่ซิงก์ในเครื่อง (ไม่ใช่จากเว็บของ Drive)"
        % (len(view["works"]), sum(len(open_issues(w)) for w in view["works"])))
    copies = sum(len(w["copies"]) for w in view["works"])
    if copies:
        out("สำเนาที่ซิงก์ชนกันของไฟล์ติดตาม %d รายการถูกนับรวมแล้วโดยอัตโนมัติ ไม่ต้องทำอะไร และห้ามลบ" % copies)
    print_warnings(view["warnings"])
    for b in load_handoffs(proj)[1]:
        out("คำเตือน: Handoff อ่านไม่ได้หรือชื่อไฟล์ไม่ตรงรูปแบบ ไม่ถูกนับ: _claude/handoff/%s" % b)
    return 0 if ok else 1


# ---------------------------------------------------------------- tracker commands

def changed(proj: Path, saved: str = "") -> int:
    """Last step of every command that wrote tracker data. The data IS saved at this point, so the command has
    succeeded whatever happens to the page: a page that could not be rebuilt is a warning, never an error, and
    the user is told to run only `dashboard`, not the command again (that would save the same thing twice)."""
    try:
        ok = publish(proj)
    except Exception as e:   # noqa: BLE001 - a page problem must never look like a failed save
        out("DASHBOARD: สร้างหน้าไม่สำเร็จ (%s) หน้าเดิมยังอยู่" % (str(e) or type(e).__name__))
        ok = False
    if not ok:
        out("บันทึกแล้ว %s | ข้อมูลอยู่ครบ ห้ามรันคำสั่งเดิมซ้ำ (จะได้รายการซ้ำ) ให้รันเฉพาะคำสั่ง dashboard เพื่อสร้างหน้าใหม่" % (saved or "ข้อมูล"))
    return 0


def cmd_track_new(args) -> int:
    proj, me = require_member(args)
    check_raw_id(args.work)
    wid = clean_work(args.work)
    err = valid_work_id(wid)
    if err:
        raise Fail(err)
    w = find_work(proj, wid)
    if w and w["created"]:
        raise Fail("มีข้อมูลติดตามของ %s อยู่แล้ว (สร้างโดย %s เมื่อ %s) PM ปรับข้อมูลได้ด้วย track set"
                   % (w["id"], w["created"]["by"], w["created"]["at"]))
    f = {"title": clean_line(args.title), "module": clean_line(args.module, 40), "type": clean_line(args.type, 40),
         "priority": clean_line(args.priority, 20), "owner": clean_line(args.owner, 60)}
    if not f["title"]:
        raise Fail("ต้องระบุ --title (ชื่องานตาม Requirement Log)")
    if text_guard(*f.values()):
        return 2
    append_events(proj, me, detect_agent(args.agent), wid, [dict(f, kind="work.create", due=parse_due(args.due) or "")])
    out("TRACK: สร้าง %s | %s" % (wid, f["title"]))
    return changed(proj, wid)


def cmd_track_set(args) -> int:
    proj, me = require_member(args)
    w = get_work(proj, args.work)
    if "PM" not in me["roles"]:
        raise Fail("การแก้ข้อมูลของงาน (ชื่อ โมดูล ประเภท ลำดับความสำคัญ เจ้าของ กำหนดส่ง) ทำได้เฉพาะ PM "
                   "ให้ส่ง Handoff GENERAL ถึง PM | ความคืบหน้าบันทึกได้ทุกคนด้วย track note")
    new = {"title": args.title, "module": args.module, "type": args.type, "priority": args.priority, "owner": args.owner}
    new = {k: clean_line(v, WORK_CAPS[k]) for k, v in new.items() if v is not None}
    due = parse_due(args.due)
    if due is not None:
        new["due"] = due
    if text_guard(*new.values()):
        return 2
    if "title" in new and not new["title"]:
        raise Fail("ชื่องานห้ามว่าง")
    new = {k: v for k, v in new.items() if w[k] != v}
    if not new:
        raise Fail("ไม่มีค่าที่เปลี่ยน ระบุอย่างน้อยหนึ่งอย่าง: --title --module --type --priority --owner --due "
                   "(พักงานหรือยกเลิกงานใช้ track stage)")
    append_events(proj, me, detect_agent(args.agent), w["id"], [{"kind": "work.set", "set": new}])
    out("TRACK: ปรับ %s | %s" % (w["id"], " | ".join("%s: %s -> %s" % (k, w[k] or "-", v or "-") for k, v in new.items())))
    return changed(proj, w["id"])


def cmd_track_stage(args) -> int:
    proj, me = require_member(args)
    w = get_work(proj, args.work)
    if "PM" not in me["roles"]:
        raise Fail("การพักงาน ยกเลิกงาน หรือให้งานเดินต่อ ทำได้เฉพาะ PM ขั้นอื่นของงานมาจาก Handoff เท่านั้น ไม่มีการตั้งด้วยมือ")
    k = nfc(args.set.strip()).upper()
    value = {"HOLD": "HOLD", "พักงาน": "HOLD", "CANCELLED": "CANCELLED", "CANCELED": "CANCELLED", "CANCEL": "CANCELLED",
             "ยกเลิก": "CANCELLED", "RESUME": "RESUME", "AUTO": "RESUME", "เดินต่อ": "RESUME"}.get(k)
    if k == "DONE":
        raise Fail("ตั้งงานเป็น เสร็จ ด้วยมือไม่ได้ งานเป็น เสร็จ เองเมื่อ Handoff PM-TC รอบล่าสุดของ %s ถูกปิดโดยผู้เขียนที่มีบทบาท PM "
                   "(handoff close) ถ้างานถูกยกเลิกให้ใช้ --set CANCELLED" % w["id"])
    if not value:
        raise Fail("--set ใช้ได้: HOLD CANCELLED resume (ขั้นอื่นมาจาก Handoff เท่านั้น)")
    cur = w["stage_set"]["value"] if w["stage_set"] else "RESUME"
    if cur == value:
        raise Fail("งาน %s %s อยู่แล้ว" % (w["id"], {"HOLD": "พักอยู่", "CANCELLED": "ถูกยกเลิก", "RESUME": "เดินตาม Handoff"}[value]))
    append_events(proj, me, detect_agent(args.agent), w["id"], [{"kind": "stage.set", "value": value}])
    wid = w["id"]
    try:
        w = get_work(proj, wid)
        out("TRACK: %s | ขั้น %s | ผู้ถือ %s" % (w["id"], stage_label(w["stage"]), w["holder"] or "-"))
    except Exception:   # noqa: BLE001 - saved; reading it back is only for the message
        out("TRACK: %s | บันทึก %s แล้ว" % (wid, value))
    return changed(proj, wid)


def cmd_track_note(args) -> int:
    proj, me = require_member(args)
    w = get_work(proj, args.work)
    text = clean_line(args.text, 400)
    if not text:
        raise Fail("ต้องระบุข้อความความคืบหน้า")
    if text_guard(text):
        return 2
    append_events(proj, me, detect_agent(args.agent), w["id"], [{"kind": "work.note", "text": text}])
    out("TRACK: บันทึกความคืบหน้าของ %s" % w["id"])
    return changed(proj, w["id"])


def cmd_track_show(args) -> int:
    proj = require_project(args)
    w = get_work(proj, args.work)
    out(work_line(w),
        "โมดูล %s | ประเภท %s | ลำดับความสำคัญ %s | เจ้าของ %s | อยู่ขั้นนี้ตั้งแต่ %s | รับเมื่อ %s" % (
            w["module"] or "-", w["type"] or "-", w["priority"] or "-", w["owner"] or "-",
            w["stage_since"] or "-", w["holder_since"] or "ยังไม่มีผู้ตอบรับ"))
    if w["stage_note"]:
        out("หมายเหตุขั้น: %s" % w["stage_note"])
    if w["note"]:
        out("ความคืบหน้าล่าสุด: %s" % w["note"])
    out("Issue (%d):" % len(w["issues"]))
    for i in w["issues"]:
        out(" - " + issue_line(i))
    out("Object (%d):" % len(w["objects"]))
    for o in w["objects"]:
        out(" - %s | %s%s" % (o["kind"], o["id"], " | " + o["name"] if o["name"] else ""))
    out("เอกสาร (%d):" % len(w["docs"]))
    for d in w["docs"]:
        out(" - %s | %s" % (d["kind"], d["path"]))
    out("ไฟล์ข้อมูล (%d): %s" % (len(w["files"]), ", ".join(Path(f).name for f in w["files"])))
    out("ประวัติล่าสุด:")
    for h in w["history"][-8:]:
        out(" - %s | %s | %s | %s" % (h["at"], h["by"], h["action"], h["detail"]))
    print_warnings(w["warnings"])
    return 0


def cmd_track_list(args) -> int:
    proj = require_project(args)
    view = load_tracker(proj)
    me = None
    if args.mine:
        _, me = require_member(args)
    n = 0
    for w in view["works"]:
        if args.open and w["stage"] in STAGE_END:
            continue
        if me and not is_mine(w["holder"], me):
            continue
        out(work_line(w))
        n += 1
    if not n:
        out("ไม่มีงานตามเงื่อนไข" if view["works"] else "ยังไม่มีงานที่ติดตาม สร้างด้วย track new")
    if view["fatal"]:
        out("คำเตือน: " + view["fatal"])
    print_warnings(view["warnings"])
    return 0


def cmd_track_sync(args) -> int:
    """Since 0.6.0 there is nothing to bring in line: the stage is worked out from the handoffs on every read.
    The command writes no tracker data. It names the work IDs that have handoffs but are not tracked yet, and
    rebuilds the page."""
    proj = require_project(args)
    view = load_tracker(proj)
    lost = untracked_works(load_handoffs(proj)[0], tracker_ids(view))
    out("SYNC: ไม่ต้องปรับขั้น ขั้นและผู้ถือคำนวณจาก Handoff ทุกครั้งที่อ่าน | รหัสงานที่มี Handoff แต่ยังไม่ถูกติดตาม %d รหัส%s"
        % (len(lost), (" (" + ", ".join(lost) + ")") if lost else ""))
    if lost:
        out("ขั้นต่อไป: สร้างทีละรหัสงานด้วย track new <รหัสงาน> --title \"<ชื่องาน>\" --module --type --priority --owner "
            "โดยใช้ข้อมูลจาก Requirement Log แล้วเสนอ Issue ที่ค้างให้ผู้ใช้ดูก่อนเพิ่ม (ดู references/tracker.md หัวข้อ Backfill)")
    print_warnings(view["warnings"])
    publish(proj)
    return 0


def norm_issue_status(v: str) -> str:
    k = nfc(v.strip()).lower()
    alias = {"เปิด": "open", "กำลังทำ": "doing", "ติดขัด": "blocked", "wip": "doing", "in-progress": "doing",
             "block": "blocked"}
    k = alias.get(k, k)
    if k not in ISSUE_OPEN:
        raise Fail("--status ใช้ได้: open doing blocked (ปิดด้วย track issue close เปิดใหม่ด้วย track issue reopen)")
    return k


def cmd_issue_add(args) -> int:
    proj, me = require_member(args)
    w = get_work(proj, args.work)
    title, detail, source = clean_line(args.title), clean_line(args.detail, 600), clean_line(args.source, 160)
    if not title:
        raise Fail("ต้องระบุ --title")
    if text_guard(title, detail, source):
        return 2
    assignee = resolve_person(load_team(proj), args.assignee) if args.assignee else ""
    ev = append_events(proj, me, detect_agent(args.agent), w["id"], [{
        "kind": "issue.add", "issue": None, "type": args.type, "title": title, "detail": detail, "assignee": assignee,
        "due": parse_due(args.due) or "", "severity": args.severity, "source": source}],
        guard=None if args.force else no_repeat(w, args.type, title))[0]
    # the ID as the fold shows it (it differs from the one written only after a collision between two machines)
    iid = ev["issue"]
    try:
        iid = next((x["id"] for x in get_work(proj, w["id"])["issues"] if x["key"] == ev["id"]), iid)
    except Exception:   # noqa: BLE001 - saved; reading it back is only for the message
        pass
    out("ISSUE: เพิ่ม %s | %s | ผู้รับผิดชอบ %s | %s" % (iid, ISSUE_TYPES[args.type], assignee or "-", title))
    return changed(proj, iid)


def cmd_issue_update(args) -> int:
    proj, me = require_member(args)
    w, i = find_issue(proj, args.issue)
    note, title, detail, source = clean_line(args.note, 400), clean_line(args.title), clean_line(args.detail, 600), \
        clean_line(args.source, 160)
    if text_guard(note, title, detail, source):
        return 2
    new = {}
    if args.status:
        if i["status"] == ISSUE_CLOSED:
            raise Fail("Issue %s ปิดอยู่ ให้เปิดใหม่ด้วย track issue reopen %s ก่อน (ผู้รับผิดชอบ ผู้แจ้ง หรือ PM)" % (i["id"], i["id"]))
        new["status"] = norm_issue_status(args.status)
    if args.assignee:
        new["assignee"] = resolve_person(load_team(proj), args.assignee)
    if args.severity:
        new["severity"] = args.severity
    if args.type:
        new["type"] = args.type
    due = parse_due(args.due)
    if due is not None:
        new["due"] = due
    for k, v in (("title", title), ("detail", detail), ("source", source)):
        if v:
            new[k] = v
    new = {k: v for k, v in new.items() if i.get(k, "") != v}
    payloads = [{"kind": "issue.update", "ref": i["key"], "issue": i["id"], "set": new}] if new else []
    if note:
        payloads.append({"kind": "issue.note", "ref": i["key"], "issue": i["id"], "text": note})
    if not payloads:
        raise Fail("ไม่มีค่าที่เปลี่ยน ระบุอย่างน้อยหนึ่งอย่าง: --status --note --assignee --severity --type --due --title --detail --source")
    append_events(proj, me, detect_agent(args.agent), w["id"], payloads)
    out("ISSUE: ปรับ %s | %s" % (i["id"], " | ".join(["%s: %s -> %s" % (k, i.get(k) or "-", v or "-") for k, v in new.items()]
                                                    + (["note: %s" % note] if note else []))))
    return changed(proj, i["id"])


CLOSE_RIGHT = "%s Issue ได้เฉพาะผู้รับผิดชอบ (%s) ผู้แจ้ง (%s) หรือ PM ถ้างานเสร็จแล้วให้บันทึกด้วย track issue update %s --note \"<ผล>\" แล้วแจ้งผู้มีสิทธิ์"


def cmd_issue_close(args) -> int:
    proj, me = require_member(args)
    w, i = find_issue(proj, args.issue)
    if i["status"] == ISSUE_CLOSED:
        raise Fail("Issue %s ปิดอยู่แล้ว" % i["id"])
    if not may_close(i, me["code"], me["roles"]):
        raise Fail(CLOSE_RIGHT % ("ปิด", i["assignee"] or "-", i["raised_by"] or "-", i["id"]))
    res = clean_line(args.resolution, 400)
    if not res:
        raise Fail("ต้องระบุ --resolution (ผลหรือคำตอบที่ทำให้ปิดได้)")
    if text_guard(res):
        return 2
    append_events(proj, me, detect_agent(args.agent), w["id"],
                  [{"kind": "issue.close", "ref": i["key"], "issue": i["id"], "resolution": res}])
    out("ISSUE: ปิด %s | %s" % (i["id"], res))
    return changed(proj, i["id"])


def cmd_issue_reopen(args) -> int:
    proj, me = require_member(args)
    w, i = find_issue(proj, args.issue)
    if i["status"] != ISSUE_CLOSED:
        raise Fail("Issue %s ยังเปิดอยู่" % i["id"])
    if not may_close(i, me["code"], me["roles"]):
        raise Fail(CLOSE_RIGHT % ("เปิดใหม่", i["assignee"] or "-", i["raised_by"] or "-", i["id"]))
    note = clean_line(args.note, 400)
    if text_guard(note):
        return 2
    append_events(proj, me, detect_agent(args.agent), w["id"],
                  [{"kind": "issue.reopen", "ref": i["key"], "issue": i["id"], "text": note}])
    out("ISSUE: เปิดใหม่ %s%s" % (i["id"], " | " + note if note else ""))
    return changed(proj, i["id"])


def cmd_issue_list(args) -> int:
    proj = require_project(args)
    me = None
    if args.mine:
        _, me = require_member(args)
    rows = []
    check_raw_id(args.work)
    for w in load_tracker(proj)["works"]:
        if args.work and not same(w["id"], clean_work(args.work)):
            continue
        for i in w["issues"]:
            if i["status"] == ISSUE_CLOSED and not args.all:
                continue
            if me and not is_mine(i["assignee"], me):
                continue
            rows.append(i)
    rows.sort(key=lambda i: (i["status"] == ISSUE_CLOSED, not is_overdue(i["due"]), i["due"] or "9999", natural_key(i["id"])))
    for i in rows:
        out(issue_line(i))
    if not rows:
        out("ไม่มี Issue ตามเงื่อนไข")
    return 0


def cmd_object_add(args) -> int:
    proj, me = require_member(args)
    w = get_work(proj, args.work)
    oid, name, note = clean_line(args.id, 120), clean_line(args.name, 120), clean_line(args.note, 200)
    if not oid:
        raise Fail("ต้องระบุ --id (Script ID หรือ Object ID)")
    if text_guard(oid, name, note):
        return 2
    old = any(same(o["id"], oid) for o in w["objects"])
    append_events(proj, me, detect_agent(args.agent), w["id"],
                  [{"kind": "object.add", "object": oid, "otype": args.kind, "name": name, "note": note}])
    out("OBJECT: %s %s ใน %s" % ("ปรับ" if old else "เพิ่ม", oid, w["id"]))
    return changed(proj, "%s (Object %s)" % (w["id"], oid))


def cmd_object_rm(args) -> int:
    proj, me = require_member(args)
    w = get_work(proj, args.work)
    old = next((o for o in w["objects"] if same(o["id"], clean_line(args.id, 120))), None)
    if not old:
        raise Fail("ไม่พบ Object %s ใน %s" % (args.id, w["id"]))
    append_events(proj, me, detect_agent(args.agent), w["id"], [{"kind": "object.rm", "object": old["id"]}])
    out("OBJECT: ลบ %s ออกจาก %s" % (old["id"], w["id"]))
    return changed(proj, "%s (Object %s)" % (w["id"], old["id"]))


def clean_doc_path(proj: Path, raw: str) -> str:
    p = nfc(raw.strip().strip('"').strip("`")).replace("\\", "/")
    try:
        ap = Path(raw).expanduser()
        if ap.is_absolute():
            p = ap.resolve().relative_to(proj).as_posix()
    except (ValueError, OSError):
        raise Fail("ไฟล์ต้องอยู่ในโฟลเดอร์โครงการ ให้ระบุทางอ้างอิงจากโฟลเดอร์โครงการ เช่น 40-Build/Tech Design/<ไฟล์>")
    parts = [s for s in p.split("/") if s not in ("", ".")]
    if not parts or ".." in parts or re.match(r"^[A-Za-z]:$", parts[0]) or p.startswith("/"):
        raise Fail("ทางอ้างอิงไฟล์ต้องเริ่มจากโฟลเดอร์โครงการ และห้ามมี .. เช่น 40-Build/Tech Design/<ไฟล์>")
    return clean_line("/".join(parts), 400)


def guess_doc_kind(path: str) -> str:
    s = path.lower()
    for kind, pat in (("TEST", r"unit test|evidence|test result|50-test|uat|sit"),
                      ("FS", r"functional spec|func spec|_fs_"), ("TD", r"technical design|tech design|_td_"),
                      ("REQ", r"requirement")):
        if re.search(pat, s):
            return kind
    return "OTHER"


def cmd_doc_add(args) -> int:
    proj, me = require_member(args)
    w = get_work(proj, args.work)
    path = clean_doc_path(proj, args.path)
    label = clean_line(args.label, 120)
    if text_guard(path, label):
        return 2
    kind = args.kind or guess_doc_kind(path)
    old = any(d["path"] == path for d in w["docs"])
    append_events(proj, me, detect_agent(args.agent), w["id"],
                  [{"kind": "doc.add", "path": path, "dtype": kind, "label": label}])
    out("DOC: %s %s | %s ใน %s" % ("ปรับ" if old else "เพิ่ม", kind, path, w["id"]))
    if not disk_rel(proj, path)[1]:
        out("คำเตือน: ไม่พบไฟล์นี้ในโฟลเดอร์โครงการ ลิงก์ในหน้า Dashboard จะเปิดไม่ได้จนกว่าไฟล์จะซิงก์มาถึง")
    return changed(proj, "%s (เอกสาร %s)" % (w["id"], path))


def cmd_doc_rm(args) -> int:
    proj, me = require_member(args)
    w = get_work(proj, args.work)
    path = clean_doc_path(proj, args.path)
    if not any(d["path"] == path for d in w["docs"]):
        raise Fail("ไม่พบเอกสาร %s ใน %s" % (path, w["id"]))
    append_events(proj, me, detect_agent(args.agent), w["id"], [{"kind": "doc.rm", "path": path}])
    out("DOC: ลบ %s ออกจาก %s (ไฟล์จริงไม่ถูกแตะ)" % (path, w["id"]))
    return changed(proj, "%s (เอกสาร %s)" % (w["id"], path))


# ---------------------------------------------------------------- init

def bootstrap_block(kind: str) -> str:
    v = {"claude": {"AI": "Claude Code", "FILE": "CLAUDE.md", "AGENT": "claude", "SKILL_HOME": "~/.claude/skills",
                    "OTHER_AI": "Codex", "OTHER_FILE": "AGENTS.md", "OTHER_AGENT": "codex",
                    "OTHER_SKILL_HOME": "~/.codex/skills", "PROJECT_SKILL_HOME": ".claude/skills"},
         "codex": {"AI": "Codex", "FILE": "AGENTS.md", "AGENT": "codex", "SKILL_HOME": "~/.codex/skills",
                   "OTHER_AI": "Claude Code", "OTHER_FILE": "CLAUDE.md", "OTHER_AGENT": "claude",
                   "OTHER_SKILL_HOME": "~/.claude/skills", "PROJECT_SKILL_HOME": ".agents/skills"}}[kind]
    body = render(template("bootstrap.md"), v).strip("\r\n")
    return BEGIN + "\n" + body + "\n" + END


def upsert_block(p: Path, block: str, backup_dir: Path, position: str = "top") -> str:
    """Insert or refresh the marker block. Content outside the markers is kept byte for byte."""
    if not p.exists():
        atomic_write(p, block + "\n")
        return "สร้าง"
    raw = p.read_bytes()
    text = raw.decode("utf-8-sig")
    nl = "\r\n" if "\r\n" in text else "\n"
    blk = block.replace("\n", nl)
    rx = re.compile(re.escape(BEGIN) + r".*?" + re.escape(END), re.S)
    if rx.search(text):
        new = rx.sub(lambda _: blk, text, count=1)
        if new == text:
            return "คงเดิม"
        action = "ปรับบล็อก"
    else:
        new = (blk + nl + nl + text) if position == "top" else (
            text + ("" if text.endswith(("\n", "\r")) or not text else nl) + nl + blk + nl)
        action = "แทรกบล็อก"
    bak = backup_dir / ("%s.bak_%s" % (p.name, now().strftime("%Y%m%d_%H%M%S")))
    backup_dir.mkdir(parents=True, exist_ok=True)
    if not bak.exists():
        bak.write_bytes(raw)
    atomic_write(p, new, keep_bom_of=raw)
    return action + " (สำรองไว้ที่ _claude/_backup/%s)" % bak.name


PHASE_HINTS = [
    ("10-Planning", r"plan|charter|kick|meeting|minute|แผน|ประชุม"),
    ("20-Analysis", r"analy|require|as[- ]?is|interview|question|วิเคราะห์|สัมภาษณ์"),
    ("30-Design", r"design|brd|gap|to[- ]?be|spec|solution|ออกแบบ"),
    ("40-Build", r"build|dev|sdf|script|src|custom|object|พัฒนา"),
    ("50-Test", r"test|sit|uat|ทดสอบ"),
    ("60-Deploy", r"deploy|cutover|migrat|release|go[- ]?live|ขึ้นระบบ"),
    ("70-Support", r"support|hypercare|incident|ticket"),
    ("90-Admin", r"admin|contract|archive|สัญญา"),
    ("99-Tools", r"tool|util"),
]


def folder_map(proj: Path, cap: int = 5000) -> str:
    L = ["| โฟลเดอร์ | ไฟล์ | น่าจะตรงกับช่วงงาน [สมมติฐาน] | ใช้ทำอะไร |", "|---|---|---|---|"]

    def count(d):
        n = 0
        for _, dns, fns in os.walk(d):
            dns[:] = [x for x in dns if x not in (".git", "node_modules")]
            n += len(fns)
            if n > cap:
                return "%d+" % cap
        return str(n)

    def guess(name):
        m = re.match(r"^(\d{2})-", name)
        for phase, pat in PHASE_HINTS:
            if (m and phase.startswith(m.group(1))) or re.search(pat, name, re.I):
                return phase
        return "-"
    tops = [e for e in sorted(os.scandir(proj), key=lambda x: nfc(x.name))
            if e.is_dir() and not e.name.startswith(".") and e.name != "_claude"]
    for e in tops:
        L.append("| `%s/` | %s | %s | [TBD] |" % (e.name, count(e.path), guess(e.name)))
        try:
            subs = [s for s in sorted(os.scandir(e.path), key=lambda x: nfc(x.name))
                    if s.is_dir() and not s.name.startswith(".") and s.name not in ("node_modules",)]
        except OSError:
            subs = []
        for s in subs[:25]:
            L.append("| `%s/%s/` | %s | %s | [TBD] |" % (e.name, s.name, count(s.path), guess(s.name) if guess(s.name) != "-" else guess(e.name)))
        if len(subs) > 25:
            L.append("| `%s/` (อีก %d โฟลเดอร์ย่อย) | - | - | [TBD] |" % (e.name, len(subs) - 25))
    if not tops:
        L.append("| (ยังไม่มีโฟลเดอร์) | - | - | - |")
    return "\n".join(L)


def new_layout_map() -> str:
    desc = {
        "10-Planning": "แผน Charter ประชุม และ MOM",
        "20-Analysis": "Requirement As-Is และข้อมูลจากลูกค้า",
        "30-Design": "Functional Spec Gap Analysis และ Requirement Log",
        "40-Build": "Tech Design Object Inventory GIT.md และ Release Snapshot (โค้ดจริงอยู่ใน Git)",
        "50-Test": "SIT UAT Script และหลักฐานการทดสอบ",
        "60-Deploy": "Release Cutover และ Data Migration",
        "70-Support": "Hypercare และงานหลัง Go-live",
        "90-Admin": "งานธุรการภายใน และที่พักไฟล์ที่ย้ายออก",
        "99-Tools": "สคริปต์และเครื่องมือของโครงการ",
    }
    L = ["| โฟลเดอร์ | ใช้ทำอะไร |", "|---|---|"]
    for k in LAYOUT:
        L.append("| `%s/` | %s |" % (k, desc[k]))
    L.append("| `_claude/` | ชั้นข้อมูลที่ AI ดูแล: TEAM PROJECT DECISIONS BOARD DOCS handoff tracker และ DASHBOARD.html (ภายในเท่านั้น) |")
    return "\n".join(L)


def cmd_init(args) -> int:
    proj = Path(args.project).expanduser() if args.project else Path.cwd()
    if not proj.is_dir():
        raise Fail("ไม่พบโฟลเดอร์ %s" % proj)
    proj = proj.resolve()
    bad = name_problem(nfc(proj.name))
    if bad:         # before anything is created: a Windows member could not even receive this folder
        raise Fail("ชื่อโฟลเดอร์โครงการ %s ใช้บน Windows ไม่ได้: %s จึงยังไม่ตั้งค่า ให้เปลี่ยนชื่อโฟลเดอร์ก่อน แล้วรัน init อีกครั้ง" % (proj.name, bad))
    if args.name and (args.name != args.name.strip() or any(ord(ch) < 32 for ch in args.name)):
        raise Fail("ชื่อโครงการ (--name) ห้ามขึ้นต้นหรือลงท้ายด้วยช่องว่าง และห้ามมีอักขระควบคุม")
    cfg_path = proj / "_claude" / "nsteam.json"
    mode = "new" if args.new else "adopt"
    existing = project_config(proj)
    if args.new and not existing:
        foreign = [e.name for e in os.scandir(proj)
                   if not e.name.startswith(".") and e.name not in LAYOUT and e.name != "_claude"
                   and e.name not in ROOT_FILES_OK and e.name not in SKIP_FILES]
        if foreign:
            raise Fail("โฟลเดอร์นี้มีไฟล์อยู่แล้ว (%s) ให้ใช้ init --adopt ซึ่งไม่ย้ายและไม่เปลี่ยนชื่อไฟล์เดิม"
                       % ", ".join(sorted(foreign)[:5]))
    c0 = proj / "_claude"
    if not existing and c0.is_dir() and not (c0 / "TEAM.md").exists() and not args.force \
            and any(x.suffix.lower() == ".md" for x in c0.iterdir() if x.is_file()):
        raise Fail("โฟลเดอร์นี้มี _claude/ ของระบบเดิมอยู่แล้ว (เช่น โครงการที่ใช้ความจำกลางแบบของตัวเอง) "
                   "จึงไม่ตั้งค่าทับ ถ้าหัวหน้าทีมยืนยันให้ใช้ร่วมกัน ให้รันอีกครั้งด้วย --force")
    if existing.get("mode") and existing["mode"] != mode:
        out("คำเตือน: โครงการนี้ตั้งต้นแบบ %s ไว้แล้ว จะคงโหมดเดิม" % existing["mode"])
        mode = existing["mode"]
    name = args.name or existing.get("name") or proj.name
    today = now().strftime("%Y-%m-%d")
    created = []

    if args.new:
        for top, subs in LAYOUT.items():
            for d in [proj / top] + [proj / top / s for s in subs]:
                if not d.exists():
                    d.mkdir(parents=True)
                    created.append(str(d.relative_to(proj)) + "/")
        if create_only(proj / "40-Build" / "GIT.md", render(template("GIT.md"), {"PROJECT_NAME": name, "DATE": today})):
            created.append("40-Build/GIT.md")

    c = proj / "_claude"
    (c / "handoff").mkdir(parents=True, exist_ok=True)
    fmap = new_layout_map() if mode == "new" else folder_map(proj)
    values = {"PROJECT_NAME": name, "DATE": today, "FOLDER_MAP": fmap,
              "MODE_NOTE": ("โครงสร้างมาตรฐาน iCE (init --new)" if mode == "new" else
                            "โครงการเดิม เพิ่มเฉพาะชั้น AI (init --adopt) ไม่ย้ายและไม่เปลี่ยนชื่อไฟล์เดิม "
                            "ตารางด้านล่างเป็นร่างจากการสำรวจโฟลเดอร์ ให้ PM ตรวจและเติมคอลัมน์ ใช้ทำอะไร")}
    for tname, dest in [("TEAM.md", c / "TEAM.md"), ("PROJECT.md", c / "PROJECT.md"),
                        ("DECISIONS-FUNC.md", c / "DECISIONS-FUNC.md"),
                        ("DECISIONS-TECH.md", c / "DECISIONS-TECH.md"),
                        ("README_ทำงานร่วมกัน.md", c / "README_ทำงานร่วมกัน.md")]:
        if create_only(dest, render(template(tname), values)):
            created.append("_claude/" + dest.name)
    if not cfg_path.exists():
        atomic_write(cfg_path, json.dumps({"mode": mode, "name": name, "created": today, "timezone": DEFAULT_TZ,
                                           "skill_version": skill_version()}, ensure_ascii=False, indent=2) + "\n")
        created.append("_claude/nsteam.json")

    actions = []
    for kind, fname in (("claude", "CLAUDE.md"), ("codex", "AGENTS.md")):
        actions.append("%s: %s" % (fname, upsert_block(proj / fname, bootstrap_block(kind), c / "_backup", args.block_position)))

    out("INIT (%s): %s" % (mode, proj))
    out("สร้างใหม่ %d รายการ%s" % (len(created), (": " + ", ".join(created[:12]) + (" ..." if len(created) > 12 else "")) if created else " (มีครบอยู่แล้ว)"))
    for a in actions:
        out(a)
    for g in find_git(proj):
        out("คำเตือน: พบ %s ในโฟลเดอร์ที่ซิงก์ ห้ามวาง Git Repository ในโฟลเดอร์ซิงก์ ให้ย้าย Repo ออก แล้วบันทึกที่อยู่ใน 40-Build/GIT.md" % g)
    rc = 0
    if args.skills:
        targets = ("claude", "codex") if args.skill_target == "both" else (args.skill_target,)
        rc = 1 if copy_project_skills(proj, args.skills, targets, "-") else 0
    out("ขั้นต่อไป: ลงทะเบียนตัวเองด้วย register แล้วให้ PM เติม _claude/PROJECT.md")
    return rc


# ---------------------------------------------------------------- project skill copies

def load_deps():
    """deps.py and dependencies.json ship next to this script's skill folder."""
    sys.dont_write_bytecode = True
    if str(SKILL_DIR) not in sys.path:
        sys.path.insert(0, str(SKILL_DIR))
    try:
        import deps
        return deps, deps.load_manifest(SKILL_DIR)
    except (ImportError, OSError, ValueError) as e:
        raise Fail("อ่านรายการชุด Skill ไม่ได้ (%s) ให้ติดตั้ง Skill ใหม่ด้วย install.py" % e)


def resolve_pack_names(manifest: dict, packs: str) -> list:
    deps, _ = load_deps()
    try:
        return deps.resolve_packs(manifest, packs)
    except SystemExit as e:
        raise Fail(str(e).replace("ERROR: ", ""))


def machine_skill_dirs() -> list:
    h = home()
    claude = Path(os.environ["CLAUDE_CONFIG_DIR"]) if os.environ.get("CLAUDE_CONFIG_DIR") else h / ".claude"
    codex = Path(os.environ["CODEX_HOME"]) if os.environ.get("CODEX_HOME") else h / ".codex"
    return [claude / "skills", codex / "skills"]


def find_skill_source(name: str):
    if name == SKILL_NAME:
        return SKILL_DIR
    for d in machine_skill_dirs():
        c = d / name
        if (c / "SKILL.md").exists():
            return c
    return None


def skill_ref(d: Path) -> str:
    for f in (PROJECT_SKILL_MARK, ".nsteam-source.json"):
        try:
            info = json.loads(read_text(d / f))
        except (OSError, ValueError):
            continue
        if info.get("ref"):
            return str(info["ref"])
    if (d / "VERSION").exists():
        return skill_version(d)
    return "-"


def copy_skill(name: str, src: Path, dest: Path, by: str) -> str:
    """Copy one skill into the project. Folders that nsteam did not create are left alone."""
    if dest.exists() and not (dest / PROJECT_SKILL_MARK).exists():
        return "ข้าม มีโฟลเดอร์ชื่อนี้อยู่แล้วที่ไม่ได้คัดลอกด้วยคำสั่งนี้ (ไม่เขียนทับ)"
    try:
        if dest.exists() and dest.resolve() == src.resolve():
            return "ข้าม เป็นโฟลเดอร์เดียวกับต้นทาง"
    except OSError:
        pass
    ref = skill_ref(src)
    dest.parent.mkdir(parents=True, exist_ok=True)
    staging = dest.parent / (".%s.nsteam-tmp" % name)
    old = dest.parent / (".%s.nsteam-tmp-old" % name)
    for d in (staging, old):
        if d.exists():
            shutil.rmtree(d)
    shutil.copytree(src, staging, ignore=SKILL_COPY_IGNORE)
    try:
        prov = json.loads(read_text(src / ".nsteam-source.json"))
    except (OSError, ValueError):
        prov = {}
    atomic_write(staging / PROJECT_SKILL_MARK, json.dumps({
        "name": name, "ref": ref, "source": prov.get("source") or ("self" if src == SKILL_DIR else "machine"),
        "repo": prov.get("repo", ""), "copied_at": now().strftime("%Y-%m-%d %H:%M"), "copied_by": by},
        ensure_ascii=False, indent=2) + "\n")
    if dest.exists():
        os.replace(dest, old)
        try:
            os.replace(staging, dest)
        except OSError:
            os.replace(old, dest)
            raise
        shutil.rmtree(old, ignore_errors=True)
        return "ปรับแล้ว [%s]" % ref
    os.replace(staging, dest)
    return "คัดลอกแล้ว [%s]" % ref


def copy_project_skills(proj: Path, packs: str, targets, by: str) -> int:
    _, manifest = load_deps()
    names = resolve_pack_names(manifest, packs)
    missing = []
    out("คัดลอก Skill ลงโครงการ (ชุด %s) ไปที่ %s" % (
        packs, " และ ".join(str(PROJECT_SKILL_DIRS[t]) for t in targets)))
    for name in names:
        src = find_skill_source(name)
        if not src:
            missing.append(name)
            continue
        notes = []
        for t in targets:
            notes.append("%s: %s" % (t, copy_skill(name, src, proj / PROJECT_SKILL_DIRS[t] / name, by)))
        out(" - %-40s %s" % (name, " | ".join(notes)))
    cfg_path = proj / "_claude" / "nsteam.json"
    cfg = project_config(proj)
    cfg.update({"skill_packs": packs, "skill_targets": list(targets),
                "skills_copied": now().strftime("%Y-%m-%d %H:%M")})
    atomic_write(cfg_path, json.dumps(cfg, ensure_ascii=False, indent=2) + "\n")
    for name in missing:
        out("คำเตือน: ไม่พบ %s ในเครื่องนี้ (ยังไม่ได้ติดตั้ง หรือมีเป็น Plugin) จึงไม่ได้คัดลอก "
            "ให้รัน install.py ของ netsuite-team-collab แล้วรันคำสั่ง skills อีกครั้ง" % name)
    out("คนที่เปิด Claude Code ในโครงการนี้จะเห็น Skill ชุดนี้ทันที ถ้าในเครื่องมี Skill ชื่อเดียวกัน Claude Code ใช้ของในเครื่อง")
    return len(missing)


def cmd_skills(args) -> int:
    proj = require_project(args)
    cfg = project_config(proj)
    if args.list:
        out("Skill ในโครงการ %s" % proj.name)
        found = False
        for t, rel in PROJECT_SKILL_DIRS.items():
            base = proj / rel
            if not base.is_dir():
                continue
            for d in sorted(x for x in base.iterdir() if x.is_dir() and not x.name.startswith(".")):
                found = True
                src = find_skill_source(d.name)
                mine = skill_ref(src) if src else "ไม่มีในเครื่อง"
                out(" - %s/%s | โครงการ %s | เครื่องนี้ %s" % (rel, d.name, skill_ref(d), mine))
        if not found:
            out("ยังไม่มี ให้ PM รัน skills --packs all")
        return 0
    team = load_team(proj)
    by = "-"
    if team:
        ident = get_identity(args.agent)
        me = member_by_email(team, ident["email"]) if ident else None
        if not me or "PM" not in me["roles"]:
            raise Fail("การคัดลอกหรือปรับ Skill ในโครงการทำโดยผู้มีบทบาท PM เพราะมีผลกับทุกคนในทีม "
                       "ให้ส่ง Handoff GENERAL ถึง PM")
        by = me["code"]
    packs = args.packs or cfg.get("skill_packs") or "all"
    targets = ("claude", "codex") if args.target == "both" else (args.target,)
    missing = copy_project_skills(proj, packs, targets, by)
    return 1 if missing else 0


def _sync_label(p: Path) -> str:
    for part in p.parts:
        k = nfc(part).strip().casefold()
        for name, label in SYNC_PARTS:
            if k == name:
                return label
        for name, label in SYNC_PREFIXES:
            if k.startswith(name):
                return label
    return ""


def is_synced_folder(p: Path) -> str:
    """Label of the sync client that keeps this folder (or a folder above it) in step, '' when none is seen.
    Looks at the path as written and at the real path behind symlinks; a folder is told by the name of a path
    part, whatever its case: Google Drive, GoogleDrive-<account>, My Drive, Shared drives, CloudStorage,
    OneDrive<anything>, Dropbox, iCloud Drive, Mobile Documents, SharePoint."""
    p = Path(p)
    label = _sync_label(p)
    if not label:
        try:
            label = _sync_label(Path(os.path.realpath(str(p))))
        except (OSError, ValueError):
            pass
    return label


def folder_survey(p: Path) -> list:
    try:
        entries = [e.name for e in os.scandir(p) if not e.name.startswith(".")
                   and e.name not in SKIP_FILES and e.name not in ROOT_FILES_OK]
    except OSError:
        entries = []
    lines = []
    sync = is_synced_folder(p)
    lines.append("โฟลเดอร์ปัจจุบัน: %s" % p)
    lines.append("มีไฟล์และโฟลเดอร์อยู่ %d รายการ | โฟลเดอร์ซิงก์: %s" % (
        len(entries), sync or "ไม่พบ (ทีมจะใช้ร่วมกันไม่ได้ ถ้าไม่ได้อยู่ใน Google Drive OneDrive หรือ SharePoint)"))
    if p == home().resolve() or p == Path(p.anchor):
        lines.append("คำเตือน: นี่คือโฟลเดอร์ Home หรือรากของดิสก์ ห้ามตั้งค่าที่นี่ ให้ผู้ใช้เปิด AI ในโฟลเดอร์โครงการ")
    elif entries:
        lines.append("แนะนำ: init --adopt (มีไฟล์อยู่แล้ว เพิ่มเฉพาะชั้น AI ไม่ย้ายไฟล์เดิม) ตัวอย่าง: %s"
                     % ", ".join(sorted(entries)[:6]))
    else:
        lines.append("แนะนำ: init --new (โฟลเดอร์ว่าง สร้างโครงสร้างมาตรฐาน iCE)")
    return lines


def project_skill_warning(proj: Path) -> str | None:
    for rel in PROJECT_SKILL_DIRS.values():
        d = proj / rel / SKILL_NAME
        if not (d / "VERSION").exists():
            continue
        pv, mv = skill_version(d), skill_version()
        if d.resolve() == SKILL_DIR or pv == mv:
            return None
        if version_tuple(pv) > version_tuple(mv):
            return ("Skill ในโครงการเป็นรุ่น %s ใหม่กว่าในเครื่องนี้ (%s) ให้ติดตั้งใหม่: git clone "
                    "แล้วรัน install.py (ดู _claude/README_ทำงานร่วมกัน.md)" % (pv, mv))
        return ("Skill ในเครื่องนี้เป็นรุ่น %s ใหม่กว่าสำเนาในโครงการ (%s) ให้ PM รัน skills เพื่อปรับสำเนาในโครงการ"
                % (mv, pv))
    return None


# ---------------------------------------------------------------- start

def install_warning() -> str | None:
    try:
        info = json.loads(read_text(SKILL_DIR / ".install.json"))
    except (OSError, ValueError):
        return None
    master = Path(info.get("master_path", ""))
    try:
        if master.is_dir() and (master / "VERSION").exists():
            mv, iv = skill_version(master), skill_version()
            if version_tuple(mv) > version_tuple(iv):
                return ("Skill ที่ติดตั้งเป็นรุ่น %s แต่ต้นฉบับเป็นรุ่น %s ให้รัน install.py จากโฟลเดอร์ต้นฉบับอีกครั้ง"
                        % (iv, mv))
    except OSError:
        return None
    return None


def cmd_start(args) -> int:
    proj = find_project(args.project)
    today = now().strftime("%Y-%m-%d")
    if detect_agent(args.agent) == "codex":
        # Codex in its default sandbox cannot write outside the project: every later write would stop at the
        # lock. Say what to set up, once, before anything else, and do not go on as if the session were usable
        blocked = codex_state_problem(proj)
        if blocked:
            out("STATE: CODEX_SETUP", *codex_setup_lines(*blocked))
            return 1
    vw = install_warning()
    if not proj:
        here = (Path(args.project).expanduser() if args.project else Path.cwd()).resolve()
        out("STATE: NO_PROJECT",
            "โฟลเดอร์นี้ยังไม่ได้ตั้งค่าทีม (ไม่พบ _claude/TEAM.md)", *folder_survey(here))
        out("ขั้นต่อไป: ตั้งค่าโครงการตาม references/project-setup.md ของ Skill netsuite-team-collab "
            "ถามผู้ใช้ทีละข้อพร้อมคำตอบที่แนะนำ (แบบ grill-me) ห้ามสร้างโฟลเดอร์หรือไฟล์ก่อนผู้ใช้ยืนยันสรุป "
            "แล้วจึงรัน init, register, skills และเติม PROJECT.md")
        if vw:
            out("คำเตือน: " + vw)
        return 0
    ident = get_identity(args.agent)
    if not ident:
        out("STATE: NO_IDENTITY", "โครงการ: %s" % proj.name,
            "ไม่พบบัญชี Claude Code หรือ Codex ในเครื่องนี้ จึงไม่รู้ว่าใครใช้งาน",
            "ให้ถามอีเมลจากผู้ใช้ แล้วรันคำสั่งอีกครั้งโดยตั้งค่าตัวแปร NSTEAM_EMAIL")
        return 0
    team = load_team(proj)
    me = member_by_email(team, ident["email"])
    if not me:
        out("STATE: NOT_REGISTERED",
            "โครงการ: %s | %s" % (project_config(proj).get("name") or proj.name, today),
            "ผู้ใช้: %s (%s | %s) ยังไม่เคยใช้โฟลเดอร์นี้" % (
                mask_email(ident["email"]), ident["name"] or "ไม่มีชื่อในบัญชี", ident["source"]),
            "ให้ทำ Onboarding: ถามทีละคำถาม 1) ชื่อที่ใช้แสดง 2) รหัสย่อ 3) บทบาทในโครงการนี้ (FC TC DEV PM เลือกได้หลายบทบาท)",
            "แล้วรัน: register --name \"<ชื่อ>\" --code <รหัส> --roles <FC,TC,...> จากนั้นรัน start อีกครั้ง",
            "รหัสที่มีคนใช้แล้ว (รวมรหัสของผู้ที่ออกจากทีมแล้ว ซึ่งใช้ซ้ำไม่ได้): %s" % (", ".join(used_codes(proj, team)) or "ยังไม่มี"))
        return 0

    try:        # TEAM.md is a view of the register events: bring it in line when events arrived by sync
        if rewrite_team_md(proj)[0]:
            team = load_team(proj)
            me = member_by_email(team, ident["email"]) or me
    except Exception:   # noqa: BLE001 - the view never stops a session from starting
        pass
    page_lines = refresh_page(proj)     # first: what follows is then read once, from the same files as the page
    board_text, s, items = build_board(proj)
    mine, answered = inbox_for(items, me)
    out("STATE: OK",
        "โครงการ: %s | %s" % (project_config(proj).get("name") or proj.name, today),
        "ผู้ใช้: %s (%s) | บทบาท: %s | %s | %s" % (
            me["name"], me["code"], ", ".join(me["roles"]), mask_email(ident["email"]), ident["source"]))
    own = [f for f, rs in MEMORY_OWNERS.items() if set(rs) & set(me["roles"])]
    out("ความจำกลางที่คุณแก้ได้: %s | ไฟล์อื่นให้เสนอผ่าน Handoff" % (", ".join(own) or "ไม่มี"))
    out("Handoff ถึงคุณหรือบทบาทของคุณ (%d):" % len(mine))
    for h in mine[:15]:
        out(" - " + fmt_line(h) + " | จาก %s ถึง %s" % (h["from"], h["to"]))
    if len(mine) > 15:
        out(" - และอีก %d ไฟล์ ดูด้วย inbox" % (len(mine) - 15))
    if answered:
        out("ไฟล์ของคุณที่มีคำตอบ (%d) ปรับสถานะด้วย handoff sync หรือ handoff close:" % len(answered))
        for h in answered[:10]:
            out(" - " + fmt_line(h) + " | ตอบโดย %s" % ", ".join(sorted({r["from"] for r in h["replies"]})))
    out("BOARD: เปิดอยู่ %d | รอรับ %d | รับแล้ว %d | เสร็จรอปิด %d | รอรับเกิน %d วัน %d" % (
        s["open"], s["wait"], s["ack"], s["done"], STALE_DAYS, s["stale"]))
    view = load_tracker(proj)
    works = view["works"]
    if works:
        my_issues = [i for w in works for i in open_issues(w) if is_mine(i["assignee"], me)]
        my_works = [w for w in works if w["stage"] not in STAGE_END and is_mine(w["holder"], me)]
        out("งานติดตาม: Issue เปิดของคุณ %d (เกินกำหนด %d) | งานที่คุณถือ %d | ทั้งโครงการ %d รหัสงาน Issue เปิด %d | "
            "ดูรายละเอียดด้วย track issue list --mine หรือเปิด _claude/%s" % (
                len(my_issues), sum(is_overdue(i["due"]) for i in my_issues), len(my_works),
                len(works), sum(len(open_issues(w)) for w in works), DASH_NAME))
    for line in page_lines:
        out(line)
    warns = []

    def some(lines, limit, more):
        """The first few of a kind, and how many more there are: nothing is dropped without saying so."""
        warns.extend(lines[:limit])
        if len(lines) > limit:
            warns.append(more % (len(lines) - limit))
    if vw:
        warns.append(vw)
    lost = untracked_works(items, tracker_ids(view))
    if lost:
        warns.append("มี Handoff ของรหัสงานที่ยังไม่ถูกติดตาม: %s%s ให้สร้างด้วย track new โดยใช้ข้อมูลจาก Requirement Log"
                     % (", ".join(lost[:5]), " และอีก %d รหัส" % (len(lost) - 5) if len(lost) > 5 else ""))
    if view["fatal"]:
        warns.append(view["fatal"])
    some(["ข้อมูลติดตามงาน: " + x for x in view["warnings"]], 5,
         "ข้อมูลติดตามงาน: และอีก %%d คำเตือน ดูทั้งหมดด้วยคำสั่ง dashboard หรือส่วนบนของ _claude/%s" % DASH_NAME)
    copies = [c for w in works for c in w["copies"]]
    if copies:
        warns.append("พบสำเนาที่ซิงก์ชนกันของไฟล์ติดตาม %d รายการ (เช่น %s) ถูกนับรวมแล้วโดยอัตโนมัติ ไม่ต้องทำอะไร และห้ามลบ"
                     % (len(copies), copies[0]))
    dash_cc = {"_claude/" + x.name for x in dashboard_conflicts(proj)}
    if dash_cc:
        warns.append("พบสำเนาที่ซิงก์ชนกันของ %s %d ไฟล์ เป็นไฟล์ที่สร้างอัตโนมัติ รันคำสั่ง dashboard เพื่อลบและสร้างใหม่"
                     % (DASH_NAME, len(dash_cc)))
    if not works and not view["broken"] and (page_work_count(proj / "_claude" / DASH_NAME) or 0) > 0:
        warns.append("ไม่พบข้อมูลติดตามงานใน _claude/tracker/ ทั้งที่หน้า %s แสดงงานอยู่ โฟลเดอร์อาจยังซิงก์มาไม่ถึง หน้าเดิมถูกเก็บไว้" % DASH_NAME)
    sw = project_skill_warning(proj)
    if sw:
        warns.append(sw)
    others = [cc for cc in conflict_copies(proj / "_claude", limit=500) if Path(cc).as_posix() not in dash_cc]
    some(["สำเนาที่ซิงก์ชนกัน: %s (เปิดเทียบกับไฟล์หลัก รวมเนื้อหา แล้วแจ้งเจ้าของไฟล์ ห้ามลบเอง)" % cc for cc in others], 5,
         "สำเนาที่ซิงก์ชนกัน: และอีก %d ไฟล์ใน _claude/ (ดูรายชื่อด้วยคำสั่ง board)")
    for g in find_git(proj):
        warns.append("พบ %s ในโฟลเดอร์ที่ซิงก์ โค้ดต้องอยู่ใน Git นอกโฟลเดอร์นี้ (ดู 40-Build/GIT.md)" % g)
    stale_mine = [h for h in mine if h["eff"] == ST_WAIT and age_days(h) > STALE_DAYS]
    if stale_mine:
        warns.append("มี Handoff ถึงคุณที่รอรับเกิน %d วัน %d ไฟล์" % (STALE_DAYS, len(stale_mine)))
    if s["bad"]:
        warns.append("มีไฟล์ใน handoff ที่ชื่อไม่ตรงรูปแบบ %d ไฟล์ (ดูรายละเอียดด้วย board)" % s["bad"])
    codes = [m["code"].casefold() for m in team]
    if len(set(codes)) != len(codes):
        warns.append("TEAM.md มีรหัสซ้ำกัน ให้เจ้าของแถวแก้รหัสของตัวเอง")
    if not (proj / "_claude" / "PROJECT.md").exists():
        warns.append("ไม่พบ _claude/PROJECT.md")
    if warns:
        out("คำเตือน:")
        for w in warns:
            out(" - " + w)
    out("ขั้นต่อไป: อ่าน _claude/PROJECT.md และไฟล์ Handoff ที่ถึงคุณ (อ่านคู่กับไฟล์ตอบ) ก่อนเริ่มงาน | PROD อ่านอย่างเดียว")
    return 0


# ---------------------------------------------------------------- cli

def build_parser() -> argparse.ArgumentParser:
    def commons(default):
        c = argparse.ArgumentParser(add_help=False)
        c.add_argument("--project", default=default,
                       help="โฟลเดอร์โครงการ (ค่าเริ่มต้น: โฟลเดอร์ปัจจุบันหรือโฟลเดอร์แม่)")
        c.add_argument("--agent", default=default, choices=("claude", "codex"),
                       help="AI ที่กำลังใช้ (เลือกบัญชีที่จะอ่าน)")
        return c
    # SUPPRESS on sub-commands so a value given before the sub-command is not reset to None.
    common = commons(argparse.SUPPRESS)
    ap = argparse.ArgumentParser(prog="nsteam", description="netsuite-team-collab helper",
                                 parents=[commons(None)])
    sub = ap.add_subparsers(dest="cmd")

    def add(name, fn, help_):
        p = sub.add_parser(name, parents=[common], help=help_)
        p.set_defaults(fn=fn)
        return p

    p = add("whoami", cmd_whoami, "แสดงผู้ใช้จากบัญชี AI (ปิดบังอีเมล)")
    p.add_argument("--full", action="store_true", help="แสดงอีเมลเต็ม (เมื่อผู้ใช้ขอเท่านั้น)")
    add("start", cmd_start, "เริ่ม Session: ตัวตน งานค้าง คำเตือน")
    p = add("register", cmd_register, "ลงทะเบียนหรือปรับข้อมูลของตัวเอง (บันทึกใน _claude/team-log/ แล้วปรับ TEAM.md)")
    p.add_argument("--name")
    p.add_argument("--code")
    p.add_argument("--roles", help="FC,TC,DEV,PM")
    p.add_argument("--leave", action="store_true", help="ออกจากทีมของโครงการนี้ (ไฟล์ที่เคยเขียนไม่ถูกลบ)")
    p = add("team", cmd_team, "รายชื่อทีม")
    p.add_argument("--full", action="store_true")
    p = add("init", cmd_init, "ตั้งค่าโครงการ")
    g = p.add_mutually_exclusive_group(required=True)
    g.add_argument("--new", action="store_true", help="โครงการใหม่: สร้างโครงสร้างเต็ม")
    g.add_argument("--adopt", action="store_true", help="โครงการเดิม: เพิ่มเฉพาะชั้น AI")
    p.add_argument("--name", help="ชื่อโครงการ")
    p.add_argument("--block-position", choices=("top", "bottom"), default="top")
    p.add_argument("--force", action="store_true", help="ตั้งค่าแม้มี _claude/ ของระบบเดิมอยู่แล้ว")
    p.add_argument("--skills", help="คัดลอก Skill ชุดนี้ลงโครงการด้วย: core, dev, consult หรือ all (core รวมเสมอ)")
    p.add_argument("--skill-target", choices=("claude", "codex", "both"), default="both")
    p = add("skills", cmd_skills, "คัดลอกหรือปรับ Skill ในโครงการ (.claude/skills และ .agents/skills)")
    p.add_argument("--packs", help="core, dev, consult หรือ all (ค่าเริ่มต้น ชุดที่โครงการเลือกไว้ หรือ all)")
    p.add_argument("--target", choices=("claude", "codex", "both"), default="both")
    p.add_argument("--list", action="store_true", help="ดูรุ่นของ Skill ในโครงการเทียบกับในเครื่อง")
    add("inbox", cmd_inbox, "Handoff ที่เปิดอยู่ถึงฉันหรือบทบาทของฉัน")
    add("board", cmd_board, "สร้าง _claude/BOARD.md ใหม่")
    add("docs", cmd_docs, "สร้าง _claude/DOCS.md ใหม่")
    p = add("scan", cmd_scan, "ตรวจเนื้อหาต้องห้าม")
    p.add_argument("file", nargs="?")
    p.add_argument("--text")

    h = sub.add_parser("handoff", help="ส่งต่องาน")
    hs = h.add_subparsers(dest="hcmd")

    def hadd(name, fn, help_):
        q = hs.add_parser(name, parents=[common], help=help_)
        q.set_defaults(fn=fn)
        return q

    p = hadd("new", cmd_handoff_new, "สร้างไฟล์ร่างจากแม่แบบตามประเภท")
    p.add_argument("--type", required=True, help="FC-TC TC-DEV DEV-TC DEV-FC FC-DEV FC-PM PM-TC GENERAL")
    p.add_argument("--to", help="รหัสบุคคล หรือบทบาท FC TC DEV PM ALL")
    p.add_argument("--work", help="รหัสงาน เช่น REQ-012")
    p.add_argument("--topic", required=True)
    p = hadd("send", cmd_handoff_send, "ตรวจแล้วส่งไฟล์ร่างเข้า _claude/handoff/")
    p.add_argument("draft")
    p.add_argument("--confirm-sensitive", action="store_true", help="ผู้ใช้ยืนยันแล้วว่าไม่ใช่ความลับ")
    p = hadd("check", cmd_handoff_check, "ตรวจเช็กลิสต์และเนื้อหาต้องห้ามของไฟล์")
    p.add_argument("file")
    p = hadd("reply", cmd_handoff_reply, "ตอบเป็นไฟล์ใหม่")
    p.add_argument("--to-file", required=True)
    p.add_argument("--status", help="รับแล้ว | ปิด (คำตอบต่อไฟล์ต้นทาง)")
    p.add_argument("--note", help="ข้อความตอบสั้น")
    p.add_argument("--topic")
    p.add_argument("--send", action="store_true", help="ส่งทันทีโดยไม่ผ่านไฟล์ร่าง")
    p.add_argument("--needs-answer", action="store_true", help="คำตอบนี้ต้องการให้อีกฝ่ายตอบกลับ")
    p.add_argument("--confirm-sensitive", action="store_true")
    p = hadd("close", cmd_handoff_close, "ผู้เขียนปิดไฟล์ของตัวเอง")
    p.add_argument("file")
    p.add_argument("--status", help="ค่าเริ่มต้น ปิด")
    hadd("sync", cmd_handoff_sync, "ปรับสถานะไฟล์ของตัวเองตามคำตอบที่ได้รับ")

    p = add("dashboard", cmd_dashboard, "สร้าง _claude/DASHBOARD.html ใหม่จากข้อมูลติดตามงานและ Handoff")
    p.add_argument("--accept-empty", action="store_true",
                   help="เขียนหน้าว่างแม้หน้าเดิมแสดงงานอยู่ (ใช้เมื่องานที่ติดตามถูกลบออกจริงเท่านั้น)")
    tr = sub.add_parser("track", help="ติดตามงานต่อรหัสงาน (_claude/tracker/) แก้ผ่านคำสั่งเท่านั้น")
    ts = tr.add_subparsers(dest="tcmd")

    def tadd(parent, name, fn, help_):
        q = parent.add_parser(name, parents=[common], help=help_)
        q.set_defaults(fn=fn)
        return q

    def work_fields(q):
        q.add_argument("--module", help="โมดูล เช่น AP AR")
        q.add_argument("--type", help="ประเภทงานตาม Requirement Log")
        q.add_argument("--priority", help="ลำดับความสำคัญตาม Requirement Log")
        q.add_argument("--owner", help="เจ้าของงานตาม Requirement Log")
        q.add_argument("--due", help="กำหนดส่ง YYYY-MM-DD")

    p = tadd(ts, "new", cmd_track_new, "เริ่มติดตามรหัสงานใหม่จากแถวใน Requirement Log")
    p.add_argument("work", help="รหัสงาน เช่น REQ-012")
    p.add_argument("--title", required=True, help="ชื่องานตาม Requirement Log")
    work_fields(p)
    p = tadd(ts, "set", cmd_track_set, "ปรับข้อมูลงาน: ชื่อ โมดูล ประเภท ลำดับความสำคัญ เจ้าของ กำหนดส่ง (เฉพาะ PM)")
    p.add_argument("work")
    p.add_argument("--title")
    work_fields(p)
    p = tadd(ts, "stage", cmd_track_stage, "พักงาน ยกเลิกงาน หรือให้งานเดินต่อ (เฉพาะ PM) ขั้นอื่นมาจาก Handoff เท่านั้น")
    p.add_argument("work")
    p.add_argument("--set", required=True, help="HOLD | CANCELLED | resume")
    p = tadd(ts, "note", cmd_track_note, "บันทึกความคืบหน้าล่าสุดของงาน")
    p.add_argument("work")
    p.add_argument("text")
    p = tadd(ts, "show", cmd_track_show, "ดูรายละเอียดของรหัสงาน")
    p.add_argument("work")
    p = tadd(ts, "list", cmd_track_list, "รายการงานที่ติดตาม")
    p.add_argument("--open", action="store_true", help="เฉพาะงานที่ยังไม่เสร็จและไม่ยกเลิก")
    p.add_argument("--mine", action="store_true", help="เฉพาะงานที่ฉันหรือบทบาทของฉันถือ")
    tadd(ts, "sync", cmd_track_sync, "บอกรหัสงานที่มี Handoff แต่ยังไม่ถูกติดตาม และสร้างหน้าใหม่ (ไม่เขียนข้อมูลติดตาม)")

    isub = ts.add_parser("issue", help="Issue ของรหัสงาน: bug question task risk").add_subparsers(dest="icmd")
    p = tadd(isub, "add", cmd_issue_add, "เพิ่ม Issue")
    p.add_argument("work")
    p.add_argument("--type", required=True, choices=tuple(ISSUE_TYPES))
    p.add_argument("--title", required=True)
    p.add_argument("--assignee", help="รหัสบุคคลหรือบทบาท")
    p.add_argument("--severity", choices=SEVERITIES, default="medium")
    p.add_argument("--due", help="YYYY-MM-DD")
    p.add_argument("--detail", help="รายละเอียดเพิ่มเติม")
    p.add_argument("--source", help="ที่มา เช่น S-01 ใน Tech Design หรือชื่อไฟล์ Handoff")
    p.add_argument("--force", action="store_true",
                   help="เพิ่มแม้เพิ่งเพิ่ม Issue ชื่อและประเภทเดียวกันจากเครื่องนี้ภายใน 2 นาที (ปกติถือเป็นคำสั่งซ้ำ)")
    p = tadd(isub, "update", cmd_issue_update, "ปรับความคืบหน้าของ Issue")
    p.add_argument("issue", help="เช่น REQ-001-SRP-02")
    p.add_argument("--status", help="open doing blocked")
    p.add_argument("--note")
    p.add_argument("--assignee")
    p.add_argument("--severity", choices=SEVERITIES)
    p.add_argument("--type", choices=tuple(ISSUE_TYPES))
    p.add_argument("--due")
    p.add_argument("--title")
    p.add_argument("--detail")
    p.add_argument("--source")
    p = tadd(isub, "close", cmd_issue_close, "ปิด Issue (ผู้รับผิดชอบ ผู้แจ้ง หรือ PM)")
    p.add_argument("issue")
    p.add_argument("--resolution", required=True)
    p = tadd(isub, "reopen", cmd_issue_reopen, "เปิด Issue ที่ปิดแล้วใหม่ (ผู้รับผิดชอบ ผู้แจ้ง หรือ PM)")
    p.add_argument("issue")
    p.add_argument("--note", help="เหตุผลที่เปิดใหม่")
    p = tadd(isub, "list", cmd_issue_list, "รายการ Issue ที่เปิดอยู่")
    p.add_argument("--mine", action="store_true")
    p.add_argument("--work")
    p.add_argument("--all", action="store_true", help="รวมที่ปิดแล้ว")

    osub = ts.add_parser("object", help="Script และ Object ของรหัสงาน").add_subparsers(dest="ocmd")
    p = tadd(osub, "add", cmd_object_add, "เพิ่มหรือปรับ Script ID หรือ Object ID")
    p.add_argument("work")
    p.add_argument("--id", required=True)
    p.add_argument("--kind", choices=OBJ_KINDS, default="script")
    p.add_argument("--name")
    p.add_argument("--note")
    p = tadd(osub, "rm", cmd_object_rm, "ลบรายการ Object ออกจากไฟล์ติดตาม")
    p.add_argument("work")
    p.add_argument("--id", required=True)

    dsub = ts.add_parser("doc", help="เอกสารของรหัสงาน (ลิงก์ไปไฟล์จริงในโครงการ)").add_subparsers(dest="dcmd")
    p = tadd(dsub, "add", cmd_doc_add, "เพิ่มลิงก์เอกสาร")
    p.add_argument("work")
    p.add_argument("--path", required=True, help="ทางอ้างอิงจากโฟลเดอร์โครงการ")
    p.add_argument("--kind", choices=DOC_KINDS, help="FS TD TEST REQ OTHER (ไม่ระบุ = เดาจากชื่อไฟล์)")
    p.add_argument("--label")
    p = tadd(dsub, "rm", cmd_doc_rm, "ลบลิงก์เอกสารออกจากไฟล์ติดตาม (ไม่แตะไฟล์จริง)")
    p.add_argument("work")
    p.add_argument("--path", required=True)
    return ap


def main(argv=None) -> int:
    for s in (sys.stdout, sys.stderr):
        try:
            s.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass
    ap = build_parser()
    args = ap.parse_args(argv)
    if not getattr(args, "fn", None):
        ap.print_help()
        return 1
    try:
        return args.fn(args)
    except Fail as e:
        print("ERROR: %s" % e, file=sys.stderr)
        return 1
    finally:
        for p in list(_LOCKS):      # nothing should be left; a lock this process still holds is given back
            _LOCKS[p][0] = 1
            lock_release(p)


if __name__ == "__main__":
    sys.exit(main())
