# -*- coding: utf-8 -*-
"""Tests for netsuite-team-collab. Standard library only. Everything runs in temp dirs.

Run:  python3 -m unittest discover -s tests -v      (Windows: python ...)
"""
import base64
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SKILL = Path(__file__).resolve().parent.parent
NSTEAM = SKILL / "scripts" / "nsteam.py"
INSTALL = SKILL / "install.py"

FC, TC, DEV, PM = "fc@example.com", "tc@example.com", "dev@example.com", "pm@example.com"


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="nsteam-test-")).resolve()
        self.home = self.tmp / "home"
        self.proj = self.tmp / "ACME NetSuite"
        self.drafts = self.tmp / "drafts"
        self.home.mkdir()
        self.proj.mkdir()
        self.clock = "2026-12-01T09:00"

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def run_ns(self, *args, email=FC, cwd=None, env_extra=None, ok=None):
        env = {k: v for k, v in os.environ.items()
               if not k.startswith(("NSTEAM_", "CODEX_", "CLAUDE"))}
        env.update({"HOME": str(self.home), "USERPROFILE": str(self.home), "NSTEAM_HOME": str(self.home),
                    "NSTEAM_NOW": self.clock, "NSTEAM_DRAFT_DIR": str(self.drafts),
                    "PYTHONIOENCODING": "utf-8", "PYTHONDONTWRITEBYTECODE": "1"})
        if email:
            env["NSTEAM_EMAIL"] = email
        env.update(env_extra or {})
        r = subprocess.run([sys.executable, str(NSTEAM)] + list(args), cwd=str(cwd or self.proj),
                           env=env, capture_output=True, text=True, encoding="utf-8")
        if ok is not None:
            self.assertEqual(r.returncode, ok, "exit %s\nSTDOUT:\n%s\nSTDERR:\n%s" % (r.returncode, r.stdout, r.stderr))
        return r

    def team3(self):
        self.run_ns("init", "--new", "--name", "ACME", ok=0)
        self.run_ns("register", "--name", "ฝน", "--code", "FON", "--roles", "FC", email=FC, ok=0)
        self.run_ns("register", "--name", "Tee", "--code", "TEE", "--roles", "TC", email=TC, ok=0)
        self.run_ns("register", "--name", "Dan", "--code", "DAN", "--roles", "DEV", email=DEV, ok=0)

    def hdir(self):
        return self.proj / "_claude" / "handoff"

    def new_handoff(self, email, *args, fill=None, send_ok=0):
        """handoff new + optional edit of the draft + send. Returns the sent file name."""
        r = self.run_ns("handoff", "new", *args, email=email, ok=0)
        draft = Path(re.search(r"^DRAFT: (.+)$", r.stdout, re.M).group(1))
        self.assertTrue(draft.exists())
        self.assertNotIn(str(self.proj), str(draft), "draft must stay outside the synced project")
        if fill:
            draft.write_text(fill(draft.read_text(encoding="utf-8")), encoding="utf-8")
        s = self.run_ns("handoff", "send", draft.name, email=email, ok=send_ok)
        return draft.name, s

    def snapshot(self, root):
        snap = {}
        for p in sorted(root.rglob("*")):
            if p.is_file():
                snap[str(p.relative_to(root))] = hashlib.md5(p.read_bytes()).hexdigest()
        return snap


class TestInit(Base):
    def test_init_new_layout_and_idempotent(self):
        r = self.run_ns("init", "--new", "--name", "ACME", email=None, ok=0)
        for d in ("10-Planning", "20-Analysis", "30-Design", "40-Build", "50-Test", "60-Deploy",
                  "70-Support", "90-Admin", "99-Tools", "_claude/handoff", "50-Test/_working"):
            self.assertTrue((self.proj / d).is_dir(), d)
        for f in ("_claude/TEAM.md", "_claude/PROJECT.md", "_claude/DECISIONS-FUNC.md",
                  "_claude/DECISIONS-TECH.md", "_claude/README_ทำงานร่วมกัน.md", "40-Build/GIT.md",
                  "CLAUDE.md", "AGENTS.md"):
            self.assertTrue((self.proj / f).is_file(), f)
        self.assertNotIn("{{", (self.proj / "_claude" / "PROJECT.md").read_text(encoding="utf-8"))
        # user edits survive a second run
        pj = self.proj / "_claude" / "PROJECT.md"
        pj.write_text(pj.read_text(encoding="utf-8") + "\nEDITED BY PM\n", encoding="utf-8")
        before = self.snapshot(self.proj)
        self.clock = "2026-12-02T10:00"
        r2 = self.run_ns("init", "--new", email=None, ok=0)
        self.assertEqual(before, self.snapshot(self.proj))
        self.assertIn("คงเดิม", r2.stdout)

    def test_bootstrap_twin_and_markers(self):
        self.run_ns("init", "--new", email=None, ok=0)
        c = (self.proj / "CLAUDE.md").read_text(encoding="utf-8")
        a = (self.proj / "AGENTS.md").read_text(encoding="utf-8")
        for t in (c, a):
            self.assertIn("<!-- nsteam:begin -->", t)
            self.assertIn("<!-- nsteam:end -->", t)
            self.assertIn("~/.claude/skills/netsuite-team-collab/scripts/nsteam.py start", t)
            self.assertIn("~/.codex/skills/netsuite-team-collab/scripts/nsteam.py start", t)
            self.assertIn("NOT_REGISTERED", t)
        self.assertNotEqual(c, a)
        self.assertEqual(len(c.splitlines()), len(a.splitlines()))

    def test_marker_insertion_preserves_existing_content(self):
        original = "# CLAUDE.md\r\n\r\nกติกาเดิมของโครงการ ห้ามหาย\r\n- ข้อ 1\r\n"
        (self.proj / "CLAUDE.md").write_bytes(original.encode("utf-8"))
        (self.proj / "Old Docs").mkdir()
        self.run_ns("init", "--adopt", email=None, ok=0)
        raw = (self.proj / "CLAUDE.md").read_bytes().decode("utf-8")
        self.assertTrue(raw.endswith(original), "existing content must be kept byte for byte")
        self.assertEqual(raw.count("<!-- nsteam:begin -->"), 1)
        self.assertNotIn("\n", raw.replace("\r\n", ""), "line endings stay CRLF")
        baks = list((self.proj / "_claude" / "_backup").glob("CLAUDE.md.bak_*"))
        self.assertEqual(len(baks), 1)
        self.assertEqual(baks[0].read_bytes().decode("utf-8"), original)
        # idempotent
        self.run_ns("init", "--adopt", email=None, ok=0)
        self.run_ns("init", "--adopt", email=None, ok=0)
        raw2 = (self.proj / "CLAUDE.md").read_bytes().decode("utf-8")
        self.assertEqual(raw, raw2)
        self.assertEqual(len(list((self.proj / "_claude" / "_backup").glob("CLAUDE.md.bak_*"))), 1)
        # a stale block is refreshed in place, content around it untouched
        stale = raw.replace("ทีมทำงานร่วมกันผ่าน AI", "OLD TITLE")
        (self.proj / "CLAUDE.md").write_bytes(stale.encode("utf-8"))
        self.clock = "2026-12-03T08:00"
        self.run_ns("init", "--adopt", email=None, ok=0)
        self.assertEqual((self.proj / "CLAUDE.md").read_bytes().decode("utf-8"), raw)

    def test_adopt_does_not_move_or_modify_existing_files(self):
        (self.proj / "01 Project Plan").mkdir()
        (self.proj / "01 Project Plan" / "Plan_V01R02_20261101.xlsx").write_bytes(b"xlsx-bytes")
        (self.proj / "UAT Test" / "Evidence").mkdir(parents=True)
        (self.proj / "UAT Test" / "Evidence" / "shot.png").write_bytes(b"png")
        (self.proj / "sdf" / ".git").mkdir(parents=True)
        (self.proj / "sdf" / ".git" / "HEAD").write_text("ref: refs/heads/main\n")
        (self.proj / "notes.txt").write_text("keep me")
        before = self.snapshot(self.proj)
        r = self.run_ns("init", "--adopt", "--name", "Legacy", email=None, ok=0)
        after = self.snapshot(self.proj)
        for k, v in before.items():
            self.assertEqual(after.get(k), v, "existing file changed or moved: " + k)
        new = set(after) - set(before)
        self.assertTrue(all(n.startswith("_claude") or n in ("CLAUDE.md", "AGENTS.md") for n in new), new)
        self.assertFalse((self.proj / "10-Planning").exists(), "adopt must not create the phase layout")
        pj = (self.proj / "_claude" / "PROJECT.md").read_text(encoding="utf-8")
        self.assertIn("`01 Project Plan/`", pj)
        self.assertIn("`UAT Test/Evidence/`", pj)
        self.assertIn("50-Test", pj)
        self.assertIn(".git", r.stdout)
        self.assertIn("คำเตือน", r.stdout)

    def test_adopt_refuses_foreign_claude_folder(self):
        (self.proj / "_claude" / "handoff").mkdir(parents=True)
        (self.proj / "_claude" / "X_SHARED_MEMORY.md").write_text("own system")
        before = self.snapshot(self.proj)
        r = self.run_ns("init", "--adopt", email=None, ok=1)
        self.assertIn("--force", r.stderr)
        self.assertEqual(before, self.snapshot(self.proj))
        self.assertFalse((self.proj / "CLAUDE.md").exists())
        self.run_ns("init", "--adopt", "--force", email=None, ok=0)
        self.assertEqual((self.proj / "_claude" / "X_SHARED_MEMORY.md").read_text(), "own system")

    def test_new_refuses_folder_with_existing_content(self):
        (self.proj / "Existing").mkdir()
        r = self.run_ns("init", "--new", email=None, ok=1)
        self.assertIn("--adopt", r.stderr)
        self.assertFalse((self.proj / "_claude").exists())


