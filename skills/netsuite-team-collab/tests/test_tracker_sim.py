# -*- coding: utf-8 -*-
"""Regression suite of the tracker: the scenarios that broke 0.6.0 in the fourth review and 0.6.1 in the fifth,
kept as tests.

Every test here fails on 0.6.0 unless its name ends in _still: those pin down behaviour that already held and
must go on holding. The script is used as a module, so one step of it can be made to fail. Standard library
only. Everything runs in temp folders.
"""
import contextlib
import importlib.util
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from html.parser import HTMLParser
from pathlib import Path
from unittest import mock
from uuid import uuid4

SKILL = Path(__file__).resolve().parent.parent
NSTEAM = SKILL / "scripts" / "nsteam.py"
W, A, B, P = "REQ-001", "SRP", "TEE", "PIM"
MID, MID2 = "k3m7qa2x", "p5w2n6yd"
NOW = "2026-12-01T09:00:00+07:00"


def load():
    spec = importlib.util.spec_from_file_location("nsteam_sim", NSTEAM)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


ns = load()


class Sim(unittest.TestCase):
    def setUp(self):
        self.base = Path(tempfile.mkdtemp(prefix="nsteam-sim-")).resolve()
        self.addCleanup(shutil.rmtree, self.base, True)
        keep = {k: v for k, v in os.environ.items() if not k.startswith(("NSTEAM_", "CODEX_", "CLAUDE"))}
        keep.update(NSTEAM_NOW=NOW, NSTEAM_AGENT="codex", NSTEAM_HOME=str(self.base / "home"), NSTEAM_TZ="+07:00",
                    NSTEAM_LOCK_DIR=str(self.base / "locks"), NSTEAM_MACHINE_ID=MID, NSTEAM_LOCK_WAIT="0.3",
                    NSTEAM_DRAFT_DIR=str(self.base / "drafts"), PYTHONDONTWRITEBYTECODE="1", PYTHONIOENCODING="utf-8",
                    NSTEAM_FINGERPRINT="sim-hardware")      # 0.6.4: no test reads the hardware of the machine it runs on
        p = mock.patch.dict(os.environ, keep, clear=True)
        p.start()
        self.addCleanup(p.stop)
        (self.base / "home").mkdir()

    # ---- helpers

    def project(self, create=True):
        proj = self.base / uuid4().hex
        c = proj / "_claude"
        (c / "handoff").mkdir(parents=True)
        (c / "TEAM.md").write_text("".join("| %s@example.test | %s | %s | %s | | |\n" % (code.lower(), code, code, role)
                                           for code, role in [(A, "FC"), (B, "TC"), (P, "PM")]), encoding="utf-8")
        (c / "nsteam.json").write_text('{"name":"Review"}', encoding="utf-8")
        if create:
            self.append(proj, A, "work.create", title="initial")
        return proj

    def append(self, proj, code, kind, **fields):
        ns.forget(proj)
        with contextlib.redirect_stdout(io.StringIO()):
            return ns.append_events(proj, {"code": code}, "codex", W, [dict(fields, kind=kind)])[0]

    def add(self, proj, code, title):
        return self.append(proj, code, "issue.add", issue=None, type="task", title=title)

    def state(self, proj):
        ns.forget(proj)
        return ns.get_work(proj, W)

    def file(self, proj, code=A, mid=MID):
        return ns.tracker_dir(proj) / W / ("%s@%s.jsonl" % (code, mid))

    def data(self, proj):
        ns.forget(proj)
        return ns.build_dashboard_data(proj)

    def page(self, proj):
        text = (proj / "_claude" / ns.DASH_NAME).read_text(encoding="utf-8")
        return json.loads(re.search(r'<script type="application/json" id="nsteam-data">(.*?)</script>', text, re.S)[1])

    def publish(self, proj, **kw):
        o = io.StringIO()
        with contextlib.redirect_stdout(o):
            ok = ns.publish(proj, **kw)
        return ok, o.getvalue()

    def cli(self, proj, *args, email=A):
        """One command through main(). Returns (exit code, stdout, stderr)."""
        o, e = io.StringIO(), io.StringIO()
        with mock.patch.dict(os.environ, NSTEAM_EMAIL=email.lower() + "@example.test"), \
                contextlib.redirect_stdout(o), contextlib.redirect_stderr(e):
            rc = ns.main(["--project", str(proj)] + list(args))
        return rc, o.getvalue(), e.getvalue()

    def clock(self, iso, **more):
        return mock.patch.dict(os.environ, dict(more, NSTEAM_NOW=iso))

    def machine(self, mid):
        return mock.patch.dict(os.environ, NSTEAM_MACHINE_ID=mid)

    def handoff(self, proj, code, day, topic, status, close=None, sent=None):
        p = ns.handoff_dir(proj) / ("202612%02d-0900_%sถึงTC_%s_%s.md" % (day, code, W, topic))
        text = "# Test\n- **ประเภท:** PM-TC\n- **วันที่:** %s\n- **สถานะ:** %s\n" % (sent or "2026-12-%02d 09:00:00" % day, status)
        if close:
            text += "- **ปิดเมื่อ:** %s โดย %s\n" % (close, code)
        p.write_text(text, encoding="utf-8")
        return p

    def stage(self, proj):
        d = self.data(proj)
        return d["works"][0]["stage"], d["warnings"]

    # ---- H1: a failed read never becomes an overwrite

    def test_h1_listing_of_the_tracker_folder_fails_under_the_lock(self):
        proj = self.project()
        self.add(proj, A, "prior")
        root, real = ns.tracker_dir(proj), os.scandir

        def denied(path):
            if Path(path) == root:
                raise PermissionError(13, "simulated unavailable listing")
            return real(path)
        self.state(proj)                    # the command has read everything; only the scan under the lock fails
        before = self.file(proj).read_bytes()
        with mock.patch.object(ns.os, "scandir", denied), self.assertRaises(ns.Fail) as c:
            ns.append_events(proj, {"code": A}, "codex", W, [{"kind": "work.note", "text": "after"}])
        self.assertIn("ยังไม่บันทึก", str(c.exception))
        self.assertEqual(self.file(proj).read_bytes(), before, "0.6.0 wrote one line over the two that were there")
        self.assertEqual(len(self.state(proj)["issues"]), 1)
        self.assertEqual([p.name for p in self.file(proj).parent.iterdir()], [self.file(proj).name], "no temp file left")

    def test_h1_work_folder_entry_or_own_file_cannot_be_read_under_the_lock(self):
        proj = self.project()
        self.add(proj, A, "prior")
        work, real = ns.tracker_dir(proj) / W, os.scandir
        before = self.file(proj).read_bytes()

        def no_work_listing(path):
            if Path(path) == work:
                raise OSError(5, "Input/output error")
            return real(path)

        class Entry:
            def __init__(self, e):
                self.e, self.name, self.path = e, e.name, e.path

            def is_dir(self):
                raise OSError(5, "Input/output error")

        def no_entry_check(path):
            return iter([Entry(e) for e in real(path)]) if Path(path) == work.parent else real(path)
        real_read = Path.read_bytes

        def no_read(p):
            if p == self.file(proj):
                raise PermissionError(13, "Permission denied")
            return real_read(p)
        for what, patch in (("work folder listing", mock.patch.object(ns.os, "scandir", no_work_listing)),
                            ("work folder entry", mock.patch.object(ns.os, "scandir", no_entry_check)),
                            ("own file", mock.patch.object(Path, "read_bytes", no_read))):
            with self.subTest(fails=what):
                self.state(proj)
                with patch, self.assertRaises(ns.Fail) as c:
                    ns.append_events(proj, {"code": A}, "codex", W, [{"kind": "work.note", "text": "after"}])
                self.assertIn("ยังไม่บันทึก", str(c.exception))
                self.assertEqual(real_read(self.file(proj)), before)
        self.assertEqual(len(self.state(proj)["issues"]), 1)
        # the same through the command line: exit 1, a Thai message, nothing written, no page rebuilt from nothing
        self.state(proj)
        with mock.patch.object(Path, "read_bytes", no_read):
            rc, out, err = self.cli(proj, "track", "note", W, "x")
        self.assertEqual((rc, real_read(self.file(proj))), (1, before))
        self.assertIn("อ่านไฟล์ของคุณ", err)

    def test_h1_interrupt_before_the_rename_keeps_the_file_still(self):
        proj = self.project()
        prior = self.file(proj).read_bytes()
        program = ("import sys, os\nfrom pathlib import Path\nsys.path.insert(0, sys.argv[1])\nimport nsteam as ns\n"
                   "ns.os.replace = lambda *a: os._exit(53)\n"
                   "ns.append_events(Path(sys.argv[2]), {'code': 'SRP'}, 'codex', 'REQ-001', [{'kind': 'work.note', 'text': 'later'}])\n")
        r = subprocess.run([sys.executable, "-c", program, str(NSTEAM.parent), str(proj)])
        self.assertEqual((r.returncode, self.file(proj).read_bytes()), (53, prior))
        # the process died holding the lock: the next writer gets it at once
        self.append(proj, A, "work.note", text="next")
        self.assertEqual(self.state(proj)["note"], "next")

    # ---- H2: the lock

    def test_h2_twelve_processes_of_one_person_still(self):
        proj = self.project()
        env = dict(os.environ, NSTEAM_EMAIL="srp@example.test", NSTEAM_LOCK_WAIT="60")
        jobs = [subprocess.Popen([sys.executable, str(NSTEAM), "--project", str(proj), "track", "issue", "add", W, "--type", "task",
                                  "--title", str(i)], stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env) for i in range(12)]
        for proc in jobs:
            out, err = proc.communicate(timeout=120)
            self.assertEqual(proc.returncode, 0, (out, err))
        evs = [json.loads(x) for x in self.file(proj).read_text(encoding="utf-8").splitlines()]
        self.assertEqual((len({e["id"] for e in evs}), len(self.state(proj)["issues"])), (13, 12))
        self.assertEqual(len(self.page(proj)["works"][0]["issues"]), 12, "the page written last has all of them")

    def test_h2_a_held_lock_is_never_judged_by_age_and_a_killed_holder_frees_it(self):
        proj = self.project()
        code = ("import sys, time\nfrom pathlib import Path\nsys.path.insert(0, sys.argv[1])\nimport nsteam\n"
                "nsteam.lock_acquire(Path(sys.argv[2]), 'test')\nprint('held', flush=True)\ntime.sleep(600)\n")
        holder = subprocess.Popen([sys.executable, "-c", code, str(NSTEAM.parent), str(proj)], stdout=subprocess.PIPE)
        self.addCleanup(lambda: (holder.kill(), holder.wait(), holder.stdout.close()))
        self.assertEqual(holder.stdout.readline().strip(), b"held")
        lock = ns.lock_path(proj, "test")
        age = time.time() - 601
        os.utime(lock, (age, age))          # 0.6.0: "age 601, pid alive, deemed stale"
        with mock.patch.dict(os.environ, NSTEAM_LOCK_STALE="1"), self.assertRaises(ns.Fail) as c:
            ns.lock_acquire(proj, "test")
        self.assertIn("กำลังถูกใช้โดยอีกคำสั่งหนึ่ง", str(c.exception))
        self.assertIsNone(holder.poll(), "the holder still runs and still holds the lock")
        holder.kill()
        holder.wait()
        with mock.patch.dict(os.environ, NSTEAM_LOCK_WAIT="0"):
            got = ns.lock_acquire(proj, "test")     # free right after, with no waiting and nothing to break
        self.assertTrue(ns.lock_held(got))
        ns.lock_release(got)
        self.assertFalse(ns.lock_held(got))

    def test_h2_the_lock_file_is_never_renamed_or_removed(self):
        # 0.6.0 moved the lock file aside to judge it, and a third contender took the name in that gap.
        proj = self.project()
        lock = ns.lock_path(proj, "track\n%s\n%s" % (W, A))
        moved = []
        real_rename, real_replace, real_unlink = os.rename, os.replace, os.unlink

        def watch(real):
            def call(src, *rest, **kw):
                if Path(str(src)).parent == lock.parent:
                    moved.append(str(src))
                return real(src, *rest, **kw)
            return call
        with mock.patch.object(ns.os, "rename", watch(real_rename)), mock.patch.object(ns.os, "replace", watch(real_replace)), \
                mock.patch.object(ns.os, "unlink", watch(real_unlink)):
            for n in range(3):
                self.add(proj, A, "issue %d" % n)
            self.publish(proj)
        self.assertEqual(moved, [])
        self.assertTrue(lock.exists())
        self.assertEqual({p.suffix for p in lock.parent.iterdir()}, {".lock"})
        self.assertEqual({p.stat().st_size for p in lock.parent.iterdir()}, {0})
        for gone in ("lock_stale", "lock_remove", "_lock_create", "pid_alive"):
            self.assertFalse(hasattr(ns, gone))

    def test_h2_lock_folder_location(self):
        proj = self.project()
        for bad in ("relative", str(proj / "locks"), str(proj)):
            with mock.patch.dict(os.environ, NSTEAM_LOCK_DIR=bad), self.assertRaises(ns.Fail):
                ns.lock_dir(proj)
        # 0.6.0: "sibling of project in same simulated sync root accepted: True"
        root = self.base / "Google Drive"
        synced = root / "project"
        synced.mkdir(parents=True)
        for bad in (root / "shared-locks", root, root / "a" / "b"):
            with mock.patch.dict(os.environ, NSTEAM_LOCK_DIR=str(bad)), self.assertRaises(ns.Fail) as c:
                ns.lock_dir(synced)
            self.assertIn("ซิงก์", str(c.exception))
        self.assertEqual(ns.lock_dir(synced), self.base / "locks")
        self.assertEqual(ns.sync_root(synced), root)
        self.assertIsNone(ns.sync_root(proj))

    def test_h2_the_page_is_read_built_and_replaced_under_its_lock_still(self):
        proj = self.project()
        self.add(proj, A, "visible")
        lock, seen = ns.lock_path(proj, ns.DASH_NAME), []
        real_fold, real_write = ns.fold_work, ns.atomic_write

        def fold(*a, **kw):
            seen.append(("read", ns.lock_held(lock)))
            return real_fold(*a, **kw)

        def write(p, *a, **kw):
            seen.append(("replace", ns.lock_held(lock)))
            return real_write(p, *a, **kw)
        with mock.patch.object(ns, "fold_work", fold), mock.patch.object(ns, "atomic_write", write):
            ok, _ = self.publish(proj)
        self.assertTrue(ok)
        self.assertEqual(seen, [("read", True), ("replace", True)])
        self.assertFalse(ns.lock_held(lock))

    # ---- the page is never replaced by a picture of nothing

    def test_page_is_kept_when_the_source_cannot_be_listed_is_busy_or_is_missing(self):
        proj = self.project()
        self.add(proj, A, "visible")
        page = proj / "_claude" / ns.DASH_NAME
        self.assertTrue(self.publish(proj)[0])
        before = page.read_bytes()
        root, real = ns.tracker_dir(proj), os.scandir

        def denied(path):
            if Path(path) == root:
                raise PermissionError(13, "simulated unavailable listing")
            return real(path)
        with mock.patch.object(ns.os, "scandir", denied):
            self.assertEqual((self.publish(proj)[0], page.read_bytes()), (False, before))
        with mock.patch.object(ns, "lock_acquire", side_effect=ns.Fail("busy")):
            self.assertEqual((self.publish(proj)[0], page.read_bytes()), (False, before))
        # 0.6.0: "missing root after first render: published true, works 0, warnings []"
        root.rename(root.with_name("temporarily-unavailable"))
        ok, out = self.publish(proj)
        self.assertEqual((ok, page.read_bytes()), (False, before))
        self.assertIn("หน้าเดิมแสดง 1 รหัสงาน", out)
        rc, out, _ = self.cli(proj, "dashboard")
        self.assertEqual((rc, page.read_bytes()), (1, before))
        rc, out, _ = self.cli(proj, "start")
        self.assertEqual((rc, page.read_bytes()), (0, before))
        self.assertIn("หน้าเดิมถูกเก็บไว้", out)
        # an empty tracker folder (created, content not arrived yet) is no better
        root.mkdir()
        self.assertEqual((self.publish(proj)[0], page.read_bytes()), (False, before))
        # the user says the work really is gone
        rc, out, _ = self.cli(proj, "dashboard", "--accept-empty")
        self.assertEqual((rc, self.page(proj)["works"]), (0, []))

    def test_all_event_files_of_a_work_unreadable_is_broken_not_untracked(self):
        proj = self.project()
        (ns.handoff_dir(proj) / ("20261201-0900_SRPถึงTC_%s_spec.md" % W)).write_text(
            "# Spec\n- **ประเภท:** FC-TC\n- **สถานะ:** รอรับ\n", encoding="utf-8")
        real = Path.read_bytes

        def partial(path):
            if path == self.file(proj):
                raise PermissionError(13, "temporary read error")
            return real(path)
        with mock.patch.object(Path, "read_bytes", partial):
            d = self.data(proj)
        # 0.6.0: tracked 0, broken 0, untracked ["REQ-001"]
        self.assertEqual((len(d["works"]), [b["id"] for b in d["broken"]], d["untracked"]), (0, [W], []))
        self.assertEqual((d["broken"][0]["handoffs"], d["broken"][0]["list"][0]["status"]), (1, "รอรับ"))
        self.assertIn("อ่านไฟล์ข้อมูลของรหัสงานนี้ไม่ได้เลย", d["broken"][0]["reason"])
        self.assertTrue(any("PermissionError" in x or "temporary read error" in x for x in d["warnings"]))
        # and a page that shows the work is not replaced by one that shows it as broken AND empty of everything else
        with mock.patch.object(Path, "read_bytes", partial):
            ns.forget(proj)
            with self.assertRaises(ns.Fail) as c:
                ns.get_work(proj, W)
        self.assertIn("ไม่ได้ในตอนนี้", str(c.exception))

    # ---- H3: DONE only when certain

    def test_h3_gate_progression_reopen_and_tie_still(self):
        proj = self.project()
        phases = [self.state(proj)["stage"]]
        self.handoff(proj, P, 1, "one", ns.ST_CLOSED, "2026-12-02 09:00:00")
        phases.append(self.state(proj)["stage"])
        second = self.handoff(proj, P, 3, "two", ns.ST_WAIT)
        phases.append(self.state(proj)["stage"])
        self.handoff(proj, P, 3, "two", ns.ST_CLOSED, "2026-12-04 09:00:00")
        phases.append(self.state(proj)["stage"])
        with self.clock("2026-12-05T09:00:00+07:00"):
            ns._set_status(second, ns.ST_WAIT, P)
        phases.append(self.state(proj)["stage"])
        self.assertEqual(phases, ["FC_SPEC", "DONE", "DEPLOY", "DONE", "DEPLOY"])
        self.handoff(proj, P, 3, "same", ns.ST_CLOSED, "2026-12-04 09:00:00")
        stage, warns = self.stage(proj)
        self.assertEqual(stage, "DEPLOY")
        self.assertTrue(any(W in x and "เวลาส่งตรงกัน" in x for x in warns))
        self.assertEqual(self.data(proj)["works"][0]["stage_since"], "2026-12-03")

    def test_h3_latest_round_unreadable(self):
        proj = self.project()
        self.handoff(proj, P, 1, "one", ns.ST_CLOSED, "2026-12-02 09:00:00")
        second = self.handoff(proj, P, 3, "two", ns.ST_WAIT)
        read = ns.read_text

        def partial(p):
            if p == second:
                raise PermissionError("partial sync")
            return read(p)
        with mock.patch.object(ns, "read_text", partial):
            d = self.data(proj)
        w = d["works"][0]
        self.assertEqual(w["stage"], "DEPLOY", "0.6.0 fell back to the older closed round and showed DONE")
        self.assertNotIn(8, w["evidence"])
        self.assertIn("ยังไม่รับรองว่า เสร็จ", w["stage_note"])
        mine = [x for x in d["warnings"] if x.startswith(W + ": ยังไม่รับรองว่างานเป็น เสร็จ")]
        self.assertEqual(len(mine), 1, d["warnings"])
        self.assertIn(second.name, mine[0])
        # a file that arrived without its header (cut off), and a copy whose name no longer parses
        self.assertEqual(self.stage(proj)[0], "DEPLOY")
        second.unlink()
        self.assertEqual(self.stage(proj)[0], "DONE")
        cut = ns.handoff_dir(proj) / ("20261203-0900_PIMถึงTC_%s_two.md" % W)
        cut.write_text("# Test\n", encoding="utf-8")
        stage, warns = self.stage(proj)
        self.assertEqual(stage, "DEPLOY")
        self.assertTrue(any(W in x and cut.name in x for x in warns))
        cut.unlink()
        odd = ns.handoff_dir(proj) / ("PIM %s deploy round two.md" % W)
        odd.write_text("x", encoding="utf-8")
        self.assertEqual(self.stage(proj)[0], "DEPLOY")
        odd.rename(odd.with_name("notes about something else.md"))
        self.assertEqual(self.stage(proj)[0], "DONE", "a stray file that does not name the work ID blocks nothing")

    def test_h3_role_removed_from_the_author_of_the_latest_round(self):
        proj = self.project()
        self.handoff(proj, P, 1, "one", ns.ST_CLOSED, "2026-12-02 09:00:00")
        team = proj / "_claude" / "TEAM.md"
        initial = team.read_text(encoding="utf-8")
        team.write_text(initial.replace("| TEE | TC |", "| TEE | PM |"), encoding="utf-8")
        new = self.handoff(proj, B, 4, "newpm", ns.ST_WAIT)
        self.assertEqual(self.stage(proj)[0], "DEPLOY")
        team.write_text(initial, encoding="utf-8")          # TEAM.md edited by hand: no history, judged as of now
        d = self.data(proj)
        w = d["works"][0]
        self.assertEqual(w["stage"], "DEPLOY", "0.6.0: before DEPLOY, after DONE")
        self.assertEqual(w["stage_note"], "ยังไม่รับรองว่า เสร็จ: ระบุรอบ Deploy ล่าสุดไม่ได้")
        self.assertEqual(sum(x.startswith(W + ": ยังไม่รับรองว่างานเป็น เสร็จ") and new.name in x for x in d["warnings"]), 1)
        self.assertEqual(sum("ไม่มีบทบาท PM" in x and x.startswith(W + ": Handoff PM-TC") for x in d["warnings"]), 1)
        # an excluded round that is OLDER than the closed one says nothing about which round is the latest
        new.unlink()
        self.handoff(proj, B, 1, "older", ns.ST_WAIT, sent="2026-11-30 09:00:00")
        self.assertEqual(self.stage(proj)[0], "DONE")

    def test_h3_two_time_zones(self):
        # 0.6.0: "older 09:00Z closed and newer 10:30Z open -> DONE, no warning": 16:00 was compared with 10:30.
        proj = self.project()
        team = proj / "_claude" / "TEAM.md"
        team.write_text(team.read_text(encoding="utf-8").replace("| TEE | TC |", "| TEE | PM |"), encoding="utf-8")
        import datetime as dt
        for code, iso, closed in ((P, "2026-12-05T16:00:00+07:00", True), (B, "2026-12-05T10:30:00+00:00", False)):
            t = dt.datetime.fromisoformat(iso)
            src = "# Test\n- **ประเภท:** PM-TC\n- **วันที่:** placeholder\n- **สถานะ:** %s\n" % (ns.ST_CLOSED if closed else ns.ST_WAIT)
            if closed:
                src += "- **ปิดเมื่อ:** 2026-12-05 16:15:00 +07:00 โดย PIM\n"
            issued = ns.stamp_sent(src, t)
            self.assertIn("- **วันที่:** " + iso[:10] + " " + iso[11:19] + " " + iso[19:], issued, "the stamp carries its offset")
            (ns.handoff_dir(proj) / (t.strftime("%Y%m%d-%H%M") + "_%sถึงTC_%s_round.md" % (code, W))).write_text(issued, encoding="utf-8")
        d = self.data(proj)
        self.assertEqual((d["works"][0]["stage"], d["warnings"]), ("DEPLOY", []))
        self.assertEqual([h["from"] for h in d["works"][0]["handoffs"]], [P, B], "in the order things happened")
        self.assertEqual([h["at"] for h in d["works"][0]["handoffs"]], ["2026-12-05 16:00", "2026-12-05 10:30"], "shown as each sender's clock had it")
        # the same moment sent from two zones is a tie, as two files with the same local time are
        ns.handoff_dir(proj).joinpath("20261205-1730_PIMถึงTC_%s_same.md" % W).write_text(
            "# Test\n- **ประเภท:** PM-TC\n- **วันที่:** 2026-12-05 17:30:00 +07:00\n- **สถานะ:** %s\n- **ปิดเมื่อ:** 2026-12-05 18:00:00 +07:00 โดย PIM\n" % ns.ST_CLOSED,
            encoding="utf-8")
        stage, warns = self.stage(proj)
        self.assertEqual(stage, "DEPLOY")
        self.assertTrue(any("เวลาส่งตรงกัน" in x for x in warns))

    def test_h3_stamps_written_by_the_commands_carry_the_offset_and_old_files_use_the_project_zone(self):
        proj = self.project()
        with self.clock("2026-12-05T10:00:00", NSTEAM_TZ="+09:00"):
            rc, out, err = self.cli(proj, "handoff", "new", "--type", "PM-TC", "--work", W, "--topic", "tokyo", email=P)
            draft = Path(re.search(r"^DRAFT: (.+)$", out, re.M).group(1)).name
            self.assertEqual(self.cli(proj, "handoff", "send", draft, email=P)[0], 0)
            sent = ns.handoff_dir(proj) / draft
            self.assertIn("- **วันที่:** 2026-12-05 10:00:00 +09:00\n", sent.read_text(encoding="utf-8"))
        with self.clock("2026-12-05T11:00:00", NSTEAM_TZ="+09:00"):
            self.assertEqual(self.cli(proj, "handoff", "close", draft, email=P)[0], 0)
            self.assertIn("- **ปิดเมื่อ:** 2026-12-05 11:00:00 +09:00 โดย PIM\n", sent.read_text(encoding="utf-8"))
        self.assertEqual(self.stage(proj), ("DONE", []))
        self.assertEqual(self.data(proj)["works"][0]["stage_since"], "2026-12-05")
        # An old file without an offset, 09:30 local. In a +07:00 project that is 02:30Z, after the 01:00Z round
        # above: it is the latest round and it is open. In a +09:00 project it is 00:30Z, before it.
        self.handoff(proj, P, 5, "old-style", ns.ST_WAIT, sent="2026-12-05 09:30:00")
        self.assertEqual(self.stage(proj)[0], "DEPLOY")
        cfg = proj / "_claude" / "nsteam.json"
        cfg.write_text('{"name":"Review","timezone":"+09:00"}', encoding="utf-8")
        self.assertEqual(self.stage(proj)[0], "DONE")
        cfg.write_text('{"name":"Review","timezone":"Bangkok"}', encoding="utf-8")
        stage, warns = self.stage(proj)
        self.assertEqual(stage, "DEPLOY")
        self.assertTrue(any("timezone" in x and "+07:00" in x for x in warns))
        # init writes the default into a new project
        fresh = self.base / "fresh"
        fresh.mkdir()
        self.assertEqual(self.cli(fresh, "init", "--new")[0], 0)
        self.assertEqual(json.loads((fresh / "_claude" / "nsteam.json").read_text(encoding="utf-8"))["timezone"], "+07:00")

    def test_h3_closed_round_without_a_close_time(self):
        proj = self.project()
        first = self.handoff(proj, P, 1, "legacy", ns.ST_CLOSED)
        os.utime(first, (time.time(), time.time()))
        d = self.data(proj)
        w = d["works"][0]
        # 0.6.0: stage DONE, date = the day the file was last touched
        self.assertEqual((w["stage"], w["stage_since"], w["handoffs"][0]["closed_at"]), ("DEPLOY", "2026-12-01", ""))
        self.assertEqual(w["stage_note"], "ยังไม่รับรองว่า เสร็จ: ไม่มีเวลาปิดที่ยืนยันได้")
        self.assertEqual(sum(x.startswith(W + ": ยังไม่รับรอง") and "ไม่มีเวลาปิด" in x and first.name in x for x in d["warnings"]), 1)
        # the way out the warning names: the PM reopens and closes again, which records the time
        with self.clock("2026-12-06T10:00:00+07:00"):
            self.assertEqual(self.cli(proj, "handoff", "close", first.name, "--status", "รับแล้ว", email=P)[0], 0)
            self.assertEqual(self.cli(proj, "handoff", "close", first.name, email=P)[0], 0)
        d = self.data(proj)
        self.assertEqual((d["works"][0]["stage"], d["works"][0]["stage_since"], d["warnings"]), ("DONE", "2026-12-06", []))

    # ---- H4: one person, two machines

    def branches(self):
        """The same person (and one other) working on two machines that do not see each other."""
        original = self.project()
        base = self.add(original, A, "common")
        made = []
        for who, label, mid in ((A, "left", MID), (B, "right", MID2)):
            clone = self.base / label
            shutil.copytree(original, clone)
            with self.machine(mid):
                own = self.add(clone, A, label)
                self.append(clone, A, "issue.note", ref=own["id"], text=label)
                self.append(clone, who, "issue.update", ref=base["id"], set={"detail": label})
            made.append(clone)
        return original, made

    def test_h4_event_file_is_per_machine_and_the_machine_id_is_kept_outside_the_project(self):
        proj = self.project()
        self.assertEqual([p.name for p in (ns.tracker_dir(proj) / W).iterdir()], ["SRP@%s.jsonl" % MID])
        with mock.patch.dict(os.environ):
            del os.environ["NSTEAM_MACHINE_ID"]
            first = ns.machine_id()
            self.assertRegex(first, r"^[a-z2-7]{6,8}$")
            store = self.base / "home" / ".nsteam" / "machine-id"
            # 0.6.2: the file also records the name of the computer, on a second line
            self.assertEqual((store.read_text(encoding="utf-8").split("\n")[0], ns.machine_id()), (first, first), "made once, then stable")
            self.assertNotIn(str(proj), str(store))
            self.add(proj, A, "from the stored id")
            self.assertTrue(self.file(proj, A, first).exists())
            # 0.6.2: a file that holds no id was left by a command that died while making it. It is put aside
            # (not deleted), a new id is made and a warning says so. 0.6.1 stopped until somebody deleted the file.
            store.write_text("NOT VALID", encoding="utf-8")
            o = io.StringIO()
            with contextlib.redirect_stdout(o):
                again = ns.machine_id()
            self.assertRegex(again, r"^[a-z2-7]{8}$")
            self.assertNotEqual(again, first)
            self.assertIn("คำเตือน", o.getvalue())
            aside = [p for p in store.parent.iterdir() if p.name.startswith("machine-id.unusable-")]
            self.assertEqual([p.read_text(encoding="utf-8") for p in aside], ["NOT VALID"], "put aside, never silently lost")
        with self.machine("Bad Id"), self.assertRaises(ns.Fail):
            ns.machine_id()
        self.assertEqual(ns.split_event_name("SRP@k3m7qa2x (1) (2)"), ("SRP", "k3m7qa2x", " (1) (2)"))
        self.assertEqual(ns.split_event_name("SRP"), ("SRP", "", ""))
        self.assertEqual(ns.split_event_name("SRP-DESKTOP-AB12CD"), ("SRP", "", "-DESKTOP-AB12CD"))

    def test_h4_sync_that_overwrites_without_a_copy_loses_nothing(self):
        # 0.6.0: "overwrite 0: titles [common, right]", "overwrite 1: titles [common, left]", no warning
        original, (left, right) = self.branches()
        got = []
        for plain, other in ((left, right), (right, left)):
            dest = self.base / ("lost-%s" % plain.name)
            shutil.copytree(plain, dest)
            for f in (ns.tracker_dir(other) / W).iterdir():
                was = ns.tracker_dir(original) / W / f.name
                if not (was.exists() and was.read_bytes() == f.read_bytes()):       # the sync client sends what changed
                    shutil.copyfile(f, ns.tracker_dir(dest) / W / f.name)           # ... and overwrites, no "(1)"
            w = self.state(dest)
            self.assertEqual(sorted(x["title"] for x in w["issues"]), ["common", "left", "right"])
            self.assertEqual(len(w["history"]), 8)
            self.assertFalse(w["copies"])
            got.append(([(x["id"], x["title"], [n["text"] for n in x["notes"]]) for x in w["issues"]], w["history"]))
        self.assertEqual(got[0], got[1], "the order of syncing does not change the result")
        # both were written in the same second by the same person: the event id decides which one keeps the plain
        # number, the same way on every machine; each note stays with its own issue
        self.assertEqual([x[0] for x in got[0][0]], ["REQ-001-SRP-01", "REQ-001-SRP-02", "REQ-001-SRP-02b"])
        self.assertEqual(sorted(x[1:] for x in got[0][0]), [("common", []), ("left", ["left"]), ("right", ["right"])])
        # numbering reads every machine's file of the person
        with self.machine("zzzzzz22"):
            self.assertEqual(self.add(dest, A, "third machine")["issue"], "REQ-001-SRP-03")

    def test_h4_copies_folders_and_files_of_0_6_0_are_all_read_and_never_written(self):
        original, (left, right) = self.branches()
        for n, (plain, other) in enumerate(((left, right), (right, left))):
            dest = self.base / ("merged%d" % n)
            shutil.copytree(plain, dest)
            dc = ns.tracker_dir(dest)
            shutil.copytree(ns.tracker_dir(other) / W, dc / (W + " (1)"))
            for f in (ns.tracker_dir(other) / W).iterdir():
                shutil.copyfile(f, dc / W / (f.stem + " (1).jsonl"))
            w = self.state(dest)
            pairs = [(x["id"], x["title"]) for x in w["issues"]]
            self.assertEqual((len(w["history"]), [x[0] for x in pairs], sorted(x[1] for x in pairs)),
                             (8, ["REQ-001-SRP-01", "REQ-001-SRP-02", "REQ-001-SRP-02b"], ["common", "left", "right"]))
        # a file as 0.6.0 named it: read as one more machine of that person, counted for numbering, left alone
        proj = self.project(create=False)
        old = ns.tracker_dir(proj) / W / "SRP.jsonl"
        old.parent.mkdir(parents=True)
        rows = [{"v": 1, "id": "o1", "at": "2026-11-30T09:00:00+07:00", "by": A, "agent": "claude", "work": W, "kind": "work.create", "title": "from 0.6.0",
                 "module": "", "type": "", "priority": "", "owner": "", "due": ""},
                {"v": 1, "id": "o2", "at": "2026-11-30T09:00:01+07:00", "by": A, "agent": "claude", "work": W, "kind": "issue.add", "issue": "REQ-001-SRP-01",
                 "type": "task", "title": "old issue", "detail": "", "assignee": "", "due": "", "severity": "medium", "source": ""}]
        old.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
        before = old.read_bytes()
        self.assertEqual([(i["id"], i["title"]) for i in self.state(proj)["issues"]], [("REQ-001-SRP-01", "old issue")])
        self.assertEqual(self.add(proj, A, "new issue")["issue"], "REQ-001-SRP-02")
        self.assertEqual(old.read_bytes(), before, "never written again")
        self.assertEqual(sorted(p.name for p in old.parent.iterdir()), ["SRP.jsonl", "SRP@%s.jsonl" % MID])
        w = self.state(proj)
        self.assertEqual(([i["title"] for i in w["issues"]], w["warnings"], w["copies"]), (["old issue", "new issue"], [], []))

    def test_h4_start_rebuilds_a_page_that_is_older_than_the_files(self):
        # 0.6.0: "page synced after tracker: folded 2, displayed before rebuild 1"
        p = self.project()
        r = self.base / "offline-page"
        shutil.copytree(p, r)
        for target, actor, mid in ((p, A, MID), (r, B, MID2)):
            with self.machine(mid):
                self.add(target, actor, actor)
            self.publish(target)
        shutil.copyfile(self.file(r, B, MID2), self.file(p, B, MID2))
        page = p / "_claude" / ns.DASH_NAME
        shutil.copyfile(r / "_claude" / ns.DASH_NAME, page)        # the other machine's page arrives last
        old = time.time() - 3600
        os.utime(self.file(p, B, MID2), (old, old))                # a synced file keeps the time it was written
        self.assertEqual((len(self.state(p)["issues"]), len(self.page(p)["works"][0]["issues"])), (2, 1))
        rc, out, _ = self.cli(p, "start")
        self.assertEqual(rc, 0)
        self.assertIn("DASHBOARD: _claude/DASHBOARD.html (เขียนใหม่)", out)
        self.assertEqual(len(self.page(p)["works"][0]["issues"]), 2)
        before = page.read_bytes()
        rc, out, _ = self.cli(p, "start")
        self.assertNotIn("DASHBOARD:", out)
        self.assertEqual(page.read_bytes(), before)
        text = page.read_text(encoding="utf-8")
        self.assertIn("ข้อมูลเท่าที่ซิงก์มาถึงเครื่องที่สร้างหน้า ณ", text)
        self.assertIn("ไฟล์ของสมาชิกคนอื่นที่ซิงก์มาถึงทีหลังยังไม่อยู่ในหน้านี้จนกว่าหน้าจะถูกสร้างใหม่", text)
        # a project nobody has tracked anything in: start makes no page
        bare = self.project(create=False)
        self.assertEqual(self.cli(bare, "start")[0], 0)
        self.assertFalse((bare / "_claude" / ns.DASH_NAME).exists())

    # ---- H5: only copies of DASHBOARD.html are deleted

    def test_h5_other_reports_survive(self):
        p = self.project()
        c = p / "_claude"
        keep = [c / "DASHBOARD-budget (1).html", c / "DASHBOARD_old.html", c / "DASHBOARD-budget.html", c / "DASHBOARDS (1).html"]
        gone = [c / "DASHBOARD (1).html", c / "DASHBOARD (2).html", c / "DASHBOARD (1) (1).html", c / "DASHBOARD-DESKTOP-AB12CD.html"]
        for f in keep + gone:
            f.write_text("budget report", encoding="utf-8")
        ok, out = self.publish(p)
        self.assertTrue(ok)
        self.assertEqual([f.name for f in keep if not f.exists()], [], "0.6.0 deleted DASHBOARD-budget (1).html")
        self.assertEqual([f.name for f in gone if f.exists()], [])
        self.assertEqual(out.count("ลบสำเนาที่ซิงก์ชนกัน"), len(gone))

    # ---- H6: a saved event is never duplicated by a retry

    def test_h6_page_write_fails_then_the_same_command_is_run_again(self):
        proj = self.project()
        args = ("track", "issue", "add", W, "--type", "task", "--title", "retry")
        with mock.patch.object(ns, "atomic_write", side_effect=OSError("page unavailable")):
            rc, out, err = self.cli(proj, *args)
        self.assertEqual(rc, 0, "the save succeeded: 0.6.0 ended in an error here")
        self.assertIn("ISSUE: เพิ่ม REQ-001-SRP-01", out)
        self.assertIn("DASHBOARD: สร้างหน้าไม่สำเร็จ (page unavailable)", out)
        self.assertIn("บันทึกแล้ว REQ-001-SRP-01 |", out)
        self.assertIn("ให้รันเฉพาะคำสั่ง dashboard", out)
        self.assertEqual(len(self.state(proj)["issues"]), 1)
        rc, out, err = self.cli(proj, *args)
        self.assertEqual(rc, 1)
        self.assertIn("มี Issue นี้แล้ว: REQ-001-SRP-01", err)
        self.assertIn("--force", err)
        self.assertEqual(len(self.state(proj)["issues"]), 1, "0.6.0: after_error 1, after_retry 2")
        self.assertEqual(self.cli(proj, "dashboard")[0], 0)
        self.assertEqual([i["id"] for i in self.page(proj)["works"][0]["issues"]], ["REQ-001-SRP-01"])
        # not a repeat: another type, another title, another person, another machine, later, or said so
        self.assertEqual(self.cli(proj, "track", "issue", "add", W, "--type", "bug", "--title", "retry")[0], 0)
        self.assertEqual(self.cli(proj, "track", "issue", "add", W, "--type", "task", "--title", "retry 2")[0], 0)
        self.assertEqual(self.cli(proj, *args, email=B)[0], 0)
        with self.machine(MID2):
            self.assertEqual(self.cli(proj, *args)[0], 0)
        self.assertEqual(self.cli(proj, "track", "issue", "add", W, "--type", "task", "--title", " RETRY ")[0], 1, "case and spaces do not make it new")
        with self.clock("2026-12-01T09:02:00+07:00"):
            self.assertEqual(self.cli(proj, *args)[0], 1, "two minutes")
        with self.clock("2026-12-01T09:02:01+07:00"):
            self.assertEqual(self.cli(proj, *args)[0], 0)
            rc, out, _ = self.cli(proj, *args, "--force")
            self.assertEqual(rc, 0)
            self.assertIn("ISSUE: เพิ่ม", out)
        self.assertEqual(sum(i["title"] == "retry" and i["type"] == "task" for i in self.state(proj)["issues"]), 5)

    def test_h6_every_writing_command_ends_with_0_when_only_the_page_failed(self):
        proj = self.project()
        self.assertEqual(self.cli(proj, "track", "issue", "add", W, "--type", "task", "--title", "one", "--assignee", B)[0], 0)
        doc = proj / "a.docx"
        doc.write_bytes(b"x")
        for who, args in ((A, ("track", "note", W, "progress")), (A, ("track", "issue", "update", "REQ-001-SRP-01", "--status", "doing")),
                          (A, ("track", "issue", "close", "REQ-001-SRP-01", "--resolution", "done")),
                          (A, ("track", "issue", "reopen", "REQ-001-SRP-01")), (A, ("track", "object", "add", W, "--id", "customscript_x")),
                          (A, ("track", "object", "rm", W, "--id", "customscript_x")), (A, ("track", "doc", "add", W, "--path", "a.docx")),
                          (A, ("track", "doc", "rm", W, "--path", "a.docx")), (P, ("track", "set", W, "--priority", "High")),
                          (P, ("track", "stage", W, "--set", "HOLD")), (B, ("track", "new", "REQ-002", "--title", "second"))):
            with self.subTest(command=args[:3]):
                before = sum(len(f.read_bytes().splitlines()) for f in ns.tracker_dir(proj).rglob("*.jsonl"))
                with mock.patch.object(ns, "atomic_write", side_effect=OSError("page unavailable")):
                    rc, out, err = self.cli(proj, *args, email=who)
                self.assertEqual(rc, 0, err)
                self.assertNotIn("ERROR", err)
                self.assertIn("บันทึกแล้ว REQ-00", out)
                self.assertIn("ให้รันเฉพาะคำสั่ง dashboard", out)
                self.assertEqual(sum(len(f.read_bytes().splitlines()) for f in ns.tracker_dir(proj).rglob("*.jsonl")), before + 1)

    # ---- M1: membership and roles

    def test_m1_a_code_that_is_not_in_team_md_adds_nothing(self):
        proj = self.project()
        d = ns.tracker_dir(proj) / W
        rec = {"v": 1, "id": "z1", "at": "2026-12-01T08:59:00+07:00", "by": "ZED", "agent": "x", "work": W, "kind": "issue.add",
               "issue": "REQ-001-ZED-01", "type": "task", "title": "outsider", "detail": "", "assignee": "", "due": "", "severity": "medium", "source": ""}
        (d / "ZED@aaaaaa22.jsonl").write_text(json.dumps(rec) + "\n" + json.dumps(dict(rec, id="z2", kind="work.note", text="hello")) + "\n", encoding="utf-8")
        w = self.state(proj)
        self.assertEqual((w["issues"], w["note"]), ([], ""), "0.6.0 let the issue of ZED in")
        self.assertEqual(len(w["warnings"]), 1)
        self.assertIn("ไม่นับ 2 รายการของ ZED", w["warnings"][0])
        self.assertIn("TEAM.md", w["warnings"][0])
        # the commands say the same
        rc, _, err = self.cli(proj, "track", "note", W, "x", email="ZED")
        self.assertEqual(rc, 1)
        self.assertIn("ยังไม่ได้ลงทะเบียน", err)
        # once the person is a member the events count, with the roles of a member who had none then
        self.assertEqual(self.cli(proj, "register", "--name", "Zed", "--code", "ZED", "--roles", "PM", email="ZED")[0], 0)
        w = self.state(proj)
        self.assertEqual(([i["id"] for i in w["issues"]], w["note"], w["warnings"]), (["REQ-001-ZED-01"], "hello", []))

    def test_m1_roles_are_judged_at_the_time_of_the_event(self):
        proj = self.project()
        d = ns.tracker_dir(proj) / W

        def by_hand(code, n, at, **payload):
            with open(d / ("%s@handmade.jsonl" % code), "a", encoding="utf-8") as f:
                f.write(json.dumps(dict({"v": 1, "id": "%s-%d" % (code, n), "at": "2026-12-01T%s+07:00" % at, "by": code, "agent": "x", "work": W}, **payload)) + "\n")
        by_hand(B, 1, "09:10:00", kind="work.set", set={"title": "set by TC"})
        by_hand(B, 2, "09:10:01", kind="stage.set", value="CANCELLED")
        by_hand(P, 1, "09:20:00", kind="work.set", set={"priority": "High"})
        with self.clock("2026-12-01T10:00:00+07:00"):
            w = self.state(proj)
            self.assertEqual((w["title"], w["stage"], w["priority"]), ("initial", "FC_SPEC", "High"))
            self.assertEqual(sum("ของ TEE" in x for x in w["warnings"]), 2)
            # TEE is given the PM role through the command: the two older events stay rejected (0.6.0 revived them)
            self.assertEqual(self.cli(proj, "register", "--name", "Tee", "--code", B, "--roles", "TC,PM", email=B)[0], 0)
            w = self.state(proj)
            self.assertEqual((w["title"], w["stage"]), ("initial", "FC_SPEC"))
            self.assertEqual(sum("ของ TEE" in x for x in w["warnings"]), 2)
            # PIM gives the PM role up: what PIM did as PM stands
            self.assertEqual(self.cli(proj, "register", "--name", "Pim", "--code", P, "--roles", "FC", email=P)[0], 0)
        by_hand(B, 3, "10:30:00", kind="work.set", set={"title": "set by the new PM"})
        by_hand(P, 2, "10:30:01", kind="work.set", set={"priority": "Low"})
        with self.clock("2026-12-01T11:00:00+07:00"):
            w = self.state(proj)
            self.assertEqual((w["title"], w["priority"]), ("set by the new PM", "High"))
            self.assertEqual(sum("work.set ของ PIM" in x for x in w["warnings"]), 1)
            # the commands go by the roles of now, as before
            self.assertEqual(self.cli(proj, "track", "set", W, "--priority", "Low", email=P)[0], 1)
            self.assertEqual(self.cli(proj, "track", "set", W, "--priority", "Medium", email=B)[0], 0)
            log = sorted(p.name for p in (proj / "_claude" / "team-log").iterdir())
            self.assertEqual(log, ["PIM@%s.jsonl" % MID, "TEE@%s.jsonl" % MID])
            # TEAM.md edited by hand leaves no history: such a person is judged by TEAM.md as it is now
            lookup = ns.role_lookup(proj, ns.load_team(proj))
            t = ns.parse_at("2026-11-01T00:00:00+07:00")
            self.assertEqual((lookup(A, t), lookup(B, t), lookup(P, t), lookup("ZED", t)), (["FC"], ["TC"], ["PM"], None))
            self.assertEqual((lookup(B, ns.now_aware()), lookup(P, ns.now_aware())), (["TC", "PM"], ["FC"]))

    # ---- M2: malformed and ambiguous data

    def test_m2_torn_line_still(self):
        proj = self.project()
        self.add(proj, A, "whole")
        with self.file(proj).open("ab") as f:
            f.write(b'{"partial"')
        self.add(proj, A, "next")
        w = self.state(proj)
        self.assertEqual(len(w["issues"]), 2)
        self.assertIn("บรรทัด 3", w["warnings"][0])

    def test_m2_same_id_with_different_content(self):
        results = []
        for n in range(2):
            p = self.project()
            ev = self.add(p, A, "original")
            raw = self.file(p).read_text(encoding="utf-8").splitlines()
            raw[-1] = json.dumps(dict(ev, title="changed"))
            cp = self.file(p).with_name("SRP@%s (1).jsonl" % MID)
            if n:
                cp.write_bytes(self.file(p).read_bytes())
                self.file(p).write_text("\n".join(raw) + "\n", encoding="utf-8")
            else:
                cp.write_text("\n".join(raw) + "\n", encoding="utf-8")
            w = self.state(p)
            # 0.6.0: "divergent UUID 0: original", "divergent UUID 1: changed", no warning either time
            self.assertEqual(len(w["issues"]), 1)
            mine = [x for x in w["warnings"] if "เนื้อหาไม่ตรงกัน" in x]
            self.assertEqual(len(mine), 1, w["warnings"])
            self.assertIn(ev["id"], mine[0])
            self.assertIn("บรรทัด 2", mine[0])
            self.assertIn("(1).jsonl", mine[0])
            self.assertEqual([h["action"] for h in w["history"]].count("duplicate-id"), 1, "both are on record")
            results.append(w["issues"][0]["title"])
        self.assertEqual(results[0], results[1], "which file holds which content does not matter")
        # the same id with the SAME content in two files is one event and no warning
        p = self.project()
        self.add(p, A, "one")
        shutil.copyfile(self.file(p), self.file(p).with_name("SRP@%s (1).jsonl" % MID))
        w = self.state(p)
        self.assertEqual((len(w["issues"]), len(w["history"]), w["warnings"]), (1, 2, []))

    def test_m2_nested_copy_names(self):
        p = self.project()
        self.add(p, A, "from offline machine")
        raw = self.file(p).read_text(encoding="utf-8").splitlines()
        duplicate = ns.tracker_dir(p) / (W + " (1) (1)")
        duplicate.mkdir()
        shutil.copyfile(self.file(p), duplicate / ("SRP@%s (1) (2).jsonl" % MID))
        self.file(p).write_text(raw[0] + "\n", encoding="utf-8")       # the other machine had only the creation
        d = self.data(p)
        # 0.6.0: tracked ["REQ-001", "REQ-001 (1)"], visible issues 0, 2 warnings
        self.assertEqual(([w["id"] for w in d["works"]], [i["title"] for i in d["works"][0]["issues"]], d["warnings"]),
                         ([W], ["from offline machine"], []))
        self.assertEqual(len(d["works"][0]["conflicts"]), 2)
        for name, want in ((W + " (1) (1)", W), (W + " (2) (1) (3)", W), (W + "-DESKTOP-AB12CD (1)", W), (W + " (conflicted copy 2026-12-01) (1)", W),
                           (W, W), ("REQ-001b", "REQ-001b")):
            self.assertEqual(ns.dir_work_id(name), want, name)
        self.assertEqual(self.add(p, A, "next")["issue"], "REQ-001-SRP-02", "numbering counts the nested copy")

    def test_m2_wrong_field_type_skips_only_that_line(self):
        p = self.project()
        self.add(p, A, "good before")
        good = {"v": 1, "at": "2026-12-01T08:59:30+07:00", "by": A, "agent": "x", "work": W, "kind": "issue.add", "type": "task", "title": "t", "detail": "",
                "assignee": "", "due": "", "severity": "medium", "source": ""}
        bad = [dict(good, id="b1", issue="REQ-001-SRP-90", type=["task"]), dict(good, id="b2", issue="REQ-001-SRP-91", severity={"x": 1}),
               dict(good, id="b3", issue=["REQ-001-SRP-92"]), dict(good, id="b4", issue="REQ-001-SRP-93", title=None),
               dict(good, id="b5", kind="work.set", set=["title"]), dict(good, id="b6", kind="issue.update", ref={"a": 1}, set={"status": ["doing"]}),
               dict(good, id="b7", kind="doc.add", path="a.docx", dtype=["TD"], label=""), dict(good, id="b8", kind="object.add", object="x", otype={}, name="", note=""),
               dict(good, id="b9", kind="stage.set", value=["HOLD"]), dict(good, id="b10", kind="work.note", text=5),
               dict(good, id="b11", issue="REQ-001-SRP-94", seq="soon")]
        with self.file(p).open("a", encoding="utf-8") as f:
            for row in bad:
                f.write(json.dumps(row) + "\n")
        self.add(p, A, "good after")
        w = self.state(p)        # 0.6.0: TypeError: unhashable type, the whole work could not be folded
        self.assertEqual([i["title"] for i in w["issues"]], ["good before", "good after"])
        self.assertEqual(len(w["warnings"]), len(bad), w["warnings"])
        for n, row in enumerate(bad, 3):
            self.assertEqual(sum("SRP@%s.jsonl บรรทัด %d" % (MID, n) in x for x in w["warnings"]), 1, "file and line of %s" % row["id"])
        self.assertEqual(len(self.data(p)["works"]), 1)

    # ---- M3: the clock

    def test_m3_time_shown_is_the_real_clock_and_the_order_is_kept_apart(self):
        proj = self.project()
        first = self.add(proj, A, "issue")
        skew = "2027-01-01T00:00:00+00:00"
        with self.clock(skew):
            future = self.append(proj, B, "issue.update", ref=first["id"], set={"detail": "ahead"})
        o = io.StringIO()
        with contextlib.redirect_stdout(o):
            ns.forget(proj)
            lagging = ns.append_events(proj, {"code": A}, "codex", W, [{"kind": "issue.update", "ref": first["id"], "set": {"detail": "after seen"}},
                                                                     {"kind": "issue.note", "ref": first["id"], "text": "note"}])
        # 0.6.0 saved "at": "2027-01-01T07:00:01+07:00" for an event written on 1 Dec 2026
        self.assertEqual([e["at"] for e in lagging], [NOW, NOW], "the time is what the clock of the writer said")
        gaps = [(ns.parse_at(e["seq"]) - ns.parse_at(future["at"])).total_seconds() for e in lagging]
        self.assertEqual(gaps, [1.0, 2.0], "the order comes after what the writer had seen")
        self.assertNotIn("seq", future)
        self.assertIn("ถูกจัดลำดับหลังเวลาจริงของเครื่องนี้", o.getvalue())
        w = self.state(proj)
        self.assertEqual(w["issues"][0]["detail"], "after seen", "the later decision wins although its clock is behind")
        self.assertEqual(w["issues"][0]["notes"][0]["at"], "2026-12-01 09:00")
        self.assertEqual([h["at"] for h in w["history"]][-3:], ["2027-01-01 00:00", "2026-12-01 09:00", "2026-12-01 09:00"])
        self.assertEqual(sum("ล้ำหน้านาฬิกาของเครื่องนี้เกิน 5 นาที" in x and W in x for x in w["warnings"]), 1)
        self.assertEqual(sum("ลำดับ (seq) ถูกเลื่อนจากเวลาจริงเกิน 5 นาที" in x for x in w["warnings"]), 1)
        # five minutes of difference between two clocks is ordinary and is not reported
        quiet = self.project()
        with self.clock("2026-12-01T09:04:59+07:00"):
            self.append(quiet, B, "work.note", text="a little ahead")
        self.add(quiet, A, "ordinary")
        self.assertEqual(self.state(quiet)["warnings"], [])

    def test_m3_offline_edits_are_ordered_by_clock_and_say_so(self):
        proj = self.project()
        issue = self.add(proj, A, "shared")
        other = self.base / "skew-offline"
        shutil.copytree(proj, other)
        with self.clock("2027-01-01T00:00:00+00:00"):
            self.append(proj, A, "issue.update", ref=issue["id"], set={"detail": "ahead"})
        with self.machine(MID2):
            self.append(other, B, "issue.update", ref=issue["id"], set={"detail": "actually later"})
        shutil.copyfile(self.file(other, B, MID2), self.file(proj, B, MID2))
        w = self.state(proj)
        self.assertEqual((w["issues"][0]["detail"], sum(h["action"] == "issue-update" for h in w["history"])), ("ahead", 2))
        self.assertTrue(any("ล้ำหน้านาฬิกา" in x for x in w["warnings"]), "0.6.0 gave no hint that a clock decided this")

    # ---- M4: names Windows cannot use

    def test_m4_reserved_names(self):
        for bad in ("CON", "con", "PRN", "AUX", "NUL", "COM1", "COM9", "LPT1", "lpt9"):
            self.assertIsNotNone(ns.valid_code(bad), bad)
            self.assertIsNotNone(ns.valid_work_id(bad), bad)
            self.assertIsNotNone(ns.valid_work_id(bad + ".x"), bad)
        for bad in ("REQ-1.", "REQ-1 ", "REQ<1", "REQ>1", "REQ:1", 'REQ"1', "REQ/1", "REQ\\1", "REQ|1", "REQ?1", "REQ*1"):
            self.assertIsNotNone(ns.valid_work_id(bad), bad)
        for good in ("SRP", "COM10", "CONSOLE", "ฝน", "A1"):
            self.assertIsNone(ns.valid_code(good), good)
        for good in ("REQ-001", "CR-3", "GAP-002", "COM10", "REQ-CON"):
            self.assertIsNone(ns.valid_work_id(good), good)
        proj = self.project()
        rc, _, err = self.cli(proj, "register", "--name", "Con", "--code", "CON", "--roles", "FC", email="new")
        self.assertEqual(rc, 1)
        self.assertIn("Windows", err)
        self.assertNotIn("| CON |", (proj / "_claude" / "TEAM.md").read_text(encoding="utf-8"))
        for wid in ("AUX", "LPT1", "nul"):
            rc, _, err = self.cli(proj, "track", "new", wid, "--title", "x")
            self.assertEqual(rc, 1, wid)
            self.assertIn("Windows", err)
        self.assertEqual([p.name for p in ns.tracker_dir(proj).iterdir()], [W])
        # every path build: a code that got into TEAM.md some other way still writes nothing
        with self.assertRaises(ns.Fail):
            ns.append_events(proj, {"code": "CON"}, "codex", W, [{"kind": "work.note", "text": "x"}])
        with self.assertRaises(ns.Fail):
            ns.append_events(proj, {"code": A}, "codex", "PRN", [{"kind": "work.create", "title": "x"}])
        self.assertEqual(sorted(p.name for p in ns.tracker_dir(proj).rglob("*")), [W, "SRP@%s.jsonl" % MID])
        # init names a project folder that Windows cannot hold
        odd = self.base / "COM1"
        odd.mkdir()
        # 0.6.2: refused before anything is created (0.6.1 created the project and only warned)
        rc, out, err = self.cli(odd, "init", "--new")
        self.assertEqual(rc, 1)
        self.assertIn("ใช้บน Windows ไม่ได้", err)
        self.assertEqual(list(odd.iterdir()), [])

    # ---- L1: every ID that is shown works in the commands

    def test_l1_twenty_five_collisions(self):
        p = self.project()
        seed = self.add(p, A, "first")
        f = self.file(p)
        for index in range(1, 25):
            rec = dict(seed, id=str(uuid4()), title="offline %d" % index, at="2026-12-01T08:00:%02d+07:00" % index)
            f.with_name("SRP@%s (%d).jsonl" % (MID, index)).write_text(json.dumps(rec) + "\n", encoding="utf-8")
        w = self.state(p)
        ids = [i["id"] for i in w["issues"]]
        self.assertEqual((len(ids), len(set(ids))), (25, 25))
        unresolved = []
        for item in w["issues"]:
            try:
                self.assertEqual(ns.find_issue(p, item["id"])[1]["key"], item["key"])
            except ns.Fail:
                unresolved.append(item["id"])
        self.assertEqual(unresolved, [], "0.6.0: 25 issues, 2 of them could not be addressed")
        self.assertTrue(all(ns.ISSUE_ID_RE.match(x) for x in ids))
        tails = {x[len("REQ-001-SRP-01"):] for x in ids}
        self.assertEqual(tails, {""} | set("bcdefghjkmnpqrstuvwxyz") | {"bb", "bc"})
        # and through the command line
        last = [x for x in ids if x.endswith("bc")][0]
        rc, out, err = self.cli(p, "track", "issue", "update", last, "--status", "doing")
        self.assertEqual(rc, 0, err)
        self.assertEqual({i["id"]: i["status"] for i in self.state(p)["issues"]}[last], "doing")
        self.assertEqual(self.add(p, A, "next")["issue"], "REQ-001-SRP-02")

    # ---- the page as a document

    def test_page_keeps_text_literal_still(self):
        proj = self.project()
        marker = 'Review <sample> & "</script>" {{DATA}}'
        self.append(proj, A, "work.note", text=marker)
        self.add(proj, A, marker)
        d = self.data(proj)
        d["project"]["name"] = marker
        html = ns.render_dashboard(d)

        class Shell(HTMLParser):
            def __init__(self):
                super().__init__()
                self.tags = []

            def handle_starttag(self, tag, attrs):
                self.tags.append(tag)
        parsed = Shell()
        parsed.feed(html)
        self.assertEqual(parsed.tags.count("script"), 2)
        self.assertNotIn("sample", parsed.tags)
        got = json.loads(re.search(r'<script type="application/json" id="nsteam-data">(.*?)</script>', html, re.S)[1])
        self.assertEqual((got["works"][0]["note"], got["works"][0]["issues"][0]["title"]), (marker, marker))
        self.assertIn("{{DATA}}</span>", html)


    # ================================================================ 0.6.2: the fifth review
    # Every test below fails on 0.6.1.

    def child(self, program, *args, env=None, wait=True):
        """A real second process that uses the script as a module."""
        e = dict(os.environ)
        e.update(env or {})
        p = subprocess.Popen([sys.executable, "-B", "-c", program] + [str(a) for a in args], cwd=str(NSTEAM.parent), env=e,
                             stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        if not wait:
            return p
        o, err = p.communicate(timeout=60)
        return p.returncode, o.decode("utf-8", "replace"), err.decode("utf-8", "replace")

    # ---- A: what was there and is gone is never taken for new work

    def test_a_tracker_or_work_folder_moved_away_between_the_first_reading_and_the_lock(self):
        for what in ("tracker folder", "work folder", "own file"):
            with self.subTest(gone=what):
                proj = self.project()
                self.add(proj, A, "prior")
                root, hidden, real = ns.tracker_dir(proj), proj / "moved-by-sync", ns.own_paths
                before = self.file(proj).read_bytes()
                self.assertEqual(len(before.splitlines()), 2)

                def moved(*a):
                    if what == "tracker folder":
                        root.rename(hidden)
                    elif what == "work folder":
                        hidden.mkdir()
                        (root / W).rename(hidden / W)
                    else:
                        hidden.mkdir()
                        (hidden / W).mkdir()
                        self.file(proj).rename(hidden / W / self.file(proj).name)
                    return real(*a)
                with mock.patch.object(ns, "own_paths", moved):
                    rc, out, err = self.cli(proj, "track", "issue", "add", W, "--type", "task", "--title", "after")
                # 0.6.1: rc 0, a NEW file with 1 line, while the history of 2 lines sat in the folder moved away
                self.assertEqual(rc, 1, out + err)
                self.assertIn("หายไประหว่างทำงาน", err)
                self.assertIn("ยังไม่บันทึก", err)
                self.assertFalse(self.file(proj).exists(), "no new file was started")
                moved_file = (hidden / W / self.file(proj).name) if what != "tracker folder" else hidden / W / self.file(proj).name
                self.assertEqual(moved_file.read_bytes(), before)
        # a work ID that really is new still starts
        proj = self.project()
        rc, _, err = self.cli(proj, "track", "new", "REQ-777", "--title", "new work")
        self.assertEqual(rc, 0, err)
        self.assertTrue((ns.tracker_dir(proj) / "REQ-777").is_dir())
        # ... and so does the very first work of a project that has no tracker folder yet
        proj = self.project(create=False)
        self.assertEqual(self.cli(proj, "track", "new", W, "--title", "first")[0], 0)

    def test_a_work_folder_that_cannot_be_looked_at_is_unreadable_not_untracked(self):
        proj = self.project()
        self.add(proj, A, "real")
        (ns.handoff_dir(proj) / ("20261201-0900_SRPถึงTC_%s_spec.md" % W)).write_text(
            "# Spec\n- **ประเภท:** FC-TC\n- **วันที่:** 2026-12-01 09:00:00 +07:00\n- **สถานะ:** รอรับ\n", encoding="utf-8")
        root, real = ns.tracker_dir(proj), os.scandir

        class Entry:
            def __init__(self, e):
                self.name, self.path = e.name, e.path

            def is_dir(self):
                raise PermissionError(13, "not available")

        def scan(path):
            return iter([Entry(e) for e in real(path)]) if Path(path) == root else real(path)
        with mock.patch.object(ns.os, "scandir", scan):
            d = self.data(proj)
        # 0.6.1: broken 0, untracked ["REQ-001"]
        self.assertEqual(([b["id"] for b in d["broken"]], d["untracked"], d["works"]), ([W], [], []))
        self.assertEqual((d["broken"][0]["handoffs"], d["broken"][0]["list"][0]["status"]), (1, "รอรับ"), "the handoff stays in the queue")
        self.assertTrue(any("ตรวจ _claude/tracker/%s ไม่ได้" % W in x for x in d["warnings"]))
        with mock.patch.object(ns.os, "scandir", scan):
            rc, _, err = self.cli(proj, "track", "note", W, "x")
        self.assertEqual(rc, 1)
        self.assertIn("ไม่ได้ในตอนนี้", err)

    # ---- B: synced folders are told by the real path, whatever the case

    def test_b_lock_folder_under_any_synced_root(self):
        names = ("Google Drive", "google drive", "GOOGLE DRIVE", "My Drive", "my drive", "Shared drives", "GoogleDrive-me@example.test",
                 "CloudStorage", "cloudstorage", "OneDrive", "OneDrive - iCE Consulting", "onedrive", "Dropbox", "dropbox",
                 "iCloud Drive", "Mobile Documents")
        outside = self.project()
        for name in names:
            with self.subTest(root=name):
                root = self.base / "b" / name
                proj = root / "project"
                proj.mkdir(parents=True)
                self.assertTrue(ns.is_synced_folder(proj), name)
                for lock in (root / "locks", root / "deep" / "er" / "locks"):
                    # a sibling of the project, and the same folder used by a project that is not synced at all
                    for p in (proj, outside):
                        with mock.patch.dict(os.environ, NSTEAM_LOCK_DIR=str(lock)), self.assertRaises(ns.Fail) as c:
                            ns.lock_dir(p)
                        self.assertIn("ซิงก์", str(c.exception))
                shutil.rmtree(self.base / "b")
        # a word inside a longer name is not a synced folder
        for name in ("notes on my drive", "x-dropbox", "googledrivers-club-not", "cloudstorage2"):
            ok = self.base / "c" / name / "locks"
            with self.subTest(plain=name), mock.patch.dict(os.environ, NSTEAM_LOCK_DIR=str(ok)):
                if name == "googledrivers-club-not":      # starts like GoogleDrive-<account>: refused, on the safe side
                    with self.assertRaises(ns.Fail):
                        ns.lock_dir(outside)
                else:
                    self.assertEqual(ns.lock_dir(outside), ok)
        # the folder a symlink leads to counts, not the name of the link
        real = self.base / "My Drive" / "state"
        real.mkdir(parents=True)
        link = self.base / "plain-name"
        try:
            os.symlink(str(real), str(link), target_is_directory=True)
        except (OSError, NotImplementedError, AttributeError):
            link = None
        if link is not None:
            with mock.patch.dict(os.environ, NSTEAM_LOCK_DIR=str(link / "locks")), self.assertRaises(ns.Fail) as c:
                ns.lock_dir(outside)
            self.assertIn("ซิงก์", str(c.exception))
        # the default folder is judged as well: a home or state folder that lies in a synced folder is refused
        # (0.6.3: the default is <home>/.nsteam/locks or <state folder>/locks, no longer the temp folder)
        for var in ("NSTEAM_HOME", "NSTEAM_STATE_DIR"):
            with self.subTest(default_under=var), mock.patch.dict(os.environ, {var: str(self.base / "OneDrive" / "Home")}):
                del os.environ["NSTEAM_LOCK_DIR"]
                with self.assertRaises(ns.Fail) as c:
                    ns.lock_dir(outside)
                self.assertIn("NSTEAM_LOCK_DIR", str(c.exception))
        with mock.patch.dict(os.environ):
            del os.environ["NSTEAM_LOCK_DIR"]
            self.assertEqual(ns.lock_dir(outside), self.base / "home" / ".nsteam" / "locks")

    def test_b_the_windows_lock_calls_are_exercised_on_every_system(self):
        calls, held = [], set()

        class FakeMsvcrt:
            LK_NBLCK, LK_UNLCK = 2, 0

            @staticmethod
            def locking(fd, mode, nbytes):
                name = os.fstat(fd).st_ino
                calls.append((mode, nbytes))
                if mode == FakeMsvcrt.LK_NBLCK:
                    if name in held:
                        raise OSError(13, "Permission denied")
                    held.add(name)
                else:
                    held.discard(name)
        proj = self.project()
        with mock.patch.object(ns, "IS_WINDOWS", True), mock.patch.dict(sys.modules, msvcrt=FakeMsvcrt):
            lock = ns.lock_acquire(proj, "page")
            self.assertTrue(ns.lock_held(lock))
            self.assertEqual(calls, [(FakeMsvcrt.LK_NBLCK, 1)])
            with open(lock, "a+b") as other:
                self.assertFalse(ns._os_lock(other), "a second handle on the same lock file is refused, without waiting")
            ns.lock_release(lock)
            self.assertEqual(calls[-1], (FakeMsvcrt.LK_UNLCK, 1))
            self.assertEqual(held, set())
            with ns.local_lock(proj, "page"):
                with open(lock, "a+b") as other:
                    self.assertFalse(ns._os_lock(other))
            # the whole write path under the Windows branch
            self.add(proj, A, "written under the windows lock")
        self.assertEqual(held, set())
        self.assertEqual([i["title"] for i in self.state(proj)["issues"]], ["written under the windows lock"])
        self.assertTrue(lock.exists(), "the lock file stays")

    # ---- C: DONE

    def test_c_latest_file_with_a_cut_off_or_unknown_type_withholds_done(self):
        for line in ("- **ประเภท:** PM-\n", "- **ประเภท:** \n", "- **ประเภท:** PM-XX\n", "# cut off before the type line\n"):
            with self.subTest(header=line):
                proj = self.project()
                self.handoff(proj, P, 1, "closed", ns.ST_CLOSED, "2026-12-02 09:00:00")
                self.assertEqual(self.stage(proj)[0], "DONE")
                later = self.handoff(proj, P, 3, "new", ns.ST_WAIT)
                later.write_text(line, encoding="utf-8")
                stage, warns = self.stage(proj)
                # 0.6.1: DONE, no warning, for "PM-" and for an empty type
                self.assertEqual(stage, "DEPLOY")
                self.assertTrue(any(W in x and "ยังไม่รับรอง" in x and later.name in x for x in warns), warns)

    def test_c_stamps_that_say_nothing_certain_withhold_done(self):
        # a newer file whose date line is no time must not fall back to the (older) time of its draft
        proj = self.project()
        self.handoff(proj, P, 1, "closed", ns.ST_CLOSED, "2026-12-02 09:00:00")
        f = self.handoff(proj, P, 3, "new", ns.ST_WAIT, sent="not-a-timestamp")
        f = f.rename(f.with_name(f.name.replace("20261203", "20261130")))
        stage, warns = self.stage(proj)
        self.assertEqual(stage, "DEPLOY")
        self.assertTrue(any(f.name in x for x in warns))
        # a close time with an offset that is none, and a close time before the time sent
        for close in ("2026-12-02 09:00:00 +99:99", "2026-11-01 09:00:00 +07:00", "0001-01-01 00:00:00 +14:00"):
            with self.subTest(close=close):
                proj = self.project()
                self.handoff(proj, P, 1, "closed", ns.ST_CLOSED, close)
                stage, warns = self.stage(proj)
                self.assertEqual(stage, "DEPLOY")
                self.assertTrue(any(W in x and "ยังไม่รับรอง" in x for x in warns), warns)
        self.assertEqual(ns.parse_when("2026-12-02 09:00:00 +99:99"), (None, None))
        self.assertIsNotNone(ns.parse_when("2026-12-02 09:00:00 +07:00")[1])

    def test_c_project_time_zone_that_cannot_be_read_withholds_done(self):
        proj = self.project()
        cfg = proj / "_claude" / "nsteam.json"
        cfg.write_text('{"name":"Review","timezone":"+09:00"}', encoding="utf-8")
        # 15:00 at +09:00 is 06:00 UTC: closed BEFORE the round sent at 06:30 UTC, which is still open
        self.handoff(proj, P, 1, "old", ns.ST_CLOSED, "2026-12-01 15:00:01", sent="2026-12-01 15:00:00")
        self.handoff(proj, P, 2, "later", ns.ST_WAIT, sent="2026-12-01 06:30:00 +00:00")
        self.assertEqual(self.stage(proj), ("DEPLOY", []))
        real = ns.read_text

        def no_config(path):
            if path == cfg:
                raise PermissionError(13, "temporarily not readable")
            return real(path)
        (ns.handoff_dir(proj) / next(p.name for p in ns.handoff_dir(proj).iterdir() if "later" in p.name)).unlink()
        self.assertEqual(self.stage(proj)[0], "DONE", "one closed round, zone readable")
        for label, patch in (("unreadable", mock.patch.object(ns, "read_text", no_config)), ("not json", None), ("no offset", None)):
            with self.subTest(config=label):
                if label == "not json":
                    cfg.write_text('{"name":"Review","timezone', encoding="utf-8")
                elif label == "no offset":
                    cfg.write_text('{"name":"Review","timezone":"Asia/Bangkok"}', encoding="utf-8")
                with (patch or contextlib.nullcontext()):
                    stage, warns = self.stage(proj)
                # 0.6.1: DONE without a warning (the default +07:00 was used as if it were known)
                self.assertEqual(stage, "DEPLOY")
                self.assertTrue(any(W in x and "เขตเวลา" in x or "timezone" in x for x in warns), warns)
        # a work whose stamps all carry their own offset does not depend on the project zone
        for p in list(ns.handoff_dir(proj).iterdir()):
            p.unlink()
        self.handoff(proj, P, 1, "own", ns.ST_CLOSED, "2026-12-01 15:00:01 +07:00", sent="2026-12-01 15:00:00 +07:00")
        self.assertEqual(self.stage(proj)[0], "DONE")
        # no nsteam.json at all is the documented default, not a failure
        cfg.unlink()
        for p in list(ns.handoff_dir(proj).iterdir()):
            p.unlink()
        self.handoff(proj, P, 1, "old", ns.ST_CLOSED, "2026-12-01 15:00:01")
        self.assertEqual(self.stage(proj), ("DONE", []))

    def test_c_author_who_lost_the_pm_role_before_closing_certifies_nothing(self):
        def day(n):
            return self.clock("2026-12-%02dT09:00:00+07:00" % n)
        proj = self.project()
        f = self.handoff(proj, P, 1, "round", ns.ST_WAIT)
        offline = self.base / "offline-machine"
        shutil.copytree(proj, offline)
        with day(2):
            self.assertEqual(self.cli(proj, "register", "--name", "Pim", "--code", P, "--roles", "TC", email=P)[0], 0)
        with day(3):        # the other machine has not seen the change: its command still lets PIM close
            self.assertEqual(self.cli(offline, "handoff", "close", f.name, email=P)[0], 0)
        shutil.copyfile(ns.handoff_dir(offline) / f.name, f)
        with day(4):
            stage, warns = self.stage(proj)
            # 0.6.1: ("DONE", [])
            self.assertEqual(stage, "DEPLOY")
            self.assertTrue(any(W in x and "ไม่มีบทบาท PM แล้วในเวลาที่ปิด" in x for x in warns), warns)
            # the command refuses the same thing where the change is known
            rc, _, err = self.cli(proj, "handoff", "close", f.name, email=P)
            self.assertEqual(rc, 1)
            self.assertIn("PM", err)
        # the other way round stays certified: closed as PM, role given up afterwards
        proj = self.project()
        f = self.handoff(proj, P, 1, "round", ns.ST_WAIT)
        with day(2):
            self.assertEqual(self.cli(proj, "handoff", "close", f.name, email=P)[0], 0)
        with day(3):
            self.assertEqual(self.cli(proj, "register", "--name", "Pim", "--code", P, "--roles", "TC", email=P)[0], 0)
        with day(4):
            self.assertEqual(self.stage(proj), ("DONE", []))

    # ---- D: the machine id

    def test_d_machine_id_is_refused_in_a_synced_home(self):
        proj = self.project()
        for name in ("Google Drive", "my drive", "OneDrive - Corp", "Dropbox"):
            home = self.base / name / "SharedHome"
            with self.subTest(home=name), mock.patch.dict(os.environ, NSTEAM_HOME=str(home)):
                del os.environ["NSTEAM_MACHINE_ID"]
                with self.assertRaises(ns.Fail) as c:
                    ns.machine_id()
                # 0.6.1: an id was made and stored there
                self.assertIn("NSTEAM_STATE_DIR", str(c.exception))
                self.assertFalse((home / ".nsteam").exists())
                rc, _, err = self.cli(proj, "track", "note", W, "x")
                self.assertEqual(rc, 1)
                self.assertIn("ซิงก์", err)
                # the documented way out: a state folder of this machine
                local = self.base / "state-of-this-machine"
                with mock.patch.dict(os.environ, NSTEAM_STATE_DIR=str(local)):
                    mid = ns.machine_id()
                    self.assertEqual((local / "machine-id").read_text(encoding="utf-8").split("\n")[0], mid)
                    self.assertEqual(ns.machine_id(), mid)
                with mock.patch.dict(os.environ, NSTEAM_STATE_DIR=str(self.base / "My Drive" / "state")), self.assertRaises(ns.Fail):
                    ns.machine_id()
                with mock.patch.dict(os.environ, NSTEAM_STATE_DIR="relative/state"), self.assertRaises(ns.Fail):
                    ns.machine_id()

    def test_d_first_creation_is_all_or_nothing_and_an_empty_file_is_replaced(self):
        home = self.base / "firstrun"
        env = {"NSTEAM_HOME": str(home), "NSTEAM_MACHINE_ID": ""}
        store = home / ".nsteam" / "machine-id"
        # the process dies at the moment the finished temp file would get its name: no machine-id is left behind
        rc, _, _ = self.child("import os, nsteam\ndef die(*a, **k):\n    os._exit(41)\nos.link = die\nnsteam.machine_id()\n", env=env)
        self.assertEqual(rc, 41)
        self.assertFalse(store.exists(), "0.6.1 left a file of 0 bytes here")
        with mock.patch.dict(os.environ, env):
            first = ns.machine_id()
            self.assertRegex(first, r"^[a-z2-7]{8}$")
            self.assertEqual(ns.machine_id(), first)
            # a file of 0 bytes (left by 0.6.1, or by a file system without hard links)
            for junk in (b"", b"\x00\x00", b"\n"):
                store.write_bytes(junk)
                o = io.StringIO()
                with contextlib.redirect_stdout(o):
                    again = ns.machine_id()
                # 0.6.1: Fail on every later command until somebody deleted the file
                self.assertRegex(again, r"^[a-z2-7]{8}$")
                self.assertIn("ยังไม่เคยมีรายการใดถูกบันทึกด้วยไฟล์นี้", o.getvalue())
                self.assertEqual(ns.machine_id(), again)
        # twelve first commands at once agree on one id
        home2 = self.base / "race"
        jobs = [self.child("import nsteam\nprint(nsteam.machine_id())\n", env={"NSTEAM_HOME": str(home2), "NSTEAM_MACHINE_ID": ""}, wait=False)
                for _ in range(12)]
        got = set()
        for j in jobs:
            o, e = j.communicate(timeout=60)
            self.assertEqual(j.returncode, 0, e)
            got.add(o.decode().strip())
        self.assertEqual(len(got), 1, got)

    def test_d_a_copied_home_is_noticed_by_the_hardware_fingerprint(self):
        # 0.6.4 (was test_d_a_copied_home_is_noticed_by_the_computer_name): the hardware fingerprint decides.
        # The name of the computer no longer does, so "mac", "mac.local" and "mac-2" are one machine.
        proj = self.project(create=False)
        mac_home, win_home = self.base / "MacHome", self.base / "WinHome"

        def machine(home, host, hw, **more):
            return mock.patch.dict(os.environ, dict(more, NSTEAM_HOME=str(home), NSTEAM_MACHINE_ID="", NSTEAM_HOSTNAME=host,
                                                    NSTEAM_FINGERPRINT=hw))
        with machine(mac_home, "Office-MacBook.local", "HW-MAC"):
            mid = ns.machine_id()
            self.append(proj, A, "work.create", title="shared")
            for name in (" OFFICE-MACBOOK ", "office-macbook", "office-macbook-2.local", "new-name"):
                with mock.patch.dict(os.environ, NSTEAM_HOSTNAME=name):
                    self.assertEqual(ns.machine_id(), mid)
        shutil.copytree(mac_home, win_home)
        remote = self.base / "remote"
        shutil.copytree(proj, remote)
        with machine(win_home, "DESKTOP-WIN11", "HW-WIN"):
            with self.assertRaises(ns.Fail) as c:
                ns.machine_id()
            self.assertIn("NSTEAM_HOST_CONFIRM", str(c.exception))
            before = sorted(p.name for p in (ns.tracker_dir(remote) / W).iterdir())
            rc, _, err = self.cli(remote, "track", "issue", "add", W, "--type", "task", "--title", "Windows")
            # 0.6.1: both machines got the same id, wrote the same file name, and one side was lost in the sync
            self.assertEqual(rc, 1)
            self.assertIn("คัดลอก", err)
            self.assertEqual(sorted(p.name for p in (ns.tracker_dir(remote) / W).iterdir()), before, "nothing was written")
            # reading still works
            self.assertEqual(self.cli(remote, "track", "show", W)[0], 0)
            # copied home: delete the file, this machine gets its own id
            (win_home / ".nsteam" / "machine-id").unlink()
            other = ns.machine_id()
            self.assertNotEqual(other, mid)
            self.assertEqual(self.cli(remote, "track", "issue", "add", W, "--type", "task", "--title", "Windows")[0], 0)
        with machine(mac_home, "Office-MacBook.local", "HW-MAC"):
            self.add(proj, A, "Mac")
        for f in (ns.tracker_dir(remote) / W).iterdir():
            if not (ns.tracker_dir(proj) / W / f.name).exists():
                shutil.copyfile(f, ns.tracker_dir(proj) / W / f.name)
        self.assertEqual(sorted(i["title"] for i in self.state(proj)["issues"]), ["Mac", "Windows"])
        # the same machine with other hardware (a repair): the user says so once, the id stays
        with machine(mac_home, "Office-MacBook.local", "HW-MAC-NEW-BOARD"):
            with self.assertRaises(ns.Fail):
                ns.machine_id()
            with mock.patch.dict(os.environ, NSTEAM_HOST_CONFIRM="1"), contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ns.machine_id(), mid)
            self.assertEqual(ns.machine_id(), mid)

    # ---- E: only certain copies of DASHBOARD.html are deleted

    def test_e_reports_with_names_like_a_copy_survive(self):
        proj = self.project()
        c = proj / "_claude"
        keep = ["DASHBOARD (1).htm", "DASHBOARD (conflict budget).html", "DASHBOARD-budget (1).html", "DASHBOARD_old.html",
                "DASHBOARD (conflicted copy 2026-12-01).html", "DASHBOARD (1a).html", "DASHBOARD (1).html.txt", "DASHBOARD (1) .html",
                "DASHBOARD  (1).html", "DASHBOARD(1).html"]
        gone = ["DASHBOARD (1).html", "DASHBOARD (27).html", "DASHBOARD (1) (2).html", "DASHBOARD-DESKTOP-AB12CD.html"]
        for name in keep + gone:
            (c / name).write_text("manual report", encoding="utf-8")
        ok, out = self.publish(proj)
        self.assertTrue(ok)
        # 0.6.1 deleted "DASHBOARD (1).htm" and "DASHBOARD (conflict budget).html"
        self.assertEqual([n for n in keep if not (c / n).exists()], [])
        self.assertEqual([n for n in gone if (c / n).exists()], [])
        self.assertEqual(out.count("ลบสำเนาที่ซิงก์ชนกัน"), len(gone))

    # ---- F: a repeated command is noticed wherever the first one ended up

    def test_f_repeat_guard_reads_every_file_of_the_person(self):
        args = ("track", "issue", "add", W, "--type", "task", "--title", "retry")
        for where in ("sync copy", "copy of a copy", "file of 0.6.0", "copy folder"):
            with self.subTest(original_in=where):
                proj = self.project(create=False)
                self.append(proj, B, "work.create", title="by somebody else")
                self.assertEqual(self.cli(proj, *args)[0], 0)
                own = self.file(proj)
                if where == "sync copy":
                    own.rename(own.with_name(own.stem + " (1).jsonl"))
                elif where == "copy of a copy":
                    own.rename(own.with_name(own.stem + " (1) (2).jsonl"))
                elif where == "file of 0.6.0":
                    lines = [json.loads(x) for x in own.read_text(encoding="utf-8").splitlines()]
                    for ev in lines:
                        ev.pop("machine", None)
                    own.with_name("SRP.jsonl").write_text("".join(json.dumps(ev, ensure_ascii=False) + "\n" for ev in lines), encoding="utf-8")
                    own.unlink()
                else:
                    twin = ns.tracker_dir(proj) / (W + " (1)")
                    twin.mkdir()
                    own.rename(twin / own.name)
                ns.forget(proj)         # a new command: nothing is remembered from the one before
                rc, _, err = self.cli(proj, *args)
                # 0.6.1: rc 0 and two issues REQ-001-SRP-01 and -02, both "retry"
                self.assertEqual(rc, 1, where)
                self.assertIn("มี Issue นี้แล้ว: REQ-001-SRP-01", err)
                self.assertEqual([(i["id"], i["title"]) for i in self.state(proj)["issues"]], [("REQ-001-SRP-01", "retry")])
                self.assertEqual(self.cli(proj, *(args + ("--force",)))[0], 0)
                self.assertEqual(len(self.state(proj)["issues"]), 2)
        # the same issue written by ANOTHER machine of the person is not a repeated command of this one
        proj = self.project()
        self.assertEqual(self.cli(proj, *args)[0], 0)
        with self.machine(MID2):
            self.assertEqual(self.cli(proj, *args)[0], 0)
        self.assertEqual(len(self.state(proj)["issues"]), 2)

    # ---- G: registering

    REGISTER = ("import sys\nfrom pathlib import Path\nimport nsteam as n\n"
                "sys.exit(n.main(['--project', sys.argv[1], 'register', '--name', sys.argv[2], '--code', sys.argv[2], '--roles', 'FC']))\n")
    # a second machine: it does not see the lock of the first, so both reach the write of TEAM.md with the same
    # picture of the file. The barrier holds each of them right before that write until all are there.
    REGISTER_AT_BARRIER = ("import sys, time\nfrom pathlib import Path\nimport nsteam as n\n"
                           "code, signal = sys.argv[2], Path(sys.argv[3])\nreal = n.atomic_write\n"
                           "def write(path, *a, **k):\n"
                           "    if path.name == 'TEAM.md':\n"
                           "        (signal / code).touch()\n"
                           "        for _ in range(3000):\n"
                           "            if (signal / 'go').exists():\n                break\n"
                           "            time.sleep(.01)\n"
                           "    return real(path, *a, **k)\n"
                           "n.atomic_write = write\n"
                           "sys.exit(n.main(['--project', sys.argv[1], 'register', '--name', code, '--code', code, '--roles', 'FC']))\n")

    def codes(self, proj):
        ns.forget(proj)
        return sorted(m["code"] for m in ns.load_team(proj))

    def rows(self, proj):
        return sorted(m["code"] for m in ns.parse_team((proj / "_claude" / "TEAM.md").read_text(encoding="utf-8")))

    def test_g_eight_people_register_at_once_on_one_machine(self):
        proj = self.project()
        new = ["N%d" % i for i in range(8)]
        jobs = [self.child(self.REGISTER, proj, c, env={"NSTEAM_EMAIL": c.lower() + "@example.test", "NSTEAM_LOCK_WAIT": "30"}, wait=False)
                for c in new]
        for j in jobs:
            o, e = j.communicate(timeout=120)
            self.assertEqual(j.returncode, 0, e.decode("utf-8", "replace"))
        everybody = sorted([A, B, P] + new)
        self.assertEqual(self.codes(proj), everybody)
        self.assertEqual(self.rows(proj), everybody, "TEAM.md shows every one of them and still every old row")
        self.assertEqual(sorted(p.name for p in ns.team_log_dir(proj).iterdir()), sorted("%s@%s.jsonl" % (c, MID) for c in new))

    def test_g_two_machines_register_from_the_same_picture_of_team_md(self):
        proj = self.project()
        sig = self.base / "barrier"
        sig.mkdir()
        new = ("ONE", "TWO", "TRI")
        jobs = [self.child(self.REGISTER_AT_BARRIER, proj, c, sig, wait=False,
                           env={"NSTEAM_EMAIL": c.lower() + "@example.test", "NSTEAM_LOCK_DIR": str(self.base / ("locks-" + c)),
                                "NSTEAM_MACHINE_ID": {"ONE": "aaaaaaaa", "TWO": "bbbbbbbb", "TRI": "cccccccc"}[c]})
                for c in new]
        end = time.monotonic() + 30
        while not all((sig / c).exists() for c in new):
            self.assertLess(time.monotonic(), end, "the processes did not reach the write")
            time.sleep(0.01)
        (sig / "go").touch()
        for j in jobs:
            o, e = j.communicate(timeout=60)
            self.assertEqual(j.returncode, 0, e.decode("utf-8", "replace"))
        everybody = sorted([A, B, P] + list(new))
        # 0.6.1: both ended with 0 and only ONE of the new members was left
        self.assertEqual(self.codes(proj), everybody, "membership is the fold of everybody's own file: nobody is lost")
        # the view may have lost a row to the last writer; the next command that looks puts it right
        self.assertTrue(set(self.rows(proj)) >= {A, B, P})
        rc, _, err = self.cli(proj, "start", email="ONE")
        self.assertEqual(rc, 0, err)
        self.assertEqual(self.rows(proj), everybody)
        # every member can work straight away, also the one whose row had been overwritten
        for c in new:
            self.assertEqual(self.cli(proj, "track", "note", W, "note of " + c, email=c)[0], 0, c)

    def test_g_register_fails_when_the_register_event_cannot_be_written_and_a_second_run_repairs(self):
        proj = self.project()
        team = proj / "_claude" / "TEAM.md"
        before = team.read_bytes()
        real = ns.replace_file

        def full(path, data):
            if path.parent.name == "team-log":
                raise OSError(28, "No space left on device")
            return real(path, data)
        with mock.patch.object(ns, "replace_file", full):
            rc, out, err = self.cli(proj, "register", "--name", "New", "--code", "NEW", "--roles", "DEV", email="NEW")
            rc2, _, err2 = self.cli(proj, "register", "--name", "Tee", "--code", B, "--roles", "TC,PM", email=B)
        # 0.6.1: exit 0 with TEAM.md changed and no history; running it again did not write the history either
        self.assertEqual((rc, rc2), (1, 1), out)
        self.assertIn("ยังไม่ได้ลงทะเบียน", err)
        self.assertIn("register อีกครั้ง", err2)
        self.assertEqual(team.read_bytes(), before)
        self.assertEqual(self.codes(proj), sorted([A, B, P]))
        self.assertEqual(ns.role_lookup(proj, ns.load_team(proj))(B, ns.now_aware()), ["TC"])
        self.assertEqual(self.cli(proj, "track", "note", W, "x", email="NEW")[0], 1)
        # the same commands again: everything is written
        with self.clock("2026-12-01T10:00:00+07:00"):
            self.assertEqual(self.cli(proj, "register", "--name", "New", "--code", "NEW", "--roles", "DEV", email="NEW")[0], 0)
            self.assertEqual(self.cli(proj, "register", "--name", "Tee", "--code", B, "--roles", "TC,PM", email=B)[0], 0)
        self.assertEqual(self.codes(proj), sorted([A, B, P, "NEW"]))
        self.assertEqual(self.rows(proj), sorted([A, B, P, "NEW"]))
        self.assertEqual(sorted(p.name for p in ns.team_log_dir(proj).iterdir()), ["NEW@%s.jsonl" % MID, "TEE@%s.jsonl" % MID])
        log = [json.loads(x) for x in (ns.team_log_dir(proj) / ("TEE@%s.jsonl" % MID)).read_text(encoding="utf-8").splitlines()]
        self.assertEqual([(e["roles"], e["prev"]) for e in log], [(["TC", "PM"], ["TC"])])
        # a view that cannot be written is only a warning: the registration is on record
        with mock.patch.object(ns, "atomic_write", side_effect=OSError(13, "Permission denied")):
            rc, out, _ = self.cli(proj, "register", "--name", "Zed", "--code", "ZED", "--roles", "FC", email="ZED")
        self.assertEqual(rc, 0)
        self.assertIn("ยังไม่ได้ปรับไฟล์ _claude/TEAM.md", out)
        self.assertIn("ZED", self.codes(proj))
        self.assertNotIn("ZED", self.rows(proj))

    def test_g_a_role_given_later_never_makes_an_older_event_count(self):
        proj = self.project()
        # TEE (TC) writes what only a PM may write; in the very same second TEE is given the PM role
        self.append(proj, B, "work.set", set={"title": "rejected when written"})
        self.assertEqual(self.state(proj)["title"], "initial")
        self.assertEqual(self.cli(proj, "register", "--name", "Tee", "--code", B, "--roles", "TC,PM", email=B)[0], 0)
        w = self.state(proj)
        # 0.6.1: "accepted retroactively" (the role counted from the second it was given, and before)
        self.assertEqual(w["title"], "initial")
        self.assertEqual(sum("work.set ของ TEE" in x for x in w["warnings"]), 1)
        with self.clock("2026-12-01T09:00:01+07:00"):
            self.assertEqual(self.cli(proj, "track", "set", W, "--priority", "High", email=B)[0], 0)
            self.assertEqual((self.state(proj)["title"], self.state(proj)["priority"]), ("initial", "High"))
        # TEAM.md arrives on another machine before the register log does: the view carries the history
        other = self.base / "other-machine"
        shutil.copytree(proj, other)
        shutil.rmtree(ns.team_log_dir(other))
        with self.clock("2026-12-02T09:00:00+07:00"):
            w = self.state(other)
            # 0.6.1: "previously rejected" became the title, no warning
            self.assertEqual((w["title"], w["priority"]), ("initial", "High"))
            self.assertEqual(ns.role_lookup(other, ns.load_team(other))(B, ns.parse_at("2026-12-01T08:00:00+07:00")), ["TC"])
        # somebody who registers for the first time may act at once (there is no "before" to protect)
        self.assertEqual(self.cli(proj, "register", "--name", "Boss", "--code", "BOSS", "--roles", "PM", email="BOSS")[0], 0)
        self.assertEqual(self.cli(proj, "track", "set", W, "--module", "AP", email="BOSS")[0], 0)
        self.assertEqual(self.state(proj)["module"], "AP")

    def test_g_rows_that_exist_only_in_team_md_are_never_dropped_and_leaving_is_an_event(self):
        proj = self.project()
        team = proj / "_claude" / "TEAM.md"
        team.write_text("# ทีม\n\nหมายเหตุของ PM: แถวนี้เขียนด้วยมือ\n\n" + team.read_text(encoding="utf-8") + "\nท้ายไฟล์\n", encoding="utf-8")
        self.assertEqual(self.cli(proj, "register", "--name", "New", "--code", "NEW", "--roles", "DEV", email="NEW")[0], 0)
        text = team.read_text(encoding="utf-8")
        for keep in ("หมายเหตุของ PM: แถวนี้เขียนด้วยมือ", "ท้ายไฟล์", "| srp@example.test | SRP | SRP | FC |", "| new@example.test | New | NEW | DEV |"):
            self.assertIn(keep, text)
        self.assertEqual(self.rows(proj), sorted([A, B, P, "NEW"]))
        self.assertEqual(text.count("nsteam:team-log:begin"), 1)
        self.assertNotIn("new@example.test", text.split("nsteam:team-log:begin")[1], "the copy holds roles, not addresses")
        # running it again changes nothing, byte for byte
        self.assertEqual(self.cli(proj, "register", "--name", "New", "--code", "NEW", "--roles", "DEV", email="NEW")[0], 0)
        self.assertEqual(team.read_text(encoding="utf-8"), text)
        # a copy of TEAM.md that a sync client made holds rows too
        (proj / "_claude" / "TEAM (1).md").write_text("| old@example.test | Old | OLD | TC | | |\n", encoding="utf-8")
        self.assertIn("OLD", self.codes(proj))
        # leaving: an event of one's own, the row goes, the files stay
        self.add(proj, "NEW", "by the one who leaves")
        with self.clock("2026-12-02T09:00:00+07:00"):
            rc, out, err = self.cli(proj, "register", "--leave", email="NEW")
            self.assertEqual(rc, 0, err)
            self.assertNotIn("NEW", self.codes(proj))
            self.assertNotIn("NEW", self.rows(proj))
            self.assertEqual(self.rows(proj), sorted([A, B, P]))
            self.assertTrue(self.file(proj, "NEW").exists())
            self.assertEqual(self.cli(proj, "track", "note", W, "x", email="NEW")[0], 1)
        with self.clock("2026-12-03T09:00:00+07:00"):
            self.assertEqual(self.cli(proj, "register", "--name", "New", "--code", "NEW", "--roles", "DEV", email="NEW")[0], 0)
            self.assertIn("NEW", self.rows(proj))
            self.assertEqual([i["title"] for i in self.state(proj)["issues"]], ["by the one who leaves"])

    # ---- H: a page that lost data is never published

    def test_h_old_page_unreadable_and_nothing_to_show_keeps_the_page(self):
        proj = self.project()
        self.add(proj, A, "visible")
        self.assertTrue(self.publish(proj)[0])
        page = proj / "_claude" / ns.DASH_NAME
        before = page.read_bytes()
        root = ns.tracker_dir(proj)
        root.rename(proj / "delayed")
        real = ns.read_text

        def denied(path):
            if path == page:
                raise PermissionError(13, "page read blocked")
            return real(path)
        with mock.patch.object(ns, "read_text", denied):
            ok, out = self.publish(proj)
            # 0.6.1: published a page with 0 work IDs
            self.assertEqual((ok, page.read_bytes()), (False, before))
            self.assertIn("อ่านหน้าเดิมไม่ได้", out)
            self.assertIn("--accept-empty", out)
            rc, _, _ = self.cli(proj, "dashboard")
            self.assertEqual((rc, page.read_bytes()), (1, before))
        # a page that is there but is not a page (cut off by the sync) is the same case
        page.write_bytes(before[:200])
        self.assertEqual((self.publish(proj)[0], page.read_bytes()), (False, before[:200]))
        # work that is there but could not be read completely, and no issue left to show
        (proj / "delayed").rename(root)
        real_bytes = Path.read_bytes

        def partial(path):
            if path == self.file(proj):
                raise PermissionError(13, "held by the sync client")
            return real_bytes(path)
        self.append(proj, B, "work.note", text="readable file of somebody else")
        with mock.patch.object(Path, "read_bytes", partial):
            ok, out = self.publish(proj)
        self.assertEqual((ok, page.read_bytes()), (False, before[:200]))
        # everything readable again: the page is rebuilt, also over a broken old page
        ok, _ = self.publish(proj)
        self.assertTrue(ok)
        self.assertEqual([i["title"] for i in self.page(proj)["works"][0]["issues"]], ["visible"])
        # the user says it really is empty
        shutil.rmtree(root)
        page.write_bytes(b"not a page")
        self.assertFalse(self.publish(proj)[0])
        self.assertEqual(self.cli(proj, "dashboard", "--accept-empty")[0], 0)
        self.assertEqual(self.page(proj)["works"], [])
        # a new project: no page yet, nothing tracked yet. The first page is written.
        fresh = self.project(create=False)
        self.assertTrue(self.publish(fresh)[0])

    def test_h_membership_that_cannot_be_read_keeps_the_page(self):
        proj = self.project()
        self.add(proj, A, "visible")
        self.add(proj, B, "second")
        self.assertTrue(self.publish(proj)[0])
        page = proj / "_claude" / ns.DASH_NAME
        before = page.read_bytes()
        team = proj / "_claude" / "TEAM.md"
        away = team.rename(team.with_suffix(".delayed"))
        ok, out = self.publish(proj)
        # 0.6.1: published, the work showed 0 issues
        self.assertEqual((ok, page.read_bytes()), (False, before))
        self.assertIn("ยืนยันรายชื่อสมาชิกไม่ได้", out)
        self.assertIn("TEAM.md", out)
        rc, o, _ = self.cli(proj, "dashboard")
        self.assertEqual((rc, page.read_bytes()), (1, before))
        away.rename(team)
        real = Path.read_bytes

        def held(path):
            if path == team:
                raise PermissionError(13, "held by the sync client")
            return real(path)
        with mock.patch.object(Path, "read_bytes", held):
            self.assertEqual((self.publish(proj)[0], page.read_bytes()), (False, before))
        # a register log that cannot be read is membership that cannot be confirmed as well
        self.assertEqual(self.cli(proj, "register", "--name", "New", "--code", "NEW", "--roles", "DEV", email="NEW")[0], 0)
        self.add(proj, "NEW", "by the new member")
        self.assertTrue(self.publish(proj)[0])
        before = page.read_bytes()
        log = ns.team_log_dir(proj) / ("NEW@%s.jsonl" % MID)

        def held_log(path):
            if path == log:
                raise PermissionError(13, "held by the sync client")
            return real(path)
        self.add(proj, A, "third")
        with mock.patch.object(Path, "read_bytes", held_log):
            ok, out = self.publish(proj)
        self.assertEqual((ok, page.read_bytes()), (False, before))
        self.assertIn("team-log", out)
        ok, _ = self.publish(proj)
        self.assertTrue(ok)
        self.assertEqual(len(self.page(proj)["works"][0]["issues"]), 4)
        # issues never get deleted: a page with issues is not replaced by one without
        for f in (ns.tracker_dir(proj) / W).iterdir():
            f.write_text("".join(x + "\n" for x in f.read_text(encoding="utf-8").splitlines() if '"issue.add"' not in x), encoding="utf-8")
        before = page.read_bytes()
        ok, out = self.publish(proj)
        self.assertEqual((ok, page.read_bytes()), (False, before))
        self.assertIn("หน้าเดิมแสดง 4 Issue", out)

    # ---- I: the medium items

    def test_i_same_id_where_the_first_copy_cannot_be_applied(self):
        for broken in ({"title": ""}, {"type": ["task"]}, {"severity": "urgent"}, {"due": "soon"}):
            with self.subTest(copy=broken):
                proj = self.project()
                seed = self.add(proj, A, "normal")
                copy = self.file(proj).with_name(self.file(proj).stem + " (1).jsonl")
                copy.write_text(json.dumps(dict(seed, **broken)) + "\n", encoding="utf-8")
                w = self.state(proj)
                # 0.6.1: 0 issues for the empty title (the malformed copy sorted first and hid the good one)
                self.assertEqual([i["title"] for i in w["issues"]], ["normal"])
                self.assertEqual(sum("เนื้อหาไม่ตรงกัน" in x for x in w["warnings"]), 1)
                self.assertTrue(copy.exists())
        # two copies that can both be applied: the choice is the same whichever file is read first
        proj = self.project()
        seed = self.add(proj, A, "b-title")
        self.file(proj).with_name(self.file(proj).stem + " (1).jsonl").write_text(json.dumps(dict(seed, title="a-title")) + "\n", encoding="utf-8")
        self.assertEqual([i["title"] for i in self.state(proj)["issues"]], ["a-title"])

    def test_i_values_are_judged_as_typed(self):
        proj = self.project()
        self.assertEqual(self.cli(proj, "track", "new", "REQ-ALIAS", "--title", "alias")[0], 0)
        for bad in ("REQ?-ALIAS", "REQ-ALIAS ", " REQ-ALIAS", "REQ-ALIAS.", "REQ#-ALIAS", "REQ*-ALIAS", "REQ%-ALIAS", 'REQ"-ALIAS', "REQ-AL|IAS"):
            with self.subTest(work=bad):
                rc, _, err = self.cli(proj, "track", "note", bad, "changed")
                # 0.6.1: "REQ?-ALIAS" wrote into REQ-ALIAS
                self.assertEqual(rc, 1, bad)
                self.assertIn("ใช้ไม่ได้", err)
                self.assertEqual(self.cli(proj, "track", "show", bad)[0], 1)
                self.assertEqual(self.cli(proj, "track", "issue", "add", bad, "--type", "task", "--title", "x")[0], 1)
                self.assertEqual(self.cli(proj, "track", "issue", "update", bad + "-SRP-01", "--note", "x")[0], 1)
                self.assertEqual(self.cli(proj, "track", "issue", "list", "--work", bad)[0], 1)
        ns.forget(proj)
        self.assertEqual(ns.get_work(proj, "REQ-ALIAS")["note"], "")
        self.assertEqual(self.cli(proj, "track", "new", "REQ?X", "--title", "x")[0], 1)
        self.assertEqual(sorted(p.name for p in ns.tracker_dir(proj).iterdir()), ["REQ-001", "REQ-ALIAS"])
        # handoff new --work
        for bad in ("CON", "com1", "LPT9.txt", "REQ?-001", "REQ-001 "):
            with self.subTest(handoff_work=bad):
                rc, _, err = self.cli(proj, "handoff", "new", "--type", "FC-TC", "--work", bad, "--topic", "gate")
                # 0.6.1: 0 for CON
                self.assertEqual(rc, 1, bad)
                self.assertIn("ใช้ไม่ได้", err)
        self.assertFalse(list((self.base / "drafts").glob("*")) if (self.base / "drafts").exists() else [])
        self.assertEqual(self.cli(proj, "handoff", "new", "--type", "FC-TC", "--work", "REQ-001", "--topic", "gate")[0], 0)
        self.assertEqual(self.cli(proj, "handoff", "new", "--type", "GENERAL", "--to", "TC", "--topic", "no work id")[0], 0)
        # register --code
        for bad in ("AB?", "AB ", " AB", "NUL", "AB."):
            with self.subTest(code=bad):
                rc, _, err = self.cli(proj, "register", "--name", "X", "--code", bad, "--roles", "FC", email="X1")
                self.assertEqual(rc, 1, bad)
                self.assertIn("ใช้ไม่ได้", err)
        self.assertNotIn("x1@example.test", (proj / "_claude" / "TEAM.md").read_text(encoding="utf-8"))
        self.assertFalse(ns.team_log_dir(proj).exists())
        # init: the folder name, before anything is created
        for bad in ("COM1", "aux", "LPT3.backup"):
            with self.subTest(folder=bad):
                odd = self.base / "init" / bad
                odd.mkdir(parents=True)
                rc, out, err = self.cli(odd, "init", "--new")
                # 0.6.1: 0, and the whole project was created inside
                self.assertEqual(rc, 1)
                self.assertIn("ใช้บน Windows ไม่ได้", err)
                self.assertEqual(list(odd.iterdir()), [])
        fine = self.base / "init" / "ACME"
        fine.mkdir()
        self.assertEqual(self.cli(fine, "init", "--new", "--name", "ACME")[0], 0)

    def test_i_a_stamp_that_cannot_be_converted_skips_only_that_line(self):
        proj = self.project()
        seed = self.add(proj, A, "ok")
        for n, at in enumerate(("0001-01-01T00:00:00+14:00", "9999-12-31T23:59:59-14:00", "0001-01-01T00:00:00+00:00")):
            with self.file(proj).open("a", encoding="utf-8") as f:
                f.write(json.dumps(dict(seed, id=str(uuid4()), at=at, title="out of range %d" % n)) + "\n")
                f.write(json.dumps(dict(seed, id=str(uuid4()), seq=at, title="seq out of range %d" % n)) + "\n")
        # 0.6.1: OverflowError, no page at all
        d = self.data(proj)
        self.assertEqual([i["title"] for i in d["works"][0]["issues"]], ["ok"])
        self.assertEqual(sum("ใช้ไม่ได้ จึงข้ามบรรทัดนี้" in x for x in d["warnings"]), 6)
        ok, _ = self.publish(proj)
        self.assertTrue(ok)
        # the writer goes on as well
        self.add(proj, A, "after")
        self.assertEqual([i["title"] for i in self.state(proj)["issues"]], ["ok", "after"])
        # a handoff with such a stamp is left out and named; the others are shown
        self.handoff(proj, P, 1, "fine", ns.ST_WAIT)
        odd = self.handoff(proj, P, 2, "odd", ns.ST_WAIT, sent="0001-01-01 00:00:00 +14:00")
        odd2 = self.handoff(proj, P, 3, "odd2", ns.ST_CLOSED, "9999-12-31 23:59:59 -14:00", sent="9999-12-31 23:59:59 -14:00")
        d = self.data(proj)
        self.assertEqual([h["topic"] for h in d["works"][0]["handoffs"]], ["fine"])
        self.assertTrue(all(any(n.name in x for x in d["warnings"]) for n in (odd, odd2)))
        rc, out, _ = self.cli(proj, "start")
        self.assertEqual(rc, 0)
        self.assertEqual(self.cli(proj, "board")[0], 0)

    def test_i_handoff_age_is_counted_between_moments_not_between_calendars(self):
        proj = self.project()
        self.handoff(proj, P, 1, "a", ns.ST_WAIT, sent="2026-12-01 23:59:00 -08:00")
        cases = (("2026-12-02T15:59:10+08:00", 0),      # ten seconds later, on "the next day" of the reader
                 ("2026-12-02T07:59:10+00:00", 0),
                 ("2026-12-03T07:58:59+00:00", 0),      # one second short of 24 hours
                 ("2026-12-03T07:59:00+00:00", 1),
                 ("2026-12-05T16:00:00+08:00", 3),
                 ("2026-12-01T00:00:00+00:00", 0))      # a clock that is behind never gives a negative age
        for at, want in cases:
            with self.subTest(now=at), self.clock(at):
                ns.forget(proj)
                h = ns.load_handoffs(proj)[0][0]
                # 0.6.1: 1 day for the first case
                self.assertEqual(ns.age_days(h), want)
        # the page gets the moment itself and works the age out the same way
        d = self.data(proj)
        h = d["works"][0]["handoffs"][0]
        import datetime
        self.assertEqual((h["at"], h["ts"]), ("2026-12-01 23:59", int(datetime.datetime(2026, 12, 2, 7, 59, tzinfo=datetime.timezone.utc).timestamp())))
        js = (SKILL / "templates" / "dashboard.html").read_text(encoding="utf-8")
        self.assertIn("Math.floor((Date.now() / 1000 - x.ts) / 86400)", js)
        self.assertIn("var n = ageDays(x)", js)
        self.assertNotIn("days(x.at, TODAY)), done", js)
        # an old file without an offset is read in the zone of the project
        self.handoff(proj, P, 2, "b", ns.ST_WAIT, sent="2026-12-02 09:00:00")
        with self.clock("2026-12-03T08:59:59+07:00"):
            ns.forget(proj)
            self.assertEqual([ns.age_days(h) for h in ns.load_handoffs(proj)[0] if h["topic"] == "b"], [0])

    def test_i_page_keeps_the_filter_when_every_list_is_empty_and_red_means_prohibition_only(self):
        text = (SKILL / "templates" / "dashboard.html").read_text(encoding="utf-8")
        css = text.split("<style>")[1].split("</style>")[0]
        js = text.split("</style>")[1]
        # the branch for "nothing to chase at all" no longer clears what the reader chose
        branch = js.split("if (!todo.length) {")[1].split("var chips")[0]
        self.assertNotIn('S.todo = "";\n        todoBox', branch, "0.6.1 cleared the filter here without a word")
        self.assertIn("if (S.todo && KIND[S.todo])", branch)
        self.assertIn("กลับไปแสดงรายการที่ต้องตามทั้งหมด", branch)
        self.assertIn('"กำลังกรอง: " + KIND[S.todo][0]', branch)
        self.assertEqual(branch.count('S.todo = ""'), 1, "only inside the handler of the control that leads back")
        # red (--stop) is for prohibitions: the one use left is the "internal, do not send" mark
        rules = re.findall(r"([^{}]+)\{([^{}]*var\(--stop(?:-soft)?\)[^{}]*)\}", re.sub(r"/\*.*?\*/", "", css, flags=re.S))
        self.assertEqual([sel.strip() for sel, _ in rules], [".brandbar__internal"])
        self.assertIn("ห้ามส่งลูกค้า", text)
        self.assertNotIn("tag--stop", text)
        for rule in (".mk--bug{background:var(--c-bug);border-radius:50%}",      # 0.7.0: the shape stays, the fill is the blue ramp of the charts ".sev-critical{font-weight:700;color:var(--hold)}",
                     ".tag--alert{border-color:var(--hold);color:var(--paper);background:var(--hold)}"):
            self.assertIn(rule, css)
        self.assertIn('class: "tag tag--hold", style: "margin-left:.45rem", text: "ไม่พบไฟล์"', js)
        # never colour alone: each of the three carries its word
        self.assertIn('"Bug: ข้อบกพร่องจากการทดสอบ"', js)
        self.assertIn('critical: "วิกฤต"', js)

        def lum(hexa):
            v = [int(hexa[i:i + 2], 16) / 255 for i in (1, 3, 5)]
            v = [c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in v]
            return 0.2126 * v[0] + 0.7152 * v[1] + 0.0722 * v[2]

        def ratio(a, b):
            hi, lo = sorted((lum(a), lum(b)), reverse=True)
            return (hi + 0.05) / (lo + 0.05)
        tok = dict(re.findall(r"--([a-z0-9-]+):(#[0-9a-f]{6})", css))
        for ground in ("paper", "surface", "surface-2", "hold-soft"):
            self.assertGreaterEqual(ratio(tok["hold"], tok[ground]), 4.5, ground)
        self.assertGreaterEqual(ratio(tok["paper"], tok["hold"]), 4.5)


    # ================================================================ 0.6.3: the sixth review
    # Every test below fails on 0.6.2.

    TWO_AGENTS = ("import sys, time\nfrom pathlib import Path\nimport nsteam as n\n"
                  "bar, who, where = Path(sys.argv[1]), sys.argv[2], sys.argv[3]\n"
                  "other = 'codex' if who == 'claude' else 'claude'\n"
                  "real = n.replace_file\n"
                  "def write(path, *a, **k):\n"
                  "    if path.suffix == '.jsonl' and path.parent.name == where:\n"
                  "        # both programs have read the file when they get here, unless one lock keeps them apart\n"
                  "        (bar / who).touch()\n"
                  "        end = time.monotonic() + 1.5\n"
                  "        while not (bar / other).exists() and time.monotonic() < end:\n"
                  "            time.sleep(.005)\n"
                  "    return real(path, *a, **k)\n"
                  "n.replace_file = write\n"
                  "print('LOCKDIR', n.lock_dir(Path(sys.argv[4])))\n"
                  "sys.exit(n.main(['--project', sys.argv[4], '--agent', who] + sys.argv[5:]))\n")

    def two_agents(self, proj, where, email, args_of):
        """Claude and Codex of ONE person on one machine, as they are really started: each with a temp folder
        of its own and no NSTEAM_LOCK_DIR. Returns the lock folders they used."""
        bar = self.base / ("barrier-" + uuid4().hex[:6])
        bar.mkdir()
        jobs = []
        for n, who in enumerate(("claude", "codex")):
            tmp = self.base / (who + "-tmp")
            tmp.mkdir(exist_ok=True)
            env = {"TMPDIR": str(tmp), "TEMP": str(tmp), "TMP": str(tmp), "NSTEAM_EMAIL": email, "NSTEAM_LOCK_WAIT": "30",
                   "NSTEAM_NOW": "2026-12-02T09:00:0%d+07:00" % (n + 1)}
            e = dict(os.environ, **env)
            del e["NSTEAM_LOCK_DIR"]
            jobs.append(subprocess.Popen([sys.executable, "-B", "-c", self.TWO_AGENTS, str(bar), who, where, str(proj)] + args_of(who),
                                         cwd=str(NSTEAM.parent), env=e, stdout=subprocess.PIPE, stderr=subprocess.PIPE))
        dirs = set()
        for j in jobs:
            o, err = j.communicate(timeout=90)
            self.assertEqual(j.returncode, 0, err.decode("utf-8", "replace"))
            dirs.add(o.decode("utf-8", "replace").splitlines()[0])
        for who in ("claude", "codex"):
            self.assertEqual(list((self.base / (who + "-tmp")).iterdir()), [], "nothing of the lock lives in a temp folder")
        return dirs

    # ---- 1: one lock folder per user, whatever TMPDIR says

    def test_1_two_programs_with_different_temp_folders_share_one_lock_for_issue_add(self):
        proj = self.project()
        dirs = self.two_agents(proj, W, "srp@example.test", lambda who: ["track", "issue", "add", W, "--type", "task", "--title", who])
        self.assertEqual(dirs, {"LOCKDIR %s" % (self.base / "home" / ".nsteam" / "locks")})
        # 0.6.2: two locks, both said saved, one issue was left
        self.assertEqual(sorted(i["title"] for i in self.state(proj)["issues"]), ["claude", "codex"])
        self.assertEqual(len({i["id"] for i in self.state(proj)["issues"]}), 2)

    def test_1_two_programs_with_different_temp_folders_share_one_lock_for_register(self):
        proj = self.project()
        self.two_agents(proj, "team-log", "tee@example.test",
                        lambda who: ["register", "--name", "Tee", "--code", B, "--roles", "TC,PM" if who == "claude" else "TC,DEV"])
        log = ns.team_log_dir(proj) / ("%s@%s.jsonl" % (B, MID))
        roles = sorted(json.loads(x)["roles"] for x in log.read_text(encoding="utf-8").splitlines())
        # 0.6.2: one of the two lines was overwritten, and with it the moment the PM role was given
        self.assertEqual(roles, [["TC", "DEV"], ["TC", "PM"]])
        ns.forget(proj)
        self.assertTrue(any("PM" in r[1] for r in ns.team_state(proj)["log"][B.casefold()]))

    def test_1_default_lock_folder_never_follows_the_temp_folder(self):
        proj = self.project()
        with mock.patch.dict(os.environ):
            del os.environ["NSTEAM_LOCK_DIR"]
            first = ns.lock_dir(proj)
            with mock.patch.object(ns.tempfile, "gettempdir", return_value=str(self.base / "elsewhere")), \
                    mock.patch.dict(os.environ, TMPDIR=str(self.base / "elsewhere")):
                self.assertEqual(ns.lock_dir(proj), first)
            self.assertEqual(first, self.base / "home" / ".nsteam" / "locks")
            with mock.patch.dict(os.environ, NSTEAM_STATE_DIR=str(self.base / "state")):
                self.assertEqual(ns.lock_dir(proj), self.base / "state" / "locks")
            # Windows: %LOCALAPPDATA%\nsteam\locks
            with mock.patch.dict(os.environ, LOCALAPPDATA=str(self.base / "AppData" / "Local")), mock.patch.object(ns, "IS_WINDOWS", True):
                del os.environ["NSTEAM_HOME"]
                self.assertEqual(ns.default_lock_dir(), self.base / "AppData" / "Local" / "nsteam" / "locks")
        # the explicit folder still wins
        self.assertEqual(ns.lock_dir(proj), self.base / "locks")

    # ---- 2: a person code belongs to the first email that registered it

    def reg(self, proj, who, code, roles, expect=0):
        rc, out, err = self.cli(proj, "register", "--name", who, "--code", code, "--roles", roles, email=who)
        self.assertEqual(rc, expect, err)
        return out + err

    def day(self, n):
        return self.clock("2026-12-%02dT11:00:00+07:00" % n)

    def test_2_pm_evidence_stays_with_the_person_when_the_code_is_claimed_by_another_email(self):
        proj = self.project()
        with self.day(1):
            self.reg(proj, P, P, "PM")
        with self.day(2):
            f = self.handoff(proj, P, 2, "deploy", ns.ST_WAIT)
            offline = self.base / "offline"
            shutil.copytree(proj, offline)
        with self.day(3):
            self.assertEqual(self.cli(proj, "register", "--leave", email=P)[0], 0)
        with self.day(4):
            # register refuses a code that another email ever held, after the leave as well
            said = self.reg(proj, "newperson", P, "PM", expect=1)
            self.assertIn("ผูกกับผู้ที่ลงทะเบียนเป็นคนแรก", said)
            self.assertEqual(list(ns.team_log_dir(proj).glob("*@*.jsonl")), [ns.team_log_dir(proj) / ("%s@%s.jsonl" % (P, MID))])
            # the same claim written by an older version, or on a machine that had not seen the first owner
            (ns.team_log_dir(proj) / ("%s@%s.jsonl" % (P, MID2))).write_text(json.dumps({
                "v": 1, "at": "2026-12-04T11:00:00+07:00", "code": P, "email": "newperson@example.test", "name": "New",
                "since": "2026-12-04", "roles": ["PM"], "prev": []}) + "\n", encoding="utf-8")
            self.assertNotIn(P, self.codes(proj))
            st = ns.team_state(proj)
            self.assertTrue(any("ผูกกับ" in w and P in w for w in st["warnings"]), st["warnings"])
            self.assertEqual(st["owner"][P.casefold()], ns.who_of("pim@example.test"))
            self.assertEqual(self.cli(proj, "track", "note", W, "x", email="newperson")[0], 1)
        with self.day(5):
            # the old author, on a machine that never saw the leave, closes the deploy order
            self.assertEqual(self.cli(offline, "handoff", "close", f.name, email=P)[0], 0)
        shutil.copy2(ns.handoff_dir(offline) / f.name, f)
        with self.day(6):
            self.assertTrue(self.publish(proj)[0])
            work = self.page(proj)["works"][0]
            # 0.6.2: DONE, without a warning
            self.assertEqual(work["stage"], "DEPLOY")
            self.assertTrue(any(W in w and "ยังไม่รับรอง" in w for w in self.page(proj)["warnings"]))
            roles_at = ns.role_lookup(proj, ns.load_team(proj))
            at = ns.parse_at
            self.assertEqual(roles_at(P, at("2026-12-02T09:00:00+07:00")), ["PM"], "PM while a member")
            self.assertIsNone(roles_at(P, at("2026-12-04T12:00:00+07:00")), "the claim of the other email gives the code nothing")
            self.assertIsNone(roles_at(P, at("2026-12-05T11:00:00+07:00")))
        # the first owner may come back under the own code
        with self.day(7):
            self.reg(proj, P, P, "PM")
            self.assertIn(P, self.codes(proj))

    def test_2_a_code_someone_changed_away_from_stays_theirs(self):
        proj = self.project()
        with self.day(1):
            self.reg(proj, "NEW", "NEW", "DEV")
            self.add(proj, "NEW", "written as NEW")
        with self.day(2):
            self.reg(proj, "NEW", "NEW2", "DEV")
        with self.day(3):
            self.assertIn("ผูกกับ", self.reg(proj, "other", "NEW", "PM", expect=1))
            self.assertEqual(self.codes(proj), sorted([A, B, P, "NEW2"]))
            # what the person wrote under the old code while it was the code stays counted
            self.assertEqual([i["title"] for i in self.state(proj)["issues"]], ["written as NEW"])

    # ---- 3: membership comes from the register events, TEAM.md never overrides them

    def test_3_team_md_that_arrives_before_the_logs_never_revives_a_member_who_left(self):
        proj = self.project()
        with self.day(1):
            self.reg(proj, B, B, "TC")
            self.add(proj, B, "accepted while a member")
        other = self.base / "peer"
        shutil.copytree(proj, other)
        with self.day(2):
            self.assertEqual(self.cli(proj, "register", "--leave", email=B)[0], 0)
        self.assertNotIn("tee@example.test", (proj / "_claude" / "TEAM.md").read_text(encoding="utf-8"), "no address of the one who left")
        shutil.copy2(proj / "_claude" / "TEAM.md", other / "_claude" / "TEAM.md")       # the view arrives, the log not yet
        with self.day(3):
            self.assertNotIn(B, self.codes(other))
            self.assertEqual(self.cli(other, "start")[0], 0)
            # 0.6.2: the row came back, the write was accepted, and the issue vanished when the log arrived
            self.assertNotIn(B, self.rows(other))
            rc, _, err = self.cli(other, "track", "issue", "add", W, "--type", "task", "--title", "after the leave", email=B)
            self.assertEqual(rc, 1)
            self.assertIn("ยังไม่ได้ลงทะเบียน", err)
        before = [i["title"] for i in self.state(other)["issues"]]
        shutil.copytree(ns.team_log_dir(proj), ns.team_log_dir(other), dirs_exist_ok=True)
        self.assertNotIn(B, self.codes(other))
        # what was accepted when it was written is there before and after the log arrives
        self.assertEqual(before, ["accepted while a member"])
        self.assertEqual([i["title"] for i in self.state(other)["issues"]], ["accepted while a member"])
        self.assertEqual([i["title"] for i in self.state(proj)["issues"]], ["accepted while a member"])

    def test_3_a_leave_event_wins_over_any_row_and_events_after_it_do_not_count(self):
        proj = self.project()
        team = proj / "_claude" / "TEAM.md"
        with self.day(1):
            self.reg(proj, B, B, "TC")
        old_view = team.read_bytes()
        with self.day(2):
            self.assertEqual(self.cli(proj, "register", "--leave", email=B)[0], 0)
        # an older TEAM.md (with the row) comes back over the new one, and a sync copy has the row too
        team.write_bytes(old_view)
        (proj / "_claude" / "TEAM (1).md").write_bytes(old_view)
        self.assertNotIn(B, self.codes(proj))
        self.assertEqual(self.cli(proj, "track", "note", W, "x", email=B)[0], 1)
        # an event written under the code after the leave (a machine that had not synced) does not count
        log = self.file(proj, B, MID2)
        ev = {"v": 1, "id": str(uuid4()), "at": "2026-12-03T09:00:00+07:00", "by": B, "machine": MID2, "agent": "codex", "work": W,
              "kind": "issue.add", "issue": "%s-%s-01" % (W, B), "type": "task", "title": "after", "detail": "", "assignee": "",
              "due": "", "severity": "medium", "source": ""}
        log.write_text(json.dumps(dict(ev, at="2026-12-01T12:00:00+07:00", id=str(uuid4()), title="before")) + "\n" + json.dumps(ev) + "\n",
                       encoding="utf-8")
        w = self.state(proj)
        self.assertEqual([i["title"] for i in w["issues"]], ["before"])
        self.assertEqual(w["left_out"], 1)

    def test_3_a_member_known_only_from_an_unreadable_copy_of_team_md_keeps_the_page(self):
        proj = self.project()
        copy = proj / "_claude" / "TEAM (1).md"
        copy.write_text("| extra@example.test | Legacy | EXTRA | FC | | |\n", encoding="utf-8")
        self.reg(proj, "NEW", "NEW", "DEV")
        self.add(proj, "EXTRA", "legacy-only")
        self.add(proj, A, "other")
        self.assertTrue(self.publish(proj)[0])
        page = proj / "_claude" / ns.DASH_NAME
        before = page.read_bytes()
        self.assertEqual(len(self.page(proj)["works"][0]["issues"]), 2)
        real = ns.read_text

        def read(path):
            if path == copy:
                raise PermissionError(13, "Drive temporarily unavailable")
            return real(path)
        with mock.patch.object(ns, "read_text", read):
            ok, out = self.publish(proj)
            # 0.6.2: published, 2 issues became 1
            self.assertEqual((ok, page.read_bytes()), (False, before))
            self.assertIn("TEAM (1).md", out)
            ns.forget(proj)
            self.assertIn("TEAM (1).md", ns.team_state(proj)["problem"])
            self.assertEqual(ns.rewrite_team_md(proj)[0], False)
            self.assertEqual(self.cli(proj, "dashboard")[0], 1)
        self.assertTrue(self.publish(proj)[0])
        self.assertEqual(len(self.page(proj)["works"][0]["issues"]), 2)

    def test_3_rows_count_only_for_codes_without_register_events_still(self):
        proj = self.project()
        with self.day(1):
            self.reg(proj, "NEW", "NEW", "DEV")
        team = proj / "_claude" / "TEAM.md"
        # somebody edits the row by hand: more roles, and a second row that takes the code for another address
        text = team.read_text(encoding="utf-8").replace("| NEW | DEV |", "| NEW | DEV, PM |")
        team.write_text(text + "| thief@example.test | Thief | NEW | PM | | |\n", encoding="utf-8")
        ns.forget(proj)
        got = {m["email"]: m["roles"] for m in ns.load_team(proj)}
        self.assertEqual(got["new@example.test"], ["DEV"], "the events say which roles, not the row")
        self.assertNotIn("thief@example.test", got)
        self.assertTrue(any("thief" not in w and "NEW" in w for w in ns.team_state(proj)["warnings"]))
        # a row of somebody without any register event is read as before
        self.assertEqual(got["srp@example.test"], ["FC"])

    # ---- 4: the full computer name

    def test_4_two_computers_whose_names_differ_only_in_the_last_digits(self):
        proj = self.project()
        far = self.base / "far"
        shutil.copytree(proj, far)
        one, two = self.base / "state-one", self.base / "state-two"

        def machine(state, host, **more):
            # 0.6.4: the computer name is only the fallback, for a machine whose hardware fingerprint cannot be
            # read. This test is about that fallback, so no machine in it has a fingerprint.
            return mock.patch.dict(os.environ, dict(more, NSTEAM_STATE_DIR=str(state), NSTEAM_MACHINE_ID="", NSTEAM_HOSTNAME=host,
                                                    NSTEAM_FINGERPRINT=""))
        ns._WARNED.clear()
        with machine(one, "OFFICE-01"):
            self.assertEqual(ns.host_name(), "office-01")
            said = io.StringIO()
            with contextlib.redirect_stdout(said):
                mid = ns.machine_id()
            self.assertIn("อ่านรหัสฮาร์ดแวร์ของเครื่องนี้ไม่ได้", said.getvalue(), "the weaker check is announced")
            self.assertIn("host=office-01", (one / "machine-id").read_text(encoding="utf-8"))
            self.assertEqual(self.cli(proj, "track", "issue", "add", W, "--type", "task", "--title", "left")[0], 0)
        shutil.copytree(one, two)       # the local state was copied to the second computer
        with machine(two, "OFFICE-02"):
            self.assertEqual(ns.host_name(), "office-02")
            before = sorted(p.name for p in (ns.tracker_dir(far) / W).iterdir())
            with self.assertRaises(ns.Fail) as c:       # 0.6.2: both names were cut to "office", the id was shared
                ns.machine_id()
            self.assertIn("NSTEAM_HOST_CONFIRM", str(c.exception))
            rc, _, err = self.cli(far, "track", "issue", "add", W, "--type", "task", "--title", "right")
            self.assertEqual(rc, 1)
            self.assertIn("office-01", err)
            self.assertEqual(sorted(p.name for p in (ns.tracker_dir(far) / W).iterdir()), before, "the write stopped")
            (two / "machine-id").unlink()               # what the message says for a copied home
            self.assertEqual(self.cli(far, "track", "issue", "add", W, "--type", "task", "--title", "right")[0], 0)
            mid2 = ns.machine_id()
        self.assertNotEqual(mid, mid2)
        self.assertNotEqual(self.file(proj, mid=mid).name, self.file(far, mid=mid2).name)
        shutil.copyfile(self.file(far, mid=mid2), self.file(proj, mid=mid2))        # the sync
        self.assertEqual(sorted(i["title"] for i in self.state(proj)["issues"]), ["left", "right"], "no issue is lost")
        # 0.6.4: the fallback compare is exact. 0.6.3 took "office-01" and "office-01.branch" for one computer
        # (a missing domain was let through), and two machines then wrote the same file name
        with machine(one, "office-01.branch"):
            with self.assertRaises(ns.Fail) as c:
                ns.machine_id()
            self.assertIn("NSTEAM_HOST_CONFIRM", str(c.exception))
        with machine(one, "office-01."), self.assertRaises(ns.Fail):
            ns.machine_id()
        with machine(one, "Office-01"):         # case-folding is all that is done to a name
            self.assertEqual(ns.machine_id(), mid)
        # a computer that really was renamed keeps its id after one confirmation
        with machine(one, "OFFICE-09"):
            with self.assertRaises(ns.Fail):
                ns.machine_id()
            with mock.patch.dict(os.environ, NSTEAM_HOST_CONFIRM="1"), contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ns.machine_id(), mid)
            self.assertEqual(ns.machine_id(), mid)

    # ---- 5: the page guard covers the handoffs

    def test_5_handoff_folder_gone_and_old_page_unreadable_keeps_the_page(self):
        proj = self.project()
        self.handoff(proj, P, 1, "visible", ns.ST_WAIT)
        self.assertTrue(self.publish(proj)[0])
        page = proj / "_claude" / ns.DASH_NAME
        before = page.read_bytes()
        self.assertEqual(len(self.page(proj)["works"][0]["handoffs"]), 1)
        ns.handoff_dir(proj).rename(proj / "handoffs-in-transit")
        real = ns.read_text

        def denied(path):
            if path == page:
                raise PermissionError(13, "read unavailable")
            return real(path)
        with mock.patch.object(ns, "read_text", denied):
            ok, out = self.publish(proj)
            # 0.6.2: the page was replaced by one without the waiting handoff
            self.assertEqual((ok, page.read_bytes()), (False, before))
            self.assertIn("ยืนยัน Handoff ไม่ได้", out)
            self.assertIn("--accept-empty", out)
            self.assertEqual(self.cli(proj, "dashboard")[0], 1)
        # the old page can be read and shows the handoff: kept as well
        ok, out = self.publish(proj)
        self.assertEqual((ok, page.read_bytes()), (False, before))
        self.assertIn("หน้าเดิมแสดง Handoff 1 ใบ", out)
        # a folder that is there but cannot be listed is the same case
        (proj / "handoffs-in-transit").rename(ns.handoff_dir(proj))
        real_iter = Path.iterdir

        def no_listing(path):
            if path == ns.handoff_dir(proj):
                raise PermissionError(13, "held by the sync client")
            return real_iter(path)
        with mock.patch.object(Path, "iterdir", no_listing):
            ok, out = self.publish(proj)
            self.assertEqual((ok, page.read_bytes()), (False, before))
            self.assertIn("อ่านรายชื่อไฟล์ใน _claude/handoff/ ไม่ได้", out)
        # back again: the page is written as always
        self.add(proj, A, "new issue")
        self.assertTrue(self.publish(proj)[0])
        self.assertEqual(len(self.page(proj)["works"][0]["handoffs"]), 1)
        # the user says the handoffs really are gone
        ns.handoff_dir(proj).rename(proj / "removed")
        self.assertFalse(self.publish(proj)[0])
        self.assertEqual(self.cli(proj, "dashboard", "--accept-empty")[0], 0)
        self.assertEqual(self.page(proj)["works"][0]["handoffs"], [])

    def test_5_other_signs_that_the_project_has_had_handoffs(self):
        # no page yet, but BOARD.md names a handoff file
        proj = self.project()
        f = self.handoff(proj, P, 1, "visible", ns.ST_WAIT)
        ns.forget(proj)
        self.assertEqual(self.cli(proj, "board")[0], 0)
        ns.handoff_dir(proj).rename(proj / "away")
        ok, out = self.publish(proj)
        self.assertFalse(ok)
        self.assertIn("BOARD.md", out)
        self.assertFalse((proj / "_claude" / ns.DASH_NAME).exists())
        # no page, no board, but an issue names the handoff file as its source
        proj = self.project()
        self.append(proj, A, "issue.add", issue=None, type="task", title="from a handoff", source=f.name)
        ns.handoff_dir(proj).rmdir()
        ok, out = self.publish(proj)
        self.assertFalse(ok)
        self.assertIn("อ้างถึงไฟล์ Handoff", out)
        # a project without any sign of a handoff: the page is written, the folder is simply not there
        proj = self.project()
        self.add(proj, A, "plain")
        self.assertTrue(self.publish(proj)[0])
        ns.handoff_dir(proj).rmdir()
        self.add(proj, A, "second")
        self.assertTrue(self.publish(proj)[0])
        self.assertEqual(len(self.page(proj)["works"][0]["issues"]), 2)


    # ---- 6, 7, 8: the pilot kit

    def pilot_kit(self):
        """A copy of the skill outside every synced folder (the master of the skill may itself lie in a Drive
        folder), and what a real user has: a home, a temp folder, and no NSTEAM_ variable at all."""
        kit = self.base / "kit"
        shutil.copytree(SKILL, kit, ignore=shutil.ignore_patterns("__pycache__", "tests", ".pilot-state", ".install.json"))
        for d in ("user-home", "user-tmp"):
            (self.base / d).mkdir()
        env = {k: v for k, v in os.environ.items() if not k.startswith("NSTEAM_")}
        env.update(HOME=str(self.base / "user-home"), USERPROFILE=str(self.base / "user-home"), PYTHONDONTWRITEBYTECODE="1",
                   LOCALAPPDATA=str(self.base / "user-home" / "AppData" / "Local"),
                   TMPDIR=str(self.base / "user-tmp"), TEMP=str(self.base / "user-tmp"), TMP=str(self.base / "user-tmp"))

        def run(project, *step, host="mac-sim", expect=0):
            r = subprocess.run([sys.executable, "-B", str(kit / "tools" / "pilot.py"), str(project)] + list(step),
                               env=dict(env, NSTEAM_HOSTNAME=host, NSTEAM_FINGERPRINT="hardware-of-" + host),
                               capture_output=True, encoding="utf-8", errors="replace")
            self.assertEqual(r.returncode, expect, r.stdout + r.stderr)
            return r.stdout + r.stderr
        return kit, run

    def pilot_round(self, run, mac, win, wid, first):
        """One round on two simulated machines: each has its own copy of the project folder (the "Drive") and
        its own state folder; "sync" copies what the other side does not have."""
        def sync(src, dst):
            for f in sorted(src.rglob("*")):
                t = dst / f.relative_to(src)
                if f.is_dir():
                    t.mkdir(exist_ok=True)
                elif not t.exists() or f.stat().st_mtime > t.stat().st_mtime:       # the newer file wins, as on a drive
                    shutil.copy2(f, t)
        run(mac, "seed", wid)
        sync(mac, win)
        run(mac, "offline", wid, "MAC")
        run(win, "offline", wid, "WIN", host="win-sim")
        a, b = (mac, win) if first == "MAC" else (win, mac)
        sync(a, b)
        sync(b, a)
        return sync

    def test_6_pilot_kit_writes_only_in_the_test_project_and_its_own_state_folder(self):
        kit, run = self.pilot_kit()
        project = self.base / "My Drive" / "PILOT-EMPTY"
        project.mkdir(parents=True)
        kit_before = sorted(str(f.relative_to(kit)) for f in kit.rglob("*"))
        out = run(project, "setup")
        state = kit / "tools" / ".pilot-state" / "mac-sim"
        self.assertIn(str(state), out, "the state folder is printed")
        out += run(project, "identity")
        self.assertIn("| state %s | lock_dir %s" % (state, state / "locks"), out)
        run(project, "seed", "PILOT-A")
        run(project, "offline", "PILOT-A", "MAC")
        run(project, "kill", "PILOT-A", "MAC")
        # 0.6.4: step 7 of the guide goes through pilot.py as well. 0.6.3 told the user to run nsteam.py by hand
        # there, which left user-home/.nsteam/locks/<hash>.lock
        said = run(project, "dashboard")
        self.assertIn("PASS dashboard", said)
        self.assertIn(str(project / "_claude" / ns.DASH_NAME), said)
        guide = (kit / "references" / "pilot-check.md").read_text(encoding="utf-8")
        self.assertFalse("nsteam.py" in guide, "no step of the guide calls nsteam.py directly")
        self.assertIn("probe dashboard", guide)
        # 0.6.2: user-home/.nsteam/machine-id and a lock file in user-tmp
        for d in ("user-home", "user-tmp"):
            self.assertEqual(sorted(str(f.relative_to(self.base)) for f in (self.base / d).rglob("*")), [], d)
        inside = (project, state, kit)
        stray = [str(f.relative_to(self.base)) for f in self.base.rglob("*")
                 if f.is_file() and not any(q == f or q in f.parents for q in inside)]
        self.assertEqual(stray, [])
        kit_after = sorted(str(f.relative_to(kit)) for f in kit.rglob("*") if state.parent not in f.parents and f != state.parent)
        self.assertEqual(kit_after, kit_before, "nothing in the kit but its state folder")
        self.assertTrue((state / "machine-id").is_file())
        self.assertTrue(any((state / "locks").iterdir()))
        # a kit that lies in a synced folder refuses to run: its state folder would travel to the other machine
        synced = self.base / "OneDrive - Company" / "kit"
        shutil.copytree(kit, synced, ignore=shutil.ignore_patterns(".pilot-state"))
        r = subprocess.run([sys.executable, "-B", str(synced / "tools" / "pilot.py"), str(project), "identity"],
                           env={k: v for k, v in os.environ.items() if not k.startswith("NSTEAM_")},
                           capture_output=True, encoding="utf-8", errors="replace")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("FAIL: pilot.py อยู่ในโฟลเดอร์ที่ซิงก์", r.stdout + r.stderr)
        self.assertFalse((synced / "tools" / ".pilot-state").exists())

    def test_7_8_pilot_check_compares_the_page_with_the_tracker_and_seeds_what_the_eye_checks_need(self):
        kit, run = self.pilot_kit()
        mac, win = self.base / "mac" / "PILOT-TEST", self.base / "win" / "PILOT-TEST"
        mac.mkdir(parents=True)
        run(mac, "setup")
        shutil.copytree(mac, win)
        sync = self.pilot_round(run, mac, win, "PILOT-A", "MAC")
        out = run(mac, "check", "PILOT-A")
        self.assertIn("PASS check PILOT-A", out)
        sync(mac, win)
        self.assertIn("PASS check PILOT-A", run(win, "check", "PILOT-A", host="win-sim"))
        # 8: enough for the checks by eye, and members of the round's own
        page = mac / "_claude" / ns.DASH_NAME
        data = self.page(mac)
        bulk = next(w for w in data["works"] if w["id"] == "PILOT-BULK")
        self.assertGreater(sum(i["status"] != "closed" for i in bulk["issues"]), 100)
        self.assertEqual([h["status"] for w in data["works"] for h in w["handoffs"]], [ns.ST_WAIT])
        self.assertEqual(sorted(m["code"] for m in data["team"]), ["MAC", "SQA", "WIN", "XAMAC", "XAWIN"])
        # 7: a page with the right IDs and a wrong detail, which start cannot rebuild (the page lock is held)
        text = page.read_text(encoding="utf-8")
        m = re.search(r'id="nsteam-data">(.*?)</script>', text, re.S)
        shared = next(i for w in data["works"] if w["id"] == "PILOT-A" for i in w["issues"] if i["title"] == "shared")
        right = shared["detail"]
        shared["detail"] = "old field value"
        good = page.read_bytes()
        page.write_text(text[:m.start(1)] + json.dumps(data, ensure_ascii=False) + text[m.end(1):], encoding="utf-8")
        state = kit / "tools" / ".pilot-state" / "mac-sim"
        with mock.patch.dict(os.environ, NSTEAM_LOCK_DIR=str(state / "locks")), ns.local_lock(mac, ns.DASH_NAME):
            out = run(mac, "check", "PILOT-A", expect=1)        # 0.6.2: PASS
        self.assertIn("FAIL:", out)
        self.assertIn("สร้างหน้า", out)
        self.assertNotIn("PASS check", out)
        # the lock is free again: check lets start rebuild the page, and compares what is then on disk
        self.assertIn("PASS check PILOT-A", run(mac, "check", "PILOT-A"))
        self.assertEqual(next(i for w in self.page(mac)["works"] if w["id"] == "PILOT-A" for i in w["issues"]
                              if i["title"] == "shared")["detail"], right)
        # 0.6.4: file times have no tolerance and decide nothing. The page below is byte for byte a page of the
        # data that is there, so nothing rebuilds it; its file time is ONE second behind the newest data file.
        # 0.6.3 said nothing up to 2 seconds and FAIL above; now the content decides (PASS) and every second
        # behind is reported (WARN).
        page.write_bytes(good)
        newest = max(f.stat().st_mtime for d in (ns.tracker_dir(mac), ns.handoff_dir(mac)) for f in d.rglob("*")
                     if f.is_file() and f.suffix in (".jsonl", ".md"))
        os.utime(page, (newest - 1, newest - 1))
        out = run(mac, "check", "PILOT-A")
        self.assertIn("WARN: เวลาของไฟล์หน้า Dashboard เก่ากว่าไฟล์ข้อมูลล่าสุด", out)
        self.assertIn("PASS check PILOT-A", out)
        self.assertEqual(page.read_bytes(), good, "nothing changed, so the page was not rewritten")
        # round B: the other machine syncs first, and its new members are not those of round A
        page.unlink()
        self.pilot_round(run, mac, win, "PILOT-B", "WIN")
        out = run(win, "check", "PILOT-B", host="win-sim")
        self.assertIn("PASS check PILOT-B", out)
        logs = sorted(f.name.split("@")[0] for f in ns.team_log_dir(win).iterdir())
        self.assertEqual(logs, ["MAC", "SQA", "WIN", "XAMAC", "XAWIN", "XBMAC", "XBWIN"])

    # ================================================================ 0.6.4 (seventh review)

    # ---- 1: a code claimed by two emails certifies nothing

    def pm_round(self, proj, who, peer=None, closer=None, days=(3, 4)):
        """who sends a PM-TC for W in proj; closer (default who) closes it, in peer when given (a machine that
        has the handoff but not the register log of proj). Returns the handoff file in proj."""
        with self.day(days[0]):
            rc, out, err = self.cli(proj, "handoff", "new", "--type", "PM-TC", "--work", W, "--topic", "release-%d" % days[0], email=who)
            self.assertEqual(rc, 0, err)
            draft = next(x[6:].strip() for x in out.splitlines() if x.startswith("DRAFT:"))
            self.assertEqual(self.cli(proj, "handoff", "send", draft, email=who)[0], 0)
        f = max(ns.handoff_dir(proj).glob("*.md"), key=lambda p: p.stat().st_mtime_ns)
        where = peer or proj
        if peer:
            shutil.copy2(f, ns.handoff_dir(peer) / f.name)
        with self.day(days[1]), self.machine(MID2 if peer else MID):
            rc, _, err = self.cli(where, "handoff", "close", f.name, email=closer or who)
            self.assertEqual(rc, 0, err)
        if peer:
            shutil.copy2(ns.handoff_dir(peer) / f.name, f)
        return f

    def test_064_1_code_claimed_by_two_emails_withholds_done(self):
        # pm.log of the seventh review, step by step: two people register SAM before their machines sync; the
        # handoff of the first reaches the second before the register log does; the second closes it
        proj = self.project()
        peer = self.base / "peer"
        shutil.copytree(proj, peer)
        with self.day(1):
            self.reg(proj, "FIRST", "SAM", "PM")
        with self.day(2), self.machine(MID2):
            self.reg(peer, "SECOND", "SAM", "PM")
        f = self.pm_round(proj, "FIRST", peer=peer, closer="SECOND")
        shutil.copytree(ns.team_log_dir(peer), ns.team_log_dir(proj), dirs_exist_ok=True)
        with self.day(5):
            ok, _ = self.publish(proj)
            self.assertTrue(ok)
            page = self.page(proj)
            self.assertEqual(ns.member_by_code(ns.load_team(proj), "SAM")["name"], "FIRST")
            # 0.6.3: DONE, although the person who closed is not the person the code belongs to
            self.assertEqual(page["works"][0]["stage"], "DEPLOY")
            self.assertEqual(sorted(ns.team_state(proj)["contested"]), ["sam"])
            self.assertIn("SAM", page["works"][0]["stage_note"])
            hit = [w for w in page["warnings"] if w.startswith(W + ":") and "รหัสบุคคล SAM" in w and "ยังไม่รับรองว่างานเป็น เสร็จ" in w]
            self.assertEqual(len(hit), 1, page["warnings"])
            self.assertIn(f.name, hit[0])
        # the way out the warning names: the real PM takes a code nobody else has and runs a new round
        with self.day(6):
            self.reg(proj, "FIRST", "SAMPM", "PM")
        self.pm_round(proj, "FIRST", days=(7, 8))
        with self.day(9):
            stage, warns = self.stage(proj)
            self.assertEqual(stage, "DONE", warns)

    def test_064_1_done_of_the_second_claimant_and_of_a_doubled_row_is_withheld_too(self):
        # scope.log of the seventh review: the second claimant sends AND closes on a machine that never saw
        # the first registration
        proj = self.project()
        peer = self.base / "peer"
        shutil.copytree(proj, peer)
        with self.day(1):
            self.reg(proj, "FIRST", "SAM", "PM")
        with self.machine(MID2):
            with self.day(2):
                self.reg(peer, "SECOND", "SAM", "PM")
            f = self.pm_round(peer, "SECOND")
            with self.day(5):
                self.assertEqual(self.stage(peer)[0], "DONE", "on the machine that knows one SAM only, nothing says otherwise")
        shutil.copytree(ns.team_log_dir(peer), ns.team_log_dir(proj), dirs_exist_ok=True)
        shutil.copy2(f, ns.handoff_dir(proj) / f.name)
        with self.day(5):
            stage, warns = self.stage(proj)
            self.assertEqual(stage, "DEPLOY")       # 0.6.3: DONE
            self.assertTrue(any(w.startswith(W + ":") and "รหัสบุคคล SAM" in w for w in warns), warns)
        # the sender cannot be tied to one person either when two rows of TEAM.md carry the code (no log at all)
        proj = self.project()
        self.handoff(proj, P, 1, "deploy", ns.ST_CLOSED, close="2026-12-01 10:00:00 +07:00")
        self.assertEqual(self.stage(proj)[0], "DONE")
        team = proj / "_claude" / "TEAM.md"
        team.write_text(team.read_text(encoding="utf-8") + "| other@example.test | Other | %s | PM | | |\n" % P, encoding="utf-8")
        stage, warns = self.stage(proj)
        self.assertEqual(stage, "DEPLOY")           # 0.6.3: DONE
        self.assertTrue(any(w.startswith(W + ":") and "รหัสบุคคล %s" % P in w for w in warns), warns)

    # ---- 2: _claude cannot be listed

    def test_064_2_unlistable_claude_folder_keeps_the_page_and_team_md(self):
        proj = self.project()
        c = proj / "_claude"
        (c / "TEAM (1).md").write_text("| extra@example.test | Legacy | EXTRA | FC | | |\n", encoding="utf-8")
        self.reg(proj, "NEW", "NEW", "DEV")
        for who, title in (("EXTRA", "legacy-only"), (A, "other")):
            self.assertEqual(self.cli(proj, "track", "issue", "add", W, "--type", "task", "--title", title, email=who)[0], 0)
        page, team = c / ns.DASH_NAME, c / "TEAM.md"
        raw, team_raw = page.read_bytes(), team.read_bytes()
        self.assertEqual([i["title"] for i in self.page(proj)["works"][0]["issues"]], ["legacy-only", "other"])
        real = os.scandir

        def denied(q):
            if isinstance(q, (str, Path)) and Path(q) == c:
                raise PermissionError(13, "Drive list temporarily unavailable")
            return real(q)
        with mock.patch.object(ns.os, "scandir", denied):
            ok, said = self.publish(proj)
            # 0.6.3: published a page without the member who is only in the copy, 2 issues became 1
            self.assertFalse(ok)
            self.assertIn("ยืนยันรายชื่อสมาชิกไม่ได้", said)
            self.assertIn("อ่านรายชื่อไฟล์ใน _claude/ ไม่ได้", said)
            self.assertEqual(page.read_bytes(), raw)
            self.assertEqual(self.cli(proj, "dashboard")[0], 1)
            self.assertEqual(self.cli(proj, "start")[0], 0)
            self.assertEqual(ns.rewrite_team_md(proj)[0], False)
            self.assertEqual(page.read_bytes(), raw)
            self.assertEqual(team.read_bytes(), team_raw)
            self.assertTrue(ns.team_state(proj)["unlisted"])
            # the user says the membership is as read
            ok, _ = self.publish(proj, accept_empty=True)
            self.assertTrue(ok)
            self.assertEqual([i["title"] for i in self.page(proj)["works"][0]["issues"]], ["other"])
            self.assertEqual(team.read_bytes(), team_raw)
        ok, _ = self.publish(proj)
        self.assertTrue(ok)
        self.assertEqual([i["title"] for i in self.page(proj)["works"][0]["issues"]], ["legacy-only", "other"])

    # ---- 3: the machine is known by its hardware, not by its name

    def test_064_3_copied_state_stops_on_another_fingerprint_and_a_new_name_does_not(self):
        proj = self.project()
        far = self.base / "far"
        shutil.copytree(proj, far)
        one, two = self.base / "state-one", self.base / "state-two"

        def machine(state, host, hw, **more):
            return mock.patch.dict(os.environ, dict(more, NSTEAM_STATE_DIR=str(state), NSTEAM_MACHINE_ID="", NSTEAM_HOSTNAME=host,
                                                    NSTEAM_FINGERPRINT=hw))
        with machine(one, "mac", "4C4C4544-0042-3510-8052-B4C04F4D3732"):
            mid = ns.machine_id()
            text = (one / "machine-id").read_text(encoding="utf-8")
            self.assertRegex(text, r"\A%s\nhost=mac\nfp=[0-9a-f]{32}\n\Z" % mid)
            self.assertNotIn("4c4c4544", text.casefold(), "a hash is stored, never the identifier itself")
            self.assertEqual(self.cli(proj, "track", "issue", "add", W, "--type", "task", "--title", "left")[0], 0)
        # the same hardware under the names macOS gives one computer: no stop, no question (0.6.3 stopped at mac-2)
        for name in ("mac.local", "mac-2", "mac-2.local", "MAC", "something-else"):
            with self.subTest(host=name), machine(one, name, "4C4C4544-0042-3510-8052-B4C04F4D3732"):
                self.assertEqual(ns.machine_id(), mid)
                self.assertEqual(self.cli(proj, "track", "note", W, "as " + name)[0], 0)
        # the state folder copied to a computer with the SAME name and other hardware: every write stops.
        # 0.6.3 compared names only, both wrote <code>@<same id>.jsonl, and the sync kept one of the two files
        shutil.copytree(one, two)
        with machine(two, "something-else", "OTHER-HARDWARE"):
            before = sorted(p.name for p in (ns.tracker_dir(far) / W).iterdir())
            with self.assertRaises(ns.Fail) as c:
                ns.machine_id()
            self.assertIn("NSTEAM_HOST_CONFIRM", str(c.exception))
            for args in (("track", "issue", "add", W, "--type", "task", "--title", "right"), ("track", "note", W, "x"),
                         ("register", "--name", "Srp", "--code", A, "--roles", "FC,TC")):
                rc, _, err = self.cli(far, *args)
                self.assertEqual(rc, 1, args)
                self.assertIn("คัดลอก", err)
            self.assertEqual(sorted(p.name for p in (ns.tracker_dir(far) / W).iterdir()), before)
            self.assertFalse(ns.team_log_dir(far).exists() and any(ns.team_log_dir(far).iterdir()))
            self.assertEqual(self.cli(far, "track", "show", W)[0], 0, "reading goes on")
            (two / "machine-id").unlink()
            self.assertEqual(self.cli(far, "track", "issue", "add", W, "--type", "task", "--title", "right")[0], 0)
            mid2 = ns.machine_id()
        self.assertNotEqual(mid, mid2)
        shutil.copyfile(self.file(far, mid=mid2), self.file(proj, mid=mid2))
        self.assertEqual(sorted(i["title"] for i in self.state(proj)["issues"]), ["left", "right"])
        # a file of 0.6.3 (name only) gets the fingerprint of the computer whose name it carries
        old = self.base / "state-063"
        old.mkdir()
        (old / "machine-id").write_bytes(b"abcdefgh\nhost=office-01\n")
        with machine(old, "OFFICE-01", "HW-OFFICE"):
            self.assertEqual(ns.machine_id(), "abcdefgh")
            self.assertRegex((old / "machine-id").read_text(encoding="utf-8"), r"\nfp=[0-9a-f]{32}\n")
        with machine(old, "OFFICE-01", "HW-CLONE"), self.assertRaises(ns.Fail):
            ns.machine_id()

    def test_064_3_fingerprint_is_read_from_the_system_with_the_standard_library(self):
        self.addCleanup(ns._FINGERPRINT.clear)

        class Ioreg:
            stdout = (b'+-o Root  <class IOPlatformExpertDevice>\n    {\n      "IOPlatformSerialNumber" = "C02XXXXXXXXX"\n'
                      b'      "IOPlatformUUID" = "11111111-2222-3333-4444-555555555555"\n    }\n')

        class Winreg:
            HKEY_LOCAL_MACHINE, KEY_READ, KEY_WOW64_64KEY = "HKLM", 1, 256
            asked = []

            class OpenKey:
                def __init__(self, root, path, reserved, access):
                    Winreg.asked.append((root, path, access))

                def __enter__(self):
                    return self

                def __exit__(self, *a):
                    return False

            @staticmethod
            def QueryValueEx(key, name):
                Winreg.asked.append(name)
                return ("aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee", 1)
        with mock.patch.dict(os.environ):
            del os.environ["NSTEAM_FINGERPRINT"]
            with mock.patch.object(ns, "IS_WINDOWS", False), mock.patch.object(sys, "platform", "darwin"), \
                    mock.patch("subprocess.run", return_value=Ioreg) as run:
                self.assertEqual(ns._read_fingerprint(), "11111111-2222-3333-4444-555555555555")
                self.assertEqual(run.call_args[0][0][1:], ["-rd1", "-c", "IOPlatformExpertDevice"])
                ns._FINGERPRINT.clear()
                first = ns.machine_fingerprint()
                self.assertRegex(first, r"^[0-9a-f]{32}$")
                self.assertEqual(ns.machine_fingerprint(), first)
                self.assertEqual(run.call_count, 2, "read once per process")
            with mock.patch.object(ns, "IS_WINDOWS", True), mock.patch.dict(sys.modules, winreg=Winreg):
                self.assertEqual(ns._read_fingerprint(), "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee")
                self.assertEqual(Winreg.asked, [("HKLM", r"SOFTWARE\Microsoft\Cryptography", 257), "MachineGuid"])
            # a system that gives nothing: '' (the caller falls back to the computer name), never an error
            with mock.patch.object(ns, "IS_WINDOWS", False), mock.patch.object(sys, "platform", "darwin"), \
                    mock.patch("subprocess.run", side_effect=OSError(1, "not permitted")):
                self.assertEqual(ns._read_fingerprint(), "")
                ns._FINGERPRINT.clear()
                self.assertEqual(ns.machine_fingerprint(), "")

    # ---- 4: one state folder per system, and what Codex needs

    def test_064_4_windows_keeps_all_state_in_one_local_folder_and_moves_the_063_machine_id(self):
        proj = self.project()
        user = self.base / "Users" / "pim"
        local = user / "AppData" / "Local"
        old = user / ".nsteam" / "machine-id"
        old.parent.mkdir(parents=True)
        old.write_bytes(b"abcdefgh\nhost=office-01\n")
        with mock.patch.dict(os.environ, HOME=str(user), USERPROFILE=str(user), LOCALAPPDATA=str(local), NSTEAM_MACHINE_ID="",
                             NSTEAM_HOSTNAME="OFFICE-01"), mock.patch.object(ns, "IS_WINDOWS", True):
            del os.environ["NSTEAM_HOME"]
            del os.environ["NSTEAM_LOCK_DIR"]
            # 0.6.3: machine-id in %USERPROFILE%\.nsteam (may roam), locks in %LOCALAPPDATA%\nsteam\locks: two folders
            self.assertEqual(ns.state_dir(), local / "nsteam")
            self.assertEqual(ns.lock_dir(proj), local / "nsteam" / "locks")
            said = io.StringIO()
            with contextlib.redirect_stdout(said):
                mid = ns.machine_id()
            self.assertEqual(mid, "abcdefgh", "the id of 0.6.3 is kept: the event files of this machine stay its own")
            self.assertIn("ย้ายรหัสเครื่องของรุ่น 0.6.3", said.getvalue())
            self.assertRegex((local / "nsteam" / "machine-id").read_text(encoding="utf-8"), r"\Aabcdefgh\nhost=office-01\nfp=[0-9a-f]{32}\n\Z")
            self.assertFalse(old.exists())
            self.assertTrue((old.parent / "machine-id.moved-to-localappdata").is_file(), "the old file is kept under another name")
            self.assertEqual(ns.machine_id(), "abcdefgh")
            self.assertEqual(ns.codex_state_problem(proj), None)
        self.assertEqual(ns.toml_string(r"C:\Users\NAME\AppData\Local\nsteam"), r"'C:\Users\NAME\AppData\Local\nsteam'")
        self.assertEqual(ns.toml_string("/Users/NAME/.nsteam"), '"/Users/NAME/.nsteam"')
        self.assertEqual(ns.codex_config_block([r"C:\Users\O'Neil\AppData\Local\nsteam"]),
                         '[sandbox_workspace_write]\nwritable_roots = ["C:\\\\Users\\\\O\'Neil\\\\AppData\\\\Local\\\\nsteam"]')

    @unittest.skipIf(os.name == "nt" or (hasattr(os, "geteuid") and os.geteuid() == 0), "needs a folder this user cannot write")
    def test_064_4_codex_with_a_read_only_state_folder_gets_the_exact_config_and_a_failing_exit_code(self):
        proj = self.project()
        self.add(proj, A, "there")
        state = self.base / "readonly-state"
        state.mkdir()
        state.chmod(0o555)
        self.addCleanup(state.chmod, 0o755)
        block = '[sandbox_workspace_write]\nwritable_roots = ["%s"]' % state
        with mock.patch.dict(os.environ, NSTEAM_STATE_DIR=str(state), NSTEAM_AGENT="codex"):
            del os.environ["NSTEAM_LOCK_DIR"]
            rc, out, err = self.cli(proj, "start")
            # 0.6.3: rc 0 and STATE: OK; the first write then failed with "cannot open the lock file" and no way out
            self.assertEqual(rc, 1)
            self.assertIn("STATE: CODEX_SETUP", out)
            self.assertIn(block, out)
            self.assertIn(str(Path(os.environ["NSTEAM_HOME"]) / ".codex" / "config.toml"), out)
            self.assertIn("เริ่มเซสชันใหม่", out)
            self.assertIn('mkdir -p "%s"' % state, out)
            self.assertNotIn("STATE: OK", out)
            # a write command stops as before, and now says the same
            rc, _, err = self.cli(proj, "track", "issue", "add", W, "--type", "task", "--title", "blocked")
            self.assertEqual(rc, 1)
            self.assertIn('writable_roots = ["%s"]' % state, err)
            self.assertEqual([i["title"] for i in self.state(proj)["issues"]], ["there"])
            self.assertEqual(list(state.iterdir()), [])
            # nothing of this is said to somebody who does not use Codex
            with mock.patch.dict(os.environ, NSTEAM_AGENT="claude"):
                rc, out, _ = self.cli(proj, "start")
                self.assertEqual(rc, 0)
                self.assertNotIn("sandbox_workspace_write", out)
            # the folder made writable (what the config block does for Codex): the same commands work
            state.chmod(0o755)
            rc, out, _ = self.cli(proj, "start")
            self.assertEqual(rc, 0)
            self.assertIn("STATE: OK", out)
            self.assertEqual(self.cli(proj, "track", "issue", "add", W, "--type", "task", "--title", "written")[0], 0)
        self.assertFalse((Path(os.environ["NSTEAM_HOME"]) / ".codex").exists(), "config.toml is never written by the tool")


