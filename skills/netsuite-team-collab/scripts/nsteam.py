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
  NSTEAM_NOW        fixed "now", ISO format, e.g. 2026-12-04T09:30
  NSTEAM_DRAFT_DIR  where handoff drafts are kept before sending
"""
from __future__ import annotations

import argparse
import base64
import datetime as dt
import hashlib
import json
import os
import re
import shutil
import sys
import tempfile
import unicodedata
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
SYNC_HINTS = (("GoogleDrive", "Google Drive"), ("Google Drive", "Google Drive"), ("OneDrive", "OneDrive"),
              ("SharePoint", "SharePoint"), ("Dropbox", "Dropbox"), ("CloudStorage", "Cloud Storage"))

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
    return read_text(p)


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


def load_team(proj: Path) -> list[dict]:
    try:
        return parse_team(read_text(proj / "_claude" / "TEAM.md"))
    except OSError:
        return []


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
    code = nfc(args.code.strip())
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

    team_path = proj / "_claude" / "TEAM.md"
    # Re-read immediately before writing: another member may have just synced a new row.
    raw = team_path.read_bytes() if team_path.exists() else b""
    text = raw.decode("utf-8-sig") if raw else render(template("TEAM.md"), {"PROJECT_NAME": proj.name})
    team = parse_team(text)
    other = member_by_code(team, code)
    if other and other["email"] != ident["email"]:
        raise Fail("รหัส %s มีผู้ใช้แล้ว (%s) ให้เลือกรหัสอื่น" % (code, other["name"]))
    today = now().strftime("%Y-%m-%d")
    mine = member_by_email(team, ident["email"])
    row = "| %s | %s | %s | %s | %s | %s |" % (
        ident["email"], name, code, ", ".join(roles), mine["since"] if mine else today, today)
    nl = "\r\n" if "\r\n" in text else "\n"
    lines = text.split(nl)
    if mine:
        lines[mine["line"]] = row
    else:
        table = [i for i, l in enumerate(lines) if l.strip().startswith("|")]
        if table:
            lines.insert(table[-1] + 1, row)
        else:
            while lines and not lines[-1].strip():
                lines.pop()
            lines += ["", TEAM_HEADER, TEAM_SEP, row, ""]
    atomic_write(team_path, nl.join(lines), keep_bom_of=raw)
    out("%s: %s (%s) | บทบาท: %s | %s" % (
        "ปรับข้อมูลแล้ว" if mine else "ลงทะเบียนแล้ว", name, code, ", ".join(roles),
        mask_email(ident["email"])))
    if mine and nfc(mine["code"]) != code:
        out("คำเตือน: เปลี่ยนรหัสจาก %s เป็น %s ไฟล์ Handoff เดิมยังใช้รหัสเก่า จะไม่ขึ้นใน Inbox ของรหัสใหม่"
            % (mine["code"], code))
    for w in conflict_copies(proj / "_claude"):
        out("คำเตือน: พบสำเนาที่ซิงก์ชนกัน: %s" % w)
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
    """Read every handoff file. Returns (list, [unparseable names])."""
    d = handoff_dir(proj)
    items, bad = [], []
    if not d.is_dir():
        return items, bad
    for p in sorted(d.iterdir(), key=lambda x: nfc(x.name)):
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
        h["type"] = (hdr.get("ประเภท", "GENERAL").split("|")[0].strip()
                     .upper().replace("->", "-") or "GENERAL")
        h["reply_to"] = nfc(hdr.get("ตอบไฟล์", "-").strip().strip("`").strip())
        h["ack"] = norm_status(hdr.get("ตอบว่า"))
        h["total"], h["missing"] = checklist_state(text)
        items.append(h)
    by_name = {h["name"]: h for h in items}
    for h in items:
        h["replies"] = []
    for h in items:
        tgt = by_name.get(h["reply_to"])
        if tgt is not None and tgt is not h:
            tgt["replies"].append(h)
    for h in items:
        to_all = h["to"].upper() == ALL
        # A handoff to ALL is information for everyone: a reply acknowledges, it does not claim.
        acks = [] if to_all else [r for r in h["replies"] if r["ack"] in (ST_ACK, ST_CLOSED)]
        h["claimer"] = acks[0]["from"] if acks else None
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
    return max(0, (now().date() - h["ts"].date()).days)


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

def cmd_handoff_new(args) -> int:
    proj, me = require_member(args)
    t = norm_type(args.type)
    frm_role, to_role, title, gate = TYPES[t]
    to = args.to or to_role
    if not to:
        raise Fail("ประเภท GENERAL ต้องระบุ --to (รหัสบุคคล หรือบทบาท FC TC DEV PM ALL)")
    to = resolve_to(load_team(proj), to)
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
        "GATE": "-", "DATE": ts.strftime("%Y-%m-%d %H:%M"), "FROM_NAME": me["name"],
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
    return 0


def _set_status(p: Path, status: str) -> bool:
    raw = p.read_bytes()  # re-read immediately before writing
    text = raw.decode("utf-8-sig")
    line = "- **สถานะ:** %s" % status
    if STATUS_LINE_RE.search(text):
        new = STATUS_LINE_RE.sub(lambda _: line, text, count=1)
    else:
        nl = "\r\n" if "\r\n" in text else "\n"
        parts = text.split(nl, 1)
        new = parts[0] + nl + nl + line + nl + (parts[1] if len(parts) > 1 else "")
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
    changed = _set_status(p, status)
    out("%s: %s -> %s" % ("ปรับสถานะแล้ว" if changed else "สถานะเดิมอยู่แล้ว", p.name, status))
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
        for h in sorted(holders[k], key=lambda x: (x["ts"], x["name"])):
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
            hs = sorted(works[w], key=lambda x: (x["ts"], x["name"]))
            main = [h for h in hs if h["type"] != "REPLY"] or hs
            h = main[-1]
            L.append("| %s | %s | %s -> %s | %s | %s | %s | %d | %s |" % (
                w, "%s %s" % (h["type"], TYPES.get(h["type"], ("", "", "", ""))[2]), h["from"], h["to"],
                h["holder"] or "-", h["eff"], h["ts"].strftime("%Y-%m-%d"), len(hs), h["name"]))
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
    found = []
    if not root.is_dir():
        return found
    for dp, dns, fns in os.walk(root):
        dns[:] = [d for d in dns if d not in (".git", "node_modules")]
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
    L.append("| `_claude/` | ชั้นข้อมูลที่ AI ดูแล: TEAM PROJECT DECISIONS BOARD DOCS และ handoff (ภายในเท่านั้น) |")
    return "\n".join(L)


def cmd_init(args) -> int:
    proj = Path(args.project).expanduser() if args.project else Path.cwd()
    if not proj.is_dir():
        raise Fail("ไม่พบโฟลเดอร์ %s" % proj)
    proj = proj.resolve()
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
        atomic_write(cfg_path, json.dumps({"mode": mode, "name": name, "created": today,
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


def is_synced_folder(p: Path) -> str:
    s = str(p)
    for key, label in SYNC_HINTS:
        if key in s:
            return label
    return ""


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
            "รหัสที่มีคนใช้แล้ว: %s" % (", ".join(m["code"] for m in team) or "ยังไม่มี"))
        return 0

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
    warns = []
    if vw:
        warns.append(vw)
    sw = project_skill_warning(proj)
    if sw:
        warns.append(sw)
    for cc in conflict_copies(proj / "_claude", limit=5):
        warns.append("สำเนาที่ซิงก์ชนกัน: %s (เปิดเทียบกับไฟล์หลัก รวมเนื้อหา แล้วแจ้งเจ้าของไฟล์ ห้ามลบเอง)" % cc)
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
    p = add("register", cmd_register, "เพิ่มหรือปรับแถวของตัวเองใน TEAM.md")
    p.add_argument("--name", required=True)
    p.add_argument("--code", required=True)
    p.add_argument("--roles", required=True, help="FC,TC,DEV,PM")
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


if __name__ == "__main__":
    sys.exit(main())
