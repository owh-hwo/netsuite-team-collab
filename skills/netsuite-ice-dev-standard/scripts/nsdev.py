#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""nsdev - iCE development standard helper for NetSuite work.

  name      propose and validate script IDs and custom object IDs (length and charset)
  check     lint a source tree: naming, header, API version, object script IDs
  header    print, insert or extend the standard file header
  context   read a team project folder (_claude/) for interview recommendations
  sandbox-check   confirm an account alias is a non-production account in PROJECT.md
  scaffold-tests  write Jest config and test skeletons into a Git repo (no npm install)
  evidence  template | check | build   the Unit Test Result workbook

Standard library only, except `evidence build` which needs openpyxl and Pillow.
ID length limits come from the SDF metadata inside SuiteCloud CLI 2025.2.1
(see references/naming.md). No network access.
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

SKILL_DIR = Path(__file__).resolve().parent.parent
TEMPLATES = SKILL_DIR / "templates"

PREFIXES = {"ice": "iCE product or reusable iCE asset", "xcust": "customer customization"}

# code: (@NScriptType value, SDF object element, label, user sees it on screen)
TYPE_CODES = {
    "ue": ("UserEventScript", "usereventscript", "User Event Script", False),
    "cs": ("ClientScript", "clientscript", "Client Script", True),
    "sl": ("Suitelet", "suitelet", "Suitelet", True),
    "mr": ("MapReduceScript", "mapreducescript", "Map/Reduce Script", False),
    "ss": ("ScheduledScript", "scheduledscript", "Scheduled Script", False),
    "rl": ("Restlet", "restlet", "RESTlet", False),
    "wa": ("WorkflowActionScript", "workflowactionscript", "Workflow Action Script", False),
    "pl": ("Portlet", "portlet", "Portlet Script", True),
    "mu": ("MassUpdateScript", "massupdatescript", "Mass Update Script", False),
    "bi": ("BundleInstallationScript", "bundleinstallationscript", "Bundle Installation Script", False),
    "si": ("SDFInstallationScript", "sdfinstallationscript", "SDF Installation Script", False),
    "ca": ("CustomRecordActionScript", "customrecordactionscript", "Custom Record Action Script", False),
    "gl": ("", "customglplugin", "Custom GL Lines Plug-in", False),
    "pt": ("", "plugintype", "Custom Plug-in Type", False),
    "pi": ("plugintypeimpl", "pluginimplementation", "Custom Plug-in Implementation", False),
    "ec": ("", "emailcaptureplugin", "Email Capture Plug-in", False),
    "bp": ("", "bankstatementparserplugin", "Bank Statement Parser Plug-in", False),
    "px": ("", "", "Other plug-in type (name the type in the header)", False),
}
LIB_CODE = "lib"

BASE_MODULES = {
    "gl": "General Ledger", "ap": "Accounts Payable", "ar": "Accounts Receivable",
    "po": "Purchasing", "so": "Sales and Order to Cash", "inv": "Inventory",
    "fa": "Fixed Assets", "tax": "Tax (VAT)", "wht": "Withholding Tax",
    "cm": "Cash Management", "bud": "Budget", "lease": "Lease",
    "mfg": "Manufacturing and Production", "int": "Integration", "rpt": "Report",
    "com": "Common and shared library", "admin": "Administration and setup",
}

# kind: (SDF script ID prefix, max total length from SDF metadata, parts after <p>, meaning)
KINDS = {
    "script": ("customscript", 40, ("type", "module", "name"), "Script record (all script and plug-in types)"),
    "deploy": ("customdeploy", 40, ("type", "module", "name"), "Script deployment"),
    "param": ("custscript", 40, ("abbr", "name"), "Script parameter"),
    "custbody": ("custbody", 38, ("name",), "Transaction body field"),
    "custcol": ("custcol", 37, ("name",), "Transaction column field and item option"),
    "custentity": ("custentity", 40, ("name",), "Entity field"),
    "custitem": ("custitem", 38, ("name",), "Item field"),
    "custevent": ("custevent", 39, ("name",), "CRM field"),
    "custitemnumber": ("custitemnumber", 44, ("name",), "Item number field"),
    "customrecord": ("customrecord", 40, ("module", "name"), "Custom record type"),
    "custrecord": ("custrecord", 40, ("abbr", "name"), "Custom record field and other custom field"),
    "customlist": ("customlist", 38, ("name",), "Custom list"),
    "customsearch": ("customsearch", 40, ("module", "name"), "Saved search"),
    "customworkflow": ("customworkflow", 40, ("module", "name"), "Workflow"),
    "custworkflow": ("custworkflow", 42, ("name",), "Workflow field"),
    "custwfstate": ("custwfstate", 41, ("name",), "Workflow state field"),
    "customrole": ("customrole", 40, ("name",), "Role"),
    "custform": ("custform", 99, ("rectype", "name"), "Entry, transaction and address form"),
    "custtmpl": ("custtmpl", 98, ("module", "name"), "Advanced PDF/HTML template"),
    "custemailtmpl": ("custemailtmpl", 99, ("module", "name"), "Email template"),
    "customtransaction": ("customtransaction", 40, ("name",), "Custom transaction type"),
    "cseg": ("cseg", 19, ("name",), "Custom segment"),
    "custtab": ("custtab", 40, ("name",), "Subtab"),
    "custsublist": ("custsublist", 40, ("name",), "Sublist"),
    "custimport": ("custimport", 40, ("module", "name"), "Saved CSV import"),
    "custcollection": ("custcollection", 60, ("module", "name"), "Translation collection"),
    "custcenter": ("custcenter", 99, ("name",), "Center"),
    "custcentertab": ("custcentertab", 99, ("name",), "Center tab"),
    "custcentercategory": ("custcentercategory", 99, ("name",), "Center category"),
    "custlink": ("custlink", 48, ("name",), "Center link"),
    "custdataset": ("custdataset", 99, ("module", "name"), "Workbook dataset"),
    "custworkbook": ("custworkbook", 99, ("module", "name"), "Workbook"),
}
KIND_BY_PREFIX = sorted(((v[0], k) for k, v in KINDS.items()), key=lambda x: -len(x[0]))

# SDF object XML element -> kind
ELEMENT_KIND = {
    "scriptdeployment": "deploy", "scriptcustomfield": "param",
    "transactionbodycustomfield": "custbody", "transactioncolumncustomfield": "custcol",
    "itemoptioncustomfield": "custcol", "entitycustomfield": "custentity",
    "itemcustomfield": "custitem", "crmcustomfield": "custevent",
    "itemnumbercustomfield": "custitemnumber", "customrecordtype": "customrecord",
    "customrecordcustomfield": "custrecord", "othercustomfield": "custrecord",
    "customlist": "customlist", "savedsearch": "customsearch", "workflow": "customworkflow",
    "workflowcustomfield": "custworkflow", "workflowstatecustomfield": "custwfstate",
    "role": "customrole", "entryForm": "custform", "transactionForm": "custform",
    "addressForm": "custform", "advancedpdftemplate": "custtmpl", "emailtemplate": "custemailtmpl",
    "customtransactiontype": "customtransaction", "customsegment": "cseg", "subtab": "custtab",
    "sublist": "custsublist", "savedcsvimport": "custimport",
    "translationcollection": "custcollection", "center": "custcenter", "centertab": "custcentertab",
    "centercategory": "custcentercategory", "centerlink": "custlink", "dataset": "custdataset",
    "workbook": "custworkbook",
}
for _code, _t in TYPE_CODES.items():
    if _t[1]:
        ELEMENT_KIND[_t[1]] = "script"
for _e in ("promotionsplugin", "advancedrevrecplugin", "platformextensionplugin", "datasetbuilderplugin",
           "ficonnectivityplugin", "shippingpartnersplugin", "fiparserplugin", "taxcalculationplugin",
           "consolidatedrateadjustorplugin", "paymentgatewayplugin", "workbookbuilderplugin"):
    ELEMENT_KIND[_e] = "script"

WORK_RE = re.compile(r"^[A-Z][A-Z0-9]{1,9}-\d{1,6}$")
TOKEN_RE = re.compile(r"^[a-z0-9]+(?:_[a-z0-9]+)*$")
ID_RE = re.compile(r"^[a-z][a-z0-9]*(?:_[a-z0-9]+)*$")
SYNC_MARKS = ("cloudstorage", "google drive", "googledrive", "my drive", "onedrive", "sharepoint", "dropbox")

# Words that would say the work came from an AI. Built in pieces so this file can be scanned too.
_ATTR_WORDS = ["cl" + "aude", "anth" + "ropic", "co" + "dex", "chat" + "gpt", "open" + "ai", "co" + "pilot",
               "gem" + "ini", "llm", "gpt"]
ATTR_RE = re.compile(
    r"(?i:(?<![A-Za-z0-9_])(?:" + "|".join(_ATTR_WORDS) + r")(?![A-Za-z0-9_]))"
    r"|(?<![A-Za-z0-9_])A\.?I\.?(?![A-Za-z0-9_])"
    r"|เอไอ|ปัญญาประดิษฐ์"
    r"|(?i:generated (?:by|with)|co-authored-by)")

STATUSES = ("PASS", "FAIL", "KNOWN_ISSUE", "NOT_RUN", "BLOCKED")
WRITE_ACTIONS = ("created", "updated")
RESULT_SCHEMA = "nsdev-evidence/1"

CASE_ORIGINAL = ["No", "Program Name", "Issue", "Root Cause", "Solution", "Test Case", "Date", "Ref.", "PIC",
                 "Status", "Consult Test"]
CASE_EXTRA = ["Work ID", "Script ID", "Account", "Record IDs", "Expected", "Actual"]


class Fail(Exception):
    def __init__(self, msg, code=1):
        super().__init__(msg)
        self.code = code


def out(*lines):
    for ln in lines:
        sys.stdout.write(str(ln) + "\n")


def today() -> dt.date:
    v = os.environ.get("NSDEV_NOW")
    if v:
        return dt.datetime.fromisoformat(v).date()
    return dt.date.today()


def read_text(p: Path) -> str:
    return p.read_bytes().decode("utf-8-sig")


def set_mode(path) -> None:
    """mkstemp creates 0600; give the file the normal mode of a new file."""
    try:
        mask = os.umask(0)
        os.umask(mask)
        os.chmod(path, 0o666 & ~mask)
    except OSError:
        pass