class Pilot065(unittest.TestCase):
    """0.6.5: findings of the first real Mac + Windows pilot."""

    def setUp(self):
        self.d = Path(tempfile.mkdtemp(prefix="nsteam-065-")).resolve()
        self.addCleanup(shutil.rmtree, self.d, True)

    def test_065_stale_temp_of_a_killed_write_is_cleared_by_the_next_write(self):
        target = self.d / "SQA@k3m7qa2x.jsonl"
        target.write_bytes(b"old\n")
        old_tmp = self.d / (".%s.nsteam-tmp56651" % target.name)        # left by a process killed before the rename
        fresh_tmp = self.d / (".%s.nsteam-tmp777" % target.name)        # may belong to a write running right now
        other = self.d / ".WIN@p5w2n6yd.jsonl.nsteam-tmp15516"          # temp file of another file: not ours to judge
        for f in (old_tmp, fresh_tmp, other):
            f.write_bytes(b"partial")
        past = time.time() - ns.STALE_TMP_SECONDS - 60
        os.utime(old_tmp, (past, past))
        os.utime(other, (past, past))
        ns.replace_file(target, b"new\n")
        self.assertEqual(target.read_bytes(), b"new\n")
        self.assertFalse(old_tmp.exists())
        self.assertTrue(fresh_tmp.exists(), "a young temp file may belong to a running write: never removed")
        self.assertTrue(other.exists())
        # the same for atomic_write (pages, TEAM.md, CLAUDE.md)
        page = self.d / "DASHBOARD.html"
        page_tmp = self.d / ".DASHBOARD.html.nsteam-tmp42"
        page_tmp.write_bytes(b"x")
        os.utime(page_tmp, (past, past))
        ns.atomic_write(page, "<html></html>")
        self.assertFalse(page_tmp.exists())

    def test_065_templates_checked_out_with_crlf_give_the_same_block(self):
        crlf = self.d / "templates"
        shutil.copytree(ns.TEMPLATES, crlf)
        for f in crlf.rglob("*.md"):
            f.write_bytes(f.read_bytes().replace(b"\r\n", b"\n").replace(b"\n", b"\r\n"))
        lf_block = ns.bootstrap_block("claude")
        with mock.patch.object(ns, "TEMPLATES", crlf):
            crlf_block = ns.bootstrap_block("codex"), ns.bootstrap_block("claude")
        self.assertNotIn("\r", crlf_block[1])
        self.assertEqual(crlf_block[1], lf_block)
        # init run twice on a CRLF checkout keeps the block as it is (Windows git with core.autocrlf)
        md = self.d / "CLAUDE.md"
        backup = self.d / "_backup"
        with mock.patch.object(ns, "TEMPLATES", crlf):
            self.assertEqual(ns.upsert_block(md, ns.bootstrap_block("claude"), backup), "สร้าง")
            self.assertEqual(ns.upsert_block(md, ns.bootstrap_block("claude"), backup), "คงเดิม")
        self.assertFalse(backup.exists())

    def test_065_repo_pins_lf_line_ends(self):
        ga = SKILL.parent.parent / ".gitattributes"
        if not (SKILL.parent.parent / "install.py").exists():
            self.skipTest("not inside the repository layout")
        self.assertIn("eol=lf", ga.read_text(encoding="utf-8"))

    def test_065_id_used_twice_is_a_sync_note_not_a_coverage_warning(self):
        # the page data split itself is tested in test_nsteam (dash_data()["notes"]); here: the page and the CLI
        tpl = (SKILL / "templates" / "dashboard.html").read_text(encoding="utf-8")
        self.assertIn("หมายเหตุการซิงก์ (ข้อมูลครบ ไม่ต้องแก้ไข)", tpl)
        self.assertIn("D.notes", tpl)
        self.assertTrue(ns.SYNC_NOTE)
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            ns.print_warnings([ns.SYNC_NOTE + "x ถูกใช้สองครั้ง", "อ่านไม่ได้"])
        self.assertEqual(buf.getvalue().splitlines(), ["หมายเหตุ: x ถูกใช้สองครั้ง", "คำเตือน: อ่านไม่ได้"])


if __name__ == "__main__":
    unittest.main()
