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
        self.assertEqual((d["schema"], d["project"]["name"]), (2, "ACME"))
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
        self.clock = "2026-12-09T15:00"
        before = self.snapshot(self.proj / "_claude")
        self.assertIn("ไม่เปลี่ยน", self.run_ns("dashboard", ok=0).stdout)
        self.assertEqual(before, self.snapshot(self.proj / "_claude"))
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

    def test_page_for_100_works_and_500_issues_stays_small(self):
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
        self.assertEqual((shell.count("<tr"), shell.count("<table"), shell.count("<details")), (0, 0, 0))
        self.assertLess(len(text.encode("utf-8")), 3_000_000)
        js = text.rsplit("<script>", 1)[1]
        for mark in ("function workBody(w)", 'det.addEventListener("toggle"', "det.appendChild(workBody(w))",   # built when opened
                     "rows.slice(0, shown)", "setTimeout(function () { S.q = q.value;",                      # batches, debounce
                     'document.addEventListener("visibilitychange", wake)'):
            self.assertIn(mark, js)
        self.assertEqual(js.count("workBody(w)"), 3, "a work item body is built only on open or by a deep link")
        try:
            from playwright.sync_api import sync_playwright
        except ImportError:
            self.skipTest("page generated and checked; no browser here to count the DOM")
        page = (self.proj / "_claude" / "DASHBOARD.html").as_uri()
        with sync_playwright() as p:
            try:
                b = p.chromium.launch()
            except Exception as e:   # noqa: BLE001
                self.skipTest("browser not available: %s" % e)
            pg = b.new_page()
            errors = []
            pg.on("pageerror", lambda e: errors.append(str(e)))
            pg.add_init_script("Date = class extends Date { constructor(...a) { a.length ? super(...a) : super(2026, 11, 10, 9, 0); } };")
            pg.goto(page)
            count = lambda sel: pg.evaluate("s => document.querySelectorAll(s).length", sel)
            self.assertEqual(errors, [])
            self.assertEqual(count("details.work"), 100)
            self.assertEqual(count(".work__body"), 0, "no detail is built before it is opened")
            self.assertLessEqual(count("table"), 4)
            self.assertLess(count("tr"), 260, "today list + 100 works + first 100 issues + workload")
            self.assertLess(count("#app *"), 6000)
            # a deep link opens, builds and focuses exactly one item
            pg.goto(page + "#REQ-042")
            self.assertEqual((count(".work__body"), count("details.work[open]")), (1, 1))
            self.assertEqual(pg.evaluate("document.activeElement.id"), "wh-REQ-042")
            self.assertEqual(count("details.hist table"), 0, "history waits for its own click")
            pg.click("#w-REQ-042 details.hist > summary")
            pg.wait_for_selector("details.hist table tr", state="attached")     # the toggle event comes a tick after the click
            self.assertEqual(count("details.hist table tr"), 41)
            # due filters: 0 to 7 days ahead, and closed issues stay out even when they are shown
            pg.check("#f-closed")
            for value, lo, hi in (("week", 0, 7), ("over", -99, -1)):
                pg.select_option("#f-due", value)
                want = sum(1 for w in d["works"] for i in w["issues"] if i["status"] != "closed"
                           and lo <= int(i["due"][8:]) - 10 <= hi)
                line = pg.inner_text("#issues .count")
                self.assertTrue(line.startswith("พบ %d จาก 500 รายการ | แสดงแล้ว %d | ในผลที่พบ: เปิดอยู่ %d " % (
                    want, min(want, 100), want)), line)
            pg.select_option("#f-due", "")
            pg.select_option("#f-status", "blocked")
            blocked = sum(1 for w in d["works"] for i in w["issues"] if i["status"] == "blocked")
            self.assertIn("| ติดขัด %d |" % blocked, pg.inner_text("#issues .count"))
            # the totals open the filtered list
            pg.click("#overview .facts .is-over a")
            self.assertEqual(pg.evaluate("document.getElementById('f-due').value"), "over")
            self.assertEqual(pg.evaluate("document.activeElement.id"), "issues-h")
            # every table has a caption, every scroll region its own name
            names = pg.evaluate("Array.from(document.querySelectorAll('.scroll')).map(e => e.getAttribute('aria-label'))")
            self.assertEqual(len(names), len(set(names)))
            self.assertEqual(pg.evaluate("Array.from(document.querySelectorAll('table')).filter(t => !t.caption || !t.caption.textContent.trim()).length"), 0)
            b.close()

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
        self.big_project()
        self.run_ns("dashboard", ok=0)
        js = self.dash().rsplit("<script>", 1)[1]
        for mark in ('"พบ " + rows.length + " จาก " + issues.length + " รายการ | แสดงแล้ว " + shown', "focusRow(body.rows[from])",
                     'window.addEventListener("beforeprint", function () {\n    allRows(true);', "KIND_NONE[S.todo]",
                     'S.todo = "wait"; S.todoAll = false; render(); jump("today");',
                     "focusRow(t.tBodies[0].rows[TODAY_ROWS]);\n          moreTodo.parentNode.removeChild(moreTodo);"):
            self.assertIn(mark, js)
        self.assertNotIn('S.todo = waiting.length ? "wait" : ""', js)
        try:
            from playwright.sync_api import sync_playwright
        except ImportError:
            self.skipTest("page generated and checked; no browser here")
        with sync_playwright() as p:
            try:
                b = p.chromium.launch()
            except Exception as e:   # noqa: BLE001
                self.skipTest("browser not available: %s" % e)
            pg = b.new_page()
            errors = []
            pg.on("pageerror", lambda e: errors.append(str(e)))
            pg.add_init_script("Date = class extends Date { constructor(...a) { a.length ? super(...a) : super(2026, 11, 10, 9, 0); } };")
            pg.goto((self.proj / "_claude" / "DASHBOARD.html").as_uri())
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
            # the list of things to chase: the same table grows, the focus is on its first new row, the button is gone
            trows = lambda: ev("document.querySelectorAll('#today tbody tr').length")
            self.assertEqual(trows(), 15)
            ev("window.__firstRow = document.querySelector('#today tbody tr')")
            pg.focus("#today .more")
            pg.keyboard.press("Enter")
            self.assertGreater(trows(), 15)
            self.assertTrue(ev("document.activeElement === document.querySelectorAll('#today tbody tr')[15].cells[0]"),
                            "focus moved to the first new row before the button was removed")
            self.assertTrue(ev("window.__firstRow === document.querySelector('#today tbody tr')"), "the rows that were there stay")
            self.assertEqual(ev("document.querySelectorAll('#today .more').length"), 0)
            pg.click("#today .chip >> nth=0")       # back to the short list
            self.assertEqual(trows(), 15)
            # print: every matching row, not the loaded page; back to the page afterwards
            pg.select_option("#f-status", "open")
            pg.fill("#f-q", "ของงาน")
            pg.wait_for_function("document.querySelector('#issues .count').innerText.indexOf('แสดงแล้ว 100 ') > 0")
            n = int(re.match(r"พบ (\d+) ", line()).group(1))
            self.assertGreater(n, 100)
            today_all = ev("document.querySelectorAll('#today .more').length")
            self.assertEqual((rows(), today_all), (100, 1))
            ev("window.dispatchEvent(new Event('beforeprint'))")
            self.assertEqual((rows(), ev("document.querySelectorAll('.more').length")), (n, 0))
            self.assertGreater(trows(), 15)
            self.assertIn("แสดงแล้ว %d |" % n, line())
            ev("window.dispatchEvent(new Event('afterprint'))")
            self.assertEqual((rows(), trows()), (100, 15))
            self.assertEqual(ev("document.getElementById('f-q').value"), "ของงาน", "filters survive printing")
            # a total of zero opens its own empty list, not the whole chase list
            link = pg.locator("#overview .facts a").last
            self.assertEqual(link.get_attribute("aria-label"), "Handoff รอรับ (ทุกรหัสงาน) 0 เปิดรายการ")
            link.click()
            self.assertEqual(trows(), 0)
            self.assertIn("ไม่มี Handoff ที่รอรับ", pg.inner_text("#today .empty"))
            self.assertEqual(re.sub(r"\s+", "", pg.inner_text("#today .chip[aria-pressed=true]")), "รอรับHandoff0")
            self.assertEqual(ev("document.activeElement.id"), "today-h")
            pg.click("#today .empty button")
            self.assertEqual(trows(), 15)
            self.assertTrue(pg.inner_text("#today .chip[aria-pressed=true]").startswith("ทั้งหมด"))
            # the same for an issue filter that matches nothing
            pg.select_option("#f-severity", "critical")
            self.assertTrue(line().startswith("พบ 0 จาก 500 รายการ | แสดงแล้ว 0 |"), line())
            pg.click("#issues .empty button")
            self.assertEqual((rows(), ev("document.getElementById('f-severity').value")), (100, ""))
            self.assertEqual(errors, [])
            b.close()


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

    def test_version_is_0_6_5(self):
        self.assertEqual((SKILL / "VERSION").read_text(encoding="utf-8").strip(), "0.6.5")

    def test_no_placeholders_left_unrendered(self):
        known = {"PROJECT_NAME", "DATE", "FOLDER_MAP", "MODE_NOTE", "TOPIC", "STATUS", "TYPE", "TYPE_TITLE", "GATE",
                 "FROM_NAME", "FROM_CODE", "TO", "WORK", "REPLY_TO", "ACK", "NOTE", "AI", "FILE", "AGENT",
                 "SKILL_HOME", "OTHER_AI", "OTHER_FILE", "OTHER_AGENT", "OTHER_SKILL_HOME", "PROJECT_SKILL_HOME"}
        for p in (SKILL / "templates").rglob("*.md"):
            for k in re.findall(r"\{\{(\w+)\}\}", p.read_text(encoding="utf-8")):
                self.assertIn(k, known, "%s uses unknown placeholder %s" % (p.name, k))


if __name__ == "__main__":
    unittest.main()