def atomic_write_bytes(p: Path, data: bytes) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".nsdev-tmp-", dir=str(p.parent))
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
        set_mode(tmp)
        os.replace(tmp, p)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def create_only(p: Path, text: str) -> bool:
    if p.exists():
        return False
    atomic_write_bytes(p, text.encode("utf-8"))
    return True


def template(name: str) -> str:
    return (TEMPLATES / name).read_text(encoding="utf-8")


def render(text: str, values: dict) -> str:
    return re.sub(r"\{\{(\w+)\}\}", lambda m: str(values.get(m.group(1), m.group(0))), text)


def in_synced_folder(p: Path) -> str | None:
    s = str(p.resolve()).lower()
    for mark in SYNC_MARKS:
        if mark in s:
            return mark
    cur = p.resolve()
    for d in [cur] + list(cur.parents):
        if (d / "_claude" / "TEAM.md").exists() or (d / "_claude" / "PROJECT.md").exists():
            return "_claude"
    return None


# ----------------------------------------------------------------------------- project

def find_project(start: str | None) -> Path | None:
    cur = Path(start).resolve() if start else Path.cwd().resolve()
    for d in [cur] + list(cur.parents):
        if (d / "_claude" / "TEAM.md").exists() or (d / "_claude" / "PROJECT.md").exists():
            return d
    return None


def project_of(args, required=False) -> Path | None:
    p = getattr(args, "project", None)
    proj = find_project(p)
    if p and not proj:
        raise Fail("ไม่พบโฟลเดอร์ _claude ใน %s" % p, 2)
    if required and not proj:
        raise Fail("ต้องระบุ --project <โฟลเดอร์โครงการที่มี _claude/PROJECT.md>", 2)
    return proj


def project_file(proj: Path | None, name: str) -> str:
    if not proj:
        return ""
    try:
        return read_text(proj / "_claude" / name)
    except OSError:
        return ""


def parse_team(text: str) -> list[dict]:
    members = []
    for line in text.splitlines():
        s = line.strip()
        if not s.startswith("|"):
            continue
        cells = [c.strip() for c in s.strip("|").split("|")]
        if len(cells) < 4 or "@" not in cells[0] or " " in cells[0]:
            continue
        members.append({"email": cells[0].lower(), "name": cells[1], "code": cells[2],
                        "roles": [r for r in re.split(r"[,\s/]+", cells[3].upper()) if r]})
    return members


def parse_accounts(text: str) -> list[dict]:
    """Rows of the account table in PROJECT.md section 2."""
    rows = []
    for line in text.splitlines():
        s = line.strip()
        if not s.startswith("|"):
            continue
        cells = [c.strip() for c in s.strip("|").split("|")]
        if len(cells) < 3 or set(cells[0]) <= set("-: ") or cells[0] in ("ชื่อย่อ", "อีเมล") or "@" in cells[0]:
            continue
        prod = cells[2]
        if prod not in ("ใช่", "ไม่"):
            continue
        rows.append({"alias": cells[0], "type": cells[1], "is_production": prod == "ใช่",
                     "connector": cells[3] if len(cells) > 3 else ""})
    return rows


def project_modules(proj: Path | None) -> dict:
    mods = {}
    for m in re.finditer(r"^\s*-\s*module-code:\s*([a-z][a-z0-9]{1,5})\s*(?:=\s*(.+))?$",
                         project_file(proj, "DECISIONS-TECH.md"), re.M):
        mods[m.group(1)] = (m.group(2) or "").strip()
    return mods


def project_prefix(proj: Path | None) -> str | None:
    m = re.search(r"^\s*-\s*naming-prefix:\s*(ice|xcust)\b", project_file(proj, "DECISIONS-TECH.md"), re.M)
    return m.group(1) if m else None


def project_customer(proj: Path | None) -> str:
    m = re.search(r"^\s*-\s*ลูกค้า:\s*(.+)$", project_file(proj, "PROJECT.md"), re.M)
    v = m.group(1).strip() if m else ""
    return "" if v.startswith("[TBD]") else v


def all_modules(proj: Path | None) -> dict:
    mods = dict(BASE_MODULES)
    mods.update(project_modules(proj))
    return mods


def resolve_author(proj: Path | None, code: str | None, name: str | None):
    team = parse_team(project_file(proj, "TEAM.md"))
    member = None
    if code:
        member = next((m for m in team if m["code"].casefold() == code.casefold()), None)
    elif os.environ.get("NSTEAM_EMAIL"):
        member = next((m for m in team if m["email"] == os.environ["NSTEAM_EMAIL"].lower()), None)
    if member:
        return member["code"], name or member["name"]
    if not code:
        raise Fail("ไม่ทราบผู้พัฒนา ให้ระบุ --author <รหัสใน TEAM.md> (ผู้พัฒนาที่รับผิดชอบงาน)", 2)
    if team:
        raise Fail("ไม่พบรหัส %s ใน _claude/TEAM.md ผู้เขียนต้องเป็นผู้พัฒนาที่ลงทะเบียนในโครงการ" % code, 2)
    return code, name or ""


def cmd_context(args) -> int:
    proj = project_of(args, required=True)
    out("PROJECT: %s" % proj.name)
    out("customer: %s" % (project_customer(proj) or "[ไม่พบ ให้ถามผู้พัฒนา]"))
    out("naming-prefix: %s" % (project_prefix(proj) or "[ไม่พบใน DECISIONS-TECH.md ให้ถาม: ice หรือ xcust]"))
    extra = project_modules(proj)
    out("module-codes (base): " + " ".join(BASE_MODULES))
    out("module-codes (project): " + (" ".join("%s=%s" % kv for kv in extra.items()) or "-"))
    accounts = parse_accounts(project_file(proj, "PROJECT.md"))
    if accounts:
        for a in accounts:
            out("account: %s | %s | production=%s | connector=%s" % (
                a["alias"], a["type"], "yes" if a["is_production"] else "no", a["connector"] or "-"))
    else:
        out("account: [ไม่พบตาราง Account ใน PROJECT.md ข้อ 2 ให้ถือว่าเป็น Production ทั้งหมด]")
    for m in parse_team(project_file(proj, "TEAM.md")):
        if "DEV" in m["roles"] or "TC" in m["roles"]:
            out("developer: %s | %s | %s" % (m["code"], m["name"], ",".join(m["roles"])))
    test = proj / "50-Test"
    out("evidence-folder: %s" % (str(test / "Unit Test") if test.exists() else
                                 "[ไม่มี 50-Test ให้ใช้โฟลเดอร์ทดสอบตามแผนที่โฟลเดอร์ใน PROJECT.md ข้อ 7 แล้วส่งด้วย --out-dir]"))
    return 0


def sandbox_status(proj: Path | None, alias: str):
    """Returns (ok, message). Unknown alias counts as Production."""
    accounts = parse_accounts(project_file(proj, "PROJECT.md"))
    hit = next((a for a in accounts if a["alias"].casefold() == alias.casefold()), None)
    if not hit:
        return False, "ไม่พบ Account %s ใน PROJECT.md ข้อ 2 ให้ถือว่าเป็น Production ห้ามเขียน" % alias
    if hit["is_production"]:
        return False, "Account %s เป็น Production ห้ามสร้างหรือแก้ข้อมูล อ่านได้อย่างเดียว" % alias
    return True, "Account %s (%s) ไม่ใช่ Production เขียนข้อมูลทดสอบได้" % (hit["alias"], hit["type"])


def cmd_sandbox_check(args) -> int:
    proj = project_of(args, required=True)
    ok, msg = sandbox_status(proj, args.alias)
    out(("SANDBOX: OK | " if ok else "SANDBOX: REFUSED | ") + msg)
    return 0 if ok else 2


# ----------------------------------------------------------------------------- names

def check_token(label: str, value: str, errors: list) -> None:
    if not value or not TOKEN_RE.match(value):
        errors.append("%s '%s' ใช้ได้เฉพาะ a-z 0-9 และ _ ตัวพิมพ์เล็ก ห้ามขึ้นต้นหรือลงท้ายด้วย _ และห้ามมี __" % (label, value))


def check_length(kind: str, value: str, errors: list) -> None:
    limit = KINDS[kind][1]
    if len(value) > limit:
        errors.append("%s ยาว %d ตัวอักษร เกินขีดจำกัด %d ของ SDF อยู่ %d ตัว ให้ย่อส่วนชื่อ" % (
            value, len(value), limit, len(value) - limit))


def build_id(kind: str, prefix: str, parts: list) -> str:
    return "_".join([KINDS[kind][0], prefix] + [p for p in parts if p])


def script_names(prefix, type_code, module, func, feature=None, suffixes=(), mods=None):
    """Returns (info dict, errors)."""
    errors = []
    mods = mods or BASE_MODULES
    if prefix not in PREFIXES:
        errors.append("prefix ต้องเป็น ice หรือ xcust")
    if type_code not in TYPE_CODES and type_code != LIB_CODE:
        errors.append("type '%s' ไม่อยู่ในรายการ: %s %s" % (type_code, " ".join(TYPE_CODES), LIB_CODE))
    if module not in mods:
        errors.append("module '%s' ไม่อยู่ในรายการ: %s (เพิ่มได้ใน _claude/DECISIONS-TECH.md บรรทัด '- module-code: <code> = <ความหมาย>')" % (
            module, " ".join(mods)))
    check_token("func", func, errors)
    feature = feature or func
    check_token("feature", feature, errors)
    for s in suffixes:
        if not re.match(r"^[a-z0-9]{1,6}$", s or ""):
            errors.append("deploy suffix '%s' ต้องเป็น a-z 0-9 ยาว 1 ถึง 6 ตัว" % s)
    body = "%s_%s_%s_%s" % (prefix, type_code, module, func)
    folder = "SuiteScripts/%s_%s_%s" % (prefix, module, feature)
    info = {"body": body, "folder": folder}
    if type_code == LIB_CODE:
        info.update({"script_id": "", "deploy_ids": [], "file": "%s/lib/%s.js" % (folder, body),
                     "test": "__tests__/%s.test.js" % body})
        return info, errors
    script_id = "customscript_" + body
    deploys = ["customdeploy_" + body] if not suffixes else ["customdeploy_%s_%s" % (body, s) for s in suffixes]
    if not errors:
        check_length("script", script_id, errors)
        for d in deploys:
            check_length("deploy", d, errors)
    info.update({"script_id": script_id, "deploy_ids": deploys, "file": "%s/%s.js" % (folder, body),
                 "test": "__tests__/%s.test.js" % body})
    return info, errors