class TestIdentityAndTeam(Base):
    def test_identity_from_claude_account_is_masked(self):
        (self.home / ".claude.json").write_text(json.dumps(
            {"oauthAccount": {"emailAddress": "Somchai.K@Example.com", "displayName": "Somchai"}}))
        r = self.run_ns("whoami", email=None, ok=0)
        self.assertIn("so***@example.com", r.stdout)
        self.assertNotIn("somchai.k@example.com", r.stdout.lower())
        self.assertIn("Claude Code", r.stdout)
        r = self.run_ns("whoami", "--full", email=None, ok=0)
        self.assertIn("somchai.k@example.com", r.stdout)

    def test_identity_from_codex_jwt(self):
        payload = base64.urlsafe_b64encode(json.dumps({"email": "dev.codex@example.com", "name": "Dev"}).encode()).decode().rstrip("=")
        (self.home / ".codex").mkdir()
        (self.home / ".codex" / "auth.json").write_text(json.dumps({"tokens": {"id_token": "aaa.%s.sig" % payload}}))
        r = self.run_ns("whoami", "--full", "--agent", "codex", email=None, ok=0)
        self.assertIn("dev.codex@example.com", r.stdout)
        self.assertIn("Codex", r.stdout)

    def test_no_identity(self):
        self.run_ns("init", "--new", email=None, ok=0)
        r = self.run_ns("start", email=None, ok=0)
        self.assertIn("STATE: NO_IDENTITY", r.stdout)
        r = self.run_ns("register", "--name", "X", "--code", "X1", "--roles", "FC", email=None, ok=1)

    def test_start_states_and_onboarding(self):
        r = self.run_ns("start", ok=0)
        self.assertIn("STATE: NO_PROJECT", r.stdout)
        self.run_ns("init", "--new", ok=0)
        r = self.run_ns("start", ok=0)
        self.assertIn("STATE: NOT_REGISTERED", r.stdout)
        self.assertIn("register", r.stdout)
        self.assertNotIn(FC, r.stdout)
        self.run_ns("register", "--name", "ฝน", "--code", "FON", "--roles", "fc,pm", ok=0)
        r = self.run_ns("start", cwd=self.proj / "30-Design", ok=0)
        self.assertIn("STATE: OK", r.stdout)
        self.assertIn("FC, PM", r.stdout)
        self.assertIn("PROJECT.md", r.stdout)
        self.assertLess(len(r.stdout.splitlines()), 15, "start output must stay compact")

    def test_self_row_only_and_code_rules(self):
        self.team3()
        team = self.proj / "_claude" / "TEAM.md"
        text = team.read_text(encoding="utf-8")
        self.assertEqual(text.count("@example.com"), 3)
        tc_row = [l for l in text.splitlines() if TC in l][0]
        dev_row = [l for l in text.splitlines() if DEV in l][0]
        # duplicate code of another person is refused
        r = self.run_ns("register", "--name", "ฝน", "--code", "tee", "--roles", "FC", email=FC, ok=1)
        self.assertIn("มีผู้ใช้แล้ว", r.stderr)
        # reserved / invalid codes
        self.run_ns("register", "--name", "ฝน", "--code", "TC", "--roles", "FC", email=FC, ok=1)
        self.run_ns("register", "--name", "ฝน", "--code", "a_b", "--roles", "FC", email=FC, ok=1)
        self.run_ns("register", "--name", "ฝน", "--code", "FON", "--roles", "BOSS", email=FC, ok=1)
        self.assertEqual(team.read_text(encoding="utf-8"), text)
        # update own row only; others byte-identical
        self.clock = "2026-12-05T09:00"
        self.run_ns("register", "--name", "ฝน (Fon)", "--code", "FON", "--roles", "FC,PM", email=FC, ok=0)
        new = team.read_text(encoding="utf-8")
        self.assertEqual(new.count("@example.com"), 3)
        self.assertIn(tc_row, new.splitlines())
        self.assertIn(dev_row, new.splitlines())
        fc_row = [l for l in new.splitlines() if FC in l][0]
        self.assertIn("FC, PM", fc_row)
        self.assertIn("2026-12-01", fc_row)   # registered date kept
        self.assertIn("2026-12-05", fc_row)   # updated date
        self.assertEqual([l for l in new.splitlines() if not l.startswith("| fc@")],
                         [l for l in text.splitlines() if not l.startswith("| fc@")])
        self.assertEqual(list((self.proj / "_claude").glob(".*nsteam-tmp*")), [])

    def test_conflict_copy_and_git_warnings(self):
        self.team3()
        (self.proj / "_claude" / "TEAM (1).md").write_text("x")
        (self.proj / "_claude" / "PROJECT-DESKTOP-AB12CD.md").write_text("x")
        (self.proj / "40-Build" / "repo" / ".git").mkdir(parents=True)
        r = self.run_ns("start", ok=0)
        self.assertIn("TEAM (1).md", r.stdout)
        self.assertIn("PROJECT-DESKTOP-AB12CD.md", r.stdout)
        self.assertIn(".git", r.stdout)


