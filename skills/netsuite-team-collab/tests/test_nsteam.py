# -*- coding: utf-8 -*-
"""Tests for netsuite-team-collab. Standard library only. Everything runs in temp dirs.

Run:  python3 -m unittest discover -s tests -v      (Windows: python ...)
"""
import base64
import datetime as dt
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
MID, MID2 = "k3m7qa2x", "p5w2n6yd"      # machine ids of the test machines (TestTracker)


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

    def env(self, email=FC, env_extra=None):
        env = {k: v for k, v in os.environ.items()
               if not k.startswith(("NSTEAM_", "CODEX_", "CLAUDE"))}
        env.update({"HOME": str(self.home), "USERPROFILE": str(self.home), "NSTEAM_HOME": str(self.home),
                    "NSTEAM_NOW": self.clock, "NSTEAM_DRAFT_DIR": str(self.drafts),
                    "NSTEAM_LOCK_DIR": str(self.tmp / "locks"), "NSTEAM_FINGERPRINT": "test-hardware",
                    "PYTHONIOENCODING": "utf-8", "PYTHONDONTWRITEBYTECODE": "1"})
        if email:
            env["NSTEAM_EMAIL"] = email
        env.update(env_extra or {})
        return env

    def run_ns(self, *args, email=FC, cwd=None, env_extra=None, ok=None):
        env = self.env(email, env_extra)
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
                snap[p.relative_to(root).as_posix()] = hashlib.md5(p.read_bytes()).hexdigest()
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
        # (0.6.2: the copy of the role history at the end of TEAM.md gains the line of this change)
        def others(t):
            return [l for l in t.splitlines() if not l.startswith(("| fc@", "<!-- nsteam:reg "))]
        self.assertEqual(others(new), others(text))
        self.assertEqual(len([l for l in new.splitlines() if l.startswith("<!-- nsteam:reg ")]),
                         len([l for l in text.splitlines() if l.startswith("<!-- nsteam:reg ")]) + 1)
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

        # --- board (0.6.2: age is whole 24-hour days between the two moments, so "more than 3 days" after a
        # handoff sent on the 4th at 16:00 starts on the 8th at 16:00, not at midnight)
        self.clock = "2026-12-08T17:00"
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
        r = self.run_ns("handoff", "new", "--type", "TC-DEV", "--work", "CR-001", "--topic", "ออกแบบ", email=FC, ok=0)
        self.assertIn("คำเตือน", r.stdout)
        # 0.5.2: the deploy order is the one exception, only a PM writes it
        r = self.run_ns("handoff", "new", "--type", "PM-TC", "--work", "CR-001", "--topic", "deploy", email=FC, ok=1)
        self.assertIn("เฉพาะผู้ที่มีบทบาท PM", r.stderr)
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
        self.run_ns("register", "--name", "Pim", "--code", "PIM", "--roles", "PM", email=PM, ok=0)
        expect = {"FC-TC": 15, "TC-DEV": 17, "DEV-TC": 12, "DEV-FC": 12, "FC-DEV": 10, "FC-PM": 17, "PM-TC": 12, "GENERAL": 0}
        for i, (t, n) in enumerate(expect.items()):
            self.clock = "2026-12-01T09:%02d" % i
            r = self.run_ns("handoff", "new", "--type", t, "--to", "ALL", "--work", "REQ-%d" % i, "--topic", "ทดสอบ " + t,
                            email=PM if t == "PM-TC" else FC, ok=0)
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

    @unittest.skipIf(os.name == "nt", "the path in the block is checked in its POSIX form")
    def test_064_install_gives_codex_users_the_exact_config_block(self):
        cdir, xdir = self.tmp / "c" / "skills", self.tmp / "x" / "skills"
        r = self.run_install("--target", "codex", "--codex-dir", str(xdir), "--no-dependencies")
        self.assertEqual(r.returncode, 0, r.stderr)
        # 0.6.3: nothing said; Codex in its default sandbox then stopped at the first write
        self.assertIn('[sandbox_workspace_write]\nwritable_roots = ["%s"]' % (self.home / ".nsteam"), r.stdout)
        self.assertIn("config.toml", r.stdout)
        self.assertIn("เริ่มเซสชันใหม่", r.stdout)
        self.assertFalse((self.home / ".nsteam").exists(), "the installer only prints: it creates and edits nothing")
        self.assertFalse((self.home / ".codex").exists())
        r = self.run_install("--target", "claude", "--claude-dir", str(cdir), "--no-dependencies")
        self.assertNotIn("sandbox_workspace_write", r.stdout)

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
                   PYTHONDONTWRITEBYTECODE="1", NSTEAM_FINGERPRINT="test-hardware")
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


def mock_env(**values):
    from unittest import mock
    return mock.patch.dict(os.environ, values)