def classify_id(value: str, mods: dict | None = None):
    """Returns (kind or None, verdict, notes). verdict: STANDARD | LEGACY | INVALID | UNKNOWN."""
    mods = mods or BASE_MODULES
    kind = next((k for pre, k in KIND_BY_PREFIX if value.startswith(pre + "_") or value == pre), None)
    if value.startswith("customscript") or value.startswith("customdeploy"):
        kind = "script" if value.startswith("customscript") else "deploy"
    if not kind:
        return None, "UNKNOWN", ["ไม่รู้จักคำนำหน้าของ ID นี้"]
    notes = []
    limit = KINDS[kind][1]
    if len(value) > limit:
        return kind, "INVALID", ["ยาว %d เกินขีดจำกัด %d ของ SDF" % (len(value), limit)]
    if not ID_RE.match(value):
        notes.append("มีอักขระนอก a-z 0-9 _ หรือรูปแบบ _ ไม่ถูกต้อง")
        return kind, "LEGACY", notes
    rest = value[len(KINDS[kind][0]):].lstrip("_").split("_")
    if not rest or rest[0] not in PREFIXES:
        return kind, "LEGACY", ["ไม่มีคำนำหน้า ice หรือ xcust ตามมาตรฐาน"]
    parts = KINDS[kind][2]
    tail = rest[1:]
    need = len(parts)
    if len(tail) < need:
        return kind, "LEGACY", ["ส่วนประกอบไม่ครบ: ต้องมี %s" % " ".join("<%s>" % p for p in parts)]
    for i, p in enumerate(parts[:-1]):
        if p == "type" and tail[i] not in TYPE_CODES:
            return kind, "LEGACY", ["ตำแหน่งที่ 2 '%s' ไม่ใช่รหัสประเภท Script" % tail[i]]
        if p == "module" and tail[i] not in mods:
            return kind, "LEGACY", ["'%s' ไม่ใช่รหัส Module ในรายการ" % tail[i]]
    return kind, "STANDARD", notes


def cmd_name_script(args) -> int:
    proj = project_of(args)
    prefix = args.prefix or project_prefix(proj)
    if not prefix:
        raise Fail("ต้องระบุ --prefix ice หรือ xcust (ice = ผลิตภัณฑ์ของ iCE | xcust = งานเฉพาะลูกค้า)", 2)
    info, errors = script_names(prefix, args.type, args.module, args.func, args.feature,
                                args.deploy_suffix or [], all_modules(proj))
    if errors:
        out("RESULT: ERROR")
        for e in errors:
            out("- " + e)
        return 1
    out("RESULT: OK")
    if args.type == LIB_CODE:
        out("script-id: - (library ไม่มี Script Record)")
    else:
        t = TYPE_CODES[args.type]
        out("script-type: %s | @NScriptType %s | SDF <%s>" % (t[2], t[0] or "-", t[1] or "-"))
        out("script-id: %s (%d/40)" % (info["script_id"], len(info["script_id"])))
        for d in info["deploy_ids"]:
            out("deploy-id: %s (%d/40)" % (d, len(d)))
        out("param-prefix: custscript_%s_<scriptabbr>_<name> (รวมไม่เกิน 40)" % prefix)
        out("ui-facing: %s" % ("yes ต้องมีภาพหน้าจอในหลักฐาน" if t[3] else "no"))
    out("file: %s" % info["file"])
    out("test: %s" % info["test"])
    out("lib-folder: %s/lib/  | ชื่อไฟล์ %s_lib_%s_<name>.js" % (info["folder"], prefix, args.module))
    return 0


def cmd_name_object(args) -> int:
    proj = project_of(args)
    prefix = args.prefix or project_prefix(proj)
    if not prefix:
        raise Fail("ต้องระบุ --prefix ice หรือ xcust", 2)
    kind = args.kind
    if kind not in KINDS or kind in ("script", "deploy"):
        raise Fail("kind ใช้ได้: " + " ".join(k for k in KINDS if k not in ("script", "deploy")), 2)
    errors, parts = [], []
    mods = all_modules(proj)
    for p in KINDS[kind][2]:
        v = {"module": args.module, "abbr": args.abbr, "rectype": args.rectype, "name": args.name}[p]
        if not v:
            errors.append("kind %s ต้องระบุ --%s" % (kind, p))
            continue
        check_token(p, v, errors)
        if p == "module" and v not in mods:
            errors.append("module '%s' ไม่อยู่ในรายการ: %s" % (v, " ".join(mods)))
        parts.append(v)
    if prefix not in PREFIXES:
        errors.append("prefix ต้องเป็น ice หรือ xcust")
    value = build_id(kind, prefix, parts)
    if not errors:
        check_length(kind, value, errors)
    if errors:
        out("RESULT: ERROR")
        for e in errors:
            out("- " + e)
        return 1
    out("RESULT: OK", "id: %s (%d/%d)" % (value, len(value), KINDS[kind][1]), "kind: %s | %s" % (kind, KINDS[kind][3]))
    return 0


def cmd_name_check(args) -> int:
    mods = all_modules(project_of(args))
    bad = 0
    for value in args.ids:
        kind, verdict, notes = classify_id(value, mods)
        if verdict in ("INVALID", "UNKNOWN") or (args.strict and verdict != "STANDARD"):
            bad += 1
        limit = KINDS[kind][1] if kind else 0
        out("%s: %s | %s | %d/%s%s" % (verdict, value, kind or "-", len(value), limit or "?",
                                        (" | " + "; ".join(notes)) if notes else ""))
    out("RESULT: " + ("ERROR" if bad else "OK"))
    return 1 if bad else 0


def cmd_name_list(args) -> int:
    proj = project_of(args)
    out("PREFIX")
    for k, v in PREFIXES.items():
        out("  %-6s %s" % (k, v))
    out("TYPE CODES")
    for k, t in TYPE_CODES.items():
        out("  %-4s %s | @NScriptType %s | SDF <%s>" % (k, t[2], t[0] or "-", t[1] or "-"))
    out("  %-4s Library module (no script record)" % LIB_CODE)
    out("MODULE CODES")
    extra = project_modules(proj)
    for k, v in all_modules(proj).items():
        out("  %-6s %s%s" % (k, v, " [project]" if k in extra else ""))
    out("OBJECT KINDS (max length of the whole ID, from SDF metadata)")
    for k, v in KINDS.items():
        out("  %-18s %3d  %s_<p>_%s | %s" % (k, v[1], v[0], "_".join("<%s>" % p for p in v[2]), v[3]))
    return 0


# ----------------------------------------------------------------------------- header

HEADER_MARK = re.compile(r"^\s*\*\s*Script ID\s*:", re.M)
API_RE = re.compile(r"@NApiVersion\s+([0-9xX.]+)", re.I)
REV_RE = re.compile(r"^(\s*\*\s*)(\d{4}-\d{2}-\d{2})\s*\|\s*([^|]*?)\s*\|\s*([^|]*?)\s*\|\s*(.*?)\s*$")


def assert_human(*values) -> None:
    for v in values:
        if v and ATTR_RE.search(v):
            raise Fail("ข้อความ '%s' มีคำที่บอกว่างานมาจากเครื่องมืออัตโนมัติ ผู้เขียนและคำอธิบายต้องเป็นของผู้พัฒนาที่รับผิดชอบ" % v, 2)


def header_values(args, proj) -> dict:
    code, name = resolve_author(proj, args.author, args.author_name)
    work = args.work.upper()
    if not WORK_RE.match(work):
        raise Fail("รหัสงาน '%s' ไม่ถูกรูปแบบ เช่น REQ-012 GAP-003 CR-010 ISSUE-021" % args.work, 2)
    customer = args.customer or project_customer(proj)
    if not customer:
        raise Fail("ต้องระบุ --customer (ไม่พบชื่อลูกค้าใน PROJECT.md)", 2)
    script_id = args.script_id or ""
    if script_id:
        kind, verdict, notes = classify_id(script_id, all_modules(proj))
        if kind != "script" or verdict == "INVALID":
            raise Fail("Script ID '%s' ไม่ถูกต้อง: %s" % (script_id, "; ".join(notes) or "ต้องขึ้นต้นด้วย customscript_"), 2)
    assert_human(code, name, args.desc, args.change)
    return {"SCRIPT_ID": script_id or "- (library module)", "FILE": "", "WORK": work, "CUSTOMER": customer,
            "AUTHOR_CODE": code, "AUTHOR_NAME": name or code, "DESC": args.desc or "",
            "DATE": today().isoformat(), "CHANGE": args.change or "Initial version"}


def header_lines(values: dict) -> list[str]:
    return [ln for ln in render(template("header/header_body.txt"), values).splitlines()]


def full_header(values: dict, type_code: str) -> str:
    tags = [" * @NApiVersion 2.1"]
    if type_code in TYPE_CODES and TYPE_CODES[type_code][0]:
        tags.append(" * @NScriptType " + TYPE_CODES[type_code][0])
    tags.append(" * @NModuleScope SameAccount")
    return "\n".join(["/**"] + tags + [" *"] + header_lines(values) + [" */"]) + "\n"


def leading_block(text: str):
    """Span (start, end) of the first /** ... */ block that carries @NApiVersion, else None."""
    for m in re.finditer(r"/\*\*.*?\*/", text, re.S):
        if m.start() > 4000:
            break
        if API_RE.search(m.group(0)):
            return m.start(), m.end()
    return None