class TestHandoffFlow(Base):
    def test_full_flow_three_users(self):
        self.team3()
        # --- FC -> TC with most checklist items missing: warn only, still sent
        def fill(t):
            t = t.replace("- [ ] **Acceptance Criteria:** <ระบุ เกณฑ์ที่ถือว่างานผ่าน>",
                          "- [x] **Acceptance Criteria:** ยอดรวมตรงกับใบสั่งขาย")
            return t.replace("- [ ] **Business Owner:**", "- [x] **Business Owner:**")
        name1, s = self.new_handoff(FC, "--type", "FC->TC", "--work", "REQ-012", "--topic", "อนุมัติใบสั่งขาย 2 ชั้น", fill=fill)
        self.assertEqual(name1, "20261201-0900_FONถึงTC_REQ-012_อนุมัติใบสั่งขาย 2 ชั้น.md")
        self.assertIn("SENT:", s.stdout)
        self.assertIn("มี 2 จาก 15 ข้อ", s.stdout)
        body = (self.hdir() / name1).read_text(encoding="utf-8")
        self.assertIn("- **สถานะ:** รอรับ", body)
        self.assertIn("FC->TC", body)
        self.assertIn("ยังขาด 13 จาก 15 ข้อ", body)
        self.assertIn("- ขาด: Test Scenario", body)
        self.assertNotIn("- ขาด: Acceptance Criteria", body)
        self.assertNotIn("{{", body)
        self.assertEqual(list(self.drafts.glob("*.md")), [], "draft removed after send")

        # --- inbox: TC sees it (role-addressed), DEV and FC do not
        self.clock = "2026-12-02T10:30"
        r = self.run_ns("start", email=TC, ok=0)
        self.assertIn(name1, r.stdout)
        self.assertIn("ขาด 13/15", r.stdout)
        self.assertIn("Handoff ถึงคุณหรือบทบาทของคุณ (1)", r.stdout)
        self.assertIn("(0)", self.run_ns("start", email=DEV, ok=0).stdout)
        self.assertNotIn(name1, self.run_ns("inbox", email=DEV, ok=0).stdout)

        # --- nobody but the author may change the file
        r = self.run_ns("handoff", "close", name1, email=TC, ok=1)
        self.assertIn("เฉพาะไฟล์ที่ตัวเองเขียน", r.stderr)
        self.assertEqual((self.hdir() / name1).read_text(encoding="utf-8"), body)

        # --- TC claims the role-addressed handoff by replying
        r = self.run_ns("handoff", "reply", "--to-file", name1, "--status", "รับแล้ว",
                        "--note", "รับงาน เริ่มออกแบบพรุ่งนี้", "--send", email=TC, ok=0)
        reply1 = Path(re.search(r"^SENT: (.+)$", r.stdout, re.M).group(1))
        self.assertEqual(reply1.name, "20261202-1030_TEEถึงFON_REQ-012_ตอบ อนุมัติใบสั่งขาย 2 ชั้น.md")
        rt = reply1.read_text(encoding="utf-8")
        self.assertIn("- **ตอบไฟล์:** `%s`" % name1, rt)
        self.assertIn("- **ตอบว่า:** รับแล้ว", rt)
        self.assertEqual((self.hdir() / name1).read_text(encoding="utf-8"), body, "original untouched by reply")
        inbox_tc = self.run_ns("inbox", email=TC, ok=0).stdout
        self.assertIn("[รับแล้ว | 1 วัน] " + name1, inbox_tc)

        # --- author sees the answer, syncs own status
        r = self.run_ns("start", email=FC, ok=0)
        self.assertIn("ไฟล์ของคุณที่มีคำตอบ (1)", r.stdout)
        self.run_ns("handoff", "sync", email=FC, ok=0)
        self.assertIn("- **สถานะ:** รับแล้ว", (self.hdir() / name1).read_text(encoding="utf-8"))

        # --- TC -> DEV (to a person), DEV -> FC
        self.clock = "2026-12-03T14:00"
        name2, _ = self.new_handoff(TC, "--type", "TC-DEV", "--to", "dan", "--work", "REQ-012", "--topic", "User Event อนุมัติ")
        self.assertIn("_TEEถึงDAN_REQ-012_", name2)
        self.assertIn(name2, self.run_ns("inbox", email=DEV, ok=0).stdout)
        self.assertNotIn(name2, self.run_ns("inbox", email=FC, ok=0).stdout)
        self.clock = "2026-12-04T16:00"
        self.run_ns("handoff", "reply", "--to-file", name2, "--status", "ปิด", "--note", "พัฒนาเสร็จ", "--send", email=DEV, ok=0)
        name3, _ = self.new_handoff(DEV, "--type", "DEV-FC", "--work", "REQ-012", "--topic", "พร้อมทดสอบใน SB1")
        self.assertIn("_DANถึงFC_REQ-012_", name3)
        self.assertIn(name3, self.run_ns("inbox", email=FC, ok=0).stdout)
        # TC is told DEV reported done, then closes own file
        r = self.run_ns("handoff", "sync", email=TC, ok=0)
        self.assertIn("แจ้งว่าเสร็จ", r.stdout)
        self.run_ns("handoff", "close", name2, email=TC, ok=0)
        self.assertIn("- **สถานะ:** ปิด", (self.hdir() / name2).read_text(encoding="utf-8"))
        self.assertNotIn(name2, self.run_ns("inbox", email=DEV, ok=0).stdout)

        # --- board
        self.clock = "2026-12-08T09:00"
        r = self.run_ns("board", email=PM, ok=0)   # an unregistered person may still regenerate
        board = (self.proj / "_claude" / "BOARD.md").read_text(encoding="utf-8")
        self.assertIn("ห้ามแก้ไฟล์นี้ด้วยมือ", board)
        self.assertIn("สรุป: เปิดอยู่ 2 | รอรับ 1 | รับแล้ว 1 | เสร็จรอปิด 0 | รอรับเกิน 3 วัน 1 | ปิดแล้ว 3", board)
        self.assertIn("### TEE (Tee | TC)", board)        # holds REQ-012 spec after claiming
        self.assertIn("### บทบาท FC (ยังไม่มีผู้รับ)", board)
        self.assertRegex(board, r"\| %s \| FC-TC \| FON \| TC \| REQ-012 \| รับแล้ว \| 7 \| 13/15 \|" % re.escape(name1))
        self.assertRegex(board, r"\| REQ-012 \| DEV-FC พร้อมทดสอบ \| DAN -> FC \| FC \| รอรับ \| 2026-12-04 \| 5 \|")
        self.assertIn("รอรับเกิน 3 วัน: " + name3, board)
        # deterministic: same inputs -> file not rewritten
        r2 = self.run_ns("board", email=PM, ok=0)
        self.assertIn("ไม่เปลี่ยน", r2.stdout)
        self.assertEqual(board, (self.proj / "_claude" / "BOARD.md").read_text(encoding="utf-8"))

    def test_addressing_rules(self):
        self.team3()
        r = self.run_ns("handoff", "new", "--type", "GENERAL", "--topic", "ถามเรื่อง Role", email=FC, ok=1)
        self.assertIn("--to", r.stderr)
        r = self.run_ns("handoff", "new", "--type", "GENERAL", "--to", "NOBODY", "--topic", "x", email=FC, ok=1)
        self.assertIn("ไม่พบผู้รับ", r.stderr)
        r = self.run_ns("handoff", "new", "--type", "XX-YY", "--topic", "x", email=FC, ok=1)
        # unregistered user cannot write a handoff
        r = self.run_ns("handoff", "new", "--type", "GENERAL", "--to", "ALL", "--topic", "x", email=PM, ok=1)
        self.assertIn("ยังไม่ได้ลงทะเบียน", r.stderr)
        # ALL goes to everyone except the author; illegal filename characters are removed
        name, _ = self.new_handoff(DEV, "--type", "general", "--to", "all", "--topic", 'แจ้ง: ปิด SB1 / "คืนนี้"?')
        self.assertEqual(name, "20261201-0900_DANถึงALL_-_แจ้ง ปิด SB1 คืนนี้.md")
        self.assertIn(name, self.run_ns("inbox", email=FC, ok=0).stdout)
        self.assertIn(name, self.run_ns("inbox", email=TC, ok=0).stdout)
        self.assertIn("(0)", self.run_ns("inbox", email=DEV, ok=0).stdout.splitlines()[1])
        # a reply to ALL acknowledges for that person only; it does not claim the handoff
        self.run_ns("handoff", "reply", "--to-file", name, "--status", "รับแล้ว", "--send", email=FC, ok=0)
        self.assertNotIn(name, self.run_ns("inbox", email=FC, ok=0).stdout)
        self.assertIn(name, self.run_ns("inbox", email=TC, ok=0).stdout)
        # wrong-role sender is warned, not blocked
        r = self.run_ns("handoff", "new", "--type", "PM-TC", "--work", "CR-001", "--topic", "deploy", email=FC, ok=0)
        self.assertIn("คำเตือน", r.stdout)
        # same minute, same name -> a different file name, nothing overwritten
        n1, _ = self.new_handoff(FC, "--type", "FC-DEV", "--work", "ISSUE-7", "--topic", "ยอดไม่ตรง")
        n2, _ = self.new_handoff(FC, "--type", "FC-DEV", "--work", "ISSUE-7", "--topic", "ยอดไม่ตรง")
        self.assertNotEqual(n1, n2)
        self.assertTrue((self.hdir() / n1).exists() and (self.hdir() / n2).exists())

    def test_role_claim_first_reply_owns(self):
        self.team3()
        self.run_ns("register", "--name", "Tom", "--code", "TOM", "--roles", "TC,DEV", email="tc2@example.com", ok=0)
        name, _ = self.new_handoff(FC, "--type", "FC-TC", "--work", "GAP-3", "--topic", "ภาษีหัก ณ ที่จ่าย")
        self.assertIn(name, self.run_ns("inbox", email="tc2@example.com", ok=0).stdout)
        self.clock = "2026-12-01T11:00"
        self.run_ns("handoff", "reply", "--to-file", name, "--status", "ack", "--send", email=TC, ok=0)
        self.assertNotIn(name, self.run_ns("inbox", email="tc2@example.com", ok=0).stdout, "claimed by TEE")
        self.assertIn(name, self.run_ns("inbox", email=TC, ok=0).stdout)
        self.clock = "2026-12-01T12:00"
        r = self.run_ns("handoff", "reply", "--to-file", name, "--status", "รับแล้ว", "--send", email="tc2@example.com", ok=0)
        self.assertIn("TEE ตอบรับไปก่อนแล้ว", r.stdout)
        self.assertNotIn("คุณเป็นผู้ถืองานนี้แล้ว", r.stdout, "second claimer must not be told they own it")
        self.clock = "2026-12-01T12:30"
        r = self.run_ns("handoff", "reply", "--to-file", name, "--status", "รับแล้ว", "--send", email=DEV, ok=0)
        self.assertIn("ส่งถึงบทบาท TC แต่บทบาทของคุณคือ DEV", r.stdout)
        self.assertNotIn("คุณเป็นผู้ถืองานนี้แล้ว", r.stdout)
        self.run_ns("board", ok=0)
        board = (self.proj / "_claude" / "BOARD.md").read_text(encoding="utf-8")
        self.assertIn("### TEE (Tee | TC)", board)
        self.assertNotIn("### TOM", board)
        self.assertIn("มีผู้ตอบรับมากกว่า 1 คน", board)

    def test_reply_as_question_goes_to_author_inbox(self):
        self.team3()
        name, _ = self.new_handoff(FC, "--type", "FC-TC", "--work", "REQ-1", "--topic", "เรื่องหนึ่ง")
        self.clock = "2026-12-01T10:00"
        r = self.run_ns("handoff", "reply", "--to-file", name, "--topic", "ขอ Acceptance Criteria", email=TC, ok=0)
        draft = Path(re.search(r"^DRAFT: (.+)$", r.stdout, re.M).group(1))
        s = self.run_ns("handoff", "send", str(draft), email=TC, ok=0)
        inbox = self.run_ns("inbox", email=FC, ok=0).stdout
        self.assertIn(draft.name, inbox)
        self.assertIn("[รอรับ", inbox)
        # only the owner can send a draft
        r = self.run_ns("handoff", "reply", "--to-file", name, "--topic", "อีกคำถาม", email=TC, ok=0)
        d2 = Path(re.search(r"^DRAFT: (.+)$", r.stdout, re.M).group(1))
        self.run_ns("handoff", "send", str(d2), email=DEV, ok=1)
        self.assertFalse((self.hdir() / d2.name).exists())

    def test_secret_blocks_send_until_confirmed(self):
        self.team3()
        def leak(t):
            return t.replace("- <ระบุ อาการโดยย่อใน 1 ถึง 2 ประโยค>", "- เข้าไม่ได้ ใช้ password: Abc12345! แล้วขึ้น Error\n- ยอดคาดหวัง 1,070.00 บาท")
        r = self.run_ns("handoff", "new", "--type", "FC-DEV", "--work", "ISSUE-9", "--topic", "เข้าระบบไม่ได้", email=FC, ok=0)
        draft = Path(re.search(r"^DRAFT: (.+)$", r.stdout, re.M).group(1))
        draft.write_text(leak(draft.read_text(encoding="utf-8")), encoding="utf-8")
        s = self.run_ns("handoff", "send", draft.name, email=FC, ok=2)
        self.assertIn("ยังไม่ส่ง", s.stdout)
        self.assertNotIn("Abc12345", s.stdout)
        self.assertEqual(list(self.hdir().glob("*.md")), [])
        self.assertTrue(draft.exists())
        s = self.run_ns("handoff", "send", draft.name, "--confirm-sensitive", email=FC, ok=0)
        self.assertTrue((self.hdir() / draft.name).exists())
        # money alone warns but does not block
        def money(t):
            return t.replace("- <ระบุ อาการโดยย่อใน 1 ถึง 2 ประโยค>", "- ยอดคาดหวัง 1,070.00 บาท แต่ได้ 1,000.00 บาท")
        _, s = self.new_handoff(FC, "--type", "FC-DEV", "--work", "ISSUE-10", "--topic", "ยอดภาษีผิด", fill=money)
        self.assertIn("จำนวนเงิน", s.stdout)
        # secret in a quick reply note is refused as well
        r = self.run_ns("handoff", "reply", "--to-file", draft.name, "--status", "รับแล้ว",
                        "--note", "ใช้ token=abcdef123456 ได้เลย", "--send", email=DEV, ok=2)
        self.assertEqual(len(list(self.hdir().glob("*.md"))), 2)

    def test_fresh_templates_are_clean_and_have_checklists(self):
        self.team3()
        expect = {"FC-TC": 15, "TC-DEV": 17, "DEV-TC": 12, "DEV-FC": 12, "FC-DEV": 10, "FC-PM": 17, "PM-TC": 12, "GENERAL": 0}
        for i, (t, n) in enumerate(expect.items()):
            self.clock = "2026-12-01T09:%02d" % i
            r = self.run_ns("handoff", "new", "--type", t, "--to", "ALL", "--work", "REQ-%d" % i, "--topic", "ทดสอบ " + t, email=FC, ok=0)
            draft = Path(re.search(r"^DRAFT: (.+)$", r.stdout, re.M).group(1))
            text = draft.read_text(encoding="utf-8")
            self.assertEqual(len(re.findall(r"^- \[ \] ", text, re.M)), n, t)
            self.assertNotIn("{{", text)
            self.assertEqual(self.run_ns("scan", str(draft), ok=0).stdout.strip(), "SCAN: สะอาด ไม่พบเนื้อหาต้องห้าม")
            if n:
                self.assertIn("ยังขาด %d จาก %d ข้อ" % (n, n), text)


    def test_dev_fc_asks_for_developer_test_evidence(self):
        self.team3()
        labels = ["Sandbox ที่ Deploy และทดสอบ", "สรุปผล Unit Test", "ไฟล์หลักฐานผลทดสอบ (Unit Test Result)",
                  "รายการ FAIL และ Known Issue", "การปรับรุ่น SuiteScript 2.0 เป็น 2.1"]

        def fill(text):
            self.assertIn("- ผลทดสอบของผู้พัฒนา: <ระบุ", text)
            for label in labels:
                self.assertIn("- [ ] **%s:** <ระบุ" % label, text)
            text = text.replace("- [ ] **สรุปผล Unit Test:** <ระบุ จำนวนทั้งหมด ผ่าน ไม่ผ่าน ข้าม และ Coverage>",
                                "- [x] **สรุปผล Unit Test:** ทั้งหมด 12 | ผ่าน 12 | ไม่ผ่าน 0 | ข้าม 0 | Coverage (lines) 91.3%")
            return text.replace("- [ ] **การปรับรุ่น SuiteScript 2.0 เป็น 2.1:** <ระบุ ไฟล์ที่ปรับและผล Regression ทั้งไฟล์ หรือเขียนว่า ไม่เกี่ยวข้อง>",
                                "- [x] **การปรับรุ่น SuiteScript 2.0 เป็น 2.1:** ไม่เกี่ยวข้อง งานนี้เป็นไฟล์ใหม่")

        name, sent = self.new_handoff(DEV, "--type", "DEV-FC", "--work", "REQ-012", "--topic", "พร้อมทดสอบใน SB1", fill=fill)
        self.assertIn("มี 2 จาก 12 ข้อ", sent.stdout)             # warn only: sent although evidence is missing
        text = (self.hdir() / name).read_text(encoding="utf-8")
        missing = text.split("<!-- nsteam:missing:begin -->")[1].split("<!-- nsteam:missing:end -->")[0]
        for label in ("Sandbox ที่ Deploy และทดสอบ", "ไฟล์หลักฐานผลทดสอบ (Unit Test Result)", "รายการ FAIL และ Known Issue"):
            self.assertIn(label, missing)
        self.assertNotIn("สรุปผล Unit Test", missing)
        self.assertNotIn("การปรับรุ่น SuiteScript", missing)
        self.assertIn("ขาด 10/12", self.run_ns("inbox", email=FC, ok=0).stdout)