class TestTracker(Base):
    def setUp(self):
        super().setUp()
        self.team3()
        self.run_ns("register", "--name", "Pim", "--code", "PIM", "--roles", "PM", email=PM, ok=0)

    # ---- helpers

    def env(self, email=FC, env_extra=None):
        # one known machine and one known time zone, so file names and the order of events are the same everywhere
        return super().env(email, dict({"NSTEAM_MACHINE_ID": MID, "NSTEAM_TZ": "+07:00"}, **(env_extra or {})))

    def f(self, code, mid=MID):
        """Name of the event file a person writes on a machine."""
        return "%s@%s.jsonl" % (code, mid)

    def tdir(self, proj=None):
        return (proj or self.proj) / "_claude" / "tracker"

    def lines(self, wid, name, proj=None):
        """Events of one file, as written."""
        p = self.tdir(proj) / wid / name
        return [json.loads(x) for x in p.read_text(encoding="utf-8").splitlines() if x.strip()]

    def ev(self, by, kind, at, **payload):
        """One event as a line, for what a second machine or a broken tool would have written."""
        e = {"v": 1, "id": payload.pop("id", None) or "t-%s-%s-%s" % (by, kind, at), "at": "2026-12-01T%s+07:00" % at,
             "by": by, "agent": "claude", "kind": kind}
        e.update(payload)
        return e

    def put(self, wid, name, events, mode="a"):
        d = self.tdir() / wid
        d.mkdir(parents=True, exist_ok=True)
        with open(d / name, mode, encoding="utf-8") as f:
            for e in events:
                f.write(json.dumps(e, ensure_ascii=False) + "\n")

    def add_issue(self, by, at, n, title, **more):
        d = {"type": "task", "title": title, "detail": "", "assignee": "", "due": "", "severity": "medium", "source": ""}
        d.update(more)
        d.setdefault("id", "add-%s-%s-%s" % (by, n, at))
        return self.ev(by, "issue.add", at, issue="REQ-012-%s-%02d" % (by, n), **d)

    def dash(self, proj=None):
        return ((proj or self.proj) / "_claude" / "DASHBOARD.html").read_text(encoding="utf-8")

    def dash_data(self, proj=None):
        m = re.search(r'<script type="application/json" id="nsteam-data">(.*?)</script>', self.dash(proj), re.S)
        return json.loads(m.group(1))

    def work(self, wid="REQ-012", proj=None):
        """The work item as the page shows it (folded from every file)."""
        self.run_ns("dashboard", cwd=proj, ok=0)
        return next(w for w in self.dash_data(proj)["works"] if w["id"] == wid)

    def issues(self, wid="REQ-012", proj=None):
        return {i["id"]: i for i in self.work(wid, proj)["issues"]}

    def new_work(self, wid="REQ-012", email=FC):
        return self.run_ns("track", "new", wid, "--title", "อนุมัติใบสั่งขาย 2 ชั้น", "--module", "AR",
                           "--type", "Customize", "--priority", "High", "--owner", "ฝน", email=email, ok=0)

    def ns(self):
        """The script as a module, to make one step of it fail."""
        import importlib.util
        spec = importlib.util.spec_from_file_location("nsteam_under_test", NSTEAM)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod

    def inproc(self, email=FC, **extra):
        from unittest import mock
        env = {"NSTEAM_NOW": self.clock, "NSTEAM_EMAIL": email, "NSTEAM_HOME": str(self.home),
               "NSTEAM_DRAFT_DIR": str(self.drafts), "NSTEAM_LOCK_DIR": str(self.tmp / "locks"),
               "NSTEAM_MACHINE_ID": MID, "NSTEAM_TZ": "+07:00"}
        env.update(extra)
        return mock.patch.dict(os.environ, env)

    def call(self, ns, *args):
        """Run one command of the module ns. Returns (exit code, stdout, stderr)."""
        import contextlib
        import io
        o, e = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(o), contextlib.redirect_stderr(e):
            rc = ns.main(["--project", str(self.proj)] + list(args))
        return rc, o.getvalue(), e.getvalue()

    def fold(self):
        with self.inproc():
            return self.ns().load_tracker(self.proj)

    def draft(self, email, *args):
        r = self.run_ns("handoff", "new", *args, email=email, ok=0)
        return Path(re.search(r"^DRAFT: (.+)$", r.stdout, re.M).group(1)).name

    # ---- commands

    def test_create_update_and_issue_ids_per_person(self):
        r = self.new_work()
        self.assertIn("TRACK: สร้าง REQ-012", r.stdout)
        self.assertEqual([p.name for p in (self.tdir() / "REQ-012").iterdir()], ["FON@%s.jsonl" % MID], "one file per person and machine")
        e = self.lines("REQ-012", self.f("FON"))[0]
        self.assertEqual((e["v"], e["by"], e["kind"], e["work"], e["module"], e["machine"]), (1, "FON", "work.create", "REQ-012", "AR", MID))
        self.assertNotIn("seq", e, "the order is the time itself unless it had to be moved")
        self.assertRegex(e["id"], r"^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$")
        self.assertRegex(e["at"], r"^2026-12-01T09:00:00[+-]\d{2}:\d{2}$")
        self.assertIn("อนุมัติใบสั่งขาย", (self.tdir() / "REQ-012" / self.f("FON")).read_text(encoding="utf-8"), "Thai stays readable")
        self.assertEqual(self.run_ns("track", "new", "REQ-012", "--title", "ซ้ำ", ok=1).stderr.count("อยู่แล้ว"), 1)
        # issue IDs run per person within a work ID
        for n, typ in enumerate(("bug", "question", "task", "risk"), 1):
            r = self.run_ns("track", "issue", "add", "REQ-012", "--type", typ, "--title", "เรื่องที่ %d" % n,
                            "--assignee", "dan", "--due", "2026-12-10", "--detail", "รายละเอียด %d" % n, email=TC, ok=0)
            self.assertIn("REQ-012-TEE-%02d" % n, r.stdout)
        self.assertIn("REQ-012-FON-01", self.run_ns("track", "issue", "add", "REQ-012", "--type", "task", "--title", "ของ FON", ok=0).stdout)
        self.new_work("CR-003")
        self.assertIn("CR-003-FON-01", self.run_ns("track", "issue", "add", "CR-003", "--type", "task", "--title", "งานแรกของ CR", ok=0).stdout)
        self.run_ns("track", "issue", "update", "REQ-012-TEE-02", "--status", "doing", "--note", "รอคำตอบจากลูกค้า", email=DEV, ok=0)
        self.assertEqual(sorted(p.name for p in (self.tdir() / "REQ-012").iterdir()), [self.f("DAN"), self.f("FON"), self.f("TEE")])
        self.assertEqual([x["kind"] for x in self.lines("REQ-012", self.f("DAN"))], ["issue.update", "issue.note"])
        w = self.work()
        self.assertEqual([i["id"] for i in w["issues"]], ["REQ-012-FON-01"] + ["REQ-012-TEE-%02d" % n for n in range(1, 5)])
        i = w["issues"][2]
        self.assertEqual((i["status"], i["notes"][0]["by"], i["assignee"], i["detail"], i["raised_by"]),
                         ("doing", "DAN", "DAN", "รายละเอียด 2", "TEE"))
        self.assertNotIn("key", i)
        self.assertEqual(w["history"][-1]["action"], "issue-note")
        self.assertTrue(all(set(h) == {"at", "by", "action", "detail"} for h in w["history"]))
        self.assertEqual((w["stage"], w["holder"], w["stage_since"], w["updated"]["by"]), ("FC_SPEC", "FC", "2026-12-01", "DAN"))
        # every event of one work ID sorts after the ones its writer had seen, also inside one second of the clock
        evs = [x for c in ("FON", "TEE", "DAN") for x in self.lines("REQ-012", self.f(c))]
        order = [x.get("seq", x["at"]) for x in evs]
        self.assertEqual(len(set(order)), len(order))
        # ... while the time kept for people to read is the real clock of the writer (here it stands still)
        self.assertEqual({x["at"][:19] for x in evs}, {"2026-12-01T09:00:00"})
        self.assertEqual(self.work()["issues"][2]["notes"][0]["at"], "2026-12-01 09:00")
        # objects, documents, progress note
        doc = "40-Build/Tech Design/REQ-012_อนุมัติ 2 ชั้น_Technical Design_V00R01_20261201.docx"
        (self.proj / doc).write_bytes(b"x")
        self.run_ns("track", "object", "add", "REQ-012", "--id", "customscript_ice_ue_so_appr", email=DEV, ok=0)
        self.assertIn("TD", self.run_ns("track", "doc", "add", "REQ-012", "--path", doc, email=TC, ok=0).stdout)
        self.assertIn("ไม่พบไฟล์", self.run_ns("track", "doc", "add", "REQ-012", "--path", "50-Test/none.xlsx", ok=0).stdout)
        self.run_ns("track", "doc", "add", "REQ-012", "--path", "../outside.docx", ok=1)
        self.run_ns("track", "note", "REQ-012", "ออกแบบเสร็จ รอ Review", email=TC, ok=0)
        w = self.work()
        self.assertEqual(w["objects"][0]["id"], "customscript_ice_ue_so_appr")
        self.assertEqual([d["kind"] for d in w["docs"]], ["TD", "TEST"])
        self.assertEqual(w["note"], "ออกแบบเสร็จ รอ Review")
        self.run_ns("track", "doc", "rm", "REQ-012", "--path", "50-Test/none.xlsx", email=DEV, ok=0)
        self.run_ns("track", "object", "rm", "REQ-012", "--id", "customscript_ice_ue_so_appr", email=FC, ok=0)
        w = self.work()
        self.assertEqual(([d["kind"] for d in w["docs"]], w["objects"]), (["TD"], []))
        out = self.run_ns("track", "show", "REQ-012", ok=0).stdout
        self.assertIn("REQ-012-TEE-03", out)
        self.assertIn("ไฟล์ข้อมูล (3): %s, %s, %s" % (self.f("DAN"), self.f("FON"), self.f("TEE")), out)
        self.assertIn("REQ-012", self.run_ns("track", "list", "--open", ok=0).stdout)
        mine = self.run_ns("track", "issue", "list", "--mine", email=DEV, ok=0).stdout
        self.assertEqual(mine.count("REQ-012-TEE-"), 4)
        self.assertNotIn("CR-003-FON-01", mine)
        self.clock = "2026-12-15T09:00"
        self.assertIn("งานติดตาม: Issue เปิดของคุณ 4 (เกินกำหนด 4)", self.run_ns("start", email=DEV, ok=0).stdout)
        self.assertFalse((self.tdir() / "REQ-012.json").exists())
        self.assertFalse([p for p in self.tdir().rglob("*") if "nsteam-tmp" in p.name or p.suffix == ".lock"])

    def test_permissions_for_close_reopen_stage_and_fields(self):
        self.new_work()
        self.run_ns("track", "issue", "add", "REQ-012", "--type", "bug", "--title", "ยอดภาษีไม่ตรง", "--assignee", "DEV", email=FC, ok=0)
        # TC is neither assignee, raiser nor PM
        r = self.run_ns("track", "issue", "close", "REQ-012-FON-01", "--resolution", "แก้แล้ว", email=TC, ok=1)
        self.assertIn("ผู้รับผิดชอบ", r.stderr)
        self.assertEqual([p.name for p in (self.tdir() / "REQ-012").iterdir()], [self.f("FON")], "a refused command writes nothing")
        # assignee by role may close
        self.run_ns("track", "issue", "close", "REQ-012-FON-01", "--resolution", "แก้ใน Commit ล่าสุด", email=DEV, ok=0)
        i = self.issues()["REQ-012-FON-01"]
        self.assertEqual((i["status"], i["closed_by"], i["resolution"], i["closed_at"]), ("closed", "DAN", "แก้ใน Commit ล่าสุด", "2026-12-01 09:00"))
        self.assertIn("reopen", self.run_ns("track", "issue", "update", "REQ-012-FON-01", "--status", "open", email=FC, ok=1).stderr)
        self.run_ns("track", "issue", "reopen", "REQ-012-FON-01", email=TC, ok=1)       # reopen needs the same right
        self.run_ns("track", "issue", "reopen", "REQ-012-FON-01", "--note", "ยังพบอยู่", email=FC, ok=0)
        i = self.issues()["REQ-012-FON-01"]
        self.assertEqual((i["status"], i["closed_by"], i["notes"][-1]["text"]), ("open", "", "เปิดใหม่: ยังพบอยู่"))
        self.run_ns("track", "issue", "add", "REQ-012", "--type", "question", "--title", "ใช้ Role ใด", "--assignee", "TEE", email=FC, ok=0)
        self.run_ns("track", "issue", "close", "REQ-012-FON-02", "--resolution", "ตอบแล้ว", email=FC, ok=0)     # raiser
        self.run_ns("track", "issue", "add", "REQ-012", "--type", "risk", "--title", "ปริมาณข้อมูลสูง", "--assignee", "TEE", email=DEV, ok=0)
        self.run_ns("track", "issue", "close", "REQ-012-DAN-01", "--resolution", "ยอมรับ", email=PM, ok=0)      # PM
        # work fields after creation, HOLD, CANCELLED and resume: PM only. There is no manual DONE at all.
        self.assertIn("เฉพาะ PM", self.run_ns("track", "stage", "REQ-012", "--set", "HOLD", email=FC, ok=1).stderr)
        self.assertIn("เฉพาะ PM", self.run_ns("track", "set", "REQ-012", "--priority", "Low", email=FC, ok=1).stderr)
        self.run_ns("track", "set", "REQ-012", "--due", "2026-12-20", email=DEV, ok=1)
        self.run_ns("track", "set", "REQ-012", "--due", "25/12/2026", email=PM, ok=1)
        self.run_ns("track", "set", "REQ-012", "--stage", "DONE", email=PM, ok=2)           # the option is gone
        self.assertIn("ด้วยมือไม่ได้", self.run_ns("track", "stage", "REQ-012", "--set", "DONE", email=PM, ok=1).stderr)
        self.run_ns("track", "set", "REQ-012", "--priority", "Low", "--due", "2026-12-25", email=PM, ok=0)
        self.run_ns("track", "stage", "REQ-012", "--set", "hold", email=PM, ok=0)
        self.run_ns("track", "stage", "REQ-012", "--set", "HOLD", email=PM, ok=1)           # already
        w = self.work()
        self.assertEqual((w["stage"], w["stage_source"], w["priority"], w["due"], w["holder"]), ("HOLD", "manual", "Low", "2026-12-25", "FC"))
        self.assertEqual(w["history"][-1]["by"], "PIM")
        self.run_ns("track", "stage", "REQ-012", "--set", "CANCELLED", email=PM, ok=0)
        self.assertEqual(self.work()["stage"], "CANCELLED")
        self.assertIn("ขั้น Functional Spec", self.run_ns("track", "stage", "REQ-012", "--set", "resume", email=PM, ok=0).stdout)
        self.assertEqual((self.work()["stage"], self.work()["stage_source"]), ("FC_SPEC", "auto"))
        # unregistered person cannot write; merge is gone
        self.run_ns("track", "note", "REQ-012", "x", email="nobody@example.com", ok=1)
        self.run_ns("track", "merge", "REQ-012", ok=2)

    def test_stage_is_derived_from_handoffs_and_never_stored(self):
        self.new_work()
        stored = self.snapshot(self.tdir())
        name1, s = self.new_handoff(FC, "--type", "FC-TC", "--work", "REQ-012", "--topic", "Spec พร้อม")
        self.assertIn("TRACKER: REQ-012 | ขั้น Technical Design | ผู้ถือ TC", s.stdout)
        w = self.work()
        self.assertEqual((w["stage"], w["holder"], w["stage_since"]), ("TC_DESIGN", "TC", "2026-12-01"))
        self.clock = "2026-12-02T10:00"
        self.run_ns("handoff", "reply", "--to-file", name1, "--status", "รับแล้ว", "--note", "รับ", "--send", email=TC, ok=0)
        self.assertEqual(self.work()["holder"], "TEE", "the person who accepted holds the work")
        self.clock = "2026-12-03T10:00"
        self.new_handoff(TC, "--type", "TC-DEV", "--to", "DAN", "--work", "REQ-012", "--topic", "TD พร้อม")
        self.assertEqual((self.work()["stage"], self.work()["holder"]), ("DEV_BUILD", "DAN"))
        self.assertEqual(stored, self.snapshot(self.tdir()), "a handoff writes nothing into the tracker folder")
        # PM puts the work on hold: later handoffs do not show until the PM lifts the hold
        self.run_ns("track", "stage", "REQ-012", "--set", "HOLD", email=PM, ok=0)
        self.clock = "2026-12-04T10:00"
        self.new_handoff(DEV, "--type", "DEV-FC", "--work", "REQ-012", "--topic", "พร้อมทดสอบ")
        self.assertEqual((self.work()["stage"], self.work()["stage_since"]), ("HOLD", "2026-12-03"))
        self.run_ns("track", "stage", "REQ-012", "--set", "resume", email=PM, ok=0)
        self.assertEqual((self.work()["stage"], self.work()["holder"]), ("FC_TEST", "FC"))
        self.clock = "2026-12-05T10:00"
        self.new_handoff(FC, "--type", "FC-DEV", "--work", "REQ-012", "--topic", "ยอดไม่ตรง")
        self.assertEqual((self.work()["stage"], self.work()["stage_source"]), ("DEV_FIX", "auto"))
        self.clock = "2026-12-06T10:00"
        self.new_handoff(FC, "--type", "FC-PM", "--work", "REQ-012", "--topic", "ขอ Release")
        self.assertEqual(self.work()["stage"], "RELEASE")
        self.clock = "2026-12-07T10:00"
        name5, _ = self.new_handoff(PM, "--type", "PM-TC", "--work", "REQ-012", "--topic", "สั่ง Deploy")
        self.assertEqual(self.work()["stage"], "DEPLOY")
        self.clock = "2026-12-08T10:00"
        r = self.run_ns("handoff", "close", name5, email=PM, ok=0)
        self.assertIn("TRACKER: REQ-012 | ขั้น เสร็จ | ผู้ถือ -", r.stdout)
        w = self.work()
        self.assertEqual((w["stage"], w["holder"], w["stage_since"], w["evidence"]), ("DONE", "", "2026-12-08", [1, 2, 3, 5, 6, 7, 8]))
        # GENERAL does not move the stage
        self.new_handoff(FC, "--type", "GENERAL", "--to", "ALL", "--work", "REQ-012", "--topic", "แจ้งข้อมูล")
        self.assertEqual(self.work()["stage"], "DONE")
        stage_events = [x for x in self.lines("REQ-012", self.f("PIM")) if x["kind"] == "stage.set"]
        self.assertEqual([x["value"] for x in stage_events], ["HOLD", "RESUME"])
        raw = "".join(p.read_text(encoding="utf-8") for p in self.tdir().rglob("*.jsonl"))
        self.assertNotRegex(raw, r"DONE|DEPLOY|TC_DESIGN|\"stage\"|\"holder\"")

    def test_secret_is_refused_and_money_warns(self):
        self.new_work()
        before = self.snapshot(self.proj / "_claude")
        key = "pass" + "word"
        for args in (("track", "new", "REQ-099", "--title", "ทดสอบ %s: Abc12345" % key),
                     ("track", "note", "REQ-012", "ใช้ %s=Abc12345 เข้า SB1" % key),
                     ("track", "issue", "add", "REQ-012", "--type", "task", "--title", "x", "--source", "api_key=ABCDEF123456"),
                     ("track", "issue", "add", "REQ-012", "--type", "task", "--title", "x", "--detail", "%s=Abc12345" % key),
                     ("track", "object", "add", "REQ-012", "--id", "x", "--note", "Bearer abcdefghijklmnop123456")):
            r = self.run_ns(*args, ok=2)
            self.assertIn("คล้ายความลับ", r.stdout)
            self.assertNotIn("Abc12345", r.stdout)
        self.assertEqual(before, self.snapshot(self.proj / "_claude"), "nothing written when refused")
        r = self.run_ns("track", "issue", "add", "REQ-012", "--type", "bug", "--title", "ยอดที่คาดหวัง 1,500 บาท ไม่ตรง", ok=0)
        self.assertIn("คำเตือน", r.stdout)
        self.assertIn("REQ-012-FON-01", r.stdout)

    def test_untracked_work_ids_are_shown_and_sync_writes_no_tracker_data(self):
        name1, s = self.new_handoff(FC, "--type", "FC-TC", "--work", "REQ-012", "--topic", "Spec พร้อม")
        self.assertIn("ยังไม่มีข้อมูลติดตามของ REQ-012", s.stdout)
        self.assertFalse(self.tdir().exists(), "a handoff never creates tracker files")
        d = self.dash_data()
        self.assertEqual((d["works"], [u["id"] for u in d["untracked"]]), ([], ["REQ-012"]))
        self.assertEqual(d["untracked"][0]["list"][0]["status"], "รอรับ")
        self.new_handoff(TC, "--type", "TC-DEV", "--work", "GAP-002", "--topic", "ออกแบบ Gap")
        self.new_handoff(FC, "--type", "GENERAL", "--to", "ALL", "--topic", "ไม่มีรหัสงาน")
        self.assertIn("ยังไม่ถูกติดตาม: GAP-002, REQ-012", self.run_ns("start", email=TC, ok=0).stdout)
        r = self.run_ns("track", "sync", email=TC, ok=0)
        self.assertIn("ยังไม่ถูกติดตาม 2 รหัส (GAP-002, REQ-012)", r.stdout)
        self.assertIn("track new", r.stdout)
        self.assertFalse(self.tdir().exists(), "track sync reports, it does not create anything")
        # anybody starts tracking; the stage is there at once, from the handoff that already exists
        self.new_work("REQ-012", email=DEV)
        self.assertEqual((self.work()["stage"], self.work()["holder"]), ("TC_DESIGN", "TC"))
        before = self.snapshot(self.proj / "_claude")
        r = self.run_ns("track", "sync", email=FC, ok=0)
        self.assertIn("ยังไม่ถูกติดตาม 1 รหัส (GAP-002)", r.stdout)
        self.assertIn("ไม่เปลี่ยน", r.stdout)
        self.assertEqual(before, self.snapshot(self.proj / "_claude"), "no rewrite when nothing changed")

    def test_dashboard_is_self_contained_and_links_resolve(self):
        self.new_work()
        doc = "40-Build/Tech Design/REQ-012_อนุมัติ 2 ชั้น_Technical Design_V00R01_20261201.docx"
        (self.proj / doc).write_bytes(b"x")
        (self.proj / doc.replace("V00R01", "V00R02")).write_bytes(b"x")
        self.run_ns("track", "doc", "add", "REQ-012", "--path", doc, ok=0)
        self.run_ns("track", "issue", "add", "REQ-012", "--type", "bug", "--title", "ปิดแท็ก </script><b>x", "--assignee", "DEV", ok=0)
        name1, _ = self.new_handoff(FC, "--type", "FC-TC", "--work", "REQ-012", "--topic", "Spec พร้อม")
        self.new_handoff(FC, "--type", "FC-TC", "--work", "REQ-050", "--topic", "ยังไม่ติดตาม")
        text = self.dash()
        self.assertTrue(text.lower().startswith("<!doctype html>"))
        # no network at all: no URL, no external resource, nothing left unrendered
        self.assertIsNone(re.search(r"https?:|//[a-z]|@import|<link\b|\bsrc\s*=|url\(", text, re.I))
        self.assertNotIn("{{", text.split('id="nsteam-data"')[0])
        self.assertEqual(text.count("</script>"), 2, "data cannot close the script element")
        self.assertIsNone(TestHouseRules.FORBIDDEN.search(text))
        d = self.dash_data()
        self.assertEqual((d["schema"], d["project"]["name"]), (3, "ACME"))
        self.assertEqual([m["code"] for m in d["team"]], ["FON", "TEE", "DAN", "PIM"])
        self.assertNotIn("example.com", text, "no email addresses in the page")
        w = d["works"][0]
        self.assertEqual((w["id"], w["stage"], w["holder"]), ("REQ-012", "TC_DESIGN", "TC"))
        self.assertEqual(w["issues"][0]["title"], "ปิดแท็ก </script><b>x")
        self.assertEqual([u["id"] for u in d["untracked"]], ["REQ-050"])
        # relative links: percent-encoded, forward slashes, and they point at the real files
        from urllib.parse import unquote
        href = w["docs"][0]["href"]
        self.assertTrue(href.startswith("../40-Build/Tech%20Design/REQ-012_%E0%B8"), href)
        self.assertNotRegex(href, r"[ \\]|[^\x00-\x7f]")
        base = self.proj / "_claude"
        self.assertTrue((base / unquote(href)).is_file())
        self.assertTrue(w["docs"][0]["exists"])
        self.assertIn("V00R02", w["docs"][0]["newer"])
        hh = w["handoffs"][0]["href"]
        self.assertTrue(hh.startswith("handoff/20261201-0900_FON%E0%B8%96%E0%B8%B6%E0%B8%87TC_REQ-012_"), hh)
        self.assertTrue((base / unquote(hh)).is_file())
        # rebuilt only when the content changes; the time stamp alone does not count
        self.clock = "2026-12-01T15:00"
        before = self.snapshot(self.proj / "_claude")
        self.assertIn("ไม่เปลี่ยน", self.run_ns("dashboard", ok=0).stdout)
        self.assertEqual(before, self.snapshot(self.proj / "_claude"))
        # 0.7.0: the weekly figures end on the day the page is built, so a new day is new content
        self.clock = "2026-12-09T15:00"
        self.assertIn("เขียนใหม่", self.run_ns("dashboard", ok=0).stdout)
        self.assertEqual(self.dash_data()["trend"]["asof"], "2026-12-09")
        self.run_ns("track", "note", "REQ-012", "คืบหน้า", ok=0)
        self.assertIn('content="2026-12-09 15:00"', self.dash())
        # the tracker folder is gone (not synced yet, moved): the page that shows work is not replaced by an empty one
        shutil.rmtree(self.tdir())
        before = self.dash()
        r = self.run_ns("dashboard", email="nobody@example.com", ok=1)
        self.assertIn("ยังไม่ได้เขียนหน้าใหม่ หน้าเดิมยังอยู่ครบ", r.stdout)
        self.assertIn("หน้าเดิมแสดง 1 รหัสงาน", r.stdout)
        self.assertEqual(self.dash(), before)
        self.assertIn("หน้าเดิมถูกเก็บไว้", self.run_ns("start", ok=0).stdout)
        self.assertEqual(self.dash(), before)
        # ... unless the user says the work really is gone. Works without a registered user.
        self.assertIn("เขียนใหม่", self.run_ns("dashboard", "--accept-empty", email="nobody@example.com", ok=0).stdout)
        self.assertEqual(self.dash_data()["works"], [])

    def test_old_format_file_is_reported_and_ignored(self):
        self.tdir().mkdir(parents=True)
        old = self.tdir() / "REQ-001.json"
        old.write_text('{"schema": 1, "kind": "nsteam-work-item", "id": "REQ-001", "issues": []}', encoding="utf-8")
        r = self.run_ns("dashboard", ok=0)
        self.assertIn("รูปแบบเก่าของรุ่น 0.5.x", r.stdout)
        self.assertIn("REQ-001.json", r.stdout)
        d = self.dash_data()
        self.assertEqual(d["works"], [])
        self.assertTrue(any("REQ-001.json" in x for x in d["warnings"]))
        self.assertIn("REQ-001.json", self.run_ns("start", ok=0).stdout)
        self.run_ns("track", "note", "REQ-001", "x", ok=1)
        self.run_ns("track", "new", "REQ-001", "--title", "บันทึกใหม่", ok=0)
        self.assertEqual(old.read_text(encoding="utf-8")[:12], '{"schema": 1', "never rewritten, never deleted")
        self.assertEqual([w["id"] for w in self.dash_data()["works"]], ["REQ-001"])

    def test_handoff_success_and_dashboard_failure_are_reported_apart(self):
        self.new_work()
        (self.proj / "_claude" / "DASHBOARD.html").unlink()
        (self.proj / "_claude" / "DASHBOARD.html").mkdir()     # the page cannot be written
        name, s = self.new_handoff(FC, "--type", "FC-TC", "--work", "REQ-012", "--topic", "Spec พร้อม")
        self.assertTrue((self.hdir() / name).is_file())
        self.assertIn("SENT:", s.stdout)
        self.assertIn("TRACKER: REQ-012 | ขั้น Technical Design | ผู้ถือ TC", s.stdout)
        self.assertIn("HANDOFF: บันทึกสำเร็จแล้ว ไม่ต้องส่งซ้ำ", s.stdout)
        self.assertIn("DASHBOARD: สร้างหน้าไม่สำเร็จ", s.stdout)
        # a handoff whose name cannot be parsed is named on the page
        (self.proj / "_claude" / "DASHBOARD.html").rmdir()
        (self.hdir() / "บันทึกวางเอง.md").write_text("x", encoding="utf-8")
        self.run_ns("dashboard", ok=0)
        self.assertTrue(any("_claude/handoff/บันทึกวางเอง.md" in w for w in self.dash_data()["warnings"]))
        self.assertEqual(self.dash_data()["problems"]["handoffs"], ["บันทึกวางเอง.md"])

    def test_order_within_one_minute(self):
        self.new_work()
        # two gate handoffs in one minute, whose file names sort the wrong way round (FON after DAN)
        self.clock = "2026-12-05T10:00:05"
        self.new_handoff(FC, "--type", "FC-DEV", "--work", "REQ-012", "--topic", "ยอดไม่ตรง")
        self.clock = "2026-12-05T10:00:40"
        n2, _ = self.new_handoff(DEV, "--type", "DEV-TC", "--work", "REQ-012", "--topic", "แก้แล้ว")
        self.assertLess(n2, sorted(p.name for p in self.hdir().iterdir())[-1], "name order alone would pick the older file")
        self.assertIn("- **วันที่:** 2026-12-05 10:00:40 +07:00\n", (self.hdir() / n2).read_text(encoding="utf-8"))
        self.assertEqual(self.work()["stage"], "TC_REVIEW")
        self.assertEqual([h["type"] for h in self.dash_data()["works"][0]["handoffs"]], ["FC-DEV", "DEV-TC"])
        # a draft written first and sent last is the latest handoff
        self.clock = "2026-12-06T08:00"
        r = self.run_ns("handoff", "new", "--type", "DEV-FC", "--work", "REQ-012", "--topic", "ร่างค้างไว้", email=DEV, ok=0)
        old_draft = Path(re.search(r"^DRAFT: (.+)$", r.stdout, re.M).group(1)).name
        self.clock = "2026-12-06T09:00"
        self.new_handoff(FC, "--type", "FC-PM", "--work", "REQ-012", "--topic", "ขอ Release")
        self.assertEqual(self.work()["stage"], "RELEASE")
        self.clock = "2026-12-06T11:00"
        self.run_ns("handoff", "send", old_draft, email=DEV, ok=0)
        self.assertEqual((self.work()["stage"], self.work()["stage_since"]), ("FC_TEST", "2026-12-06"))

    def test_done_date_is_the_close_event_and_accept_time_is_separate(self):
        n1, _ = self.new_handoff(FC, "--type", "FC-TC", "--work", "REQ-012", "--topic", "Spec พร้อม")
        self.clock = "2026-12-02T14:30"
        self.run_ns("handoff", "reply", "--to-file", n1, "--status", "รับแล้ว", "--note", "รับ", "--send", email=TC, ok=0)
        self.clock = "2026-12-04T10:00"
        self.new_work(email=TC)
        d = self.work()
        self.assertEqual((d["stage"], d["holder"], d["stage_since"], d["holder_since"], d["evidence"]),
                         ("TC_DESIGN", "TEE", "2026-12-01", "2026-12-02 14:30", [1, 2]))
        self.assertEqual((d["handoffs"][0]["accepted_by"], d["handoffs"][0]["accepted_at"]), ("TEE", "2026-12-02 14:30"))
        self.assertIn("รับเมื่อ 2026-12-02 14:30", self.run_ns("track", "show", "REQ-012", ok=0).stdout)
        self.clock = "2026-12-07T10:00"
        n5, _ = self.new_handoff(PM, "--type", "PM-TC", "--work", "REQ-012", "--topic", "สั่ง Deploy")
        self.assertEqual((self.work()["stage"], self.work()["holder_since"]), ("DEPLOY", ""))
        self.run_ns("handoff", "close", n5, email=TC, ok=1)      # only the author closes, as before
        # the tracker folder is lost and made again days after the close: the date is still the day of the close
        shutil.rmtree(self.tdir())
        self.clock = "2026-12-08T16:45"
        self.run_ns("handoff", "close", n5, email=PM, ok=0)
        self.assertIn("- **ปิดเมื่อ:** 2026-12-08 16:45:00 +07:00 โดย PIM", (self.hdir() / n5).read_text(encoding="utf-8"))
        self.clock = "2026-12-20T09:00"
        self.new_work(email=PM)
        d = self.work()
        self.assertEqual((d["stage"], d["holder"], d["stage_since"]), ("DONE", "", "2026-12-08"))
        self.assertEqual((d["handoffs"][-1]["closed_at"], d["evidence"]), ("2026-12-08 16:45", [1, 2, 7, 8]))

    def test_render_replaces_placeholders_in_one_pass(self):
        name = "{{DATA}} & {{GENERATED}} <b>{{TITLE}}</b>"
        cfg = self.proj / "_claude" / "nsteam.json"
        c = json.loads(cfg.read_text(encoding="utf-8"))
        c["name"] = name
        cfg.write_text(json.dumps(c, ensure_ascii=False), encoding="utf-8")
        self.new_work()
        text = self.dash()
        self.assertIn("<title>สถานะงาน {{DATA}} &amp; {{GENERATED}} &lt;b&gt;{{TITLE}}&lt;/b&gt; |", text)
        self.assertEqual(text.count('id="nsteam-data"'), 1)
        self.assertEqual(text.count("</script>"), 2)
        self.assertEqual(self.dash_data()["project"]["name"], name, "the name reaches the page as the text it is")

    # ---- the storage model

    def test_concurrent_appends_of_one_person_all_survive(self):
        self.new_work()
        # Claude and Codex of the same person, and several commands at once: eight real processes, one own file
        procs = [subprocess.Popen([sys.executable, str(NSTEAM), "track", "issue", "add", "REQ-012", "--type", "task",
                                   "--title", "งานพร้อมกัน %d" % k], cwd=str(self.proj),
                                  env=self.env(FC, {"NSTEAM_AGENT": ("claude", "codex")[k % 2]}),
                                  stdout=subprocess.PIPE, stderr=subprocess.PIPE) for k in range(8)]
        outs = [p.communicate(timeout=120) for p in procs]
        self.assertEqual([p.returncode for p in procs], [0] * 8, [o[1].decode("utf-8", "replace") for o in outs])
        ev = self.lines("REQ-012", self.f("FON"))
        self.assertEqual(len(ev), 9, "the create event and all eight adds are in the file")
        self.assertEqual(len({e["id"] for e in ev}), 9)
        self.assertEqual({e["agent"] for e in ev[1:]}, {"claude", "codex"})
        self.assertEqual(sorted(e["issue"] for e in ev[1:]), ["REQ-012-FON-%02d" % n for n in range(1, 9)])
        order = [e.get("seq", e["at"]) for e in ev]
        self.assertEqual((order, len(set(order))), (sorted(order), 9), "appended in order, no two at the same place")
        i = self.issues()
        self.assertEqual(sorted(i), ["REQ-012-FON-%02d" % n for n in range(1, 9)])
        self.assertEqual(sorted(x["title"] for x in i.values()), ["งานพร้อมกัน %d" % k for k in range(8)])
        self.assertEqual(self.dash_data()["warnings"], [])
        self.assertEqual([p.name for p in (self.tdir() / "REQ-012").iterdir()], [self.f("FON")], "no temp file, no lock in the synced folder")
        self.assertFalse([p for p in self.proj.rglob("*") if p.suffix == ".lock"])
        locks = list((self.tmp / "locks").iterdir())
        self.assertTrue(locks and all(p.suffix == ".lock" and p.stat().st_size == 0 for p in locks), "lock files are empty and stay")
        # every lock was given back: the next command gets it at once
        self.run_ns("track", "note", "REQ-012", "หลังจบทุกคำสั่ง", env_extra={"NSTEAM_LOCK_WAIT": "0"}, ok=0)

    def test_several_people_add_to_the_same_work_at_once(self):
        self.new_work()
        people = [FC, TC, DEV, PM]
        procs = [subprocess.Popen([sys.executable, str(NSTEAM), "track", "issue", "add", "REQ-012", "--type", "bug",
                                   "--title", "ของคนที่ %d รอบ %d" % (k % 4, k // 4)], cwd=str(self.proj), env=self.env(people[k % 4]),
                                  stdout=subprocess.PIPE, stderr=subprocess.PIPE) for k in range(8)]
        outs = [p.communicate(timeout=120) for p in procs]
        self.assertEqual([p.returncode for p in procs], [0] * 8, [o[1].decode("utf-8", "replace") for o in outs])
        self.assertEqual(sorted(p.name for p in (self.tdir() / "REQ-012").iterdir()), [self.f(c) for c in ("DAN", "FON", "PIM", "TEE")])
        for code in ("DAN", "TEE", "PIM"):
            self.assertEqual({e["by"] for e in self.lines("REQ-012", self.f(code))}, {code}, "nobody writes another person's file")
        self.assertEqual(sorted(self.issues()), sorted("REQ-012-%s-%02d" % (c, n) for c in ("FON", "TEE", "DAN", "PIM") for n in (1, 2)))
        self.assertEqual(len(self.dash_data()["works"][0]["issues"]), 8, "the page written last has all of them")

    def test_conflict_copy_is_folded_in_without_duplicates_and_never_deleted(self):
        self.new_work()
        self.run_ns("track", "issue", "add", "REQ-012", "--type", "task", "--title", "มีทั้งสองเครื่อง", ok=0)
        d = self.tdir() / "REQ-012"
        base = (d / self.f("FON")).read_bytes()
        self.run_ns("track", "issue", "add", "REQ-012", "--type", "task", "--title", "เพิ่มที่เครื่องนี้", ok=0)
        # a copy the sync client made of this machine's file: the two old events and two that are only in the copy
        other = [self.add_issue("FON", "09:01:00", 3, "เพิ่มที่อีกเครื่อง", id="other-1"),
                 self.ev("FON", "work.note", "09:02:00", id="other-2", text="บันทึกจากอีกเครื่อง")]
        (d / ("FON@%s (1).jsonl" % MID)).write_bytes(base + "".join(json.dumps(e, ensure_ascii=False) + "\n" for e in other).encode("utf-8"))
        # some sync clients duplicate the folder instead of the file (here with a file as 0.6.0 named it)
        (self.tdir() / "REQ-012 (1)").mkdir()
        (self.tdir() / "REQ-012 (1)" / "TEE.jsonl").write_text(json.dumps(self.add_issue("TEE", "09:03:00", 1, "จากโฟลเดอร์ซ้ำ")) + "\n", encoding="utf-8")
        before = self.snapshot(self.tdir())
        r = self.run_ns("dashboard", ok=0)
        self.assertIn("สำเนาที่ซิงก์ชนกันของไฟล์ติดตาม 2 รายการถูกนับรวมแล้ว", r.stdout)
        w = self.dash_data()["works"][0]
        self.assertEqual({i["id"]: i["title"] for i in w["issues"]},
                         {"REQ-012-FON-01": "มีทั้งสองเครื่อง", "REQ-012-FON-02": "เพิ่มที่เครื่องนี้", "REQ-012-FON-03": "เพิ่มที่อีกเครื่อง",
                          "REQ-012-TEE-01": "จากโฟลเดอร์ซ้ำ"})
        self.assertEqual((w["note"], len(w["conflicts"])), ("บันทึกจากอีกเครื่อง", 2))
        self.assertEqual([h["action"] for h in w["history"]].count("create"), 1, "an event that is in two files counts once")
        self.assertEqual(self.dash_data()["warnings"], [], "a copy is not a problem: nothing to do")
        self.assertEqual(len(self.dash_data()["works"]), 1)
        s = self.run_ns("start", ok=0).stdout
        self.assertIn("ถูกนับรวมแล้วโดยอัตโนมัติ ไม่ต้องทำอะไร และห้ามลบ", s)
        self.assertNotIn("เปิดเทียบกับไฟล์หลัก", s)
        # the next number of FON counts the copy as well, and the copy is never written to
        self.assertIn("REQ-012-FON-04", self.run_ns("track", "issue", "add", "REQ-012", "--type", "task", "--title", "หลังซิงก์", ok=0).stdout)
        after = self.snapshot(self.tdir())
        del before["REQ-012/" + self.f("FON")], after["REQ-012/" + self.f("FON")]
        self.assertEqual(before, after, "copies are kept as they are")

    def drive_sync(self, src, dst, keep_both=True):
        """What a sync client does with the tracker folder of src when it reaches dst: it sends the files that src
        changed since the two machines last agreed (self.proj). keep_both = it notices the clash and keeps the
        incoming file as '<name> (1)'; otherwise the incoming file silently replaces the local one."""
        for p in sorted(self.tdir(src).rglob("*.jsonl")):
            was = self.tdir() / p.relative_to(self.tdir(src))
            if was.exists() and was.read_bytes() == p.read_bytes():
                continue        # src did not touch this file: nothing to send
            q = self.tdir(dst) / p.relative_to(self.tdir(src))
            q.parent.mkdir(parents=True, exist_ok=True)
            if not q.exists() or not keep_both or (was.exists() and q.read_bytes() == was.read_bytes()):
                shutil.copyfile(p, q)       # dst did not touch its copy either: an ordinary update, no clash
            elif q.read_bytes() != p.read_bytes():
                shutil.copyfile(p, q.with_name(q.stem + " (1)" + q.suffix))

    def two_machines(self):
        self.new_work()
        self.run_ns("track", "issue", "add", "REQ-012", "--type", "task", "--title", "ก่อนออฟไลน์", ok=0)
        m1, m2 = self.tmp / "m1" / self.proj.name, self.tmp / "m2" / self.proj.name
        for m in (m1, m2):
            shutil.copytree(self.proj, m)
        # machine 1 is the machine the work was created on; machine 2 has an id of its own
        ids = {m1: MID, m2: MID2}
        add = lambda m, email, title: self.run_ns("track", "issue", "add", "REQ-012", "--type", "task", "--title", title, email=email, cwd=m,
                                                   env_extra={"NSTEAM_MACHINE_ID": ids[m]}, ok=0)
        self.assertIn("REQ-012-FON-02", add(m1, FC, "FON ที่เครื่อง 1").stdout)
        add(m1, TC, "TEE ที่เครื่อง 1")
        self.assertIn("REQ-012-FON-02", add(m2, FC, "FON ที่เครื่อง 2").stdout)
        add(m2, DEV, "DAN ที่เครื่อง 2")
        self.run_ns("track", "issue", "close", "REQ-012-FON-01", "--resolution", "ปิดที่เครื่อง 2", email=FC, cwd=m2,
                    env_extra={"NSTEAM_MACHINE_ID": MID2}, ok=0)
        # a machine writes only its own file: what FON wrote before going offline stays in the file of machine 1
        self.assertEqual(sorted(p.name for p in (self.tdir(m2) / "REQ-012").iterdir()), [self.f("DAN", MID2), self.f("FON"), self.f("FON", MID2)])
        self.assertEqual((self.tdir(m2) / "REQ-012" / self.f("FON")).read_bytes(), (self.tdir() / "REQ-012" / self.f("FON")).read_bytes())
        return m1, m2

    def test_two_machines_offline_then_sync_in_both_orders_lose_nothing(self):
        m1, m2 = self.two_machines()
        a, b = self.tmp / "a" / self.proj.name, self.tmp / "b" / self.proj.name
        shutil.copytree(m2, a)
        self.drive_sync(m1, a)          # machine 1 arrives at machine 2
        shutil.copytree(m1, b)
        self.drive_sync(m2, b)          # machine 2 arrives at machine 1
        got = []
        for m in (a, b):
            i = self.issues(proj=m)
            self.assertEqual(sorted(x["title"] for x in i.values()),
                             ["DAN ที่เครื่อง 2", "FON ที่เครื่อง 1", "FON ที่เครื่อง 2", "TEE ที่เครื่อง 1", "ก่อนออฟไลน์"])
            self.assertEqual(sorted(i), ["REQ-012-DAN-01", "REQ-012-FON-01", "REQ-012-FON-02", "REQ-012-FON-02b", "REQ-012-TEE-01"])
            self.assertEqual((i["REQ-012-FON-01"]["status"], i["REQ-012-FON-01"]["resolution"]), ("closed", "ปิดที่เครื่อง 2"))
            # 0.6.5: an ID used twice is a sync note (nothing is missing), shown apart from the coverage warnings
            dd = self.dash_data(m)
            self.assertEqual(dd["warnings"], [])
            warns = dd["notes"]
            self.assertEqual(len(warns), 1)
            self.assertIn("REQ-012-FON-02 ถูกใช้สองครั้ง", warns[0])
            self.assertIn("REQ-012-FON-02b", warns[0])
            got.append(({k: v["title"] for k, v in i.items()}, self.dash_data(m)["works"][0]["history"]))
        self.assertEqual(got[0], got[1], "the order of syncing does not change the result")
        self.assertEqual(sorted(p.name for p in (self.tdir(a) / "REQ-012").iterdir()),
                         [self.f("DAN", MID2), self.f("FON"), self.f("FON", MID2), self.f("TEE")], "one file per machine: no copy was needed")
        # the issue with the letter can be worked on, and the next number is free of both
        self.run_ns("track", "issue", "update", "REQ-012-FON-02b", "--status", "doing", email=DEV, cwd=a, ok=0)
        self.assertEqual(self.issues(proj=a)["REQ-012-FON-02b"]["status"], "doing")
        self.assertIn("REQ-012-FON-03", self.run_ns("track", "issue", "add", "REQ-012", "--type", "task", "--title", "ต่อไป", cwd=a, ok=0).stdout)

    def test_sync_that_overwrites_without_a_copy_loses_nothing(self):
        # The sync client makes no "(1)" copy: an incoming file silently replaces the local one of the same name.
        # In 0.6.0 both machines of FON wrote FON.jsonl, and this lost what one of them had not synced yet. Now
        # each machine writes a file of its own, so the file that is replaced is one this machine never wrote.
        for src, dst in ((1, 2), (2, 1)):
            with self.subTest(arrives=src):
                shutil.rmtree(self.tmp / "m1", ignore_errors=True)
                shutil.rmtree(self.tmp / "m2", ignore_errors=True)
                shutil.rmtree(self.tdir(), ignore_errors=True)
                m = dict(zip((1, 2), self.two_machines()))
                self.drive_sync(m[src], m[dst], keep_both=False)
                i = self.issues(proj=m[dst])
                self.assertEqual(sorted(x["title"] for x in i.values()),
                                 ["DAN ที่เครื่อง 2", "FON ที่เครื่อง 1", "FON ที่เครื่อง 2", "TEE ที่เครื่อง 1", "ก่อนออฟไลน์"])
                self.assertEqual(sorted(i), ["REQ-012-DAN-01", "REQ-012-FON-01", "REQ-012-FON-02", "REQ-012-FON-02b", "REQ-012-TEE-01"])
                self.assertEqual(i["REQ-012-FON-01"]["status"], "closed")
                self.assertFalse([p for p in self.tdir(m[dst]).rglob("*") if "(1)" in p.name])

    def test_torn_last_line_is_skipped_named_and_the_file_goes_on(self):
        self.new_work()
        self.run_ns("track", "issue", "add", "REQ-012", "--type", "task", "--title", "ครบ", ok=0)
        f = self.tdir() / "REQ-012" / self.f("FON")
        whole = f.read_bytes()
        f.write_bytes(whole + b'{"v":1,"id":"torn","at":"2026-12-01T09:10:00+07:00","by":"FON","kind":"issue.a')
        r = self.run_ns("dashboard", ok=0)
        self.assertIn("_claude/tracker/REQ-012/%s บรรทัด 3 ใช้ไม่ได้" % self.f("FON"), r.stdout)
        d = self.dash_data()
        self.assertEqual([i["title"] for i in d["works"][0]["issues"]], ["ครบ"])
        self.assertTrue(any(self.f("FON") + " บรรทัด 3" in x for x in d["warnings"]))
        self.assertIn(self.f("FON") + " บรรทัด 3", self.run_ns("start", ok=0).stdout)
        # the next event starts on its own line; the torn line is left exactly as it is
        self.assertIn("REQ-012-FON-02", self.run_ns("track", "issue", "add", "REQ-012", "--type", "task", "--title", "หลังบรรทัดขาด", ok=0).stdout)
        raw = f.read_bytes()
        self.assertTrue(raw.startswith(whole + b'{"v":1,"id":"torn"'))
        self.assertEqual(len(raw.splitlines()), 4)
        self.assertEqual([i["title"] for i in self.work()["issues"]], ["ครบ", "หลังบรรทัดขาด"])
        # other kinds of bad lines: not JSON objects, wrong version, no offset, unknown kind
        self.put("REQ-012", "TEE.jsonl", [[1, 2], dict(self.ev("TEE", "work.note", "10:00:00", text="x"), v=2),
                                          dict(self.ev("TEE", "work.note", "10:00:01", text="x"), at="2026-12-01 10:00"),
                                          self.ev("TEE", "work.explode", "10:00:02"), self.ev("TEE", "work.note", "10:00:03", text="บรรทัดดี")])
        d = self.work()
        self.assertEqual(d["note"], "บรรทัดดี")
        self.assertEqual(sum("TEE.jsonl บรรทัด" in x for x in self.dash_data()["warnings"]), 4)

    def test_one_unreadable_file_or_entry_does_not_empty_the_rest(self):
        from unittest import mock
        self.new_work()
        self.run_ns("track", "issue", "add", "REQ-012", "--type", "task", "--title", "ของ TEE", email=TC, ok=0)
        self.new_work("REQ-013")
        page = self.proj / "_claude" / "DASHBOARD.html"
        with self.inproc():
            ns = self.ns()
            real_read = Path.read_bytes

            def read(p):
                if p.name == self.f("TEE"):
                    raise PermissionError(13, "Permission denied")
                return real_read(p)
            with mock.patch.object(Path, "read_bytes", read):
                v = ns.load_tracker(self.proj)
                self.assertEqual([w["id"] for w in v["works"]], ["REQ-012", "REQ-013"])
                self.assertEqual((v["works"][0]["title"], v["works"][0]["issues"]), ("อนุมัติใบสั่งขาย 2 ชั้น", []))
                self.assertTrue(any("อ่านไฟล์ _claude/tracker/REQ-012/%s ไม่ได้" % self.f("TEE") in x and "ไฟล์อื่นยังถูกนับ" in x for x in v["warnings"]))
                self.assertEqual(v["fatal"], "")
                # the owner of the unreadable file is not allowed to append to it blind
                with self.inproc(email=TC):
                    rc, _, err = self.call(ns, "track", "note", "REQ-012", "x")
                self.assertEqual(rc, 1)
                self.assertIn("อ่านไฟล์ของคุณ", err)
            self.assertEqual(len(self.lines("REQ-012", self.f("TEE"))), 1)
            # the entry of one work folder cannot be examined: that one is skipped by name, the other is there
            real_scan = os.scandir

            class Entry:
                def __init__(self, e):
                    self.e, self.name, self.path = e, e.name, e.path

                def is_dir(self):
                    if self.name == "REQ-012":
                        raise OSError(5, "Input/output error")
                    return self.e.is_dir()

            def scan(d):
                return iter([Entry(e) for e in real_scan(d)]) if Path(d).name == "tracker" else real_scan(d)
            ns.forget(self.proj)
            with mock.patch.object(ns.os, "scandir", scan):
                v = ns.load_tracker(self.proj)
            self.assertEqual([w["id"] for w in v["works"]], ["REQ-013"])
            self.assertTrue(any("_claude/tracker/REQ-012" in x and "รายการอื่นยังถูกนับ" in x for x in v["warnings"]))
            # the whole folder cannot be listed: nothing is known, so the page that exists is kept
            self.call(ns, "dashboard")
            before = page.read_bytes()

            def no_list(d):
                if Path(d).name == "tracker":
                    raise PermissionError(13, "Permission denied")
                return real_scan(d)
            with mock.patch.object(ns.os, "scandir", no_list):
                rc, out, _ = self.call(ns, "dashboard")
            self.assertEqual(rc, 1)
            self.assertIn("ยังไม่ได้เขียนหน้าใหม่ หน้าเดิมยังอยู่ครบ", out)
            self.assertEqual(page.read_bytes(), before)
            self.assertEqual(len(self.dash_data()["works"]), 2)

    def test_forbidden_events_are_ignored_by_the_fold_and_named(self):
        self.new_work()
        self.run_ns("track", "issue", "add", "REQ-012", "--type", "bug", "--title", "ของ FON", "--assignee", "DAN", ok=0)
        key = self.lines("REQ-012", self.f("FON"))[1]["id"]
        # written past the command (hand edit, older tool, a member who lost the role): the fold checks again
        self.put("REQ-012", "TEE.jsonl", [
            self.ev("TEE", "work.set", "10:00:00", set={"title": "TC เปลี่ยนชื่อเอง", "priority": "Low"}),
            self.ev("TEE", "stage.set", "10:00:01", value="CANCELLED"),
            self.ev("TEE", "issue.close", "10:00:02", ref=key, issue="REQ-012-FON-01", resolution="TC ปิดเอง"),
            self.ev("TEE", "issue.note", "10:00:03", ref=key, issue="REQ-012-FON-01", text="บันทึกได้ทุกคน"),
            self.ev("TEE", "issue.note", "10:00:04", ref="no-such-issue", issue="REQ-012-XXX-09", text="อ้าง Issue ที่ไม่มี"),
            self.ev("FON", "work.note", "10:00:05", text="เขียนในไฟล์ของคนอื่น"),
            dict(self.ev("TEE", "work.note", "10:00:06", text="ของรหัสงานอื่น"), work="REQ-999")])
        self.put("REQ-012", "PIM.jsonl", [self.ev("PIM", "work.set", "10:01:00", set={"priority": "Medium"}),
                                          self.ev("PIM", "stage.set", "10:01:01", value="DONE")])
        # somebody who is not in TEAM.md: the commands refuse such a person, and so does the fold (0.6.0 let the issue in)
        self.put("REQ-012", "ZED.jsonl", [self.ev("ZED", "stage.set", "10:02:00", value="HOLD"),
                                          self.add_issue("ZED", "10:02:01", 1, "คนนอก TEAM.md เพิ่ม Issue ไม่ได้")])
        self.clock = "2026-12-01T11:00"
        d = self.work()
        self.assertEqual((d["title"], d["priority"], d["stage"], d["note"]), ("อนุมัติใบสั่งขาย 2 ชั้น", "Medium", "FC_SPEC", ""))
        i = {x["id"]: x for x in d["issues"]}
        self.assertEqual((i["REQ-012-FON-01"]["status"], [n["text"] for n in i["REQ-012-FON-01"]["notes"]]), ("open", ["บันทึกได้ทุกคน"]))
        self.assertEqual(list(i), ["REQ-012-FON-01"], "nothing of ZED counts")
        warns = self.dash_data()["warnings"]
        self.assertEqual(len(warns), 8, warns)
        for mark in ("work.set ของ TEE", "stage.set ของ TEE", "issue.close ของ TEE", "REQ-012-XXX-09", "ไม่ใช่เจ้าของไฟล์",
                     "รหัสงานอื่น (REQ-999)", "stage.set ของ PIM", "ไม่นับ 2 รายการของ ZED"):
            self.assertEqual(sum(mark in x for x in warns), 1, mark)
        self.assertIn("(_claude/tracker/REQ-012/TEE.jsonl บรรทัด 1)", [x for x in warns if "work.set ของ TEE" in x][0], "file and line")
        self.assertNotIn("TC เปลี่ยนชื่อเอง", json.dumps(d, ensure_ascii=False))
        # A role that is given LATER does not make an older event valid (0.6.0 brought the three events back) ...
        r = self.run_ns("register", "--name", "Tee", "--code", "TEE", "--roles", "TC,PM", email=TC, ok=0)
        log = [json.loads(x) for x in (self.proj / "_claude" / "team-log" / self.f("TEE")).read_text(encoding="utf-8").splitlines()]
        self.assertEqual([(x["code"], x["roles"], x["prev"]) for x in log], [("TEE", ["TC"], []), ("TEE", ["TC", "PM"], ["TC"])])
        self.assertRegex(log[1]["at"], r"^2026-12-01T11:00:00\+07:00$")
        d = self.work()
        self.assertEqual((d["title"], d["stage"], {x["id"]: x["status"] for x in d["issues"]}["REQ-012-FON-01"]),
                         ("อนุมัติใบสั่งขาย 2 ชั้น", "FC_SPEC", "open"))
        for mark in ("work.set ของ TEE", "stage.set ของ TEE", "issue.close ของ TEE"):
            self.assertEqual(sum(mark in x for x in self.dash_data()["warnings"]), 1, mark)
        # ... what the same person writes from then on counts ...
        self.put("REQ-012", "TEE.jsonl", [self.ev("TEE", "work.set", "11:30:00", set={"title": "ชื่อที่ PM คนใหม่ตั้ง"})])
        self.clock = "2026-12-01T12:00"
        self.assertEqual(self.work()["title"], "ชื่อที่ PM คนใหม่ตั้ง")
        # ... and a role that is taken away later does not undo what its holder did while having it
        self.run_ns("register", "--name", "Pim", "--code", "PIM", "--roles", "FC", email=PM, ok=0)
        self.put("REQ-012", "PIM.jsonl", [self.ev("PIM", "work.set", "12:30:00", set={"priority": "ไม่ควรมีผล"})])
        self.clock = "2026-12-01T13:00"
        d = self.work()
        self.assertEqual((d["priority"], d["title"]), ("Medium", "ชื่อที่ PM คนใหม่ตั้ง"))
        self.assertEqual(sum("work.set ของ PIM" in x for x in self.dash_data()["warnings"]), 1)
        # a second line with the same content in a copy of the history changes nothing
        src = self.proj / "_claude" / "team-log" / self.f("TEE")
        shutil.copyfile(src, src.with_name("TEE@%s (1).jsonl" % MID))
        self.assertEqual(self.work()["title"], "ชื่อที่ PM คนใหม่ตั้ง")
        self.assertNotIn("team-log", self.run_ns("start", ok=0).stdout, "copies of the role history need no attention")

    def test_last_writer_wins_on_one_field_and_history_keeps_both(self):
        self.new_work()
        self.run_ns("track", "issue", "add", "REQ-012", "--type", "bug", "--title", "ยอดไม่ตรง", "--assignee", "DAN", ok=0)
        key = self.lines("REQ-012", self.f("FON"))[1]["id"]
        upd = lambda by, at, **s: self.ev(by, "issue.update", at, ref=key, issue="REQ-012-FON-01", set=s)
        self.clock = "2026-12-01T13:30"
        # files are read in name order (DAN before TEE); the event time decides, not the file
        self.put("REQ-012", "TEE.jsonl", [upd("TEE", "11:00:00", assignee="TEE", severity="high")])
        self.put("REQ-012", "DAN.jsonl", [upd("DAN", "11:00:05", assignee="PIM"), upd("DAN", "10:59:00", due="2026-12-09")])
        d = self.work()
        i = d["issues"][0]
        self.assertEqual((i["assignee"], i["severity"], i["due"]), ("PIM", "high", "2026-12-09"), "fields that only one side set are kept")
        lines = [h["detail"] for h in d["history"] if h["action"] == "issue-update"]
        self.assertEqual(lines, ["REQ-012-FON-01 | due: - -> 2026-12-09", "REQ-012-FON-01 | assignee: DAN -> TEE | severity: medium -> high",
                                 "REQ-012-FON-01 | assignee: TEE -> PIM"])
        # the same second: person code, then event id, the same on every machine
        self.put("REQ-012", "TEE.jsonl", [upd("TEE", "12:00:00", title="ชื่อจาก TEE")])
        self.put("REQ-012", "DAN.jsonl", [upd("DAN", "12:00:00", title="ชื่อจาก DAN")])
        self.assertEqual(self.work()["issues"][0]["title"], "ชื่อจาก TEE")
        # an offset is part of the time: 13:00 at +09:00 is before 12:30 at +07:00
        self.put("REQ-012", "DAN.jsonl", [dict(upd("DAN", "13:00:00", title="เขียนจากโตเกียว"), at="2026-12-01T13:00:00+09:00", id="tokyo")])
        self.put("REQ-012", "TEE.jsonl", [upd("TEE", "12:30:00", title="เขียนจากกรุงเทพ")])
        self.assertEqual(self.work()["issues"][0]["title"], "เขียนจากกรุงเทพ")
        # work fields by two PMs
        self.run_ns("register", "--name", "Tee", "--code", "TEE", "--roles", "TC,PM", email=TC, ok=0)
        self.put("REQ-012", "PIM.jsonl", [self.ev("PIM", "work.set", "14:00:00", set={"due": "2026-12-20"})])
        self.put("REQ-012", "TEE.jsonl", [self.ev("TEE", "work.set", "14:00:01", set={"due": "2026-12-24"})])
        self.clock = "2026-12-01T18:00"
        d = self.work()
        self.assertEqual(d["due"], "2026-12-24")
        self.assertEqual([h["detail"] for h in d["history"] if h["action"] == "set"], ["due: - -> 2026-12-20", "due: 2026-12-20 -> 2026-12-24"])

    def test_same_person_id_collision_gets_a_letter_and_both_issues_stay(self):
        self.new_work()
        self.put("REQ-012", "FON.jsonl", [self.add_issue("FON", "10:00:00", 1, "เครื่องที่หนึ่ง")])
        self.put("REQ-012", "FON (1).jsonl", [self.add_issue("FON", "10:00:07", 1, "เครื่องที่สอง", id="second"),
                                              self.ev("FON", "issue.note", "10:01:00", ref="second", issue="REQ-012-FON-01", text="บันทึกของเรื่องที่สอง")])
        self.put("REQ-012", "FON-DESKTOP-AB12CD.jsonl", [self.add_issue("FON", "10:00:09", 1, "เครื่องที่สาม", id="third")])
        self.clock = "2026-12-01T12:00"
        d = self.work()
        self.assertEqual({i["id"]: i["title"] for i in d["issues"]},
                         {"REQ-012-FON-01": "เครื่องที่หนึ่ง", "REQ-012-FON-01b": "เครื่องที่สอง", "REQ-012-FON-01c": "เครื่องที่สาม"})
        i = {x["id"]: x for x in d["issues"]}
        self.assertEqual([n["text"] for n in i["REQ-012-FON-01b"]["notes"]], ["บันทึกของเรื่องที่สอง"], "later events follow the issue, not the number")
        self.assertEqual(i["REQ-012-FON-01"]["notes"], [])
        dd = self.dash_data()
        self.assertEqual(dd["warnings"], [])
        warns = dd["notes"]     # 0.6.5: sync notes, kept apart from the coverage warnings
        self.assertEqual(len(warns), 2)
        self.assertIn("REQ-012-FON-01 ถูกใช้สองครั้ง", warns[0])
        self.assertIn("ยังอยู่ครบ", warns[0])
        self.assertIn("REQ-012-FON-01b", self.run_ns("track", "issue", "list", ok=0).stdout)
        self.run_ns("track", "issue", "close", "REQ-012-FON-01b", "--resolution", "ปิดเรื่องที่สอง", ok=0)
        i = self.issues()
        self.assertEqual((i["REQ-012-FON-01"]["status"], i["REQ-012-FON-01b"]["status"]), ("open", "closed"))
        self.assertIn("REQ-012-FON-02", self.run_ns("track", "issue", "add", "REQ-012", "--type", "task", "--title", "ถัดไป", ok=0).stdout)

    def test_done_only_from_the_latest_pm_tc_round_closed_by_a_pm(self):
        self.new_work()
        self.assertEqual(self.work()["stage"], "FC_SPEC", "no gate handoff: never DONE")
        self.clock = "2026-12-02T09:00"
        n1, _ = self.new_handoff(PM, "--type", "PM-TC", "--work", "REQ-012", "--topic", "Deploy รอบ 1")
        self.clock = "2026-12-02T15:00"
        self.run_ns("handoff", "close", n1, email=PM, ok=0)
        self.assertEqual((self.work()["stage"], self.work()["stage_since"]), ("DONE", "2026-12-02"))
        # a new round is opened: the old closed round says nothing any more
        self.clock = "2026-12-04T09:00"
        n2, s = self.new_handoff(PM, "--type", "PM-TC", "--work", "REQ-012", "--topic", "Deploy รอบ 2")
        self.assertIn("ขั้น Deploy", s.stdout)
        w = self.work()
        self.assertEqual((w["stage"], w["holder"], w["evidence"]), ("DEPLOY", "TC", [7]))
        # closing the latest round finishes the work, dated by that close
        self.clock = "2026-12-06T11:00"
        self.run_ns("handoff", "close", n2, email=PM, ok=0)
        self.assertEqual((self.work()["stage"], self.work()["stage_since"]), ("DONE", "2026-12-06"))
        # the round is reopened: DONE goes; closed again: DONE with the new date
        self.run_ns("handoff", "close", n2, "--status", "รับแล้ว", email=PM, ok=0)
        self.assertNotIn("ปิดเมื่อ", (self.hdir() / n2).read_text(encoding="utf-8"))
        self.assertEqual(self.work()["stage"], "DEPLOY")
        self.clock = "2026-12-10T16:00"
        self.run_ns("handoff", "close", n2, email=PM, ok=0)
        self.assertEqual((self.work()["stage"], self.work()["stage_since"]), ("DONE", "2026-12-10"))
        self.assertEqual(self.dash_data()["warnings"], [])
        # a PM-TC cannot be made by somebody without the PM role ...
        r = self.run_ns("handoff", "new", "--type", "PM-TC", "--work", "REQ-012", "--topic", "Deploy เอง", email=TC, ok=1)
        self.assertIn("เฉพาะผู้ที่มีบทบาท PM", r.stderr)
        # ... and one that reaches the folder some other way is not a deploy round: it does not give DONE. But it is
        # newer than the closed round, so nobody can say that round is the latest: DONE is not certified either
        # (0.6.0 went back to the older closed round and showed DONE).
        self.clock = "2026-12-11T09:00"
        forged = "20261211-0900_TEEถึงTC_REQ-012_Deploy เอง.md"
        text = (self.hdir() / n2).read_text(encoding="utf-8")
        text = re.sub(r"(?m)^- \*\*วันที่:\*\*.*$", "- **วันที่:** 2026-12-11 09:00:00", text, count=1)
        (self.hdir() / forged).write_text(text, encoding="utf-8")
        w = self.work()
        self.assertEqual((w["stage"], w["stage_since"], w["stage_note"]), ("DEPLOY", "2026-12-04", "ยังไม่รับรองว่า เสร็จ: ระบุรอบ Deploy ล่าสุดไม่ได้"))
        self.assertNotIn(8, w["evidence"])
        warns = self.dash_data()["warnings"]
        self.assertEqual(len(warns), 2, warns)
        self.assertTrue("REQ-012" in warns[0] and "ไม่มีบทบาท PM" in warns[0] and forged in warns[0], warns)
        self.assertTrue(warns[1].startswith("REQ-012: ยังไม่รับรองว่างานเป็น เสร็จ") and forged in warns[1], warns)
        (self.hdir() / forged).unlink()
        self.assertEqual((self.work()["stage"], self.work()["stage_since"], self.dash_data()["warnings"]), ("DONE", "2026-12-10", []))
        # two rounds sent in the same second: the latest cannot be told, so DONE is not certified
        self.clock = "2026-12-12T10:00:30"
        n3, _ = self.new_handoff(PM, "--type", "PM-TC", "--work", "REQ-012", "--topic", "Z รอบ 3")
        n4, _ = self.new_handoff(PM, "--type", "PM-TC", "--work", "REQ-012", "--topic", "A รอบ 4")
        self.clock = "2026-12-12T11:00"
        self.run_ns("handoff", "close", n3, email=PM, ok=0)
        r = self.run_ns("handoff", "close", n4, email=PM, ok=0)
        self.assertIn("ยังไม่รับรองว่า เสร็จ", r.stdout)
        w = self.work()
        self.assertEqual((w["stage"], w["stage_note"]), ("DEPLOY", "ระบุรอบ Deploy ล่าสุดไม่ได้ จึงยังไม่รับรองว่า เสร็จ"))
        self.assertNotIn(8, w["evidence"])
        warns = self.dash_data()["warnings"]
        self.assertTrue(len(warns) == 1 and warns[0].startswith("REQ-012: มี Handoff PM-TC 2 ใบที่เวลาส่งตรงกัน") and n3 in warns[0] and n4 in warns[0], warns)
        self.assertIn("ยังไม่รับรอง", self.run_ns("track", "show", "REQ-012", ok=0).stdout)
        # a later round that is unambiguous settles it
        self.clock = "2026-12-13T09:00"
        n5, _ = self.new_handoff(PM, "--type", "PM-TC", "--work", "REQ-012", "--topic", "รอบ 5")
        self.clock = "2026-12-13T12:00"
        self.run_ns("handoff", "close", n5, email=PM, ok=0)
        self.assertEqual((self.work()["stage"], self.work()["stage_since"], self.dash_data()["warnings"]), ("DONE", "2026-12-13", []))
        # the author gives up the PM role: closing or reopening a PM-TC is refused from then on. The rounds sent
        # while the author was PM still count (roles are judged at the time of the event), so the open round 6
        # is the latest and the work is in Deploy.
        d = self.draft(PM, "--type", "PM-TC", "--work", "REQ-012", "--topic", "ร่างของ PM")
        self.clock = "2026-12-14T09:00"
        n6, _ = self.new_handoff(PM, "--type", "PM-TC", "--work", "REQ-012", "--topic", "รอบ 6")
        self.clock = "2026-12-14T10:00"
        self.run_ns("register", "--name", "Pim", "--code", "PIM", "--roles", "FC", email=PM, ok=0)
        before = (self.hdir() / n6).read_bytes()
        r = self.run_ns("handoff", "close", n6, email=PM, ok=1)
        self.assertIn("เฉพาะผู้ที่มีบทบาท PM", r.stderr)
        self.assertEqual((self.hdir() / n6).read_bytes(), before)
        self.run_ns("handoff", "close", n5, "--status", "รับแล้ว", email=PM, ok=1)
        self.assertIn("เฉพาะผู้ที่มีบทบาท PM", self.run_ns("handoff", "send", d, email=PM, ok=1).stderr)
        self.assertEqual((self.work()["stage"], self.dash_data()["warnings"]), ("DEPLOY", []))
        # a PM-TC that turns up dated after the role was given up is left out; being the newest, it also keeps
        # the work from being certified once the last real round is closed
        (self.hdir() / n6).unlink()
        late = "20261215-0900_PIMถึงTC_REQ-012_หลังพ้นบทบาท.md"
        (self.hdir() / late).write_text(re.sub(r"(?m)^- \*\*วันที่:\*\*.*$", "- **วันที่:** 2026-12-15 09:00:00 +07:00", before.decode("utf-8"), count=1), encoding="utf-8")
        w = self.work()
        self.assertEqual((w["stage"], w["stage_since"]), ("DEPLOY", "2026-12-13"))
        self.assertEqual(sum("ไม่มีบทบาท PM" in x for x in self.dash_data()["warnings"]), 2)
        self.assertEqual(sum(x.startswith("REQ-012: ยังไม่รับรองว่างานเป็น เสร็จ") for x in self.dash_data()["warnings"]), 1)

    # ---- locks and the page

    def hold_lock(self, key, proj=None):
        """Another process on this machine that holds a lock until it is stopped."""
        code = ("import sys, time\nfrom pathlib import Path\nsys.path.insert(0, sys.argv[1])\nimport nsteam\n"
                "nsteam.lock_acquire(Path(sys.argv[2]), sys.argv[3].replace('|', chr(10)))\nprint('held', flush=True)\ntime.sleep(600)\n")
        p = subprocess.Popen([sys.executable, "-c", code, str(NSTEAM.parent), str(proj or self.proj), key.replace("\n", "|")],
                             env=self.env(), stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        self.addCleanup(lambda: (p.kill(), p.wait(), p.stdout.close(), p.stderr.close()))
        self.assertEqual(p.stdout.readline().strip(), b"held", "the holder did not get the lock")
        return p

    def test_lock_dir_must_be_absolute_and_outside_every_synced_folder(self):
        self.new_work()
        before = self.snapshot(self.proj)
        for bad in (str(self.proj / "_claude" / "shared-locks"), "_claude/shared-locks", "locks", str(self.proj)):
            r = self.run_ns("track", "note", "REQ-012", "x", env_extra={"NSTEAM_LOCK_DIR": bad}, ok=1)
            self.assertIn("NSTEAM_LOCK_DIR" if not os.path.isabs(bad) else "อยู่ในโฟลเดอร์โครงการ", r.stderr)
            r = self.run_ns("dashboard", env_extra={"NSTEAM_LOCK_DIR": bad}, ok=1)
            self.assertIn("ยังไม่ได้เขียนหน้าใหม่", r.stdout)
        self.assertEqual(before, self.snapshot(self.proj), "nothing written, no lock folder made in the project")
        with self.inproc():
            ns = self.ns()
            self.assertNotIn(str(self.proj), str(ns.lock_path(self.proj, "REQ-012")))
            # the same lock whatever folder the command is started from
            here = os.getcwd()
            try:
                os.chdir(self.proj / "_claude")
                a = ns.lock_path(self.proj, "x")
                os.chdir(self.tmp)
                self.assertEqual(a, ns.lock_path(self.proj, "x"))
            finally:
                os.chdir(here)
        # A project inside a synced folder: the whole synced folder is out, not only the project. 0.6.0 took a
        # folder next to the project, which the sync client carries to every other member.
        for root in ("Google Drive", "OneDrive - iCE", "Dropbox", "GoogleDrive-someone@example.com"):
            drive = self.tmp / "sync" / root
            proj = drive / "My Drive" / "Project A"
            proj.mkdir(parents=True)
            with self.inproc():
                ns = self.ns()
                for bad in (drive / "My Drive" / "shared-locks", drive / "locks", proj / "x", drive):
                    with mock_env(NSTEAM_LOCK_DIR=str(bad)), self.assertRaises(ns.Fail) as c:
                        ns.lock_dir(proj)
                    self.assertIn("ซิงก์", str(c.exception))
                with mock_env(NSTEAM_LOCK_DIR=str(self.tmp / "local-locks")):
                    self.assertEqual(ns.lock_dir(proj), self.tmp / "local-locks")
                # a lock folder inside some other synced folder is no better
                with mock_env(NSTEAM_LOCK_DIR=str(self.tmp / "sync" / "OneDrive" / "locks")), self.assertRaises(ns.Fail):
                    ns.lock_dir(self.proj)
        self.assertFalse((self.tmp / "sync" / "Google Drive" / "My Drive" / "shared-locks").exists())

    def test_lock_is_the_operating_systems_and_is_free_when_its_holder_is_gone(self):
        self.new_work()
        key = "track\nREQ-012\nFON"
        holder = self.hold_lock(key)
        before = self.snapshot(self.tdir())
        # held by a process that is alive: wait a short time, then refuse in Thai and write nothing
        r = self.run_ns("track", "note", "REQ-012", "ชนล็อก", env_extra={"NSTEAM_LOCK_WAIT": "0.3"}, ok=1)
        self.assertIn("กำลังถูกใช้โดยอีกคำสั่งหนึ่ง", r.stderr)
        self.assertIn("รันคำสั่งเดิมอีกครั้ง", r.stderr)
        # Age means nothing. 0.6.0 judged a lock older than 600 seconds as left behind although its holder was
        # alive, and let a second writer in.
        with self.inproc():
            lock = self.ns().lock_path(self.proj, key)
        old = os.path.getmtime(lock) - 100000
        os.utime(lock, (old, old))
        self.run_ns("track", "issue", "add", "REQ-012", "--type", "bug", "--title", "x",
                    env_extra={"NSTEAM_LOCK_WAIT": "0.3", "NSTEAM_LOCK_STALE": "1"}, ok=1)
        self.assertEqual(before, self.snapshot(self.tdir()))
        # another person and another work ID are not blocked
        self.run_ns("track", "note", "REQ-012", "ของ TEE", email=TC, ok=0)
        self.new_work("REQ-013")
        # the holder is killed without a chance to clean up: the lock is free at once, nothing to wait for or break
        holder.kill()
        holder.wait()
        self.run_ns("track", "note", "REQ-012", "ผู้ถือล็อกถูกหยุดกลางคัน", env_extra={"NSTEAM_LOCK_WAIT": "0"}, ok=0)
        self.assertEqual(self.work()["note"], "ผู้ถือล็อกถูกหยุดกลางคัน")
        self.assertTrue(lock.exists(), "the lock file stays; only the lock on it comes and goes")
        self.assertEqual(lock.stat().st_size, 0, "no owner record to judge")

    def test_lock_is_held_once_per_process_and_until_the_write_is_done(self):
        with self.inproc(NSTEAM_LOCK_WAIT="0.2"):
            ns = self.ns()
            for gone in ("lock_stale", "lock_remove", "_lock_create", "pid_alive", "LOCK_STALE"):
                self.assertFalse(hasattr(ns, gone), "%s belonged to the lock that could be broken" % gone)
            p = ns.lock_acquire(self.proj, "k")
            self.assertTrue(ns.lock_held(p))
            # nobody else gets it while it is held: not another process, not a second handle
            self.assertEqual(self.run_ns("track", "new", "REQ-012", "--title", "x", ok=0).returncode, 0)
            other = self.ns()
            with self.assertRaises(other.Fail):
                other.lock_acquire(self.proj, "k")
            self.assertTrue(ns.lock_held(p))
            # held twice in one process, released twice
            self.assertEqual(ns.lock_acquire(self.proj, "k"), p)
            ns.lock_release(p)
            self.assertTrue(ns.lock_held(p))
            with self.assertRaises(other.Fail):
                other.lock_acquire(self.proj, "k")
            ns.lock_release(p)
            self.assertFalse(ns.lock_held(p))
            other.lock_release(other.lock_acquire(self.proj, "k"))
            # the writer holds the lock of its file from the first read until the file is in place
            seen = []
            real_scan, real_replace = ns.os.scandir, ns.os.replace
            track = ns.lock_path(self.proj, "track\nREQ-012\nFON")

            def scan(d):
                if Path(d).name == "tracker":
                    seen.append(("list", ns.lock_held(track)))
                return real_scan(d)

            def replace(a, b):
                if str(b).endswith(".jsonl"):
                    seen.append(("replace", ns.lock_held(track)))
                return real_replace(a, b)
            from unittest import mock
            with mock.patch.object(ns.os, "scandir", scan), mock.patch.object(ns.os, "replace", replace):
                rc, _, err = self.call(ns, "track", "note", "REQ-012", "ภายใต้ล็อก")
            self.assertEqual(rc, 0, err)
            self.assertIn(("list", True), seen)
            self.assertEqual(seen[[k for k, _ in seen].index("replace")], ("replace", True))
            self.assertFalse(ns.lock_held(track))

    def test_page_lock_failure_keeps_the_old_page(self):
        self.new_work()
        page = self.proj / "_claude" / "DASHBOARD.html"
        before = page.read_bytes()
        holder = self.hold_lock("DASHBOARD.html")
        r = self.run_ns("track", "note", "REQ-012", "บันทึกระหว่างที่หน้าถูกล็อก", env_extra={"NSTEAM_LOCK_WAIT": "0.3"}, ok=0)
        self.assertIn("TRACK: บันทึกความคืบหน้า", r.stdout)
        self.assertIn("DASHBOARD: ยังไม่ได้เขียนหน้าใหม่ หน้าเดิมยังอยู่ครบ", r.stdout)
        self.assertIn("บันทึกแล้ว REQ-012 |", r.stdout)
        self.assertIn("ให้รันเฉพาะคำสั่ง dashboard", r.stdout)
        self.assertEqual(page.read_bytes(), before, "no page is written without the page lock")
        self.assertEqual(self.lines("REQ-012", self.f("FON"))[-1]["text"], "บันทึกระหว่างที่หน้าถูกล็อก", "the data is saved all the same")
        n, s = self.new_handoff(FC, "--type", "FC-TC", "--work", "REQ-012", "--topic", "Spec พร้อม")
        self.assertIn("SENT:", s.stdout)
        self.assertEqual(page.read_bytes(), before)
        self.run_ns("dashboard", env_extra={"NSTEAM_LOCK_WAIT": "0.3"}, ok=1)
        self.assertEqual(page.read_bytes(), before)
        # start tries to bring the page up to date as well, and says so when it cannot
        s = self.run_ns("start", env_extra={"NSTEAM_LOCK_WAIT": "0.3"}, ok=0).stdout
        self.assertIn("STATE: OK", s)
        self.assertIn("DASHBOARD: ยังไม่ได้เขียนหน้าใหม่", s)
        self.assertEqual(page.read_bytes(), before)
        holder.kill()
        holder.wait()
        # the files that arrived since the page was built are in it after the next start
        self.assertIn("DASHBOARD: _claude/DASHBOARD.html (เขียนใหม่)", self.run_ns("start", ok=0).stdout)
        w = self.dash_data()["works"][0]
        self.assertEqual((w["note"], w["stage"]), ("บันทึกระหว่างที่หน้าถูกล็อก", "TC_DESIGN"))
        self.assertNotIn("DASHBOARD:", self.run_ns("start", ok=0).stdout, "nothing to say when the page is already right")
        self.assertIn("ไม่เปลี่ยน", self.run_ns("dashboard", ok=0).stdout)
        self.assertFalse([p for p in (self.proj / "_claude").iterdir() if "nsteam-tmp" in p.name])

    def test_conflict_copies_of_the_page_are_removed_others_kept(self):
        self.new_work()
        c = self.proj / "_claude"
        dash_copies = [c / "DASHBOARD (1).html", c / "DASHBOARD-DESKTOP-AB12CD.html", c / "DASHBOARD (12).html",
                       c / "DASHBOARD (1) (2).html"]
        for p in dash_copies:
            p.write_text("old", encoding="utf-8")
        # Only a name that is certainly a copy of DASHBOARD.html is deleted. 0.6.0 went by the first letters of
        # the name and deleted somebody's "DASHBOARD-budget (1).html".
        # (0.6.2: free text between the brackets is no longer taken for a copy, see test_tracker_sim; the third
        # name above was "DASHBOARD (conflicted copy 2026-12-01).html")
        keep = [self.tdir() / "REQ-012" / ("FON@%s (1).jsonl" % MID), c / "TEAM (1).md", c / "BOARD (1).md", c / "notes (1).html",
                c / "DASHBOARD-budget (1).html", c / "DASHBOARD_old.html", c / "DASHBOARD-budget.html", c / "DASHBOARD (1) budget.html",
                c / "DASHBOARD 2026 (1).html", c / "DASHBOARD (1).html.bak", c / "MY DASHBOARD (1).html", c / "DASHBOARD (1).md"]
        for p in keep:
            p.write_text((self.tdir() / "REQ-012" / self.f("FON")).read_text(encoding="utf-8") if p.suffix == ".jsonl" else "x", encoding="utf-8")
        with self.inproc():
            self.assertEqual([p.name for p in self.ns().dashboard_conflicts(self.proj)], sorted(p.name for p in dash_copies))
        r = self.run_ns("dashboard", ok=0)
        self.assertEqual(r.stdout.count("ลบสำเนาที่ซิงก์ชนกัน"), 4)
        self.assertFalse(any(p.exists() for p in dash_copies))
        self.assertEqual([p.name for p in keep if not p.exists()], [], "only copies of DASHBOARD.html itself are removed")
        self.assertEqual(len(self.dash_data()["works"]), 1)
        s = self.run_ns("start", ok=0).stdout
        self.assertIn("BOARD (1).md", s)
        self.assertIn("DASHBOARD-budget (1).html", s, "somebody's own file: named for a person to look at, never deleted")
        self.assertEqual([p.name for p in keep if not p.exists()], [])
        # start brings the page up to date, so it clears the copies of the page as dashboard does
        dash_copies[0].write_text("old", encoding="utf-8")
        s = self.run_ns("start", ok=0).stdout
        self.assertIn("ลบสำเนาที่ซิงก์ชนกันของไฟล์ที่สร้างอัตโนมัติ: _claude/DASHBOARD (1).html", s)
        self.assertFalse(dash_copies[0].exists())

    def test_start_says_how_many_more_warnings_there_are(self):
        self.new_work()
        f = self.tdir() / "REQ-012" / self.f("FON")
        f.write_bytes(f.read_bytes() + b"".join(b"broken %d\n" % n for n in range(8)))
        for n in range(1, 9):
            (self.proj / "_claude" / ("PROJECT (%d).md" % n)).write_text("x", encoding="utf-8")
        s = self.run_ns("start", ok=0).stdout
        self.assertEqual(s.count(self.f("FON") + " บรรทัด"), 5)
        self.assertIn("ข้อมูลติดตามงาน: และอีก 3 คำเตือน", s)
        self.assertEqual(len(re.findall(r"สำเนาที่ซิงก์ชนกัน: _claude.PROJECT \(\d\)\.md", s)), 5)
        self.assertIn("สำเนาที่ซิงก์ชนกัน: และอีก 3 ไฟล์", s)
        r = self.run_ns("dashboard", ok=0).stdout
        self.assertEqual(r.count(self.f("FON") + " บรรทัด"), 8, "the dashboard command names every one")
        self.assertEqual(sum(self.f("FON") + " บรรทัด" in x for x in self.dash_data()["warnings"]), 8)

    # ---- handoffs (unchanged behaviour)

    def test_handoff_age_counts_from_the_time_sent(self):
        d = self.draft(FC, "--type", "FC-TC", "--work", "REQ-012", "--topic", "ร่างค้างห้าวัน")
        self.clock = "2026-12-06T10:00"
        self.run_ns("handoff", "send", d, email=FC, ok=0)
        self.assertTrue(d.startswith("20261201-0900_"))
        self.assertIn("[รอรับ | 0 วัน] " + d, self.run_ns("inbox", email=TC, ok=0).stdout)
        r = self.run_ns("board", ok=0)
        self.assertIn("รอรับเกิน 3 วัน 0", r.stdout)
        board = (self.proj / "_claude" / "BOARD.md").read_text(encoding="utf-8")
        self.assertIn("| รอรับ | 0 |", board)
        self.assertIn("| รอรับ | 2026-12-06 | 1 |", board)
        self.assertNotIn("รอรับเกิน 3 วัน:", board)
        self.assertNotIn("รอรับเกิน", self.run_ns("start", email=TC, ok=0).stdout.split("คำเตือน:")[-1])
        self.clock = "2026-12-10T10:00"
        self.assertIn("[รอรับ | 4 วัน]", self.run_ns("inbox", email=TC, ok=0).stdout)
        self.assertIn("รอรับเกิน 3 วัน 1", self.run_ns("board", ok=0).stdout)
        # an old file without a time in its date line falls back to the time in its name
        old = "20261203-0800_FONถึงDEV_REQ-077_ไฟล์รุ่นเก่า.md"
        (self.hdir() / old).write_text("# เก่า\n\n- **สถานะ:** รอรับ\n- **ประเภท:** GENERAL\n- **วันที่:** -\n", encoding="utf-8")
        self.assertIn("[รอรับ | 7 วัน] " + old, self.run_ns("inbox", email=DEV, ok=0).stdout)

    def test_same_second_order_is_the_same_everywhere(self):
        self.new_work()
        # two gate handoffs sent in the same second, names sorting against the pipeline (DAN before FON)
        self.clock = "2026-12-07T10:00:05"
        a, _ = self.new_handoff(FC, "--type", "FC-TC", "--work", "REQ-012", "--topic", "Spec พร้อม")
        b, _ = self.new_handoff(DEV, "--type", "DEV-FC", "--work", "REQ-012", "--topic", "พร้อมทดสอบ")
        c, _ = self.new_handoff(DEV, "--type", "DEV-FC", "--work", "REQ-012", "--topic", "ก รอบแก้")
        self.assertLess(b, a)
        self.run_ns("handoff", "reply", "--to-file", c, "--status", "รับแล้ว", "--note", "รับ", "--send", email=FC, ok=0)
        d = self.dash_data()["works"][0]
        # time, then kind (pipeline order, reply last), then sender, receiver, work, topic
        self.assertEqual([(h["type"], h["topic"]) for h in d["handoffs"]],
                         [("FC-TC", "Spec พร้อม"), ("DEV-FC", "ก รอบแก้"), ("DEV-FC", "พร้อมทดสอบ"), ("REPLY", "ตอบ ก รอบแก้")])
        self.assertEqual(len({h["at"] for h in d["handoffs"]}), 1)
        self.assertEqual(d["stage"], "FC_TEST")
        with self.inproc():
            ns = self.ns()
            items = ns.load_handoffs(self.proj)[0]
            keys = [ns.event_key(h) for h in items]
            self.assertEqual(len(set(keys)), len(keys))
            self.assertEqual([h["name"] for h in sorted(reversed(items), key=ns.event_key)],
                             [h["name"] for h in sorted(items, key=ns.event_key)])
            self.assertEqual(keys[0][1], ns.KIND_ORDER[items[0]["type"]])
        board = (self.proj / "_claude" / "BOARD.md")
        self.run_ns("board", ok=0)
        self.assertIn("| REQ-012 | DEV-FC ", board.read_text(encoding="utf-8"))

    # ---- the page in the browser

    def big_project(self, works=100, per_work=5, history=40):
        """100 work IDs and 500 issues, written as the event files three people would have left."""
        at = lambda n: "2026-11-20T09:%02d:%02d+07:00" % (n // 60, n % 60)
        for n in range(1, works + 1):
            wid, k_at = "REQ-%03d" % n, 0
            rows = {"FON": [], "DAN": []}

            def add(by, kind, **payload):
                nonlocal k_at
                k_at += 1
                rows[by].append(dict({"v": 1, "id": "%s-%d" % (wid, k_at), "at": at(k_at), "by": by, "agent": "claude",
                                      "work": wid, "kind": kind}, **payload))
                return rows[by][-1]["id"]
            add("FON", "work.create", title="งานที่ %d" % n, module="AR", type="", priority="", owner="", due="2026-12-%02d" % (n % 28 + 1))
            for k in range(1, per_work + 1):
                key = add("FON", "issue.add", issue="%s-FON-%02d" % (wid, k), type=("bug", "question", "task", "risk")[k % 4],
                          title="เรื่อง %d ของงาน %d" % (k, n), detail="", assignee=("DEV", "TEE", "DAN", "")[k % 4],
                          due="2026-12-%02d" % ((n + k) % 28 + 1), severity="medium", source="")
                st = ("open", "doing", "blocked", "closed")[(n + k) % 4]
                if st == "closed":
                    add("FON", "issue.close", ref=key, issue="x", resolution="เสร็จ")
                elif st != "open":
                    add("DAN", "issue.update", ref=key, issue="x", set={"status": st})
            while k_at < history:
                add("DAN", "work.note", text="รายการ %d" % k_at)
            d = self.tdir() / wid
            d.mkdir(parents=True)
            for by, evs in rows.items():
                (d / (by + ".jsonl")).write_text("".join(json.dumps(e, ensure_ascii=False) + "\n" for e in evs), encoding="utf-8")

    def browser(self, part="", width=1440, proj=None, locale=None, init=""):
        """A page of headless Chromium on the dashboard, with the clock of the browser fixed at 2026-12-10 09:00
        and window.print replaced by a counter. Skips the test when there is no browser."""
        import contextlib

        @contextlib.contextmanager
        def cm():
            try:
                from playwright.sync_api import sync_playwright
            except ImportError:
                self.skipTest("page generated and checked; no browser here")
            with sync_playwright() as p:
                try:
                    b = p.chromium.launch()
                except Exception as e:   # noqa: BLE001
                    self.skipTest("browser not available: %s" % e)
                pg = b.new_page(viewport={"width": width, "height": 900}, locale=locale)
                pg.errors = []
                pg.on("pageerror", lambda e: pg.errors.append(str(e)))
                pg.add_init_script("Date = class extends Date { constructor(...a) { a.length ? super(...a) : super(2026, 11, 10, 9, 0); } };"
                                   "window.print = function () { window.__printed = (window.__printed || 0) + 1; };" + init)
                pg.base = ((proj or self.proj) / "_claude" / "DASHBOARD.html").as_uri()
                # the view has changed when the address, the view in the document and the focus all say so
                pg.at = lambda part, vid, head=None: pg.wait_for_function(
                    "([h, v, f]) => location.hash === h && document.querySelector('.view').id === v && document.activeElement.id === f",
                    arg=[part, vid, head or vid + "-h"])
                pg.goto(pg.base + part)
                try:
                    yield pg
                finally:
                    b.close()
        return cm()

    def test_page_for_100_works_and_500_issues_stays_small(self):
        # 0.7.0 rewrote this test: the page is four views and a work view now, one of them in the document at a time
        self.big_project()
        r = self.run_ns("dashboard", ok=0)
        self.assertIn("งานที่ติดตาม 100 รหัสงาน", r.stdout)
        self.assertNotIn("คำเตือน", r.stdout)
        text = self.dash()
        d = self.dash_data()
        self.assertEqual((len(d["works"]), sum(len(w["issues"]) for w in d["works"]), d["warnings"]), (100, 500, []))
        self.assertEqual(sum(i["status"] != "closed" for w in d["works"] for i in w["issues"]), 375)
        self.assertTrue(all(len(w["history"]) == 40 for w in d["works"]))
        # generator side: Python writes data only, never a row; every table row is made in the browser
        shell = text.split('id="nsteam-data"')[0]
        self.assertEqual((shell.count("<tr"), shell.count("<table"), shell.count("<details"), shell.count("<svg")), (0, 0, 0, 0))
        self.assertLess(len(text.encode("utf-8")), 3_000_000)
        js = text.rsplit("<script>", 1)[1]
        for mark in ("function viewWork(root, p)", "function parseHash(raw)", "rows.slice(0, shown)",    # one view, batches
                     'timer = setTimeout(function () { setP("q", q.value);',                               # debounce
                     'document.addEventListener("visibilitychange", wake)', "part(R.view, R.p)"):
            self.assertIn(mark, js)
        with self.browser() as pg:
            count = lambda sel: pg.evaluate("s => document.querySelectorAll(s).length", sel)
            ev = pg.evaluate
            # first paint: the document is parsed and the open view is drawn in well under a second
            self.assertLess(ev("performance.getEntriesByType('navigation')[0].domContentLoadedEventEnd"), 1000)
            self.assertEqual((count(".view"), ev("document.querySelector('#tabs [aria-current=page]').textContent")), (1, "ภาพรวม"))
            self.assertEqual(count("figure.chart svg"), 4)
            self.assertLess(count("#app *"), 6000)
            # every view is drawn on its own, quickly, and stays small
            for part, most in (("#works", 110), ("#issues", 110), ("#team", 5), ("#overview", 10)):
                ms = ev("""h => new Promise(done => { const t = performance.now();
                           window.addEventListener('hashchange', () => setTimeout(() => done(performance.now() - t), 0), {once: true});
                           location.hash = h; })""", part)
                self.assertLess(ms, 400, "no wait and no jank when the view changes: %s" % part)
                self.assertEqual((count(".view"), ev("document.querySelector('.view').id")), (1, part[1:]))
                self.assertLess(count("#app tr"), most)
                self.assertLess(count("#app *"), 6000)
                self.assertEqual(ev("document.activeElement.id"), part[1:] + "-h", "the focus moves to the heading of the view")
            # a deep link opens one work item as a view of its own and puts the focus on its heading
            for part in ("#REQ-042", "#w-REQ-042"):
                pg.goto(pg.base + part)
                self.assertEqual((count(".view"), ev("document.querySelector('.view').id"), ev("document.activeElement.id")), (1, "work", "work-h"))
                self.assertIn("REQ-042", pg.inner_text("#work-h"))
            self.assertEqual(ev("document.querySelector('#tabs [aria-current=page]').textContent"), "งาน")
            self.assertEqual(count("#w-history tbody tr"), 20, "the latest 20, the rest waits for its own click")
            pg.focus("#w-history .more")
            pg.keyboard.press("Enter")
            self.assertEqual((count("#w-history tbody tr"), count("#w-history .more")), (40, 0))
            self.assertTrue(ev("document.activeElement === document.querySelectorAll('#w-history tbody tr')[20].cells[0]"))
            self.assertTrue(ev("location.hash").endswith("?hist=all"))
            # due filters: 0 to 7 days ahead, and closed issues stay out even when they are shown
            pg.goto(pg.base + "#issues")
            pg.check("#f-closed")
            for value, lo, hi in (("week", 0, 7), ("overdue", -99, -1)):
                pg.select_option("#f-due", value)
                want = sum(1 for w in d["works"] for i in w["issues"] if i["status"] != "closed"
                           and lo <= int(i["due"][8:]) - 10 <= hi)
                line = pg.inner_text("#issues .count")
                self.assertTrue(line.startswith("พบ %d จาก 500 รายการ | แสดงแล้ว %d | ในผลที่พบ: เปิดอยู่ %d " % (
                    want, min(want, 100), want)), line)
            self.assertEqual(ev("location.hash"), "#issues?closed=1&due=overdue", "the address follows the filters")
            pg.select_option("#f-due", "")
            pg.select_option("#f-status", "blocked")
            blocked = sum(1 for w in d["works"] for i in w["issues"] if i["status"] == "blocked")
            self.assertIn("| ติดขัด %d |" % blocked, pg.inner_text("#issues .count"))
            # the totals open the filtered list
            pg.goto(pg.base)
            pg.click("#kpi [data-kpi=overdue] .kpi__main")
            pg.at("#issues?due=overdue", "issues")
            self.assertEqual((ev("location.hash"), ev("document.getElementById('f-due').value")), ("#issues?due=overdue", "overdue"))
            self.assertEqual(ev("document.activeElement.id"), "issues-h")
            # every table has a caption, every scroll region its own name
            for part in ("#overview", "#works", "#issues?group=work", "#team", "#REQ-001"):
                pg.goto(pg.base + part)
                names = ev("Array.from(document.querySelectorAll('.scroll')).map(e => e.getAttribute('aria-label'))")
                self.assertEqual(len(names), len(set(names)), part)
                self.assertEqual(ev("Array.from(document.querySelectorAll('table')).filter(t => !t.caption || !t.caption.textContent.trim()).length"), 0)
            self.assertEqual(pg.errors, [])

    def test_page_contrast_captions_and_skip_link(self):
        text = (SKILL / "templates" / "dashboard.html").read_text(encoding="utf-8")
        css = text.split("<style>")[1].split("</style>")[0]
        var = dict(re.findall(r"--([a-z0-9-]+):(#[0-9a-f]{6})", css))

        def lum(hexa):
            ch = [int(hexa[i:i + 2], 16) / 255 for i in (1, 3, 5)]
            ch = [c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in ch]
            return 0.2126 * ch[0] + 0.7152 * ch[1] + 0.0722 * ch[2]

        def ratio(a, b):
            hi, lo = sorted((lum(var[a]), lum(var[b])), reverse=True)
            return (hi + 0.05) / (lo + 0.05)
        inks = set(re.findall(r"(?<![-a-z])color:var\(--([a-z0-9-]+)\)", css)) - {"paper"}
        grounds = ("paper", "surface", "surface-2", "now-soft", "past-soft", "stop-soft", "hold-soft")
        self.assertTrue({"ink", "ink-2", "ink-3", "now", "stop", "hold", "past-ink"} <= inks, inks)
        self.assertFalse(inks & {"past", "rule", "rule-strong", "brand-teal"}, "these are for lines and fills, not for text")
        low = ["%s on %s %.2f" % (i, g, ratio(i, g)) for i in sorted(inks) for g in grounds if ratio(i, g) < 4.5]
        self.assertEqual(low, [], "every text colour reaches 4.5:1 on every surface of the page")
        self.assertGreaterEqual(ratio("paper", "ink"), 4.5)      # skip link, pressed chip, hovered button
        self.assertIn('<a class="skip" href="#app">', text)
        self.assertIn('<main class="shell" id="app" tabindex="-1">', text)
        self.assertLess(text.index('class="skip"'), text.index("<header"))
        js = text.rsplit("<script>", 1)[1]
        self.assertNotRegex(js, r'\btable\(""')
        self.assertIn('h("caption", {class: "vh", text: caption})', js)
        self.assertNotIn("ผ่านแล้ว", text)
        # overdue is "needs attention" (amber), not the brick that the iCE design system keeps for prohibitions
        self.assertIn(".over{color:var(--hold);", css)
        self.assertIn(".tag--over{border-color:var(--hold);color:var(--paper);background:var(--hold)}", css)
        self.assertGreaterEqual(ratio("paper", "hold"), 4.5)
        self.assertIn('over: ["เกินกำหนด", "tag tag--over"]', js)
        self.assertNotRegex(css, r"\.(over|is-over|tag--over)[^{]*\{[^}]*--stop")
        self.assertNotIn("is-stop", text)
        self.assertIn("ภาพของไฟล์ที่ซิงก์มาถึงเครื่องที่สร้างหน้า ณ เวลาที่สร้าง", text)
        self.assertIn("head.focus(", js)
        for gone in ("track merge", "track sync", "stage_stale", "รอรวม"):
            self.assertNotIn(gone, text)

    def test_untracked_and_unreadable_work_keep_their_handoffs_in_the_queue(self):
        from unittest import mock
        self.new_work()
        self.new_handoff(FC, "--type", "FC-TC", "--work", "REQ-012", "--topic", "Spec พร้อม")
        self.new_handoff(FC, "--type", "FC-TC", "--work", "REQ-050", "--topic", "ยังไม่ติดตาม")
        with self.inproc():
            ns = self.ns()
            real_scan = os.scandir

            def scan(d):
                if Path(d).name == "REQ-012":
                    raise OSError(5, "Input/output error")
                return real_scan(d)
            with mock.patch.object(ns.os, "scandir", scan):
                rc, out, _ = self.call(ns, "dashboard")
        self.assertEqual(rc, 0, out)
        d = self.dash_data()
        self.assertEqual((d["works"], [u["id"] for u in d["untracked"]]), ([], ["REQ-050"]))
        self.assertEqual([(b["id"], b["handoffs"]) for b in d["broken"]], [("REQ-012", 1)])
        self.assertEqual((d["broken"][0]["list"][0]["status"], d["broken"][0]["list"][0]["to"]), ("รอรับ", "TC"))
        self.assertTrue(any("_claude/tracker/REQ-012/" in x for x in d["warnings"]))
        try:
            from playwright.sync_api import sync_playwright
        except ImportError:
            return
        with sync_playwright() as p:
            try:
                b = p.chromium.launch()
            except Exception:   # noqa: BLE001
                return
            pg = b.new_page()
            pg.goto((self.proj / "_claude" / "DASHBOARD.html").as_uri())
            rows = pg.evaluate("Array.from(document.querySelectorAll('#today tbody tr')).map(r => r.innerText)")
            self.assertEqual(len(rows), 2)
            self.assertEqual(sum("อ่านข้อมูลติดตามไม่ได้" in r and "REQ-012" in r for r in rows), 1)
            self.assertEqual(sum("ยังไม่ถูกติดตาม" in r and "REQ-050" in r for r in rows), 1)
            b.close()

    def test_paging_print_and_zero_totals_in_the_browser(self):
        # 0.7.0 rewrote this test: the same behaviour, reached through the views
        self.big_project()
        self.run_ns("dashboard", ok=0)
        js = self.dash().rsplit("<script>", 1)[1]
        for mark in ('"พบ " + rows.length + " จาก " + issues.length + " รายการ | แสดงแล้ว " + shown', "focusRow(body.rows[at])",
                     'window.addEventListener("beforeprint", function () { allRows(true); });', "KIND_NONE[S.todo]",
                     "focusRow(t.tBodies[0].rows[TODAY_ROWS]);\n          moreTodo.parentNode.removeChild(moreTodo);"):
            self.assertIn(mark, js)
        self.assertNotIn('S.todo = waiting.length ? "wait" : ""', js)
        with self.browser("#issues") as pg:
            ev = pg.evaluate
            found = 375      # open issues of 500
            line = lambda: pg.inner_text("#issues .count")
            rows = lambda: ev("document.querySelectorAll('#issues tbody tr').length")
            self.assertTrue(line().startswith("พบ %d จาก 500 รายการ | แสดงแล้ว 100 |" % found), line())
            self.assertEqual(rows(), 100)
            # show more: rows are added, the count says so, the focus is on the first new row
            pg.focus("#issues .more")
            pg.keyboard.press("Enter")
            self.assertEqual(rows(), 200)
            self.assertTrue(line().startswith("พบ %d จาก 500 รายการ | แสดงแล้ว 200 |" % found), line())
            self.assertTrue(ev("document.activeElement === document.querySelectorAll('#issues tbody tr')[100].cells[0]"))
            self.assertEqual(pg.inner_text("#issues .more"), "แสดงอีก 100 รายการ")
            for _ in range(2):
                pg.focus("#issues .more")
                pg.keyboard.press("Enter")
            self.assertEqual((rows(), ev("document.querySelectorAll('#issues .more').length")), (found, 0))
            self.assertTrue(ev("document.activeElement === document.querySelectorAll('#issues tbody tr')[300].cells[0]"),
                            "the button is gone, the focus is not lost with it")
            self.assertTrue(line().startswith("พบ %d จาก 500 รายการ | แสดงแล้ว %d |" % (found, found)), line())
            # print: every matching row, not the loaded page; back to the page afterwards
            pg.goto(pg.base + "#issues")
            pg.select_option("#f-status", "open")
            pg.fill("#f-q", "ของงาน")
            pg.wait_for_function("document.querySelector('#issues .count').innerText.indexOf('แสดงแล้ว 100 ') > 0 && location.hash.indexOf('q=') > 0")
            n = int(re.match(r"พบ (\d+) ", line()).group(1))
            self.assertGreater(n, 100)
            self.assertEqual((rows(), ev("document.querySelectorAll('.more').length")), (100, 1))
            ev("window.dispatchEvent(new Event('beforeprint'))")
            self.assertEqual((rows(), ev("document.querySelectorAll('.more').length")), (n, 0))
            self.assertIn("แสดงแล้ว %d |" % n, line())
            ev("window.dispatchEvent(new Event('afterprint'))")
            self.assertEqual(rows(), 100)
            self.assertEqual((ev("document.getElementById('f-q').value"), ev("document.getElementById('f-status').value")), ("ของงาน", "open"),
                             "filters survive printing")
            # an issue filter that matches nothing says so and leads back
            pg.select_option("#f-severity", "critical")
            self.assertTrue(line().startswith("พบ 0 จาก 500 รายการ | แสดงแล้ว 0 |"), line())
            pg.click("#issues .empty button")
            self.assertEqual((rows(), ev("document.getElementById('f-severity').value"), ev("location.hash")), (100, "", "#issues"))
            # the list of things to chase: 5 rows, then the same table grows, the focus is on its first new row
            pg.goto(pg.base)
            trows = lambda: ev("document.querySelectorAll('#today tbody tr').length")
            self.assertEqual(trows(), 5)
            ev("window.__firstRow = document.querySelector('#today tbody tr')")
            self.assertTrue(pg.inner_text("#today .more").startswith("ดูทั้งหมด "))
            pg.focus("#today .more")
            pg.keyboard.press("Enter")
            self.assertGreater(trows(), 5)
            self.assertTrue(ev("document.activeElement === document.querySelectorAll('#today tbody tr')[5].cells[0]"),
                            "focus moved to the first new row before the button was removed")
            self.assertTrue(ev("window.__firstRow === document.querySelector('#today tbody tr')"), "the rows that were there stay")
            self.assertEqual(ev("document.querySelectorAll('#today .more').length"), 0)
            pg.click("#today .chip >> nth=0")       # back to the short list
            self.assertEqual(trows(), 5)
            ev("window.dispatchEvent(new Event('beforeprint'))")
            self.assertGreater(trows(), 5)
            ev("window.dispatchEvent(new Event('afterprint'))")
            self.assertEqual(trows(), 5)
            # a total of zero opens its own empty list, not the whole chase list
            link = pg.locator("#kpi [data-kpi=wait] .kpi__main")
            self.assertEqual(link.get_attribute("aria-label"), "Handoff รอรับ 0 เปิดรายการ")
            link.click()
            pg.at("#overview?all=1&todo=wait", "overview")      # revision 2: the focus is on the heading of the view, as everywhere
            self.assertEqual(trows(), 0)
            self.assertIn("ไม่มี Handoff ที่รอรับ", pg.inner_text("#today .empty"))
            self.assertEqual(re.sub(r"\s+", "", pg.inner_text("#today .chip[aria-pressed=true]")), "รอรับHandoff0")
            self.assertEqual(ev("document.activeElement.id"), "overview-h")
            pg.click("#today .empty button")
            self.assertEqual(trows(), 5)
            self.assertTrue(pg.inner_text("#today .chip[aria-pressed=true]").startswith("ทั้งหมด"))
            self.assertEqual(pg.errors, [])

    # ---- 0.7.0: views, graphics, drill-down

    def test_070_derived_fields_are_fixed_for_a_given_now(self):
        self.new_work()                                                                   # 2026-12-01
        self.run_ns("track", "issue", "add", "REQ-012", "--type", "bug", "--title", "หนึ่ง", ok=0)
        self.run_ns("track", "issue", "add", "REQ-012", "--type", "task", "--title", "สอง", ok=0)
        self.clock = "2026-12-03T10:00"
        self.run_ns("track", "issue", "add", "REQ-012", "--type", "risk", "--title", "สาม", ok=0)
        self.clock = "2026-12-04T10:00"
        self.new_handoff(FC, "--type", "FC-TC", "--work", "REQ-012", "--topic", "Spec พร้อม")
        self.clock = "2026-12-05T10:00"
        self.run_ns("track", "issue", "close", "REQ-012-FON-01", "--resolution", "แก้แล้ว", ok=0)
        self.run_ns("track", "issue", "close", "REQ-012-FON-02", "--resolution", "แก้แล้ว", ok=0)
        self.clock = "2026-12-06T10:00"
        self.run_ns("track", "issue", "reopen", "REQ-012-FON-02", ok=0)
        self.clock = "2026-12-10T09:00"
        self.run_ns("dashboard", ok=0)
        d = self.dash_data()
        t = d["trend"]
        self.assertEqual((d["schema"], t["asof"], len(t["weeks"]), t["open_asof"], t["open_7d_ago"]), (3, "2026-12-10", 8, 2, 3))
        # revision 2: both issues were closed in this week; that one of them was opened again later does not undo it
        self.assertEqual(t["weeks"][-1], {"from": "2026-12-04", "to": "2026-12-10", "opened": 0, "closed": 2})
        self.assertEqual(t["weeks"][-2], {"from": "2026-11-27", "to": "2026-12-03", "opened": 3, "closed": 0})
        self.assertEqual([(k["opened"], k["closed"]) for k in t["weeks"][:-2]], [(0, 0)] * 6)
        self.assertEqual([k["from"] for k in t["weeks"]][0], "2026-10-16")
        self.assertEqual(d["works"][0]["stage_log"], [
            {"stage": "FC_SPEC", "pos": 1, "from": "2026-12-01", "to": "2026-12-04", "days": 3},
            {"stage": "TC_DESIGN", "pos": 2, "from": "2026-12-04", "to": "", "days": None}])
        with self.inproc():
            ns = self.ns()
            # the same now gives the same data; another day moves only the weekly figures; asof pins them
            self.assertEqual(ns.build_dashboard_data(self.proj), d)
            ns.forget(self.proj)
            old = ns.build_dashboard_data(self.proj, asof="2026-12-03")
            self.assertEqual((old["trend"]["asof"], old["trend"]["open_asof"], old["trend"]["open_7d_ago"], old["trend"]["weeks"][-1]["opened"]),
                             ("2026-12-03", 3, 0, 3))
            self.assertEqual({k: v for k, v in old.items() if k != "trend"}, {k: v for k, v in d.items() if k != "trend"})
            # the two functions on their own
            self.assertEqual(ns.stage_log([("FC_SPEC", "2026-11-01"), ("TC_DESIGN", "2026-11-04"), ("TC_DESIGN", "2026-11-06"),
                                           ("DEV_BUILD", "2026-11-03"), ("HOLD", "")]),
                             [{"stage": "FC_SPEC", "pos": 1, "from": "2026-11-01", "to": "2026-11-04", "days": 3},
                              {"stage": "TC_DESIGN", "pos": 2, "from": "2026-11-04", "to": "2026-11-03", "days": 0},
                              {"stage": "DEV_BUILD", "pos": 3, "from": "2026-11-03", "to": "", "days": 0},
                              {"stage": "HOLD", "pos": 0, "from": "", "to": "", "days": None}])
            import datetime
            self.assertEqual(ns.issue_trend([], datetime.date(2026, 12, 10), 2),
                             {"asof": "2026-12-10", "weeks": [{"from": "2026-11-27", "to": "2026-12-03", "opened": 0, "closed": 0},
                                                              {"from": "2026-12-04", "to": "2026-12-10", "opened": 0, "closed": 0}],
                              "open_asof": 0, "open_7d_ago": 0})
        # the PM puts the work on hold: the stay that was open is closed, the hold is the last entry
        self.clock = "2026-12-11T09:00"
        self.run_ns("track", "stage", "REQ-012", "--set", "HOLD", email=PM, ok=0)
        log = self.work()["stage_log"]
        self.assertEqual([(e["stage"], e["from"], e["days"]) for e in log],
                         [("FC_SPEC", "2026-12-01", 3), ("TC_DESIGN", "2026-12-04", 7), ("HOLD", "2026-12-11", None)])
        # tools/pilot.py check reads the page again with the day the page was built on
        pilot = (SKILL / "tools" / "pilot.py").read_text(encoding="utf-8")
        self.assertIn('n.build_dashboard_data(project, asof=(data.get("trend") or {}).get("asof"))', pilot)

    def test_070_hash_routes_and_history(self):
        self.big_project()
        self.run_ns("dashboard", ok=0)
        with self.browser() as pg:
            ev = pg.evaluate
            view = lambda: ev("[document.querySelectorAll('.view').length, document.querySelector('.view').id, "
                              "(document.querySelector('#tabs [aria-current=page]') || {}).textContent, document.activeElement.id]")
            self.assertEqual(view()[:3], [1, "overview", "ภาพรวม"])
            self.assertEqual(ev("document.querySelectorAll('#tabs a[aria-current]').length"), 1)
            for part, vid, tab in (("#works", "works", "งาน"), ("#issues", "issues", "Issue"), ("#team", "team", "ทีม"),
                                   ("#overview", "overview", "ภาพรวม"), ("#REQ-007", "work", "งาน")):
                pg.goto(pg.base + part)
                self.assertEqual(view(), [1, vid, tab, vid + "-h"])
            self.assertIn("REQ-007 |", pg.title())
            # a link with a filter opens that view with that filter
            pg.goto(pg.base + "#issues?type=bug&due=overdue")
            want = sum(1 for w in self.dash_data()["works"] for i in w["issues"]
                       if i["status"] != "closed" and i["type"] == "bug" and int(i["due"][8:]) < 10)
            self.assertEqual((ev("document.getElementById('f-type').value"), ev("document.getElementById('f-due').value")), ("bug", "overdue"))
            self.assertTrue(pg.inner_text("#issues .count").startswith("พบ %d จาก 500 รายการ" % want))
            self.assertGreater(want, 0)
            # the tabs are links: the keyboard alone moves between the views, back and forward follow
            pg.goto(pg.base)
            pg.focus("#tabs a[data-view=works]")
            pg.keyboard.press("Enter")
            pg.at("#works", "works")
            self.assertEqual(view(), [1, "works", "งาน", "works-h"])
            pg.click("#works tbody tr >> nth=2 >> a.id")
            pg.at("#REQ-003", "work")
            self.assertEqual(view(), [1, "work", "งาน", "work-h"])
            pg.click("#work .back")                # the back control is the browser's back when the reader came from inside
            pg.at("#works", "works")
            self.assertEqual(view()[1], "works")
            pg.go_back()
            pg.at("", "overview")
            self.assertEqual(view()[1], "overview")
            pg.go_forward()
            pg.at("#works", "works")
            self.assertEqual(view()[1], "works")
            # a filter that is changed inside a view writes the address without adding a step to the history
            n = ev("history.length")
            ev("window.__head = document.getElementById('works-h')")
            pg.select_option("#w-f", "over")
            self.assertEqual((ev("location.hash"), ev("history.length"), ev("window.__head === document.getElementById('works-h')")),
                             ("#works?f=over", n, True), "the view is not drawn again: the control that was used stays where it is")
            # an address that names nothing opens the overview and says so
            pg.goto(pg.base + "#REQ-999")
            self.assertEqual(view()[1], "overview")
            self.assertIn('ไม่พบส่วนหรือรหัสงาน "REQ-999"', pg.inner_text("#overview"))
            # the skip link moves the focus and leaves the view alone
            pg.goto(pg.base + "#team")
            pg.focus(".skip")
            pg.keyboard.press("Enter")
            self.assertEqual((view()[1], ev("document.activeElement.id"), ev("location.hash")), ("team", "app", "#team"))
            self.assertEqual(pg.errors, [])

    def test_070_every_mark_drills_down(self):
        self.big_project()
        self.run_ns("dashboard", ok=0)
        d = self.dash_data()
        opened = [i for w in d["works"] for i in w["issues"] if i["status"] != "closed"]
        with self.browser() as pg:
            ev = pg.evaluate
            line = lambda: pg.inner_text("#issues .count")
            # the five figures: each is a link, each says what it opens
            got = ev("Array.from(document.querySelectorAll('#kpi li')).map(li => [li.dataset.kpi, li.querySelector('.kpi__value').textContent, li.querySelector('.kpi__main').getAttribute('href')])")
            over = sum(1 for i in opened if int(i["due"][8:]) < 10)
            self.assertEqual(got, [["works", "100", "#works"], ["open", "375", "#issues"], ["overdue", str(over), "#issues?due=overdue"],
                                   ["wait", "0", "#overview?all=1&todo=wait"], ["done", "0", "#works?stage=8"]])
            # the page was built on 2026-12-01; at the end of 2026-11-24 the same 375 were open, and the page names that day
            self.assertEqual((d["trend"]["asof"], d["trend"]["open_7d_ago"], pg.inner_text("#kpi-delta").strip()), ("2026-12-01", 375, "0"))
            self.assertIn("เท่ากับสิ้นวันที่ 24 พ.ย. 69", pg.inner_text("#kpi [data-kpi=open]"))
            self.assertEqual(pg.get_attribute("#kpi [data-kpi=open] .kpi__sub time", "datetime"), "2026-11-24")
            # every chart: a title, a sentence, numbers, a table on request, and marks that are links
            figs = ev("""Array.from(document.querySelectorAll('figure.chart')).map(f => [f.id, f.querySelector('h3').textContent.length > 0,
                         f.querySelector('.chart__sum').textContent.length > 20, f.querySelector('svg').getAttribute('aria-label').length > 0,
                         f.querySelectorAll('svg a[href]').length, f.querySelectorAll('svg text').length, f.querySelectorAll('table').length])""")
            self.assertEqual([f[0] for f in figs], ["c-stage", "c-week", "c-due", "c-load"])
            for f in figs:
                self.assertEqual(f[1:4], [True, True, True], f)
                self.assertGreater(f[4], 1, f)
                self.assertGreater(f[5], 4, f)
                self.assertEqual(f[6], 0, "the table is built when it is asked for")
            self.assertEqual(ev("document.querySelectorAll('#app svg circle, #app svg [d*=\" A\"]').length"), 0, "no pie, no donut")
            pg.click("#c-due .linkbtn")
            cells = ev("Array.from(document.querySelectorAll('#c-due table tbody tr')).map(r => Array.from(r.cells).map(c => c.textContent))")
            self.assertEqual([c[0] for c in cells], ["Bug", "คำถาม", "งาน", "ความเสี่ยง"])
            self.assertEqual(sum(int(c[-1]) for c in cells), 375)
            self.assertEqual((ev("document.querySelector('#c-due .linkbtn').getAttribute('aria-expanded')"), pg.inner_text("#c-due .linkbtn")), ("true", "ซ่อนตาราง"))
            # type x due: the segment opens exactly the issues it counts
            seg = pg.locator("#c-due svg a[href='#issues?due=overdue&type=bug']")
            want = sum(1 for i in opened if i["type"] == "bug" and int(i["due"][8:]) < 10)
            self.assertEqual(seg.get_attribute("data-tip"), str(want))
            seg.focus()
            self.assertEqual(ev("document.getElementById('tip').hidden"), False, "the focus shows what the pointer shows")
            pg.keyboard.press("Enter")
            pg.at("#issues?due=overdue&type=bug", "issues")
            self.assertTrue(line().startswith("พบ %d จาก 500 รายการ" % want), line())
            # the bar under the filters: the filtered set by due date, each part filters
            pg.goto(pg.base + "#issues?type=task")
            tasks = [i for i in opened if i["type"] == "task"]
            late = sum(1 for i in tasks if int(i["due"][8:]) > 17)
            self.assertIn("ครบกำหนดหลัง 7 วัน %d" % late, pg.inner_text("#issues .duebar__cap"))
            pg.click("#issues .duebar a[data-due=later]")
            self.assertEqual((ev("location.hash"), ev("document.getElementById('f-due').value")), ("#issues?due=later&type=task", "later"))
            self.assertTrue(line().startswith("พบ %d จาก 500 รายการ" % late), line())
            self.assertEqual(ev("document.querySelector('#issues .duebar a[data-due=later]').getAttribute('aria-pressed')"), "true")
            pg.click("#issues .duebar a[data-due=later]")
            self.assertEqual(ev("location.hash"), "#issues?type=task")
            # works per stage, and the weekly columns with their date window
            pg.goto(pg.base)
            pg.click("#c-stage svg a[href='#works?stage=1'] >> nth=0")
            pg.at("#works?stage=1", "works")
            self.assertTrue(pg.inner_text("#works .count").startswith("แสดง 100 จาก 100 งานที่ตรงตัวกรอง"))
            self.assertEqual(ev("document.getElementById('w-stage').value"), "1")
            pg.goto(pg.base)
            hrefs = ev("Array.from(document.querySelectorAll('#c-week svg a')).map(a => a.getAttribute('href'))")
            self.assertEqual(sorted(hrefs), ["#issues?cfrom=2026-11-18&closed=1&cto=2026-11-24", "#issues?closed=1&from=2026-11-18&to=2026-11-24"])
            pg.click("#c-week svg a[href^='#issues?cfrom']")
            pg.at("#issues?cfrom=2026-11-18&closed=1&cto=2026-11-24", "issues")
            self.assertTrue(line().startswith("พบ 125 จาก 500 รายการ"), line())
            self.assertIn("ปิดระหว่าง 18 พ.ย. 69 ถึง 24 พ.ย. 69", pg.inner_text("#f-window"))
            self.assertEqual(ev("Array.from(document.querySelectorAll('#f-window time')).map(t => t.title)"), ["2026-11-18", "2026-11-24"])
            pg.click("#f-window button")
            self.assertEqual((ev("location.hash"), ev("document.querySelectorAll('#f-window').length")), ("#issues?closed=1", 0))
            # workload: the name opens the person, the segment opens the person and the type
            pg.goto(pg.base)
            self.assertEqual(ev("document.querySelectorAll('#c-load svg a[href=\"#issues?assignee=DAN&type=task\"]').length"), 1)
            # grouping: a header per group with its count and its split by type
            pg.goto(pg.base + "#issues?group=assignee")
            heads = ev("Array.from(document.querySelectorAll('#issues tr.grp')).map(r => r.innerText.replace(/\\s+/g, ' ').trim())")
            self.assertGreaterEqual(len(heads), 1)
            self.assertRegex(heads[0], r"\d+ รายการ .*(Bug|คำถาม|งาน|ความเสี่ยง) \d+")
            self.assertEqual(ev("document.querySelectorAll('#issues tr.grp svg').length"), len(heads))
            pg.select_option("#f-group", "work")
            self.assertEqual(ev("location.hash"), "#issues?group=work")
            self.assertEqual(ev("document.querySelector('#issues tr.grp a').getAttribute('href').slice(0, 5)"), "#REQ-")
            self.assertEqual(ev("document.querySelectorAll('#issues thead th').length"), 8, "the work column is the group header now")
            # team: one card per person and per role, most overdue first, the card opens the person's issues
            pg.goto(pg.base + "#team")
            cards = ev("Array.from(document.querySelectorAll('.person')).map(c => [c.dataset.code, +c.querySelectorAll('dd')[2].textContent, c.classList.contains('is-role')])")
            self.assertEqual(sorted(c[0] for c in cards if not c[2]), ["-", "DAN", "FON", "PIM", "TEE"])
            self.assertEqual([c[0] for c in cards if c[2]], ["DEV", "FC"])
            people = [c[1] for c in cards if not c[2]]
            self.assertEqual(people, sorted(people, reverse=True))
            pg.click(".person[data-code=TEE] h3 a")
            pg.at("#issues?assignee=TEE", "issues")
            self.assertEqual(ev("document.getElementById('f-assignee').value"), "TEE")
            self.assertEqual(pg.errors, [])

    def test_070_board_overflow_and_narrow_screen(self):
        self.big_project()
        self.run_ns("dashboard", ok=0)
        with self.browser("#works") as pg:
            ev = pg.evaluate
            self.assertEqual((ev("document.querySelectorAll('#works table').length"), ev("document.querySelectorAll('#board').length")), (1, 0), "the table is the default")
            self.assertEqual(ev("document.querySelectorAll('#works tbody tr .pipe').length"), 100)
            # sort by a column: the header says so, the address keeps it
            pg.click("#works .sort[data-sort=due]")
            self.assertEqual((ev("location.hash"), ev("document.querySelector('#works th[aria-sort]').getAttribute('aria-sort')"),
                              ev("document.activeElement.dataset.sort")), ("#works?sort=due", "ascending", "due"))
            # the eye reads the Thai short date, the order is the order of the ISO dates behind it
            dues = ev("Array.from(document.querySelectorAll('#works tbody tr')).map(r => r.cells[4].querySelector('time').getAttribute('datetime'))")
            self.assertEqual(dues, sorted(dues))
            self.assertRegex(dues[0], r"^2026-12-\d\d$")
            self.assertEqual(ev("(() => { const t = document.querySelector('#works tbody tr').cells[4].querySelector('time'); return [t.textContent, t.title]; })()"),
                             ["1 ธ.ค. 69", "2026-12-01"])
            pg.click("#v-board")
            self.assertEqual((ev("location.hash"), ev("document.activeElement.id"), ev("document.querySelectorAll('#works table').length")),
                             ("#works?sort=due&view=board", "v-board", 0))
            cols = ev("Array.from(document.querySelectorAll('#board .col')).map(c => [c.querySelectorAll('.card').length, c.querySelector('.col__n').textContent, (c.querySelector('.col__more') || {}).textContent || ''])")
            self.assertEqual(len(cols), 8)
            self.assertEqual(cols[0], [8, "100 งาน", "อีก 92 งาน"])
            self.assertEqual([c[0] for c in cols[1:]], [0] * 7)
            card = pg.inner_text("#board .card >> nth=0")
            for word in ("REQ-", "ผู้ถือ", "ส่ง 1 ธ.ค. 69", "Issue เปิด", "เกิน 9 วัน"):
                self.assertIn(word, card)
            # the choice is remembered where the browser allows it, and the address carries it everywhere
            pg.goto(pg.base + "#works")
            if ev("(() => { try { return localStorage.getItem('nsteam-dash-works-view'); } catch (e) { return null; } })()") == "board":
                self.assertEqual(ev("document.querySelectorAll('#board').length"), 1)
            pg.goto(pg.base + "#works?view=board")
            pg.click("#board .col__more")
            pg.at("#works?stage=1&view=table", "works")
            self.assertEqual((ev("document.querySelectorAll('#board').length"), ev("document.getElementById('w-stage').value")), (0, "1"))
            self.assertTrue(pg.inner_text("#works .count").startswith("แสดง 100 จาก 100 งานที่ตรงตัวกรอง"))
            self.assertEqual(pg.errors, [])
        with self.browser("#works?view=board", width=800) as pg:
            ev = pg.evaluate
            self.assertEqual((ev("document.querySelectorAll('#board').length"), ev("document.querySelectorAll('#v-board').length"),
                              ev("document.querySelectorAll('#works table').length")), (0, 0, 1), "below 900px only the table is offered")
            self.assertEqual(pg.errors, [])
        with self.browser(width=390) as pg:
            self.assertLessEqual(pg.evaluate("document.documentElement.scrollWidth"), 390, "nothing is wider than a phone screen")
            self.assertEqual(pg.evaluate("document.querySelectorAll('figure.chart svg').length"), 4)

    def test_070_print_of_one_work_and_of_every_part(self):
        self.big_project()
        self.run_ns("dashboard", ok=0)
        with self.browser("#REQ-042") as pg:
            ev = pg.evaluate
            rows = lambda: ev("document.querySelectorAll('#w-history tbody tr').length")
            self.assertEqual((rows(), ev("document.querySelectorAll('#w-issues tbody tr').length")), (20, 5))
            pg.click("#btn-print-work")
            self.assertEqual(ev("window.__printed"), 1)
            # paper gets the whole of this one work item and nothing else
            ev("window.dispatchEvent(new Event('beforeprint'))")
            self.assertEqual((rows(), ev("document.querySelectorAll('.view').length"), ev("document.querySelectorAll('#w-history .more').length")), (40, 1, 0))
            self.assertEqual(ev("Array.from(document.querySelectorAll('#work .block > h3')).map(h => h.textContent)"),
                             ["ลำดับขั้นของงาน", "Issue ของงานนี้", "Handoff", "เอกสาร และ Script หรือ Object", "ประวัติการเปลี่ยนแปลง"])
            pg.emulate_media(media="print")
            hidden = ev("['.tabs', '.back', '#btn-print', '#work .view__tools'].map(s => getComputedStyle(document.querySelector(s)).display)")
            self.assertEqual(hidden, ["none"] * 4)
            pdf = pg.pdf(format="A4", landscape=True)
            self.assertEqual(pdf[:5], b"%PDF-")
            self.assertGreater(len(pdf), 20000)
            pg.emulate_media(media="screen")
            ev("window.dispatchEvent(new Event('afterprint'))")
            self.assertEqual(rows(), 20)
            # the eight steps: the date each was entered and the days in it; the note says where the dates come from
            rail = ev("Array.from(document.querySelectorAll('#work-rail > li')).map(li => li.innerText.replace(/\\s+/g, ' '))")
            self.assertEqual(len(rail), 8)
            self.assertIn("เข้า 20 พ.ย. 69", rail[0])
            self.assertIn("20 วัน ถึงวันนี้", rail[0])        # 2026-11-20 to the browser's 2026-12-10
            self.assertIn("ขั้นปัจจุบัน", rail[0])
            self.assertEqual([("ยังไม่ถึง" in r, "วัน" in r) for r in rail[1:]], [(True, False)] * 7)
            self.assertEqual(ev("document.querySelectorAll('#work-rail .gantt__track').length"), 1, "a step that was not reached has no bar")
            self.assertEqual(ev("document.querySelector('#work-rail [aria-current=step]').dataset.pos"), "1")
            self.assertIn("วันที่เข้าแต่ละขั้นมาจากวันที่ส่ง Handoff", pg.inner_text("#w-steps"))
            self.assertIn("15 ธ.ค. 69 (อีก 5 วัน)", pg.inner_text("#work-meta"))       # due, with the days left
            self.assertEqual(ev("document.querySelector('#work-meta time').title"), "2026-12-15")
            self.assertEqual(ev("Array.from(document.querySelectorAll('#work-strip dt')).map(e => e.textContent)"), ["เปิดอยู่", "เกินกำหนด", "ปิดแล้ว"])
            # print every part: the four views, one after the other, each with all its rows
            pg.goto(pg.base)
            pg.click("#btn-print-all")
            self.assertEqual(ev("Array.from(document.querySelectorAll('.view')).map(v => v.id)"), ["overview", "works", "issues", "team"])
            self.assertEqual((ev("document.querySelectorAll('#issues tbody tr').length"), ev("document.querySelectorAll('#works tbody tr').length")), (375, 100))
            self.assertEqual(ev("window.__printed"), 1)
            ev("window.dispatchEvent(new Event('afterprint'))")
            self.assertEqual(ev("Array.from(document.querySelectorAll('.view')).map(v => v.id)"), ["overview"])
            self.assertEqual(pg.errors, [])

    # ---- 0.7.0 revision 1: Thai short dates, quieter overdue marks, the proportional stage timeline

    def synth_project(self):
        import importlib.util
        spec = importlib.util.spec_from_file_location("nsteam_synth_tool", SKILL / "tools" / "synth.py")
        synth = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(synth)
        return synth.build(self.tmp / "synth", works=12, issues=40, end="2026-12-07", seed=7)

    def test_070_dates_are_thai_short_and_the_same_in_every_locale(self):
        self.new_work()
        self.run_ns("track", "set", "REQ-012", "--due", "2027-01-02", email=PM, ok=0)
        self.run_ns("dashboard", ok=0)
        want = [["2026-11-10", False, "10 พ.ย. 69"], ["2026-12-31", False, "31 ธ.ค. 69"], ["2027-01-01", False, "1 ม.ค. 70"],
                ["2026-01-05", False, "5 ม.ค. 69"], ["2026-12-07 18:00", False, "7 ธ.ค. 69 18:00"], ["2026-12-07T09:05", False, "7 ธ.ค. 69 09:05"],
                ["2026-11-02", True, "2 พ.ย."], ["2026-12-07 18:00", True, "7 ธ.ค."], ["2056-12-31", False, "31 ธ.ค. 99"],
                ["2057-01-01", False, "1 ม.ค. 00"], ["", False, ""], ["ไม่ทราบ", False, "ไม่ทราบ"], ["2026-13-01", False, "2026-13-01"]]
        months = ["ม.ค.", "ก.พ.", "มี.ค.", "เม.ย.", "พ.ค.", "มิ.ย.", "ก.ค.", "ส.ค.", "ก.ย.", "ต.ค.", "พ.ย.", "ธ.ค."]
        want += [["2026-%02d-09" % (n + 1), False, "9 %s 69" % m] for n, m in enumerate(months)]
        seen = []
        # an English browser, a Thai browser (whose own calendar is Buddhist), and a browser with no Intl at all
        for locale, init in (("en-US", ""), ("th-TH", ""), ("de-DE", "delete window.Intl; Date.prototype.toLocaleDateString = function () { throw new Error('locale'); };")):
            with self.browser("#works", locale=locale, init=init) as pg:
                got = pg.evaluate("rows => rows.map(r => window.nsteamDash.thDate(r[0], r[1]))", want)
                self.assertEqual(got, [w[2] for w in want], locale)
                # on the page: the words for the eye, the ISO date in title and in datetime; the data stays ISO
                cell = pg.evaluate("(() => { const t = document.querySelector('#works tbody tr').cells[4].querySelector('time'); return [t.textContent, t.title, t.getAttribute('datetime')]; })()")
                self.assertEqual(cell, ["2 ม.ค. 70", "2027-01-02", "2027-01-02"])
                seen.append(pg.evaluate("Array.from(document.querySelectorAll('time')).map(t => t.textContent + '=' + t.title)"))
                self.assertEqual(pg.evaluate("document.getElementById('gen').textContent + '|' + document.getElementById('gen').title"), "1 ธ.ค. 69 09:00|2026-12-01 09:00")
                self.assertEqual(pg.inner_text("#mrest time"), "10 ธ.ค. 69")
                # the weekly chart names a week by its first day, in the same short form
                pg.goto(pg.base + "#overview")
                pg.wait_for_selector("#c-week svg")
                weeks = pg.evaluate("Array.from(document.querySelectorAll('#c-week svg text > title')).map(t => [t.parentNode.firstChild.textContent, t.textContent])")
                self.assertEqual(len(weeks), 9)
                self.assertEqual(weeks[0], ["7 ต.ค.", "2026-10-07"])
                self.assertEqual(weeks[-2:], [["25 พ.ย.", "2026-11-25"], ["ถึง 1 ธ.ค.", "2026-12-01"]])
                self.assertEqual(pg.errors, [])
        self.assertEqual(seen[0], seen[1])
        self.assertEqual(seen[0], seen[2])
        self.assertEqual(self.dash_data()["works"][0]["due"], "2027-01-02")
        js = (SKILL / "templates" / "dashboard.html").read_text(encoding="utf-8").rsplit("<script>", 1)[1]
        self.assertEqual(len(re.findall(r"function thDate\(", js)), 1, "one formatter")
        for banned in ("Intl.", "toLocaleDateString", "toLocaleString", "toLocaleTimeString"):
            self.assertNotIn(banned, js)

    def test_070_board_cards_mark_overdue_with_an_edge_and_words_not_a_block(self):
        proj = self.synth_project()
        d = self.dash_data(proj)
        on_board = [w for w in d["works"] if w["stage"] not in ("HOLD", "CANCELLED")]
        late = sorted(w["id"] for w in on_board if w["stage"] != "DONE" and w["due"] and w["due"] < "2026-12-10")
        self.assertTrue(late and len(late) < len(on_board), "the sample has overdue cards and cards that are not")
        with self.browser("#works?view=board", proj=proj) as pg:
            ev = pg.evaluate
            cards = ev("""Array.from(document.querySelectorAll('#board .card')).map(c => { const cs = getComputedStyle(c), due = c.querySelector('.card__due'), l = c.querySelector('.card__late');
                return {id: c.querySelector('.card__id').textContent, over: c.classList.contains('is-over'), edge: cs.borderLeftWidth, edgeColor: cs.borderLeftColor, top: cs.borderTopColor,
                        late: l ? l.textContent : '', dueColor: getComputedStyle(due).color, dueBg: getComputedStyle(due).backgroundColor, text: c.innerText,
                        blocks: c.querySelectorAll('.tag--over').length, time: due.querySelector('time') ? due.querySelector('time').title : ''}; })""")
            self.assertEqual(len(cards), len(on_board))
            self.assertEqual(sorted(c["id"] for c in cards if c["over"]), late)
            amber, rule, clear = "rgb(138, 90, 0)", "rgb(209, 214, 220)", "rgba(0, 0, 0, 0)"
            by = {w["id"]: w for w in d["works"]}
            for c in cards:
                self.assertEqual((c["blocks"], c["dueBg"], c["top"]), (0, clear, rule), c["id"])
                self.assertNotIn("เกินกำหนดส่ง", c["text"])
                if c["over"]:
                    n = (dt.date(2026, 12, 10) - dt.date.fromisoformat(by[c["id"]]["due"])).days
                    self.assertEqual((c["edge"], c["edgeColor"], c["dueColor"], c["late"], c["time"]), ("4px", amber, amber, "เกิน %d วัน" % n, by[c["id"]]["due"]), c["id"])
                else:
                    self.assertEqual((c["edge"], c["edgeColor"], c["late"]), ("1px", rule, ""), c["id"])
                    self.assertNotEqual(c["dueColor"], amber)
            # at 1440 px neither the date nor the words "เกิน N วัน" break in the middle, and the cards line up
            self.assertTrue(ev("Array.from(document.querySelectorAll('#board .card__due > span')).every(e => e.getBoundingClientRect().height < 26 && e.getBoundingClientRect().right <= e.parentNode.getBoundingClientRect().right + 0.5)"))
            self.assertEqual(ev("getComputedStyle(document.querySelector('#board .card__due')).display"), "flex")
            self.assertEqual(ev("new Set(Array.from(document.querySelectorAll('#board .card__id')).map(a => Math.round(a.getBoundingClientRect().left - a.closest('.col').getBoundingClientRect().left))).size"), 1)
            self.assertEqual(pg.errors, [])
        css = (SKILL / "templates" / "dashboard.html").read_text(encoding="utf-8").split("<style>")[1].split("</style>")[0]
        self.assertIn(".card.is-over{border-left:4px solid var(--hold)", css)

    def test_070_team_cards_have_neutral_borders_and_amber_only_on_the_overdue_number(self):
        proj = self.synth_project()
        with self.browser("#team", proj=proj) as pg:
            cards = pg.evaluate("""Array.from(document.querySelectorAll('#people .person')).map(c => { const cs = getComputedStyle(c), w = c.querySelectorAll('.person__nums > div')[2];
                return {cls: c.className, border: [cs.borderTopColor, cs.borderRightColor, cs.borderBottomColor, cs.borderLeftColor, cs.borderTopWidth].join('|'),
                        label: w.querySelector('dt').textContent, n: +w.querySelector('dd').textContent, dt: getComputedStyle(w.querySelector('dt')).color, dd: getComputedStyle(w.querySelector('dd')).color,
                        other: getComputedStyle(c.querySelector('.person__nums dd')).color}; })""")
            self.assertGreater(len(cards), 3)
            self.assertTrue(any(c["n"] for c in cards) and any(not c["n"] for c in cards), "people with and without overdue issues")
            rule, amber, ink = "rgb(209, 214, 220)", "rgb(138, 90, 0)", "rgb(24, 31, 38)"
            for c in cards:
                self.assertEqual((c["cls"], c["border"], c["label"], c["other"]), ("person", "|".join([rule] * 4 + ["1px"]), "เกินกำหนด", ink))
                self.assertEqual((c["dt"] == amber, c["dd"] == amber), (c["n"] > 0, c["n"] > 0))
            self.assertEqual([c["n"] for c in cards], sorted((c["n"] for c in cards), reverse=True), "overdue first")
            self.assertEqual(pg.evaluate("document.querySelectorAll('.person.is-over').length"), 0)
            self.assertEqual(pg.errors, [])
        text = (SKILL / "templates" / "dashboard.html").read_text(encoding="utf-8")
        self.assertNotRegex(text.split("<style>")[1].split("</style>")[0], r"\.person[^{,]*\.is-over")
        self.assertNotIn('"person" + (r.over', text)

    def test_070_stage_timeline_bars_are_as_long_as_the_days(self):
        self.new_work()                                                                   # 2026-12-01
        self.clock = "2026-12-04T10:00"
        self.new_handoff(FC, "--type", "FC-TC", "--work", "REQ-012", "--topic", "Spec พร้อม")
        self.clock = "2026-12-04T15:00"
        self.new_handoff(TC, "--type", "TC-DEV", "--to", "DAN", "--work", "REQ-012", "--topic", "TD พร้อม")
        self.clock = "2026-12-10T09:00"
        self.run_ns("dashboard", ok=0)
        self.assertEqual([(e["stage"], e["from"], e["days"]) for e in self.dash_data()["works"][0]["stage_log"]],
                         [("FC_SPEC", "2026-12-01", 3), ("TC_DESIGN", "2026-12-04", 0), ("DEV_BUILD", "2026-12-04", None)])
        with self.browser("#REQ-012") as pg:                                             # the browser's day is 2026-12-10
            ev = pg.evaluate
            rows = ev("""Array.from(document.querySelectorAll('#work-rail > li')).map(li => { const b = li.querySelector('.gantt__track i'), t = li.querySelector('.gantt__track');
                return {pos: li.dataset.pos, cls: li.className, days: li.dataset.days || '', text: li.innerText.replace(/\\s+/g, ' '),
                        left: b ? b.style.left : '', width: b ? b.style.width : '', px: b ? b.getBoundingClientRect().width : 0, track: t ? t.getBoundingClientRect().width : 0,
                        open: b ? b.classList.contains('is-open') : false, tip: b ? b.title : ''}; })""")
            self.assertEqual([r["pos"] for r in rows], [str(n) for n in range(1, 9)], "one row per step, in step order")
            self.assertEqual([(r["days"], r["left"], r["width"]) for r in rows[:3]],
                             [("3", "0%", "33.333%"), ("0", "33.333%", "0%"), ("6", "33.333%", "66.667%")], "3, 0 and 6 days of 9")
            # on the screen: 6 days are twice as long as 3 days, and a stay of 0 days can still be seen
            self.assertAlmostEqual(rows[2]["px"] / rows[0]["px"], 2.0, delta=0.02)
            self.assertAlmostEqual(rows[0]["px"] / rows[0]["track"], 3 / 9, delta=0.005)
            self.assertEqual(rows[1]["px"], 6)
            self.assertEqual(([r["open"] for r in rows[:3]], rows[2]["cls"], rows[0]["cls"]), ([False, False, True], "is-current", "is-past"))
            for r, words in zip(rows, (("1. Functional Spec", "เข้า 1 ธ.ค. 69", "3 วัน"), ("2. Technical Design", "เข้า 4 ธ.ค. 69", "0 วัน"),
                                       ("3. พัฒนา", "เข้า 4 ธ.ค. 69", "6 วัน ถึงวันนี้", "ขั้นปัจจุบัน"))):
                for word in words:
                    self.assertIn(word, r["text"])
            self.assertEqual(rows[2]["tip"], "4 ธ.ค. 69 ถึง 10 ธ.ค. 69 | 6 วัน")
            for r in rows[3:]:
                self.assertEqual((r["cls"], r["width"], "ยังไม่ถึง" in r["text"], "วัน" in r["text"]), ("is-zero", "", True, False))
            self.assertEqual(pg.inner_text("#work-scale").replace("\n", " "), "เริ่ม 1 ธ.ค. 69 รวม 9 วัน | เส้นแบ่งทุก 1 วัน วันนี้ 10 ธ.ค. 69")
            self.assertIn("วันที่เข้าแต่ละขั้นมาจากวันที่ส่ง Handoff", pg.inner_text("#w-steps"))
            # the same as a table, on request
            self.assertEqual(ev("document.getElementById('work-rail-table').hidden"), True)
            pg.click("#btn-rail-table")
            self.assertEqual((ev("document.getElementById('btn-rail-table').getAttribute('aria-expanded')"), ev("document.activeElement.id")), ("true", "btn-rail-table"))
            tab = ev("Array.from(document.querySelectorAll('#work-rail-table tbody tr')).map(r => Array.from(r.cells).map(c => c.textContent))")
            self.assertEqual(tab[:4], [["1. Functional Spec", "ขั้นก่อนหน้า | มี Handoff", "1 ธ.ค. 69", "3", "1"], ["2. Technical Design", "ขั้นก่อนหน้า | มี Handoff", "4 ธ.ค. 69", "0", "1"],
                                       ["3. พัฒนา", "ขั้นปัจจุบัน", "4 ธ.ค. 69", "6", "1"], ["4. Review", "ยังไม่ถึง", "-", "-", "-"]])
            # paper: the bars keep their fill, the button of the table is not printed
            pg.emulate_media(media="print")
            self.assertEqual(ev("getComputedStyle(document.getElementById('btn-rail-table')).display"), "none")
            self.assertEqual(ev("getComputedStyle(document.querySelector('#work-rail .is-current .gantt__track i')).backgroundColor"), "rgb(30, 102, 164)")
            self.assertEqual(ev("getComputedStyle(document.body).printColorAdjust || getComputedStyle(document.body).webkitPrintColorAdjust"), "exact")
            self.assertEqual(pg.errors, [])

    def test_070_chart_colours_and_page_rules(self):
        text = (SKILL / "templates" / "dashboard.html").read_text(encoding="utf-8")
        css = text.split("<style>")[1].split("</style>")[0]
        js = text.rsplit("<script>", 1)[1]
        var = dict(re.findall(r"--([a-z0-9-]+):(#[0-9a-f]{6})", css))

        def lum(hexa):
            ch = [int(hexa[i:i + 2], 16) / 255 for i in (1, 3, 5)]
            ch = [c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in ch]
            return 0.2126 * ch[0] + 0.7152 * ch[1] + 0.0722 * ch[2]

        def ratio(a, b):
            hi, lo = sorted((lum(a), lum(b)), reverse=True)
            return (hi + 0.05) / (lo + 0.05)
        marks = {k: v for k, v in var.items() if k.startswith("c-") and k != "c-track"}
        self.assertEqual(sorted(marks), ["c-amber", "c-blue", "c-bug", "c-grey", "c-question", "c-risk", "c-task", "c-teal"])
        for k, v in marks.items():
            self.assertGreaterEqual(ratio(v, var["paper"]), 3, "chart mark %s against the page" % k)
            # the number inside a fill is white or ink, whichever the script picks: it reaches 4.5:1
            self.assertGreaterEqual(max(ratio(v, "#ffffff"), ratio(v, var["ink"])), 4.5, k)
            self.assertIn('"%s"' % v, js, "the script draws with the colour the style sheet names: %s" % k)
        # the four issue types are one blue ramp, dark to light; no red anywhere in a chart
        ramp = [lum(var["c-" + t]) for t in ("bug", "question", "task", "risk")]
        self.assertEqual(ramp, sorted(ramp))
        import colorsys
        for v in marks.values():
            hue, sat, _ = colorsys.rgb_to_hsv(*(int(v[i:i + 2], 16) / 255 for i in (1, 3, 5)))
            self.assertFalse(sat > 0.35 and (hue < 20 / 360 or hue > 335 / 360), "red is kept for prohibitions: %s" % v)
        self.assertNotIn(var["stop"], js)
        self.assertNotRegex(css, r"prefers-color-scheme")
        self.assertIn("@media (prefers-reduced-motion:reduce){*{transition:none!important;scroll-behavior:auto!important}}", css)
        self.assertNotRegex(css, r"@keyframes|animation:")
        # tabs are links with aria-current; charts are SVG made by the script; nothing comes from the network
        for mark in ('<li><a href="#overview" data-view="overview">ภาพรวม</a></li>', '<li><a href="#works" data-view="works">งาน</a></li>',
                     '<li><a href="#issues" data-view="issues">Issue</a></li>', '<li><a href="#team" data-view="team">ทีม</a></li>',
                     'a.setAttribute("aria-current", "page")', "document.createElementNS(SVG_NS, tag)", '"ดูเป็นตาราง"', '"พิมพ์ทุกส่วน"',
                     "เอกสารภายใน iCE ห้ามส่งลูกค้า", "window.localStorage.setItem"):
            self.assertIn(mark, text)
        self.assertIsNone(re.search(r"https?:|//[a-z]|@import|<link\b|\bsrc\s*=|url\(", text, re.I))
        self.assertIsNone(TestHouseRules.FORBIDDEN.search(text))
        self.assertNotIn("innerHTML", js)

    def test_070_synthetic_project_writes_only_where_it_is_told(self):
        import importlib.util
        spec = importlib.util.spec_from_file_location("nsteam_synth_tool", SKILL / "tools" / "synth.py")
        synth = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(synth)
        out = self.tmp / "synth"
        before = {k: v for k, v in os.environ.items() if k.startswith("NSTEAM_")}
        proj = synth.build(out, works=12, issues=40, end="2026-12-07", seed=7)
        self.assertEqual({k: v for k, v in os.environ.items() if k.startswith("NSTEAM_")}, before, "the environment is given back")
        self.assertEqual(sorted(p.name for p in out.iterdir()), ["home", "project", "state"])
        self.assertFalse((out / "home" / ".nsteam").exists())
        d = self.dash_data(proj)
        self.assertEqual((len(d["works"]), sum(len(w["issues"]) for w in d["works"]), len(d["team"]), d["warnings"]), (12, 40, 8, []))
        self.assertEqual(d["trend"]["asof"], "2026-12-07")
        self.assertEqual(sum(k["opened"] for k in d["trend"]["weeks"]), 40)
        self.assertGreater(sum(k["closed"] for k in d["trend"]["weeks"]), 0)
        self.assertGreaterEqual(len({w["stage"] for w in d["works"]}), 6)
        self.assertTrue(any(len(w["stage_log"]) > 2 for w in d["works"]))
        self.assertTrue(any(h["status"] == "รอรับ" for w in d["works"] for h in w["handoffs"]))
        # the same arguments give the same project
        again = synth.build(self.tmp / "synth2", works=12, issues=40, end="2026-12-07", seed=7)
        d2 = self.dash_data(again)
        strip = lambda x: json.loads(re.sub(r'"(id|key|ref)": "[^"]*"', '"\\1": ""', json.dumps(x, ensure_ascii=False)))
        self.assertEqual(strip(d2["trend"]), strip(d["trend"]))
        self.assertEqual([(w["id"], w["stage"], w["stage_log"], len(w["issues"])) for w in d2["works"]],
                         [(w["id"], w["stage"], w["stage_log"], len(w["issues"])) for w in d["works"]])
        with self.browser(proj=proj) as pg:
            self.assertEqual(pg.evaluate("document.querySelectorAll('figure.chart svg a[href]').length > 20"), True)
            self.assertEqual(pg.errors, [])

    # ---- 0.7.0 revision 2 (review 9): history counts, days on hold, lists that match their numbers, keyboard, print

    R2_DAY = "Date = class extends Date { constructor(...a) { a.length ? super(...a) : super(2026, 11, 22, 9, 0); } };"
    R2_ROWS = """() => { for (let i = 0, b; i < 30 && (b = document.querySelector('.view .more')); i++) { b.click(); }
                 return document.querySelectorAll('.view tbody tr:not(.grp)').length; }"""

    def test_070r2_weekly_closes_and_the_count_of_7_days_ago_follow_the_history(self):
        self.new_work()                                                                   # 2026-12-01
        steps = [("2026-12-02T10:00", ("add", "bug", "หนึ่ง")), ("2026-12-02T11:00", ("add", "task", "สอง")),
                 ("2026-12-06T10:00", ("close", "01")), ("2026-12-07T10:00", ("close", "02")),
                 ("2026-12-09T10:00", ("reopen", "01")),
                 ("2026-12-13T10:00", ("add", "risk", "สาม")),
                 # closed, opened again and closed again inside one week: one issue closed that week
                 ("2026-12-14T10:00", ("close", "03")), ("2026-12-14T11:00", ("reopen", "03")), ("2026-12-14T12:00", ("close", "03")),
                 ("2026-12-17T10:00", ("close", "01")),                                    # closed again: counts again, in its week
                 ("2026-12-18T10:00", ("reopen", "02")),
                 ("2026-12-20T10:00", ("add", "question", "สี่")),
                 ("2026-12-21T10:00", ("reopen", "03"))]
        for at, s in steps:
            self.clock = at
            if s[0] == "add":
                self.run_ns("track", "issue", "add", "REQ-012", "--type", s[1], "--title", s[2], ok=0)
            elif s[0] == "close":
                self.run_ns("track", "issue", "close", "REQ-012-FON-" + s[1], "--resolution", "แก้แล้ว", ok=0)
            else:
                self.run_ns("track", "issue", "reopen", "REQ-012-FON-" + s[1], ok=0)
        self.clock = "2026-12-22T09:00"
        self.run_ns("dashboard", ok=0)
        d = self.dash_data()
        t = d["trend"]
        # an independent fold of the event files: the state of every issue at the end of a day, and the closes of a week
        evs = sorted((e for f in (self.tdir() / "REQ-012").glob("*.jsonl") for e in map(json.loads, f.read_text(encoding="utf-8").splitlines())),
                     key=lambda e: e.get("seq") or e["at"])

        def open_on(day):
            st = {}
            for e in evs:
                if e["at"][:10] <= day:
                    if e["kind"] == "issue.add":
                        st[e["id"]] = True
                    elif e["kind"] in ("issue.close", "issue.reopen"):
                        st[e["ref"]] = e["kind"] == "issue.reopen"
            return sum(st.values())
        closed = [len({e["ref"] for e in evs if e["kind"] == "issue.close" and k["from"] <= e["at"][:10] <= k["to"]}) for k in t["weeks"]]
        self.assertEqual((open_on("2026-12-15"), open_on("2026-12-22"), closed[-3:]), (1, 3, [2, 1, 1]), "the oracle itself")
        self.assertEqual((t["asof"], t["open_7d_ago"], t["open_asof"]), ("2026-12-22", 1, 3))
        self.assertEqual([k["closed"] for k in t["weeks"]], closed)
        self.assertEqual([(k["from"], k["opened"], k["closed"]) for k in t["weeks"][-3:]],
                         [("2026-12-02", 2, 2), ("2026-12-09", 1, 1), ("2026-12-16", 1, 1)])
        by = {i["id"][-2:]: i for i in d["works"][0]["issues"]}
        self.assertEqual(by["01"]["closes"], [["2026-12-06 10:00", "2026-12-09 10:00"], ["2026-12-17 10:00", ""]])
        self.assertEqual(by["02"]["closes"], [["2026-12-07 10:00", "2026-12-18 10:00"]])
        self.assertEqual(len(by["03"]["closes"]), 2)
        self.assertEqual((by["04"]["closes"], by["02"]["status"], by["02"]["closed_at"]), ([], "open", ""))
        with self.inproc():
            ns = self.ns()
            import datetime
            # pinned to another day, and an issue without its history (an older shape) still counts its standing close
            self.assertEqual(ns.build_dashboard_data(self.proj, asof="2026-12-08")["trend"]["open_7d_ago"], 0)
            self.assertEqual(ns.build_dashboard_data(self.proj, asof="2026-12-16")["trend"]["open_7d_ago"], 1)   # 12-09: 01 open again, 02 closed
            bare = [{"issues": [{"raised_at": "2026-12-02 10:00", "status": "closed", "closed_at": "2026-12-20 09:00"}]}]
            got = ns.issue_trend(bare, datetime.date(2026, 12, 22), 1)
            self.assertEqual((got["weeks"][0]["closed"], got["open_7d_ago"], got["open_asof"]), (1, 1, 0))
        with self.browser(init=self.R2_DAY) as pg:
            ev = pg.evaluate
            self.assertEqual(pg.inner_text("#kpi-delta").strip(), "+2")
            # the base is named by its day (the end of the day 7 days before the page was built), not "7 days ago"
            base = (dt.date.fromisoformat(t["asof"]) - dt.timedelta(days=7)).isoformat()
            self.assertRegex(pg.inner_text("#kpi [data-kpi=open]"), r"เพิ่มขึ้นจากสิ้นวันที่ \d{1,2} \S+ \d\d \(1\)")
            self.assertEqual(pg.get_attribute("#kpi [data-kpi=open] .kpi__sub time", "datetime"), base)
            # each closed column opens exactly the issues it counts, also the ones that are open again
            cols = ev("Array.from(document.querySelectorAll('#c-week svg a[href^=\"#issues?cfrom\"]')).map(a => [a.getAttribute('href'), +a.getAttribute('data-tip')])")
            self.assertEqual([c[1] for c in cols], [2, 1, 1])
            want = [["REQ-012-FON-01", "REQ-012-FON-02"], ["REQ-012-FON-03"], ["REQ-012-FON-01"]]
            for (href, n), ids in zip(cols, want):
                pg.goto(pg.base + href)
                rows = ev("Array.from(document.querySelectorAll('#issues tbody tr')).map(r => r.cells[0].textContent.trim()).sort()")
                self.assertEqual((rows, len(rows)), (ids, n), href)
            self.assertIn("ถูกปิดระหว่าง 16 ธ.ค. 69 ถึง 22 ธ.ค. 69 (รวมรายการที่ถูกเปิดใหม่ภายหลัง)", pg.inner_text("#f-window"))
            self.assertEqual(pg.errors, [])

    def test_070r2_days_on_hold_are_a_stay_of_their_own(self):
        self.new_work()                                                                   # 2026-12-01
        self.clock = "2026-12-02T10:00"
        self.new_handoff(FC, "--type", "FC-TC", "--work", "REQ-012", "--topic", "Spec พร้อม")
        self.clock = "2026-12-03T10:00"
        self.new_handoff(TC, "--type", "TC-DEV", "--to", "DAN", "--work", "REQ-012", "--topic", "TD พร้อม")
        self.clock = "2026-12-05T10:00"
        self.run_ns("track", "stage", "REQ-012", "--set", "HOLD", email=PM, ok=0)
        self.clock = "2026-12-09T10:00"
        self.run_ns("track", "stage", "REQ-012", "--set", "resume", email=PM, ok=0)
        self.clock = "2026-12-10T09:00"
        w = self.work()
        self.assertEqual((w["stage"], w["stage_source"]), ("DEV_BUILD", "auto"))
        self.assertEqual([(e["stage"], e["from"], e["to"], e["days"]) for e in w["stage_log"]],
                         [("FC_SPEC", "2026-12-01", "2026-12-02", 1), ("TC_DESIGN", "2026-12-02", "2026-12-03", 1),
                          ("DEV_BUILD", "2026-12-03", "2026-12-05", 2), ("HOLD", "2026-12-05", "2026-12-09", 4),
                          ("DEV_BUILD", "2026-12-09", "", None)])
        with self.browser("#REQ-012") as pg:                                             # the browser's day is 2026-12-10
            rows = pg.evaluate("""Array.from(document.querySelectorAll('#work-rail > li')).map(li => [li.dataset.pos || li.dataset.stage, li.dataset.days || '',
                li.querySelectorAll('.gantt__track i').length, li.className, li.innerText.replace(/\\s+/g, ' ')])""")
            dev, hold = rows[2], rows[-1]
            self.assertEqual(dev[:4], ["3", "3", 2, "is-current"], "2 days before the hold and 1 day since: the 4 days on hold are not in it")
            self.assertIn("3 วัน ถึงวันนี้", dev[4])
            self.assertIn("รวม 2 รอบ", dev[4])
            self.assertEqual(hold[:4], ["HOLD", "4", 1, "is-hold"])
            self.assertIn("เคยอยู่สถานะนี้", hold[4])
            self.assertIn("4 วัน", hold[4])
            self.assertEqual(pg.errors, [])
        # a handoff sent while the work is on hold starts no stay until the PM lets the work go on
        self.clock = "2026-12-11T10:00"
        self.run_ns("track", "stage", "REQ-012", "--set", "HOLD", email=PM, ok=0)
        self.clock = "2026-12-12T10:00"
        self.new_handoff(DEV, "--type", "DEV-TC", "--work", "REQ-012", "--topic", "ขอ Review")
        w = self.work()
        self.assertEqual((w["stage"], [(e["stage"], e["from"], e["days"]) for e in w["stage_log"]][-2:]),
                         ("HOLD", [("DEV_BUILD", "2026-12-09", 2), ("HOLD", "2026-12-11", None)]))
        self.clock = "2026-12-14T10:00"
        self.run_ns("track", "stage", "REQ-012", "--set", "resume", email=PM, ok=0)
        w = self.work()
        self.assertEqual((w["stage"], [(e["stage"], e["from"], e["days"]) for e in w["stage_log"]][-3:]),
                         ("TC_REVIEW", [("DEV_BUILD", "2026-12-09", 2), ("HOLD", "2026-12-11", 3), ("TC_REVIEW", "2026-12-14", None)]))
        # cancelled after a hold: the hold ends there
        self.clock = "2026-12-15T10:00"
        self.run_ns("track", "stage", "REQ-012", "--set", "HOLD", email=PM, ok=0)
        self.clock = "2026-12-16T10:00"
        self.run_ns("track", "stage", "REQ-012", "--set", "CANCELLED", email=PM, ok=0)
        w = self.work()
        self.assertEqual((w["stage"], [(e["stage"], e["from"], e["days"]) for e in w["stage_log"]][-3:]),
                         ("CANCELLED", [("TC_REVIEW", "2026-12-14", 1), ("HOLD", "2026-12-15", 1), ("CANCELLED", "2026-12-16", None)]))

    def test_070r2_the_list_behind_a_number_is_the_set_it_counted(self):
        self.big_project()
        self.run_ns("dashboard", ok=0)
        d = self.dash_data()
        # the reader chose the board last time
        with self.browser(init="try { localStorage.setItem('nsteam-dash-works-view', 'board'); } catch (e) {}") as pg:
            ev = pg.evaluate
            rows = lambda: ev(self.R2_ROWS)
            # B4: a card that shows 0 opens an empty list that still says for whom
            pg.goto(pg.base + "#team")
            cards = ev("Array.from(document.querySelectorAll('.person')).map(c => [c.dataset.code, c.querySelector('h3 a').getAttribute('href'), +c.querySelectorAll('dd')[1].textContent])")
            self.assertEqual(sorted(c[0] for c in cards if c[2] == 0), ["FC", "FON", "PIM"])
            for code, href, n in cards:
                pg.goto(pg.base + href)
                self.assertEqual((rows(), ev("document.getElementById('f-assignee').value"), ev("location.hash")), (n, code, href), code)
            pg.goto(pg.base + "#issues?assignee=PIM")
            self.assertTrue(pg.inner_text("#issues .count").startswith("พบ 0 จาก 500 รายการ"))
            self.assertIn("ไม่มี Issue ตรงกับตัวกรองที่เลือก (ผู้รับผิดชอบ: Pim (PIM))", pg.inner_text("#issues .empty"))
            pg.goto(pg.base + "#issues?assignee=tee&work=REQ-999")                        # other case | a work ID without issues
            self.assertEqual((ev("document.getElementById('f-assignee').value"), ev("document.getElementById('f-work').value"), rows()), ("TEE", "REQ-999", 0))
            self.assertIn("รหัสงาน: REQ-999", pg.inner_text("#issues .empty"))
            pg.goto(pg.base + "#issues?type=nonsense")                                    # a value that is no choice at all is no filter
            self.assertEqual((ev("document.getElementById('f-type').value"), ev("location.hash")), ("", "#issues?type=nonsense"))
            # B5: with closed issues shown, every part of the due bar still opens the open issues it counted
            for due in ("overdue", "week", "later"):
                pg.goto(pg.base + "#issues?closed=1")
                n = int(pg.get_attribute("#issues .duebar a[data-due=%s]" % due, "data-tip"))
                pg.click("#issues .duebar a[data-due=%s]" % due)
                self.assertEqual((ev("location.hash"), rows()), ("#issues?closed=1&due=" + due, n), due)
                self.assertEqual(ev("document.querySelectorAll('#issues tbody tr.is-closed, #issues tbody .tag--past').length"), 0, due)
            no_due = self.tdir() / "REQ-001" / "PIM.jsonl"                                # two issues without a due date: one open, one closed
            mk = lambda n, **kw: json.dumps(dict({"v": 1, "id": "nd-%d" % n, "at": "2026-11-21T10:%02d:00+07:00" % n, "by": "PIM", "agent": "claude", "work": "REQ-001"}, **kw), ensure_ascii=False) + "\n"
            no_due.write_text(mk(1, kind="issue.add", issue="REQ-001-PIM-01", type="bug", title="ไม่มีกำหนด เปิด", detail="", assignee="", due="", severity="low", source="")
                              + mk(2, kind="issue.add", issue="REQ-001-PIM-02", type="bug", title="ไม่มีกำหนด ปิด", detail="", assignee="", due="", severity="low", source="")
                              + mk(3, kind="issue.close", ref="nd-2", issue="REQ-001-PIM-02", resolution="เสร็จ"), encoding="utf-8")
            self.run_ns("dashboard", ok=0)
            pg.goto(pg.base + "#issues?closed=1")
            pg.reload()
            self.assertEqual(pg.get_attribute("#issues .duebar a[data-due=none]", "data-tip"), "1")
            pg.click("#issues .duebar a[data-due=none]")
            self.assertEqual((ev("location.hash"), rows()), ("#issues?closed=1&due=none", 1), "the closed issue without a due date is not in it")
            self.assertEqual(pg.inner_text("#issues tbody tr th").strip(), "REQ-001-PIM-01")
            # B6: every number and mark that leads to the works view opens the table with exactly that many rows
            pg.goto(pg.base + "#works")
            self.assertEqual(ev("document.querySelectorAll('#board').length"), 1, "the plain list is the board the reader chose")
            links = []
            for part in ("#overview", "#team"):
                pg.goto(pg.base + part)
                links += ev("""Array.from(document.querySelectorAll('.view a[href^="#works?"]')).map(a => [a.getAttribute('href'),
                    a.getAttribute('data-tip') || ((a.getAttribute('aria-label') || '').match(/ทั้งหมด (\\d+)/) || [])[1] || a.textContent.trim()])""")
            links = [(h, int(n)) for h, n in links if re.fullmatch(r"\d+", n or "")]
            self.assertGreaterEqual(len({h for h, _ in links}), 10)
            self.assertIn(("#works?stage=1", 100), links)
            self.assertIn(("#works?stage=3", 0), links)
            for href, n in links:
                pg.goto(pg.base + href)
                self.assertEqual((ev("document.querySelectorAll('#board').length"), rows(), ev("location.hash")), (0, n, href), href)
            pg.goto(pg.base + "#works?stage=3")                                           # 0 works: empty, and the filter is named
            self.assertIn("ขั้น: 3. พัฒนา", pg.inner_text("#works .count"))
            self.assertEqual(ev("document.querySelectorAll('#works .empty').length"), 1)
            # the board, when the address asks for it, applies the stage filter as well
            pg.goto(pg.base + "#works?stage=1&view=board")
            self.assertEqual(ev("Array.from(document.querySelectorAll('#board .col__n')).map(e => parseInt(e.textContent, 10))"), [100, 0, 0, 0, 0, 0, 0, 0])
            pg.goto(pg.base + "#works?stage=2&view=board")
            self.assertEqual(ev("document.querySelectorAll('#board .card').length"), 0)
            self.assertIn("บอร์ดแสดง 0 จาก 100 งานที่ติดตาม | ขั้น: 2. Technical Design", pg.inner_text("#works .count"))
            self.assertEqual(ev("getComputedStyle(document.getElementById('w-stage')).display !== 'none' && !document.getElementById('w-stage').closest('[hidden]')"), True)
            # a filter chosen on the remembered board keeps the board, and says so in the address
            pg.goto(pg.base + "#works")
            pg.select_option("#w-f", "active")
            self.assertEqual((ev("location.hash"), ev("document.querySelectorAll('#board').length")), ("#works?f=active&view=board", 1))
            self.assertEqual(pg.errors, [])
        self.assertEqual(len(d["works"]), 100)

    def test_070r2_keyboard_zero_marks_focus_and_due_bar_contrast(self):
        self.big_project()
        self.run_ns("dashboard", ok=0)
        with self.browser() as pg:
            ev = pg.evaluate
            # C7: a weekly point of 0 is a picture with a name: no link, no tab stop, no pointer; its number is in the table
            zero = ev("""Array.from(document.querySelectorAll('#c-week svg > g')).map(g => [g.getAttribute('role'), g.getAttribute('aria-label').endsWith(' 0 รายการ'), g.hasAttribute('tabindex'),
                         g.hasAttribute('data-tip'), g.tabIndex, getComputedStyle(g).cursor, g.querySelector('text').textContent])""")
            self.assertEqual(len(zero), 14)
            self.assertEqual({json.dumps(z, ensure_ascii=False) for z in zero}, {json.dumps(["img", True, False, False, -1, "auto", "0"], ensure_ascii=False)})
            self.assertEqual(ev("document.querySelectorAll('#app svg [data-tip=\"0\"]').length"), 0)
            self.assertEqual(ev("Array.from(document.querySelectorAll('#app svg a')).filter(a => a.getAttribute('data-tip') === '0' || !a.getAttribute('href')).length"), 0)
            pg.focus("#c-week .linkbtn")
            stops = []
            for _ in range(4):
                pg.keyboard.press("Tab")
                stops.append(ev("document.activeElement.getAttribute('href') || document.activeElement.id || document.activeElement.localName"))
            self.assertEqual(stops[:2], ["#issues?closed=1&from=2026-11-18&to=2026-11-24", "#issues?cfrom=2026-11-18&closed=1&cto=2026-11-24"], "the two points with a value")
            self.assertNotIn("g", stops)
            self.assertEqual(ev("document.activeElement.closest('#c-week') === null"), True, "after them the focus has left the chart")
            pg.click("#c-week .linkbtn")
            self.assertEqual(ev("Array.from(document.querySelectorAll('#c-week table td.num')).filter(c => c.textContent === '0').length"), 14)
            # a bar of 0 has no mark; its name opens the empty filtered list
            self.assertEqual(ev("document.querySelectorAll('#c-stage svg a[href=\"#works?stage=3\"]').length"), 1)
            # C8: whatever opens a view, the focus is on the heading of that view
            for sel, part, view in (("#kpi [data-kpi=wait] a", "#overview?all=1&todo=wait", "overview"), ("#kpi [data-kpi=open] a", "#issues", "issues"),
                                    ("#kpi [data-kpi=works] .kpi__sub a", "#works?f=active", "works"), ("#c-due svg a", "#issues?type=bug", "issues"),
                                    ("#c-load svg a", None, "issues"), ("#today tbody a", None, "work")):
                pg.goto(pg.base + "#team")
                pg.at("#team", "team")
                pg.goto(pg.base + "#overview")
                pg.at("#overview", "overview")
                pg.focus(sel)
                pg.keyboard.press("Enter")
                pg.wait_for_function("v => document.querySelector('.view').id === v && document.activeElement === document.querySelector('.view h2')", arg=view)
                if part:
                    self.assertEqual(ev("location.hash"), part)
                self.assertEqual(ev("[document.activeElement.localName, document.activeElement.id]"), ["h2", view + "-h"], sel)
            # back and forward over 5 routes: the heading of the view has the focus every time
            routes = [("#works", "works"), ("#issues?type=bug", "issues"), ("#team", "team"), ("#REQ-042", "work"), ("#overview?all=1&todo=wait", "overview")]
            pg.goto(pg.base + "#overview")
            for part, view in routes:
                ev("h => { location.hash = h; }", part)
                pg.at(part, view)
            for part, view in reversed(routes[:-1]):
                pg.go_back()
                pg.at(part, view)
            for part, view in routes[1:]:
                pg.go_forward()
                pg.at(part, view)
            # C9: the due bar, from computed styles, in every state: marks 3:1 against the page, the words on them 4.5:1
            measure = """() => { const rgb = c => (c.match(/[\\d.]+/g) || []).map(Number);
                const lum = c => c.slice(0, 3).map(v => v / 255).map(v => v <= .04045 ? v / 12.92 : ((v + .055) / 1.055) ** 2.4).reduce((s, v, i) => s + v * [.2126, .7152, .0722][i], 0);
                const ratio = (a, b) => (Math.max(lum(a), lum(b)) + .05) / (Math.min(lum(a), lum(b)) + .05);
                const mix = (f, b, o) => f.slice(0, 3).map((v, i) => v * o + b[i] * (1 - o));
                const page = rgb(getComputedStyle(document.body).backgroundColor);
                return Array.from(document.querySelectorAll('#issues .duebar a')).map(a => { const m = a.querySelector('.mark'), t = a.querySelector('text'), sm = getComputedStyle(m);
                    let o = 1; for (let e = m; e && e.id !== 'issues'; e = e.parentElement) { o *= +getComputedStyle(e).opacity; }
                    const fill = mix(rgb(sm.fill), page, o);
                    let ot = 1; for (let e = t; e && e.id !== 'issues'; e = e.parentElement) { ot *= +getComputedStyle(e).opacity; }
                    return {due: a.dataset.due, pressed: a.getAttribute('aria-pressed'), mark: ratio(fill, page), text: t ? ratio(mix(rgb(getComputedStyle(t).fill), fill, ot), fill) : 99,
                            opacity: o * ot, h: +m.getAttribute('height'), stroke: sm.stroke, sw: parseFloat(sm.strokeWidth)}; }); }"""
            for due in ("", "overdue", "week", "later"):
                pg.goto(pg.base + "#issues" + ("?due=" + due if due else ""))
                pg.at("#issues" + ("?due=" + due if due else ""), "issues")
                got = ev(measure)
                self.assertEqual([g["due"] for g in got], ["overdue", "week", "later"], due)
                for g in got:
                    self.assertEqual(g["opacity"], 1, (due, g))
                    self.assertGreaterEqual(g["mark"], 3.0, (due, g))
                    self.assertGreaterEqual(g["text"], 4.5, (due, g))
                    # the state is carried by the shape, not by a fade: chosen = full height with an ink frame, the others lower
                    want = (28, "none") if not due else (26, "rgb") if g["due"] == due else (18, "none")
                    self.assertEqual((g["h"], g["stroke"][:3] if g["stroke"] != "none" else "none"), want, (due, g))
                    self.assertEqual(g["pressed"], "true" if g["due"] == due else "false")
                    if g["due"] == due:
                        self.assertEqual(g["sw"], 2)
            self.assertEqual(pg.errors, [])

    def pdf_rows(self, pg, **kw):
        """Print the open view with Chromium and say on which pages each table row came out: every cell of a row
        gets a mark before its first and after its last text, 1px high. Returns (pages, {row: pages}, text)."""
        try:
            import fitz
        except ImportError:
            self.skipTest("no PDF reader here (PyMuPDF)")
        n = pg.evaluate("""() => { let n = 0; document.querySelectorAll('.view tbody tr').forEach(tr => { n++;
            const mk = t => { const s = document.createElement('span'); s.textContent = t; s.style.cssText = 'font-size:1px;line-height:0;color:#fff'; return s; };
            Array.from(tr.cells).forEach(c => { c.insertBefore(mk('[[S' + n + ']]'), c.firstChild); c.appendChild(mk('[[E' + n + ']]')); }); }); return n; }""")
        doc = fitz.open(stream=pg.pdf(format="A4", landscape=True, print_background=True, **kw), filetype="pdf")
        where, text = {}, []
        for no, page in enumerate(doc):
            text.append(page.get_text())
            for m in re.finditer(r"\[\[[SE](\d+)\]\]", text[-1]):
                where.setdefault(int(m.group(1)), set()).add(no)
        self.assertEqual(len(where), n, "every row is on paper")
        return doc, where, "\n".join(text)

    def test_070r2_print_in_chromium_keeps_rows_whole(self):
        self.big_project()
        self.run_ns("dashboard", ok=0)
        note = "เอกสารภายใน iCE ห้ามส่งลูกค้า"
        # Chromium tells the page "before print" and "after print" around page.pdf, as a real print does. The page
        # also has a 500 ms way back for browsers whose print() returns at once and tells nothing; here print() is
        # a counter, so that timer is left out, or it could put the screen back in the middle of the PDF.
        keep = "window.__st = window.setTimeout; window.setTimeout = function (f, ms) { return ms === 500 ? 0 : window.__st.apply(window, arguments); };"
        with self.browser("#issues", init=keep) as pg:
            ev = pg.evaluate
            split = lambda where: sorted(k for k, v in where.items() if len(v) > 1)
            # D10: the issue view after "show more", every row on one page
            pg.click("#issues .more")
            pg.emulate_media(media="print")
            ev("window.dispatchEvent(new Event('beforeprint'))")
            self.assertEqual(ev("document.querySelectorAll('#issues tbody tr').length"), 375)
            doc, where, text = self.pdf_rows(pg)
            self.assertGreater(len(doc), 10)
            self.assertEqual((len(where), split(where)), (375, []))
            self.assertIn(note, text)
            for chrome in ("ล้างตัวกรอง", "พิมพ์หน้านี้", "แสดงอีก", "ดูเป็นตาราง"):
                self.assertNotIn(chrome, text)
            self.assertEqual(ev("['.tabs', '.filters', '#btn-print'].map(s => getComputedStyle(document.querySelector(s)).display)"), ["none"] * 3)
            self.assertEqual(ev("getComputedStyle(document.querySelector('#issues tbody tr')).breakInside"), "avoid")
            # the check can see a split: a row that is forced over two pages is reported
            ev("window.dispatchEvent(new Event('beforeprint'))")           # page.pdf has told the page "after print"
            ev("""() => { const c = document.querySelector('#issues tbody tr:nth-child(3)'); c.style.breakInside = 'auto';
                   const d = document.createElement('div'); d.style.breakBefore = 'page'; d.textContent = 'x'; c.cells[2].insertBefore(d, c.cells[2].lastChild); }""")
            _, where, _ = self.pdf_rows(pg)
            self.assertEqual(split(where), [3])
            ev("window.dispatchEvent(new Event('afterprint'))")
            pg.emulate_media(media="screen")
            # one work item: the stage timeline and its tables
            pg.goto(pg.base + "#REQ-042")
            pg.at("#REQ-042", "work")
            pg.emulate_media(media="print")
            ev("window.dispatchEvent(new Event('beforeprint'))")
            doc, where, text = self.pdf_rows(pg)
            self.assertEqual(split(where), [])
            for words in (note, "REQ-042", "ลำดับขั้นของงาน", "1. Functional Spec", "ประวัติการเปลี่ยนแปลง"):
                self.assertIn(words, text)
            self.assertNotIn("กลับไปรายการงาน", text)
            self.assertNotIn("พิมพ์งานนี้", text)
            bars = [d for d in doc[0].get_drawings() if d.get("fill") and all(abs(a - b) < 0.02 for a, b in zip(d["fill"], (30 / 255, 102 / 255, 164 / 255)))]
            self.assertGreaterEqual(len(bars), 1, "the bar of the current stage is printed in its colour")
            ev("window.dispatchEvent(new Event('afterprint'))")
            pg.emulate_media(media="screen")
            # every part: the four views, the charts with their numbers, no navigation
            pg.goto(pg.base + "#overview")
            pg.at("#overview", "overview")
            pg.click("#btn-print-all")
            pg.emulate_media(media="print")
            self.assertEqual(ev("Array.from(document.querySelectorAll('.view')).map(v => v.id)"), ["overview", "works", "issues", "team"])
            doc, where, text = self.pdf_rows(pg)
            self.assertEqual(split(where), [])
            self.assertGreaterEqual(len(where), 100 + 375)
            for words in (note, "งานในแต่ละขั้น", "Issue ที่เปิดใหม่และที่ปิด รายสัปดาห์", "Issue ที่เปิดอยู่ต่อคน", "1 Functional Spec"):
                self.assertIn(words, text)
            self.assertNotIn("พิมพ์ทุกส่วน", text)
            marks = sum(1 for d in doc[0].get_drawings() + doc[1].get_drawings() if d.get("fill") and d["fill"] != (1.0, 1.0, 1.0))
            self.assertGreater(marks, 20, "the charts are drawn on paper")
            self.assertEqual(pg.errors, [])

    def test_070r2_first_paint_and_view_switches_are_fast_and_ask_the_network_for_nothing(self):
        self.big_project()
        self.run_ns("dashboard", ok=0)
        watch = ("window.__long = []; try { new PerformanceObserver(l => { for (const e of l.getEntries()) { window.__long.push(e.duration); } })"
                 ".observe({type: 'longtask', buffered: true}); } catch (e) {}")
        with self.browser(init=watch) as pg:
            ev = pg.evaluate
            asked = []
            pg.on("request", lambda r: asked.append(r.url))
            pg.reload()
            pg.wait_for_function("performance.getEntriesByName('first-contentful-paint').length > 0")
            fcp = ev("performance.getEntriesByName('first-contentful-paint')[0].startTime")
            self.assertLess(fcp, 2000, "first contentful paint of 100 works and 500 issues, no throttle")
            took = {}
            for name, sel, wait in (("works", "#tabs [data-view=works]", "#works-h"), ("board", "#v-board", "#board"), ("issues", "#tabs [data-view=issues]", "#issues-h"),
                                    ("filter", "#f-type", "#issues .count"), ("team", "#tabs [data-view=team]", "#team-h"), ("overview", "#tabs [data-view=overview]", "#overview-h")):
                took[name] = ev("""async ([name, sel, wait]) => { const e = document.querySelector(sel), t = performance.now();
                    if (name === 'filter') { e.value = 'bug'; e.dispatchEvent(new Event('change', {bubbles: true})); } else { e.click(); }
                    while (!document.querySelector(wait)) { await new Promise(requestAnimationFrame); }
                    await new Promise(f => requestAnimationFrame(() => requestAnimationFrame(f)));
                    return performance.now() - t; }""", [name, sel, wait])
            self.assertLess(max(took.values()), 1000, took)
            self.assertEqual([d for d in ev("window.__long") if d > 1000], [])
            self.assertEqual([u for u in asked if not u.startswith("file:")], [], "no request leaves the file")
            self.assertEqual(len(asked), 1, asked)
            self.assertEqual(pg.errors, [])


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

    def test_version_is_0_7_0(self):
        self.assertEqual((SKILL / "VERSION").read_text(encoding="utf-8").strip(), "0.7.0")

    def test_no_placeholders_left_unrendered(self):
        known = {"PROJECT_NAME", "DATE", "FOLDER_MAP", "MODE_NOTE", "TOPIC", "STATUS", "TYPE", "TYPE_TITLE", "GATE",
                 "FROM_NAME", "FROM_CODE", "TO", "WORK", "REPLY_TO", "ACK", "NOTE", "AI", "FILE", "AGENT",
                 "SKILL_HOME", "OTHER_AI", "OTHER_FILE", "OTHER_AGENT", "OTHER_SKILL_HOME", "PROJECT_SKILL_HOME"}
        for p in (SKILL / "templates").rglob("*.md"):
            for k in re.findall(r"\{\{(\w+)\}\}", p.read_text(encoding="utf-8")):
                self.assertIn(k, known, "%s uses unknown placeholder %s" % (p.name, k))


if __name__ == "__main__":
    unittest.main()