def cmd_header(args) -> int:
    proj = project_of(args)
    values = header_values(args, proj)
    if not args.file:
        values["FILE"] = (args.script_id or "").replace("customscript_", "") + ".js" if args.script_id else "<file>.js"
        out(full_header(values, args.type or "").rstrip("\n"))
        return 0
    path = Path(args.file)
    values["FILE"] = path.name
    if not path.exists():
        atomic_write_bytes(path, full_header(values, args.type or "").encode("utf-8"))
        out("HEADER: สร้างไฟล์ใหม่พร้อม Header | %s" % path)
        return 0
    raw = path.read_bytes()
    bom = raw.startswith(b"\xef\xbb\xbf")
    text = raw.decode("utf-8-sig")
    if HEADER_MARK.search(text[:6000]):
        out("HEADER: มี Header มาตรฐานอยู่แล้ว ไม่เปลี่ยน | ใช้ 'header revise' เพื่อเพิ่มบรรทัด Revision | %s" % path)
        return 0
    nl = "\r\n" if "\r\n" in text else "\n"
    span = leading_block(text)
    if not span and re.search(r"\bnlapi[A-Z]\w+\s*\(", text):
        raise Fail("ไฟล์นี้เป็น SuiteScript 1.0 ให้ปรับเป็น 2.1 ด้วย Skill netsuite-suitescript-upgrade ก่อน แล้วจึงใส่ Header", 2)
    if span:
        block = text[span[0]:span[1]]
        body = block[:block.rfind("*/")].rstrip()
        indent = re.search(r"^([ \t]*)\*", body.split("\n")[-1] if "\n" in body else " *")
        pad = indent.group(1) if indent else " "
        add = [pad + "*"] + [pad + ln.lstrip(" ") for ln in header_lines(values)] + [pad + "*/"]
        new_block = body + nl + nl.join(add)
        text = text[:span[0]] + new_block + text[span[1]:]
    else:
        text = full_header(values, args.type or "").replace("\n", nl) + text
    atomic_write_bytes(path, (b"\xef\xbb\xbf" if bom else b"") + text.encode("utf-8"))
    out("HEADER: แทรก Header แล้ว | %s" % path)
    return 0


def cmd_header_revise(args) -> int:
    proj = project_of(args)
    code, _name = resolve_author(proj, args.author, None)
    work = args.work.upper()
    if not WORK_RE.match(work):
        raise Fail("รหัสงาน '%s' ไม่ถูกรูปแบบ" % args.work, 2)
    assert_human(code, args.change)
    path = Path(args.file)
    raw = path.read_bytes()
    bom = raw.startswith(b"\xef\xbb\xbf")
    text = raw.decode("utf-8-sig")
    if not HEADER_MARK.search(text[:6000]):
        raise Fail("ไฟล์นี้ยังไม่มี Header มาตรฐาน ให้ใช้คำสั่ง header ก่อน", 2)
    nl = "\r\n" if "\r\n" in text else "\n"
    lines = text.split(nl)
    end = next((i for i, ln in enumerate(lines) if "*/" in ln and i > 0), len(lines) - 1)
    last, prefix = None, " * "
    for i, ln in enumerate(lines[:end + 1]):
        m = REV_RE.match(ln)
        if m:
            last, prefix = i, m.group(1)
            if (m.group(3), m.group(4), m.group(5)) == (code, work, args.change.strip()):
                out("HEADER: มีบรรทัด Revision นี้อยู่แล้ว ไม่เปลี่ยน | %s" % path)
                return 0
    if last is None:
        raise Fail("ไม่พบตาราง Revision History ใน Header", 2)
    lines.insert(last + 1, "%s%s | %s | %s | %s" % (prefix, today().isoformat(), code, work, args.change.strip()))
    for i, ln in enumerate(lines[:end + 1]):
        m = re.match(r"^(\s*\*\s*Work ID\s*:\s*)(.*)$", ln)
        if m:
            ids = [x for x in re.split(r"[,\s]+", m.group(2).strip()) if x]
            if work not in ids:
                lines[i] = m.group(1) + ", ".join(ids + [work])
            break
    atomic_write_bytes(path, (b"\xef\xbb\xbf" if bom else b"") + nl.join(lines).encode("utf-8"))
    out("HEADER: เพิ่มบรรทัด Revision แล้ว | %s" % path)
    return 0


# ----------------------------------------------------------------------------- check

def file_facts(path: Path) -> dict:
    try:
        text = read_text(path)
    except (OSError, UnicodeDecodeError):
        return {"api": None, "header": False, "work": False, "ss1": False}
    head = text[:8000]
    api = API_RE.search(head)
    block = re.search(r"/\*\*.*?\*/", head, re.S)
    has_header = bool(HEADER_MARK.search(head))
    work = bool(re.search(r"^\s*\*\s*Work ID\s*:\s*[A-Z][A-Z0-9]{1,9}-\d+", head, re.M)) if block else False
    return {"api": api.group(1).lower() if api else None, "header": has_header, "work": work,
            "ss1": not api and bool(re.search(r"\bnlapi[A-Z]\w+\s*\(", text)), "text": text}


def standard_file_name(name: str, mods: dict) -> bool:
    m = re.match(r"^(ice|xcust)_([a-z]+)_([a-z0-9]+)_[a-z0-9]+(?:_[a-z0-9]+)*\.js$", name)
    return bool(m and (m.group(2) in TYPE_CODES or m.group(2) == LIB_CODE) and m.group(3) in mods)


def git_changes(root: Path, base: str):
    def run(cmd):
        r = subprocess.run(["git", "-c", "core.quotepath=off"] + cmd, cwd=str(root), capture_output=True,
                           text=True, encoding="utf-8")
        if r.returncode != 0:
            raise Fail("อ่านรายการไฟล์จาก Git ไม่ได้: %s" % r.stderr.strip(), 2)
        return {(root / ln.strip()).resolve() for ln in r.stdout.splitlines() if ln.strip()}
    added = run(["diff", "--relative", "--name-only", "--diff-filter=A", base, "--", "."])
    added |= run(["ls-files", "--others", "--exclude-standard", "--", "."])      # not yet tracked = new
    return added, run(["diff", "--relative", "--name-only", "--diff-filter=M", base, "--", "."])


def cmd_check(args) -> int:
    root = Path(args.src).resolve()
    if not root.is_dir():
        raise Fail("ไม่พบโฟลเดอร์ %s" % args.src, 2)
    proj = project_of(args)
    mods = all_modules(proj)
    new = {Path(p).resolve() for p in (args.new or [])}
    touched = {Path(p).resolve() for p in (args.touched or [])}
    if args.git_base:
        a, m = git_changes(root, args.git_base)
        new |= a
        touched |= m
    work = args.work.upper() if args.work else None
    rows, counts = [], {"OK": 0, "LEGACY": 0, "UPGRADE": 0, "WARN": 0, "ERROR": 0}

    def add(level, rel, msg):
        rows.append((level, rel, msg))
        counts[level] += 1

    skip = {"node_modules", "__tests__", ".git", "coverage", "test-evidence"}
    for path in sorted(root.rglob("*.js")):
        if skip & set(path.relative_to(root).parts):
            continue
        rel = str(path.relative_to(root))
        facts = file_facts(path)
        std = standard_file_name(path.name, mods)
        is_new = path.resolve() in new
        is_touched = path.resolve() in touched
        problems = []
        if std or is_new:
            if not std:
                problems.append(("ERROR", "ไฟล์ใหม่ต้องตั้งชื่อ <p>_<type>_<module>_<func>.js ตัวพิมพ์เล็ก ไม่มีช่องว่าง"))
            if "_lib_" in path.name and path.parent.name != "lib":
                problems.append(("ERROR", "ไฟล์ Library ต้องอยู่ในโฟลเดอร์ lib/"))
            if not facts["header"]:
                problems.append(("ERROR", "ไม่มี Header มาตรฐาน (Script ID, Work ID, Customer, Author, Revision History)"))
            elif not facts["work"]:
                problems.append(("ERROR", "Header ไม่มีรหัสงานในบรรทัด Work ID"))
            if facts["api"] and facts["api"] != "2.1":
                problems.append(("ERROR", "ไฟล์ใหม่ต้องเป็น @NApiVersion 2.1 (พบ %s)" % facts["api"]))
            if facts["header"]:
                m = re.search(r"^\s*\*\s*Script ID\s*:\s*(\S+)", facts.get("text", "")[:8000], re.M)
                if m and m.group(1).startswith("customscript_") and m.group(1) != "customscript_" + path.stem:
                    problems.append(("ERROR", "Script ID ใน Header (%s) ไม่ตรงกับชื่อไฟล์" % m.group(1)))
        else:
            if is_touched:
                if facts["api"] in ("2.0", "2.x", "2"):
                    problems.append(("ERROR", "ไฟล์ที่แก้ในงานนี้ยังเป็น %s ต้องปรับเป็น 2.1 และทดสอบ Regression ทั้งไฟล์" % facts["api"]))
                if not facts["header"]:
                    problems.append(("ERROR", "ไฟล์ที่แก้ในงานนี้ต้องเพิ่ม Header มาตรฐาน (ไม่ต้องเปลี่ยนชื่อไฟล์)"))
            elif facts["api"] in ("2.0", "2.x", "2"):
                problems.append(("UPGRADE", "@NApiVersion %s ต้องปรับเป็น 2.1 เมื่อมีการแก้ไฟล์นี้" % facts["api"]))
            elif facts["ss1"]:
                problems.append(("UPGRADE", "SuiteScript 1.0 ให้ใช้ Skill netsuite-suitescript-upgrade เมื่อมีการแก้ไฟล์นี้"))
            problems.append(("LEGACY", "ชื่อไฟล์แบบเดิม คงไว้ ห้ามเปลี่ยนชื่อ"))
        if is_touched and work and facts["header"]:
            if not re.search(r"\|\s*%s\s*\|" % re.escape(work), facts.get("text", "")[:8000]):
                problems.append(("ERROR", "ไม่มีบรรทัด Revision ของรหัสงาน %s" % work))
        if not problems:
            add("OK", rel, "ตรงมาตรฐาน")
        for level, msg in problems:
            add(level, rel, msg)

    for path in sorted(root.rglob("*.xml")):
        parts = path.relative_to(root).parts
        if "Objects" not in parts or skip & set(parts):
            continue
        rel = str(path.relative_to(root))
        try:
            text = read_text(path)
        except (OSError, UnicodeDecodeError):
            continue
        is_new = path.resolve() in new
        root_id, script_body = None, None
        for m in re.finditer(r"<([A-Za-z]+)\b[^<>]*?\bscriptid=\"([^\"]+)\"", text):
            element, value = m.group(1), m.group(2)
            kind = ELEMENT_KIND.get(element)
            if root_id is None:
                root_id = value
                if kind == "script":
                    script_body = value[len("customscript_"):] if value.startswith("customscript_") else None
            if not kind:
                continue
            limit = KINDS[kind][1]
            if len(value) > limit:
                add("ERROR", rel, "%s ยาว %d เกินขีดจำกัด %d ของ SDF (<%s>)" % (value, len(value), limit, element))
                continue
            k2, verdict, notes = classify_id(value, mods)
            if k2 != kind:
                verdict, notes = "LEGACY", ["คำนำหน้าไม่ตรงกับชนิด Object <%s>" % element]
            if verdict == "STANDARD" and kind == "deploy" and script_body:
                body = value[len("customdeploy_"):]
                if not (body == script_body or body.startswith(script_body + "_")):
                    verdict, notes = "LEGACY", ["Deployment ID ไม่ได้ขึ้นจาก Script ID เดียวกัน"]
            if verdict == "STANDARD":
                add("OK", rel, "%s ตรงมาตรฐาน" % value)
            elif is_new:
                add("ERROR", rel, "Object ใหม่ต้องตั้งชื่อตามมาตรฐาน: %s | %s" % (value, "; ".join(notes)))
            else:
                add("LEGACY", rel, "%s ชื่อแบบเดิม คงไว้ | %s" % (value, "; ".join(notes)))
        if root_id and path.stem != root_id:
            add("WARN", rel, "ชื่อไฟล์ควรเป็น %s.xml ตาม Script ID ของ Object" % root_id)

    order = {"ERROR": 0, "UPGRADE": 1, "WARN": 2, "LEGACY": 3, "OK": 4}
    for level, rel, msg in sorted(rows, key=lambda r: (order[r[0]], r[1])):
        if level == "OK" and not args.verbose:
            continue
        out("%s: %s | %s" % (level, rel, msg))
    out("SUMMARY: " + " | ".join("%s %d" % (k, counts[k]) for k in ("ERROR", "UPGRADE", "WARN", "LEGACY", "OK")))
    out("RESULT: " + ("ERROR" if counts["ERROR"] else "OK"))
    return 1 if counts["ERROR"] else 0