class TestScan(Base):
    def scan(self, text):
        return self.run_ns("scan", "--text", text, email=None)

    def test_secrets(self):
        for t in ("password=Hunter2xx", "รหัสผ่าน: abc123", "Authorization: Bearer abcdefghijklmnop1234",
                  "-----BEGIN RSA PRIVATE KEY-----", "client_secret = 9f8e7d6c5b", "token: 1a2b3c4d5e6f",
                  "consumer_key=abcdef0123456789", "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0NTY3ODkwIn0.abc"):
            r = self.scan(t)
            self.assertEqual(r.returncode, 2, t)
            self.assertIn("ห้ามเขียน", r.stdout)
        r = self.scan("password=Hunter2xx")
        self.assertNotIn("Hunter2xx", r.stdout, "the secret itself is never echoed")

    def test_money_and_effort_warn(self):
        for t in ("ราคาสัญญา ตามใบเสนอ", "ค่าบริการ 1,680,000 บาท", "ประมาณ 12 man-days", "ใช้ 35 แมนเดย์", "เก็บไว้ในไฟล์ .env"):
            self.assertEqual(self.scan(t).returncode, 1, t)

    def test_clean_text(self):
        for t in ("ใช้ Token-based Authentication ตาม Tech Design", "Deploy ไป SB1 แล้ว commit a1b2c3d",
                  "ราคาขายต่อหน่วยดึงจาก Price Level", "ผู้ใช้ลืมรหัสผ่าน ให้ติดต่อ Admin"):
            r = self.scan(t)
            self.assertEqual(r.returncode, 0, t + r.stdout)

    def test_scan_file(self):
        f = self.tmp / "x.md"
        f.write_text("line1\napi_key: ABCDEF123456\n", encoding="utf-8")
        r = self.run_ns("scan", str(f), email=None)
        self.assertEqual(r.returncode, 2)
        self.assertIn("บรรทัด 2", r.stdout)