# ----------------------------------------------------------------------------- scaffold

def cmd_scaffold(args) -> int:
    dest = Path(args.dest).resolve()
    mark = in_synced_folder(dest)
    if mark and not args.allow_synced:
        raise Fail("ปลายทางอยู่ในโฟลเดอร์ที่ซิงก์หรือโฟลเดอร์โครงการ (%s) Unit Test ต้องอยู่ใน Git Repository นอกโฟลเดอร์ที่ซิงก์" % mark, 2)
    if not dest.is_dir():
        raise Fail("ไม่พบโฟลเดอร์ %s" % dest, 2)
    written, kept = [], []

    def put(rel, text):
        (written if create_only(dest / rel, text) else kept).append(rel)

    put("package.json", template("jest/package.json"))
    put("jest.config.js", template("jest/jest.config.js"))
    for script in args.script or []:
        name = Path(script).name
        stem = name[:-3] if name.endswith(".js") else name
        m = re.match(r"^(ice|xcust)_([a-z]+)_", stem)
        type_code = args.type or (m.group(2) if m else "")
        tpl = TEMPLATES / "jest" / "tests" / ("%s.test.js" % type_code)
        if not tpl.exists():
            tpl = TEMPLATES / "jest" / "tests" / "generic.test.js"
        rel = script.replace("\\", "/")
        idx = rel.find("SuiteScripts/")
        if idx < 0:
            raise Fail("--script ต้องเป็นทางอ้างอิงที่มี SuiteScripts/ เช่น SuiteScripts/xcust_so_approve/xcust_ue_so_approve.js", 2)
        module_path = rel[idx:]
        module_path = module_path[:-3] if module_path.endswith(".js") else module_path
        put("__tests__/%s.test.js" % stem, render(tpl.read_text(encoding="utf-8"),
                                                    {"SCRIPT_FILE": stem + ".js", "MODULE_PATH": module_path}))
    for rel in written:
        out("WRITE: " + rel)
    for rel in kept:
        out("KEEP: %s (มีอยู่แล้ว ไม่เขียนทับ)" % rel)
    out("NEXT: รัน npm install ใน Repository (ครั้งเดียว) แล้ว npm test | ส่งออกผลเพื่อทำหลักฐานด้วย npm run test:evidence")
    return 0


# ----------------------------------------------------------------------------- evidence

def load_json(path: str, label: str):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8-sig"))
    except OSError:
        raise Fail("ไม่พบไฟล์ %s: %s" % (label, path), 2)
    except ValueError as e:
        raise Fail("ไฟล์ %s ไม่ใช่ JSON ที่ถูกต้อง: %s" % (label, e), 2)