class TestDocs(Base):
    def test_docs_register(self):
        self.team3()
        d = self.proj / "30-Design" / "Functional Spec"
        for n in ("ACME_FS_Sales_V00R01_20261101.docx", "ACME_FS_Sales_V00R03_20261120.docx",
                  "ACME_FS_Sales_V01R00_20261125.docx", "ACME_FS_Purchase_V00R02_20261110.docx",
                  "Notes.pdf", "Notes (1).pdf", "~$lock.docx"):
            (d / n).write_bytes(b"x")
        (self.proj / "30-Design" / "_working" / "draft_V00R01.xlsx").write_bytes(b"x")
        for i in range(3):
            (self.proj / "50-Test" / "Evidence" / ("s%d.png" % i)).write_bytes(b"x")
        (self.proj / "Random Folder").mkdir()
        (self.proj / "loose.xlsx").write_bytes(b"x")
        r = self.run_ns("docs", ok=0)
        t = (self.proj / "_claude" / "DOCS.md").read_text(encoding="utf-8")
        self.assertIn("ห้ามแก้ไฟล์นี้ด้วยมือ", t)
        self.assertIn("| 30-Design/Functional Spec/ACME_FS_Sales_V01R00_20261125.docx | V01R00 |", t)
        self.assertIn("ล่าสุด (มีรุ่นก่อนหน้า 2 ไฟล์)", t)
        self.assertNotIn("ACME_FS_Sales_V00R01", t)
        self.assertIn("ACME_FS_Purchase_V00R02_20261110.docx | V00R02 |", t)
        self.assertIn("ภายใน", t)
        self.assertIn("- ภาพใน `50-Test/Evidence`: 3 ไฟล์", t)
        self.assertNotIn("~$lock", t)
        self.assertIn("- 30-Design/Functional Spec/Notes (1).pdf", t)
        self.assertIn("- Random Folder/", t)
        self.assertIn("- loose.xlsx", t)
        self.assertNotIn("TEAM.md", t)
        self.assertIn("ไม่เปลี่ยน", self.run_ns("docs", ok=0).stdout)