def cmd_evidence_template(args) -> int:
    work = args.work.upper()
    if not WORK_RE.match(work):
        raise Fail("รหัสงาน '%s' ไม่ถูกรูปแบบ" % args.work, 2)
    data = json.loads(template("evidence/results.template.json"))
    data.update({"work_id": work, "script_ids": args.script_id, "account_alias": args.account,
                 "pic": args.pic or "", "test_date": today().isoformat(),
                 "program_name": args.program or args.script_id[0]})
    case = data["cases"][0]
    data["cases"] = []
    for i in range(1, args.cases + 1):
        c = json.loads(json.dumps(case))
        c["no"] = i
        data["cases"].append(c)
    path = Path(args.out)
    if path.exists():
        raise Fail("มีไฟล์ %s อยู่แล้ว ไม่เขียนทับ ให้ใช้ชื่ออื่น" % path, 2)
    mark = in_synced_folder(path.parent)
    atomic_write_bytes(path, (json.dumps(data, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))
    out("TEMPLATE: %s | %d กรณี" % (path, args.cases))
    if mark:
        out("คำเตือน: ไฟล์ผลดิบควรอยู่ใน Git Repository ที่ test-evidence/<รหัสงาน>/ ไม่ใช่ในโฟลเดอร์ที่ซิงก์")
    return 0


def has_result(q: dict) -> bool:
    return bool(q.get("sql")) and ("rows" in q or "row_count" in q)


def validate_results(data: dict, base: Path, proj: Path | None):
    """Returns (errors, warnings). Errors refuse the build."""
    errors, warns = [], []
    if data.get("schema") != RESULT_SCHEMA:
        errors.append("schema ต้องเป็น %s" % RESULT_SCHEMA)
    work = str(data.get("work_id", ""))
    if not WORK_RE.match(work):
        errors.append("work_id '%s' ไม่ถูกรูปแบบ" % work)
    sids = data.get("script_ids") or []
    if not isinstance(sids, list) or not sids:
        errors.append("script_ids ต้องมีอย่างน้อย 1 รายการ")
    for s in sids if isinstance(sids, list) else []:
        if not re.match(r"^[a-z0-9_]+$", str(s)):
            errors.append("script_ids '%s' ใช้ได้เฉพาะ a-z 0-9 _" % s)
    for key, label in (("account_alias", "ชื่อย่อ Account"), ("pic", "PIC (รหัสผู้พัฒนาใน TEAM.md)"), ("test_date", "วันที่ทดสอบ")):
        if not str(data.get(key, "")).strip():
            errors.append("ต้องระบุ %s (%s)" % (key, label))
    if str(data.get("test_date", "")).strip():
        try:
            dt.date.fromisoformat(str(data["test_date"]))
        except ValueError:
            errors.append("test_date ต้องเป็นรูปแบบ YYYY-MM-DD")
    cases = data.get("cases") or []
    if not cases:
        errors.append("ต้องมีกรณีทดสอบอย่างน้อย 1 กรณี")
    writes = False
    seen = set()
    for c in cases:
        no = c.get("no")
        tag = "กรณี %s" % no
        if not isinstance(no, int) or no in seen:
            errors.append("%s: no ต้องเป็นเลขจำนวนเต็มและไม่ซ้ำ" % tag)
        seen.add(no)
        status = c.get("status")
        if status not in STATUSES:
            errors.append("%s: status ต้องเป็น %s" % (tag, " ".join(STATUSES)))
            continue
        for key in ("title", "expected"):
            if not str(c.get(key, "")).strip():
                errors.append("%s: ต้องระบุ %s" % (tag, key))
        ev = c.get("evidence") or {}
        records, fields = ev.get("records") or [], ev.get("fields") or []
        queries, logs, shots = ev.get("queries") or [], ev.get("logs") or [], ev.get("screenshots") or []
        for r in records:
            action = r.get("action", "read")
            if action == "deleted":
                errors.append("%s: ห้ามลบข้อมูลทดสอบ (record %s %s)" % (tag, r.get("type"), r.get("id")))
            if action in WRITE_ACTIONS:
                writes = True
                if action == "created" and ("TEST %s" % work) not in str(r.get("test_marker", "")):
                    warns.append("%s: record %s %s ที่สร้างใหม่ไม่มีเครื่องหมาย 'TEST %s' ใน test_marker ให้ระบุเหตุผลใน note ถ้าใส่ไม่ได้" % (
                        tag, r.get("type"), r.get("id"), work))
            if not str(r.get("type", "")).strip() or not str(r.get("id", "")).strip():
                errors.append("%s: record ต้องมี type และ id" % tag)
        for s in shots:
            f = base / str(s.get("file", ""))
            if not s.get("file") or not f.is_file():
                errors.append("%s: ไม่พบไฟล์ภาพ %s" % (tag, s.get("file")))
        if status == "PASS":
            if not str(c.get("actual", "")).strip():
                errors.append("%s: PASS ต้องมี actual (ผลที่เกิดจริง)" % tag)
            if not str(c.get("executed_at", "")).strip():
                errors.append("%s: PASS ต้องมี executed_at (เวลาที่รันจริง)" % tag)
            data_ok = bool(records) or bool(fields) or any(has_result(q) for q in queries) or bool(logs)
            if not data_ok:
                errors.append("%s: PASS ต้องมีหลักฐานข้อมูลอย่างน้อย 1 อย่าง (records, fields, queries พร้อมผล, logs)" % tag)
            for q in queries:
                if not has_result(q):
                    errors.append("%s: query ต้องมี sql และผล (rows หรือ row_count)" % tag)
            if c.get("ui_facing") and not shots:
                errors.append("%s: งานที่ผู้ใช้เห็นบนหน้าจอ (ui_facing) PASS ต้องมีภาพหน้าจออย่างน้อย 1 ภาพ" % tag)
        elif status in ("FAIL", "KNOWN_ISSUE"):
            if not str(c.get("issue", "")).strip():
                errors.append("%s: %s ต้องระบุ issue (อาการที่พบ)" % (tag, status))
            if status == "FAIL" and not str(c.get("actual", "")).strip():
                errors.append("%s: FAIL ต้องมี actual (ผลที่เกิดจริง)" % tag)
        else:
            if not str(c.get("issue", "")).strip():
                errors.append("%s: %s ต้องระบุเหตุผลใน issue" % (tag, status))
    if writes:
        if data.get("account_is_sandbox") is not True:
            errors.append("มีการสร้างหรือแก้ Record แต่ account_is_sandbox ไม่ใช่ true ต้องยืนยันจาก PROJECT.md ก่อนเขียน")
        if proj:
            ok, msg = sandbox_status(proj, str(data.get("account_alias", "")))
            if not ok:
                errors.append(msg)
        if not str(data.get("plan_approved_by", "")).strip():
            errors.append("มีการเขียนข้อมูลใน Sandbox ต้องระบุ plan_approved_by (ผู้พัฒนาที่อนุมัติแผนทดสอบ)")
    ut = data.get("unit_test") or {}
    if ut.get("not_applicable_reason") is not None and not str(ut.get("not_applicable_reason")).strip():
        errors.append("unit_test.not_applicable_reason ต้องมีเหตุผล หรือเอาออก")
    return errors, warns


def jest_summary(jest: dict | None, cov: dict | None) -> dict | None:
    if jest is None:
        return None
    names = [t.get("name", "") for t in jest.get("testResults", []) if t.get("name")]
    try:
        common = os.path.commonpath(names) if len(names) > 1 else (os.path.dirname(names[0]) if names else "")
    except ValueError:
        common = ""
    root = common
    for marker in ("__tests__", "tests"):
        i = common.replace("\\", "/").find("/" + marker)
        if i >= 0:
            root = common[:i]
    suites, failures = [], []
    for t in jest.get("testResults", []):
        rel = t.get("name", "")
        if root and rel.startswith(root):
            rel = rel[len(root):].lstrip("/\\")
        for a in t.get("assertionResults", []):
            suites.append((rel, a.get("fullName") or a.get("title", ""), a.get("status", ""), a.get("duration")))
            if a.get("status") == "failed":
                msg = "\n".join(a.get("failureMessages") or [])
                msg = re.sub(r"\x1b\[[0-9;]*m", "", msg)
                if root:
                    msg = msg.replace(root, ".")
                failures.append((rel, a.get("fullName") or a.get("title", ""), msg[:1500]))
        if t.get("status") == "failed" and not t.get("assertionResults"):
            failures.append((rel, "(suite ล้มเหลวก่อนรัน)", re.sub(r"\x1b\[[0-9;]*m", "", str(t.get("message", "")))[:1500]))
    s = {"total": jest.get("numTotalTests", 0), "passed": jest.get("numPassedTests", 0),
         "failed": jest.get("numFailedTests", 0), "pending": jest.get("numPendingTests", 0),
         "suites": jest.get("numTotalTestSuites", 0), "failed_suites": jest.get("numFailedTestSuites", 0),
         "tests": suites, "failures": failures, "coverage": None, "files": []}
    if cov:
        total = cov.get("total") or {}
        s["coverage"] = {k: (total.get(k) or {}).get("pct") for k in ("lines", "statements", "functions", "branches")}
        keys = [k for k in cov if k != "total"]
        try:
            croot = os.path.commonpath(keys) if len(keys) > 1 else (os.path.dirname(keys[0]) if keys else "")
        except ValueError:
            croot = ""
        for k in sorted(keys):
            s["files"].append((k[len(croot):].lstrip("/\\") if croot else k,
                               [(cov[k].get(m) or {}).get("pct") for m in ("lines", "statements", "functions", "branches")]))
    return s


def gate(data: dict, unit: dict | None):
    """Returns (state, reasons, counts). state: READY | READY_WITH_ISSUES | NOT_READY."""
    counts = {s: 0 for s in STATUSES}
    for c in data.get("cases") or []:
        if c.get("status") in counts:
            counts[c["status"]] += 1
    blockers, issues = [], []
    na = (data.get("unit_test") or {}).get("not_applicable_reason")
    if unit is None:
        if not na:
            blockers.append("ยังไม่มีผล Unit Test (ส่ง --jest หรือระบุ unit_test.not_applicable_reason)")
    else:
        if unit["total"] == 0:
            blockers.append("Unit Test มี 0 รายการ")
        if unit["failed"] or unit["failed_suites"]:
            blockers.append("Unit Test ไม่ผ่าน %d รายการ (%d suite)" % (unit["failed"], unit["failed_suites"]))
        cov = (unit.get("coverage") or {}).get("lines")
        if cov is not None and cov < 80:
            issues.append("Coverage รวม (lines) %.1f%% ต่ำกว่า 80%% ให้ตรวจว่า Logic สำคัญครอบคลุมแล้ว" % cov)
    if counts["NOT_RUN"] or counts["BLOCKED"]:
        blockers.append("มีกรณีที่ยังไม่ได้รัน %d และติดขัด %d" % (counts["NOT_RUN"], counts["BLOCKED"]))
    if counts["FAIL"]:
        issues.append("มีกรณี FAIL %d รายการ ต้องแสดงที่หน้าแรกของ Handoff" % counts["FAIL"])
    if counts["KNOWN_ISSUE"]:
        issues.append("มี Known Issue %d รายการ ต้องแสดงที่หน้าแรกของ Handoff" % counts["KNOWN_ISSUE"])
    state = "NOT_READY" if blockers else ("READY_WITH_ISSUES" if issues else "READY")
    return state, blockers + issues, counts


def unit_line(data: dict, unit: dict | None) -> str:
    if unit is None:
        na = (data.get("unit_test") or {}).get("not_applicable_reason")
        return "ไม่เกี่ยวข้อง: %s" % na if na else "ยังไม่มีผล"
    cov = (unit.get("coverage") or {}).get("lines")
    return "ทั้งหมด %d | ผ่าน %d | ไม่ผ่าน %d | ข้าม %d | Coverage (lines) %s" % (
        unit["total"], unit["passed"], unit["failed"], unit["pending"], ("%.1f%%" % cov) if cov is not None else "ไม่มีข้อมูล")


def handoff_block(data: dict, unit: dict | None, path_text: str) -> list[str]:
    state, reasons, counts = gate(data, unit)
    lines = ["HANDOFF DEV-FC (คัดลอกลงเช็กลิสต์ของ Handoff)",
             "- Sandbox ที่ Deploy และทดสอบ: %s" % data.get("account_alias", ""),
             "- สรุปผล Unit Test: %s" % unit_line(data, unit),
             "- ผลทดสอบใน Sandbox: PASS %d | FAIL %d | Known Issue %d | ยังไม่รัน %d" % (
                 counts["PASS"], counts["FAIL"], counts["KNOWN_ISSUE"], counts["NOT_RUN"] + counts["BLOCKED"]),
             "- ไฟล์หลักฐานผลทดสอบ: %s" % path_text]
    bad = [c for c in data.get("cases") or [] if c.get("status") in ("FAIL", "KNOWN_ISSUE")]
    if bad:
        lines.append("- รายการ FAIL และ Known Issue:")
        for c in bad:
            lines.append("  - กรณี %s [%s] %s | %s" % (c.get("no"), c["status"].replace("_", " "), c.get("title", ""), c.get("issue", "")))
    else:
        lines.append("- รายการ FAIL และ Known Issue: ไม่มี")
    up = data.get("upgraded_from")
    lines.append("- การปรับรุ่น SuiteScript เป็น 2.1: %s" % (
        "ปรับจาก %s เป็น 2.1 และทดสอบ Regression ทั้งไฟล์แล้ว" % up if up else "ไม่เกี่ยวข้อง"))
    return lines


def next_output(out_dir: Path, work: str, script_id: str, vmajor: int | None, date: dt.date) -> Path:
    stem = "%s_%s_Unit Test Result" % (work, script_id)
    pat = re.compile(re.escape(stem) + r"_V(\d\d)R(\d\d)_\d{8}\.xlsx$")
    found = []
    if out_dir.is_dir():
        for p in out_dir.iterdir():
            m = pat.match(p.name)
            if m:
                found.append((int(m.group(1)), int(m.group(2))))
    v = vmajor if vmajor is not None else (max(f[0] for f in found) if found else 0)
    rs = [f[1] for f in found if f[0] == v]
    r = (max(rs) + 1) if rs else (1 if v == 0 else 0)
    if r > 99:
        raise Fail("เลขรุ่น R เกิน 99 ให้ PM ขึ้นเลข V", 2)
    return out_dir / ("%s_V%02dR%02d_%s.xlsx" % (stem, v, r, date.strftime("%Y%m%d")))


def need_xlsx():
    try:
        import openpyxl  # noqa: F401
        from PIL import Image  # noqa: F401
    except ImportError:
        raise Fail("คำสั่งนี้ต้องใช้ openpyxl และ Pillow ซึ่งยังไม่มีในเครื่อง ให้ติดตั้งด้วย: python3 -m pip install openpyxl Pillow แล้วรันใหม่", 3)


def build_workbook(data: dict, unit: dict | None, base: Path, results_hash: str):
    import openpyxl
    from openpyxl.drawing.image import Image as XImage
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
    from openpyxl.utils import get_column_letter
    from PIL import Image as PImage

    wb = openpyxl.Workbook()
    f_norm, f_bold = Font(name="Tahoma", size=10), Font(name="Tahoma", size=10, bold=True)
    f_title = Font(name="Tahoma", size=12, bold=True)
    head_fill = PatternFill("solid", fgColor="B6DDE8")
    sect_fill = PatternFill("solid", fgColor="DDEBF7")
    bad_fill = PatternFill("solid", fgColor="F8CBAD")
    warn_fill = PatternFill("solid", fgColor="FFE699")
    thin = Side(style="thin", color="808080")
    border = Border(left=thin, right=thin, top=thin, bottom=thin)
    wrap = Alignment(wrap_text=True, vertical="top")

    def cell(ws, row, col, value, font=f_norm, fill=None, box=False, align=wrap):
        c = ws.cell(row=row, column=col, value=value)
        c.font = font
        c.alignment = align
        if fill:
            c.fill = fill
        if box:
            c.border = border
        return c

    def table(ws, row, headers, rows, col=1):
        for j, h in enumerate(headers):
            cell(ws, row, col + j, h, f_bold, head_fill, True)
        for r in rows:
            row += 1
            for j, v in enumerate(r):
                cell(ws, row, col + j, v if isinstance(v, (int, float)) or v is None else str(v), box=True)
        return row + 1

    def widths(ws, values):
        for i, w in enumerate(values, 1):
            ws.column_dimensions[get_column_letter(i)].width = w

    work, sids = data["work_id"], [str(s) for s in data["script_ids"]]
    cases = sorted(data["cases"], key=lambda c: c["no"])
    state, reasons, counts = gate(data, unit)
    label = {"PASS": "PASS", "FAIL": "FAIL", "KNOWN_ISSUE": "KNOWN ISSUE", "NOT_RUN": "NOT RUN", "BLOCKED": "BLOCKED"}
    test_date = dt.date.fromisoformat(str(data["test_date"]))

    # --- CASE (same columns as the iCE template, then the added ones)
    ws = wb.active
    ws.title = "CASE"
    headers = CASE_ORIGINAL + CASE_EXTRA
    for j, h in enumerate(headers, 1):
        cell(ws, 2, j, h, f_norm, head_fill, True)
    for i, c in enumerate(cases):
        r = 3 + i
        ev = c.get("evidence") or {}
        ids = "\n".join("%s %s (%s)" % (x.get("type"), x.get("id"), x.get("action", "read")) for x in ev.get("records") or [])
        steps = c.get("steps") or []
        test_case = c.get("title", "") + ("\n" + "\n".join("%d. %s" % (n, s) for n, s in enumerate(steps, 1)) if steps else "")
        date = str(c.get("executed_at") or "")[:10]
        values = [c["no"], data.get("program_name") or sids[0], c.get("issue") or "-", c.get("root_cause") or "-",
                  c.get("solution") or "-", test_case, date, str(c["no"]), data.get("pic", ""), label[c["status"]], None,
                  work, "\n".join(sids), data.get("account_alias", ""), ids, c.get("expected", ""), c.get("actual", "")]
        for j, v in enumerate(values, 1):
            cc = cell(ws, r, j, v, box=True)
            if j == 10 and c["status"] in ("FAIL", "BLOCKED", "NOT_RUN"):
                cc.fill = bad_fill
            if j == 10 and c["status"] == "KNOWN_ISSUE":
                cc.fill = warn_fill
        ws.cell(row=r, column=8).hyperlink = "#'%d'!A1" % c["no"]
    widths(ws, [5, 28, 30, 24, 24, 40, 12, 6, 8, 14, 14, 12, 36, 10, 28, 36, 36])
    ws.freeze_panes = "A3"

    # --- SUMMARY
    ws = wb.create_sheet("SUMMARY")
    cell(ws, 1, 1, "Unit Test Result Summary", f_title)
    rows = [("Work ID", work), ("Script ID", "\n".join(sids)), ("Program Name", data.get("program_name") or sids[0]),
            ("Customer", data.get("customer", "")), ("Account", data.get("account_alias", "")),
            ("PIC", data.get("pic", "")), ("Test Date", test_date.isoformat()),
            ("Test Plan Approved By", data.get("plan_approved_by", "")),
            ("Unit Test", unit_line(data, unit)),
            ("Sandbox Test", "PASS %d | FAIL %d | KNOWN ISSUE %d | NOT RUN %d | BLOCKED %d" % (
                counts["PASS"], counts["FAIL"], counts["KNOWN_ISSUE"], counts["NOT_RUN"], counts["BLOCKED"])),
            ("Handoff Gate", {"READY": "READY", "READY_WITH_ISSUES": "READY WITH ISSUES", "NOT_READY": "NOT READY"}[state]),
            ("SuiteScript Upgrade", ("%s -> 2.1 | regression test of the whole file" % data["upgraded_from"])
             if data.get("upgraded_from") else "-"),
            ("Results File SHA-256", results_hash)]
    r = 3
    for k, v in rows:
        cell(ws, r, 1, k, f_bold, head_fill, True)
        cell(ws, r, 2, v, box=True)
        r += 1
    r += 1
    if reasons:
        cell(ws, r, 1, "Remarks", f_bold, sect_fill)
        for msg in reasons:
            r += 1
            cell(ws, r, 1, "-")
            cell(ws, r, 2, msg)
        r += 2
    bad = [c for c in cases if c["status"] in ("FAIL", "KNOWN_ISSUE")]
    cell(ws, r, 1, "FAIL / Known Issue", f_bold, sect_fill)
    r = table(ws, r + 1, ["Case", "Status / Title", "Issue"],
              [(c["no"], "%s | %s" % (label[c["status"]], c.get("title", "")), c.get("issue", "")) for c in bad]
              or [("-", "ไม่มี", "")])
    widths(ws, [24, 70, 60])

    # --- UNIT TEST
    ws = wb.create_sheet("UNIT TEST")
    cell(ws, 1, 1, "Unit Test (Jest)", f_title)
    r = 3
    if unit is None:
        cell(ws, r, 1, unit_line(data, None))
    else:
        r = table(ws, r, ["Test Suites", "Tests", "Passed", "Failed", "Skipped"],
                  [(unit["suites"], unit["total"], unit["passed"], unit["failed"], unit["pending"])]) + 1
        if unit["coverage"]:
            cv = unit["coverage"]
            cell(ws, r, 1, "Coverage (%)", f_bold, sect_fill)
            r = table(ws, r + 1, ["File", "Lines", "Statements", "Functions", "Branches"],
                      [("All files", cv["lines"], cv["statements"], cv["functions"], cv["branches"])]
                      + [(f, *p) for f, p in unit["files"]]) + 1
        else:
            cell(ws, r, 1, "Coverage: ไม่มีข้อมูล")
            r += 2
        if unit["failures"]:
            cell(ws, r, 1, "Failures", f_bold, bad_fill)
            r = table(ws, r + 1, ["File", "Test", "Message"], unit["failures"]) + 1
        cell(ws, r, 1, "Tests", f_bold, sect_fill)
        r = table(ws, r + 1, ["File", "Test", "Status", "ms"], unit["tests"])
    widths(ws, [44, 70, 14, 12, 12])

    # --- TEST DATA
    ws = wb.create_sheet("TEST DATA")
    cell(ws, 1, 1, "Test Data in %s" % data.get("account_alias", ""), f_title)
    cell(ws, 2, 1, "ข้อมูลทดสอบไม่ถูกลบหลังทดสอบ ใช้รายการนี้ค้นหาและทดสอบซ้ำ เครื่องหมายคือ TEST %s" % work)
    trows = []
    for c in cases:
        for x in (c.get("evidence") or {}).get("records") or []:
            trows.append((c["no"], x.get("type"), x.get("id"), x.get("action", "read"), x.get("test_marker", ""), x.get("note", "")))
    table(ws, 4, ["Case", "Record Type", "Internal ID", "Action", "Test Marker", "Note"], trows or [("-", "ไม่มี", "", "", "", "")])
    widths(ws, [8, 24, 14, 12, 28, 50])

    # --- one sheet per case
    for c in cases:
        ws = wb.create_sheet(str(c["no"]))
        ev = c.get("evidence") or {}
        cell(ws, 1, 1, "Case %d: %s" % (c["no"], c.get("title", "")), f_title, align=Alignment(vertical="top"))
        meta = [("Work ID", work), ("Script ID", ", ".join(sids)), ("Account", data.get("account_alias", "")),
                ("Case Type", c.get("kind", "")), ("Source", c.get("source", "")),
                ("Status", label[c["status"]]), ("Executed At", c.get("executed_at", "")), ("PIC", data.get("pic", "")),
                ("Steps", "\n".join("%d. %s" % (n, s) for n, s in enumerate(c.get("steps") or [], 1))),
                ("Expected", c.get("expected", "")), ("Actual", c.get("actual", ""))]
        for k in ("issue", "root_cause", "solution"):
            if c.get(k):
                meta.append((k.replace("_", " ").title(), c[k]))
        if ev.get("notes"):
            meta.append(("Notes", ev["notes"]))
        r = 3
        for k, v in meta:
            cell(ws, r, 1, k, f_bold, head_fill, True)
            cell(ws, r, 2, v, box=True)
            ws.merge_cells(start_row=r, start_column=2, end_row=r, end_column=5)
            r += 1
        r += 1
        if ev.get("records"):
            cell(ws, r, 1, "Records", f_bold, sect_fill)
            r = table(ws, r + 1, ["Record Type", "Internal ID", "Action", "Test Marker", "Note"],
                      [(x.get("type"), x.get("id"), x.get("action", "read"), x.get("test_marker", ""), x.get("note", ""))
                       for x in ev["records"]]) + 1
        if ev.get("fields"):
            cell(ws, r, 1, "Field Values", f_bold, sect_fill)
            r = table(ws, r + 1, ["Record", "Field", "Before", "After"],
                      [(x.get("record"), x.get("field"), x.get("before"), x.get("after")) for x in ev["fields"]]) + 1
        for n, q in enumerate(ev.get("queries") or [], 1):
            cell(ws, r, 1, "Verification Query %d" % n, f_bold, sect_fill)
            cell(ws, r + 1, 1, q.get("sql", ""))
            ws.merge_cells(start_row=r + 1, start_column=1, end_row=r + 1, end_column=6)
            ws.row_dimensions[r + 1].height = min(300, 15 * (str(q.get("sql", "")).count("\n") + 2))
            qrows = q.get("rows") or []
            cell(ws, r + 2, 1, "Rows: %s" % q.get("row_count", len(qrows)))
            r += 3
            if q.get("columns") or qrows:
                cols = q.get("columns") or ["col%d" % (i + 1) for i in range(len(qrows[0]))]
                r = table(ws, r, cols, qrows[:200])
                if len(qrows) > 200:
                    cell(ws, r, 1, "แสดง 200 แถวแรกจาก %d แถว" % len(qrows))
                    r += 1
            r += 1
        if ev.get("logs"):
            cell(ws, r, 1, "Script Execution Log", f_bold, sect_fill)
            r = table(ws, r + 1, ["Time", "Level", "Title", "Details"],
                      [(x.get("time"), x.get("level"), x.get("title"), x.get("details")) for x in ev["logs"]]) + 1
        if ev.get("screenshots"):
            cell(ws, r, 1, "Screenshots", f_bold, sect_fill)
            r += 1
            for s in ev["screenshots"]:
                cell(ws, r, 1, s.get("caption") or s.get("file"), f_bold, align=Alignment(vertical="top"))
                r += 1
                f = base / s["file"]
                with PImage.open(f) as im:
                    w, h = im.size
                img = XImage(str(f))
                scale = min(1.0, 1000.0 / w) if w else 1.0
                img.width, img.height = int(w * scale), int(h * scale)
                ws.add_image(img, "A%d" % r)
                r += int(img.height / 20) + 2
        widths(ws, [22, 26, 22, 26, 30, 30])

    wb.properties.creator = str(data.get("pic", ""))
    wb.properties.lastModifiedBy = str(data.get("pic", ""))
    wb.properties.title = "%s Unit Test Result" % work
    stamp = dt.datetime.combine(test_date, dt.time(0, 0))
    wb.properties.created = stamp
    wb.properties.modified = stamp
    return wb


def normalize_package(path: Path, date: dt.date) -> None:
    """Rewrite the saved xlsx so file properties name no tool and equal inputs give equal bytes."""
    import zipfile
    stamp = "%sT00:00:00Z" % date.isoformat()
    with zipfile.ZipFile(path) as z:
        items = [(i.filename, z.read(i.filename)) for i in z.infolist()]
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        for name, blob in items:
            if name == "docProps/app.xml":
                blob = re.sub(rb"<Application>.*?</Application>", b"<Application>Microsoft Excel</Application>", blob)
            elif name == "docProps/core.xml":
                blob = re.sub(rb"(<dcterms:modified[^>]*>)[^<]*(</dcterms:modified>)",
                              lambda m: m.group(1) + stamp.encode() + m.group(2), blob)
            info = zipfile.ZipInfo(name, date_time=(max(date.year, 1980), date.month, date.day, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o644 << 16
            z.writestr(info, blob)


def scan_workbook(wb) -> list[str]:
    hits = []
    for ws in wb.worksheets:
        for row in ws.iter_rows():
            for c in row:
                if isinstance(c.value, str):
                    m = ATTR_RE.search(c.value)
                    if m:
                        hits.append("%s!%s '%s'" % (ws.title, c.coordinate, m.group(0)))
    for v in (wb.properties.creator, wb.properties.lastModifiedBy, wb.properties.title):
        if v and ATTR_RE.search(v):
            hits.append("คุณสมบัติไฟล์ '%s'" % v)
    return hits


def load_evidence_inputs(args):
    results_path = Path(args.results).resolve()
    data = load_json(str(results_path), "results")
    jest = load_json(args.jest, "jest") if args.jest else None
    cov = load_json(args.coverage, "coverage") if args.coverage else None
    proj = project_of(args)
    errors, warns = validate_results(data, results_path.parent, proj)
    unit = jest_summary(jest, cov)
    return data, unit, proj, errors, warns, results_path


def report_validation(errors, warns) -> None:
    for w in warns:
        out("คำเตือน: " + w)
    if errors:
        out("EVIDENCE: REFUSED | พบ %d ข้อที่ต้องแก้ก่อนสร้างเอกสาร" % len(errors))
        for e in errors:
            out("- " + e)


def cmd_evidence_check(args) -> int:
    data, unit, proj, errors, warns, _ = load_evidence_inputs(args)
    report_validation(errors, warns)
    if errors:
        return 2
    state, reasons, counts = gate(data, unit)
    out("EVIDENCE: OK")
    out("GATE: %s" % state)
    for msg in reasons:
        out("- " + msg)
    return 3 if state == "NOT_READY" else 0


def cmd_evidence_build(args) -> int:
    need_xlsx()
    data, unit, proj, errors, warns, results_path = load_evidence_inputs(args)
    report_validation(errors, warns)
    if errors:
        return 2
    if args.out_dir:
        out_dir = Path(args.out_dir).resolve()
    elif proj:
        out_dir = proj / "50-Test" / "Unit Test"
        if not (proj / "50-Test").is_dir():
            raise Fail("โครงการนี้ไม่มีโฟลเดอร์ 50-Test ให้ระบุ --out-dir เป็นโฟลเดอร์ทดสอบตามแผนที่โฟลเดอร์ใน PROJECT.md ข้อ 7", 2)
    else:
        raise Fail("ต้องระบุ --project หรือ --out-dir", 2)
    digest = hashlib.sha256(results_path.read_bytes()).hexdigest()
    wb = build_workbook(data, unit, results_path.parent, digest)
    hits = scan_workbook(wb)
    if hits and not args.confirm_terms:
        out("EVIDENCE: REFUSED | พบคำที่บอกว่างานมาจากเครื่องมืออัตโนมัติในเอกสารที่ลูกค้าเห็นได้")
        for h in hits[:30]:
            out("- " + h)
        out("ให้แก้ข้อความในไฟล์ results หรือ ถ้าเป็นข้อมูลจริงของระบบ (เช่น ชื่อผลิตภัณฑ์) ให้ผู้พัฒนายืนยันแล้วรันใหม่ด้วย --confirm-terms")
        return 2
    target = next_output(out_dir, data["work_id"], str(data["script_ids"][0]), args.v, today())
    out_dir.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".nsdev-tmp-", suffix=".xlsx", dir=str(out_dir))
    os.close(fd)
    try:
        wb.save(tmp)
        normalize_package(Path(tmp), dt.date.fromisoformat(str(data["test_date"])))
        set_mode(tmp)
        if target.exists():
            raise Fail("มีไฟล์ %s อยู่แล้ว ไม่เขียนทับ ให้รันใหม่" % target.name, 2)
        os.replace(tmp, target)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)
    state, reasons, _counts = gate(data, unit)
    out("EVIDENCE: BUILT | %s" % target)
    out("GATE: %s" % state)
    for msg in reasons:
        out("- " + msg)
    try:
        shown = str(target.relative_to(proj)) if proj else target.name
    except ValueError:
        shown = target.name
    out(*handoff_block(data, unit, shown))
    if args.strict and state == "NOT_READY":
        return 3
    return 0


# ----------------------------------------------------------------------------- cli

def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="nsdev", description="iCE development standard helper for NetSuite")
    sub = ap.add_subparsers(dest="cmd", required=True)

    def add(parent, name, fn, help_):
        p = parent.add_parser(name, help=help_)
        p.set_defaults(fn=fn)
        p.add_argument("--project", help="team project folder (has _claude/); default: search upward from the current folder")
        return p

    pn = sub.add_parser("name", help="propose and validate IDs").add_subparsers(dest="sub", required=True)
    p = add(pn, "script", cmd_name_script, "script ID, deployment ID, file and test path")
    p.add_argument("--prefix", choices=list(PREFIXES))
    p.add_argument("--type", required=True)
    p.add_argument("--module", required=True)
    p.add_argument("--func", required=True)
    p.add_argument("--feature")
    p.add_argument("--deploy-suffix", action="append")
    p = add(pn, "object", cmd_name_object, "ID of a custom object")
    p.add_argument("--kind", required=True)
    p.add_argument("--prefix", choices=list(PREFIXES))
    p.add_argument("--module")
    p.add_argument("--abbr")
    p.add_argument("--rectype")
    p.add_argument("--name", required=True)
    p = add(pn, "check", cmd_name_check, "classify existing IDs")
    p.add_argument("ids", nargs="+")
    p.add_argument("--strict", action="store_true", help="LEGACY counts as an error (use for new IDs)")
    add(pn, "list", cmd_name_list, "prefixes, type codes, module codes, object kinds and limits")

    p = add(sub, "check", cmd_check, "lint a source tree")
    p.add_argument("src")
    p.add_argument("--new", nargs="*", help="files created in this work (strict rules)")
    p.add_argument("--touched", nargs="*", help="existing files changed in this work")
    p.add_argument("--git-base", help="Git ref: added files are new, modified files are touched")
    p.add_argument("--work", help="work ID that touched files must show in the revision history")
    p.add_argument("--verbose", action="store_true")

    p = add(sub, "header", cmd_header, "print or insert the standard header")
    p.add_argument("--file")
    p.add_argument("--type", help="script type code, sets @NScriptType for a new header")
    p.add_argument("--script-id")
    p.add_argument("--work", required=True)
    p.add_argument("--customer")
    p.add_argument("--author", help="developer code in TEAM.md")
    p.add_argument("--author-name")
    p.add_argument("--desc", default="")
    p.add_argument("--change", default="Initial version")
    p = add(sub, "header-revise", cmd_header_revise, "add a revision history line")
    p.add_argument("--file", required=True)
    p.add_argument("--work", required=True)
    p.add_argument("--author")
    p.add_argument("--change", required=True)

    add(sub, "context", cmd_context, "project facts for the intake interview")
    p = add(sub, "sandbox-check", cmd_sandbox_check, "confirm an account alias is not Production")
    p.add_argument("--alias", required=True)

    p = add(sub, "scaffold-tests", cmd_scaffold, "write Jest files into a Git repo")
    p.add_argument("--dest", required=True)
    p.add_argument("--script", action="append", help="path containing SuiteScripts/... of the script or lib under test")
    p.add_argument("--type")
    p.add_argument("--allow-synced", action="store_true", help="only when the synced-folder detection is wrong")

    pe = sub.add_parser("evidence", help="Unit Test Result workbook").add_subparsers(dest="sub", required=True)
    p = add(pe, "template", cmd_evidence_template, "empty results JSON")
    p.add_argument("--work", required=True)
    p.add_argument("--script-id", action="append", required=True)
    p.add_argument("--account", required=True)
    p.add_argument("--pic")
    p.add_argument("--program")
    p.add_argument("--cases", type=int, default=1)
    p.add_argument("--out", required=True)
    for name, fn, help_ in (("check", cmd_evidence_check, "validate results and show the handoff gate"),
                            ("build", cmd_evidence_build, "build the workbook")):
        p = add(pe, name, fn, help_)
        p.add_argument("--results", required=True)
        p.add_argument("--jest", help="jest --json output file")
        p.add_argument("--coverage", help="coverage-summary.json")
        if name == "build":
            p.add_argument("--out-dir")
            p.add_argument("--v", type=int, help="V number (default: the highest existing, else 00)")
            p.add_argument("--confirm-terms", action="store_true")
            p.add_argument("--strict", action="store_true", help="exit 3 when the gate is NOT_READY")
    return ap


def main(argv=None) -> int:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8")
        except (AttributeError, ValueError):
            pass
    args = build_parser().parse_args(argv)
    try:
        return args.fn(args)
    except Fail as e:
        sys.stderr.write("ERROR: %s\n" % e)
        return e.code


if __name__ == "__main__":
    sys.exit(main())