class TestInstall(Base):
    def run_install(self, *args, installer=None):
        env = dict(os.environ, HOME=str(self.home), USERPROFILE=str(self.home), PYTHONDONTWRITEBYTECODE="1",
                   PYTHONIOENCODING="utf-8")
        env.pop("CLAUDE_CONFIG_DIR", None)
        env.pop("CODEX_HOME", None)
        return subprocess.run([sys.executable, str(installer or INSTALL)] + list(args), env=env, capture_output=True,
                              text=True, encoding="utf-8")

    def test_dry_run_and_install_and_version_warning(self):
        cdir, xdir = self.tmp / "c" / "skills", self.tmp / "x" / "skills"
        r = self.run_install("--dry-run", "--claude-dir", str(cdir), "--codex-dir", str(xdir))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertFalse(cdir.exists() or xdir.exists())
        r = self.run_install("--target", "both", "--claude-dir", str(cdir), "--codex-dir", str(xdir),
                             "--no-dependencies")
        self.assertEqual(r.returncode, 0, r.stderr)
        for d in (cdir, xdir):
            inst = d / "netsuite-team-collab"
            for f in ("SKILL.md", "VERSION", "scripts/nsteam.py", "templates/handoff/FC-TC.md", "references/rules.md"):
                self.assertTrue((inst / f).exists(), f)
            self.assertFalse((inst / "tests").exists())
            info = json.loads((inst / ".install.json").read_text(encoding="utf-8"))
            self.assertEqual(Path(info["master_path"]), SKILL)
        # re-install is clean
        r = self.run_install("--target", "claude", "--claude-dir", str(cdir), "--no-dependencies")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual([p.name for p in cdir.iterdir()], ["netsuite-team-collab"])
        # installed copy older than master -> start warns
        inst = cdir / "netsuite-team-collab"
        (inst / "VERSION").write_text("0.0.1\n")
        env = {k: v for k, v in os.environ.items() if not k.startswith("NSTEAM_")}
        env.update(HOME=str(self.home), NSTEAM_HOME=str(self.home), NSTEAM_EMAIL=FC, PYTHONIOENCODING="utf-8",
                   PYTHONDONTWRITEBYTECODE="1")
        r = subprocess.run([sys.executable, str(inst / "scripts" / "nsteam.py"), "start"], cwd=str(self.proj),
                           env=env, capture_output=True, text=True, encoding="utf-8")
        self.assertIn("รัน install.py", r.stdout)
        # the installed copy works end to end
        r = subprocess.run([sys.executable, str(inst / "scripts" / "nsteam.py"), "init", "--new"], cwd=str(self.proj),
                           env=env, capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(r.returncode, 0, r.stderr)

    def fake_sources(self):
        """Offline stand-ins for the GitHub repos named in dependencies.json."""
        manifest = json.loads((SKILL / "dependencies.json").read_text(encoding="utf-8"))
        src = self.tmp / "src"
        for name, spec in manifest["skills"].items():
            if spec["source"] != "github":
                continue
            root = src / spec["repo"].split("/")[-1]
            d = root / spec["path"]
            d.mkdir(parents=True, exist_ok=True)
            (d / "SKILL.md").write_text("---\nname: %s\n---\n" % name, encoding="utf-8")
            (root / spec.get("license", "LICENSE")).write_text("license\n", encoding="utf-8")
        return manifest, src

    def test_dependency_packs_offline(self):
        manifest, src = self.fake_sources()
        cdir = self.home / ".claude" / "skills"
        (self.home / ".claude" / "plugins").mkdir(parents=True)
        (self.home / ".claude" / "plugins" / "installed_plugins.json").write_text(
            json.dumps({"plugins": {"thai-humanizer@thai-humanizer": [{}]}}), encoding="utf-8")
        (cdir / "slide-studio").mkdir(parents=True)
        (cdir / "slide-studio" / "SKILL.md").write_text("old\n", encoding="utf-8")
        (cdir / "netsuite-sdf-roles-and-permissions").mkdir()
        r = self.run_install("--target", "claude", "--source-dir", str(src))
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        want = set()
        for p in manifest["packs"].values():
            want.update(p["skills"])
        want.discard("thai-humanizer")
        got = {p.name for p in cdir.iterdir() if not p.name.startswith(".")}
        self.assertTrue(want <= got, want - got)
        self.assertNotIn("thai-humanizer", got)
        self.assertIn("Plugin", r.stdout)
        self.assertIn("netsuite-sdf-roles-and-permissions", r.stdout)
        oracle = cdir / "netsuite-sdf-safe-guide"
        self.assertTrue((oracle / "LICENSE.txt").exists())
        info = json.loads((oracle / ".nsteam-source.json").read_text(encoding="utf-8"))
        self.assertEqual(info["repo"], "oracle/netsuite-suitecloud-sdk")
        self.assertEqual(info["source"], "github")
        backups = list((self.home / ".claude" / "skills-backup").glob("slide-studio-*"))
        self.assertEqual(len(backups), 1)
        self.assertEqual((backups[0] / "SKILL.md").read_text(encoding="utf-8"), "old\n")
        # second run: managed installs are recognised, nothing new is backed up
        r = self.run_install("--target", "claude", "--source-dir", str(src))
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("ล่าสุดแล้ว", r.stdout)
        self.assertEqual(len(list((self.home / ".claude" / "skills-backup").glob("slide-studio-*"))), 1)

    def test_packs_choose_skills_and_core_is_always_in(self):
        _, src = self.fake_sources()
        cdir = self.tmp / "only" / "skills"
        r = self.run_install("--target", "claude", "--claude-dir", str(cdir), "--packs", "consult",
                             "--source-dir", str(src))
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        got = {p.name for p in cdir.iterdir() if not p.name.startswith(".")}
        self.assertIn("netsuite-custom-role-xml", got)
        self.assertIn("slide-studio", got)
        self.assertNotIn("netsuite-sdf-safe-guide", got)
        self.assertNotIn("netsuite-ice-dev-standard", got)
        r = self.run_install("--target", "claude", "--claude-dir", str(cdir), "--packs", "nope")
        self.assertNotEqual(r.returncode, 0)

    def test_github_failure_falls_back_to_shared_copy(self):
        # A shared skill folder (as in Drive): this skill next to a copy of the role skill.
        shared = self.tmp / "shared"
        shutil.copytree(SKILL, shared / "netsuite-team-collab",
                        ignore=shutil.ignore_patterns("__pycache__", ".install.json"))
        (shared / "netsuite-custom-role-xml").mkdir()
        (shared / "netsuite-custom-role-xml" / "SKILL.md").write_text("---\nname: x\n---\n", encoding="utf-8")
        cdir = self.tmp / "fb" / "skills"
        empty = self.tmp / "empty-src"
        empty.mkdir()
        r = self.run_install("--target", "claude", "--claude-dir", str(cdir), "--packs", "core",
                             "--source-dir", str(empty), installer=shared / "netsuite-team-collab" / "install.py")
        role = cdir / "netsuite-custom-role-xml"
        self.assertTrue((role / "SKILL.md").exists(), r.stdout)
        info = json.loads((role / ".nsteam-source.json").read_text(encoding="utf-8"))
        self.assertEqual(info["source"], "fallback")

    def test_default_target_skips_missing_codex(self):
        (self.home / ".claude").mkdir()
        r = self.run_install("--dry-run")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("codex: ข้าม", r.stdout)
        self.assertFalse((self.home / ".claude" / "skills").exists())


class TestProjectSetupAndSkills(Base):
    def machine_skill(self, name, ref="abc1234"):
        d = self.home / ".claude" / "skills" / name
        d.mkdir(parents=True)
        (d / "SKILL.md").write_text("---\nname: %s\n---\n" % name, encoding="utf-8")
        (d / ".nsteam-source.json").write_text(json.dumps({"source": "github", "repo": "x/y", "ref": ref}),
                                               encoding="utf-8")
        (d / "__pycache__").mkdir()
        return d

    def core_on_machine(self):
        for n in ("grill-me", "netsuite-custom-role-xml", "netsuite-ai-connector-instructions"):
            self.machine_skill(n)

    def test_no_project_surveys_the_folder_and_points_to_the_interview(self):
        r = self.run_ns("start", ok=0)
        self.assertIn("STATE: NO_PROJECT", r.stdout)
        self.assertIn("init --new", r.stdout)
        self.assertIn("references/project-setup.md", r.stdout)
        (self.proj / "Spec.docx").write_bytes(b"x")
        r = self.run_ns("start", ok=0)
        self.assertIn("init --adopt", r.stdout)
        self.assertIn("Spec.docx", r.stdout)
        self.assertFalse((self.proj / "_claude").exists(), "start must not write anything")
        r = self.run_ns("start", cwd=self.home, ok=0)
        self.assertIn("Home", r.stdout)

    def test_init_with_skills_copies_packs_and_keeps_foreign_folders(self):
        self.core_on_machine()
        foreign = self.proj / ".claude" / "skills" / "grill-me"
        foreign.mkdir(parents=True)
        (foreign / "SKILL.md").write_text("mine\n", encoding="utf-8")
        r = self.run_ns("init", "--new", "--name", "ACME", "--skills", "core", ok=0)
        for rel in (".claude/skills", ".agents/skills"):
            base = self.proj / rel
            collab = base / "netsuite-team-collab"
            self.assertTrue((collab / "VERSION").exists(), rel)
            self.assertTrue((collab / "dependencies.json").exists())
            self.assertFalse((collab / "tests").exists())
            mark = json.loads((collab / ".nsteam-project.json").read_text(encoding="utf-8"))
            self.assertEqual(mark["source"], "self")
            role = base / "netsuite-custom-role-xml"
            self.assertTrue((role / "SKILL.md").exists())
            self.assertFalse((role / "__pycache__").exists())
            self.assertEqual(json.loads((role / ".nsteam-project.json").read_text(encoding="utf-8"))["ref"], "abc1234")
        self.assertEqual((foreign / "SKILL.md").read_text(encoding="utf-8"), "mine\n")
        self.assertTrue((self.proj / ".agents" / "skills" / "grill-me" / ".nsteam-project.json").exists())
        self.assertIn("ไม่เขียนทับ", r.stdout)
        cfg = json.loads((self.proj / "_claude" / "nsteam.json").read_text(encoding="utf-8"))
        self.assertEqual(cfg["skill_packs"], "core")
        self.assertNotIn("netsuite-ice-dev-standard", [p.name for p in (self.proj / ".claude" / "skills").iterdir()])
        self.assertIn(".claude/skills/netsuite-team-collab", (self.proj / "CLAUDE.md").read_text(encoding="utf-8"))
        self.assertIn(".agents/skills/netsuite-team-collab", (self.proj / "AGENTS.md").read_text(encoding="utf-8"))
        r = self.run_ns("docs", ok=0)
        self.assertNotIn("SKILL.md", (self.proj / "_claude" / "DOCS.md").read_text(encoding="utf-8"))

    def test_missing_skill_is_reported_and_exit_code_is_1(self):
        self.core_on_machine()
        r = self.run_ns("init", "--new", "--name", "ACME", "--skills", "dev", ok=1)
        self.assertIn("netsuite-ice-dev-standard", r.stdout)
        self.assertIn("install.py", r.stdout)

    def test_skills_command_is_for_pm_and_refreshes(self):
        self.core_on_machine()
        self.team3()
        r = self.run_ns("skills", "--packs", "core", email=FC, ok=1)
        self.assertIn("PM", r.stderr)
        self.run_ns("register", "--name", "Pam", "--code", "PAM", "--roles", "PM", email=PM, ok=0)
        r = self.run_ns("skills", "--packs", "core", email=PM, ok=0)
        self.assertIn("คัดลอกแล้ว", r.stdout)
        mark = self.proj / ".claude" / "skills" / "grill-me" / ".nsteam-project.json"
        self.assertEqual(json.loads(mark.read_text(encoding="utf-8"))["copied_by"], "PAM")
        r = self.run_ns("skills", email=PM, ok=0)
        self.assertIn("ปรับแล้ว", r.stdout)
        r = self.run_ns("skills", "--list", email=FC, ok=0)
        self.assertIn(".claude/skills/grill-me", r.stdout.replace("\\", "/"))
        self.assertIn("abc1234", r.stdout)
        r = self.run_ns("skills", "--packs", "nope", email=PM, ok=1)
        self.assertIn("nope", r.stderr)

    def test_start_warns_when_project_copy_and_machine_differ(self):
        self.core_on_machine()
        self.run_ns("init", "--new", "--name", "ACME", "--skills", "core", ok=0)
        self.run_ns("register", "--name", "Pam", "--code", "PAM", "--roles", "PM", email=PM, ok=0)
        r = self.run_ns("start", email=PM, ok=0)
        self.assertNotIn("Skill ในโครงการเป็นรุ่น", r.stdout)
        (self.proj / ".claude" / "skills" / "netsuite-team-collab" / "VERSION").write_text("9.9.9\n", encoding="utf-8")
        r = self.run_ns("start", email=PM, ok=0)
        self.assertIn("ใหม่กว่าในเครื่องนี้", r.stdout)
        (self.proj / ".claude" / "skills" / "netsuite-team-collab" / "VERSION").write_text("0.0.1\n", encoding="utf-8")
        r = self.run_ns("start", email=PM, ok=0)
        self.assertIn("ให้ PM รัน skills", r.stdout)


class TestHouseRules(unittest.TestCase):
    # Built from code points so this file itself stays keyboard-only.
    RANGES = [(0x2190, 0x21FF), (0x2010, 0x2015), (0x2022, 0x2022), (0xB7, 0xB7), (0x2026, 0x2026),
              (0x2460, 0x24FF), (0x2600, 0x27BF), (0x1F000, 0x1FAFF)]
    FORBIDDEN = re.compile("[" + "".join("%s-%s" % (chr(a), chr(b)) for a, b in RANGES) + "]")

    def test_keyboard_characters_only(self):
        bad = []
        for p in SKILL.rglob("*"):
            if p.is_file() and p.suffix in (".md", ".py", "") and "__pycache__" not in p.parts and p.name != ".DS_Store":
                try:
                    text = p.read_text(encoding="utf-8")
                except UnicodeDecodeError:
                    continue
                for no, line in enumerate(text.splitlines(), 1):
                    m = self.FORBIDDEN.search(line)
                    if m:
                        bad.append("%s:%d %r" % (p.relative_to(SKILL), no, m.group(0)))
        self.assertEqual(bad, [])

    def test_skill_md_shape(self):
        text = (SKILL / "SKILL.md").read_text(encoding="utf-8")
        self.assertTrue(text.startswith("---\nname: netsuite-team-collab\n"))
        self.assertLess(len(text.splitlines()), 250)
        for ref in re.findall(r"`((?:references|templates|scripts)/[^`\s]+)`", text):
            self.assertTrue((SKILL / ref).exists(), ref)

    def test_no_placeholders_left_unrendered(self):
        known = {"PROJECT_NAME", "DATE", "FOLDER_MAP", "MODE_NOTE", "TOPIC", "STATUS", "TYPE", "TYPE_TITLE", "GATE",
                 "FROM_NAME", "FROM_CODE", "TO", "WORK", "REPLY_TO", "ACK", "NOTE", "AI", "FILE", "AGENT",
                 "SKILL_HOME", "OTHER_AI", "OTHER_FILE", "OTHER_AGENT", "OTHER_SKILL_HOME", "PROJECT_SKILL_HOME"}
        for p in (SKILL / "templates").rglob("*.md"):
            for k in re.findall(r"\{\{(\w+)\}\}", p.read_text(encoding="utf-8")):
                self.assertIn(k, known, "%s uses unknown placeholder %s" % (p.name, k))


if __name__ == "__main__":
    unittest.main()
