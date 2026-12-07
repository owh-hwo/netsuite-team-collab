#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""pilot - real two-machine check of netsuite-team-collab (Mac + Windows on one synced test folder).

Python 3 standard library only. It runs the nsteam.py that ships next to it (../scripts/nsteam.py, or --script)
against ONE project folder that you name. It writes in two places only: that project folder, and its own state
folder next to this file, <folder of pilot.py>/.pilot-state/<computer name>/ (machine id, lock files, handoff
drafts). Every step sets NSTEAM_STATE_DIR, NSTEAM_LOCK_DIR and NSTEAM_DRAFT_DIR to that folder for itself and
for every command it starts, so nothing goes to ~/.nsteam or to the temp folder. pilot.py, and with it the
state folder, MUST lie outside every synced folder (Drive, OneDrive ...): the script refuses to run otherwise.

USE AN EMPTY TEST FOLDER. NEVER A REAL CUSTOMER PROJECT. "setup" refuses a folder that is not empty or whose
name does not contain PILOT or TEST; every other step refuses a project that "setup" did not create.

    python3 pilot.py <project folder> <step> [PILOT-A|PILOT-B] [MAC|WIN]

Steps, in the order of references/pilot-check.md:
    setup      once, on one machine: init the empty folder and register the members SQA, MAC and WIN
    identity   on each machine: machine id, computer name, state folder, lock folder, members (run it twice)
    seed       once per round, on one machine: the work ID and one shared issue. In round A also what the
               checks by eye need: the work ID PILOT-BULK with 105 open issues, and one waiting handoff
    offline    on each machine while sync is paused: an issue under the SAME person code, notes, the same
               field of the shared issue changed by two different members, and one NEW member per machine
               and per round (XAMAC, XAWIN in round A; XBMAC, XBWIN in round B)
    check      on each machine after sync: nothing lost, nothing doubled, and the page equal to a fresh
               reading of the tracker and the handoffs: every part of the data the page carries. FAIL when
               the page could not be rebuilt or differs anywhere. A page whose file time is older than the
               newest tracker or handoff file (no tolerance) and whose content is equal gets a WARN line,
               not a FAIL: file times of two machines are no order, and a page is not rewritten when
               nothing changed
    kill       on each machine: a writer is killed before its rename; the file is whole, the lock is free
    held       on Windows only: the event file is held open without sharing; the command fails clean,
               and the retry writes exactly once
    dashboard  on each machine, before the checks by eye: rebuild the page with the same state folder as
               every other step (never run nsteam.py by hand in the test: that would use ~/.nsteam)
"""
import argparse
import hashlib
import importlib.util
import json
import os
import re
import socket
import subprocess
import sys
import time
from pathlib import Path

NAME = "NSTEAM-PILOT"
SHARED = "SQA"
BULK, BULK_N = "PILOT-BULK", 105        # more than the 100 rows the issue table shows before "แสดงอีก"
STEPS = ["setup", "identity", "seed", "offline", "check", "kill", "held", "dashboard", "_wait"]


def main() -> int:
    for s in (sys.stdout, sys.stderr):
        try:
            s.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass
    ap = argparse.ArgumentParser(description="ทดสอบ netsuite-team-collab บนโฟลเดอร์ทดสอบที่ซิงก์จริง (ห้ามใช้กับโครงการของลูกค้า)")
    ap.add_argument("project", type=Path, help="โฟลเดอร์ทดสอบ (ว่าง และชื่อมีคำว่า PILOT หรือ TEST)")
    ap.add_argument("step", choices=STEPS)
    ap.add_argument("work", nargs="?", default="PILOT-A", choices=["PILOT-A", "PILOT-B"])
    ap.add_argument("device", nargs="?", default="MAC", choices=["MAC", "WIN"])
    ap.add_argument("--script", type=Path, default=Path(__file__).resolve().parent.parent / "scripts" / "nsteam.py",
                    help="nsteam.py ที่จะทดสอบ (ค่าเริ่มต้น: ของ Skill ชุดเดียวกับไฟล์นี้)")
    a = ap.parse_args()
    script, project = a.script.resolve(), a.project.expanduser().resolve()
    wid, actor = a.work, a.device
    sys.dont_write_bytecode = True
    # everything this machine keeps for the test lives next to this file, never in ~/.nsteam or the temp folder
    host = os.environ.get("NSTEAM_HOSTNAME") or socket.gethostname() or ""
    state = Path(__file__).resolve().parent / ".pilot-state" / (re.sub(r"[^a-z0-9._-]", "_", host.strip().lower()).strip("._") or "machine")
    os.environ.update(NSTEAM_STATE_DIR=str(state), NSTEAM_LOCK_DIR=str(state / "locks"), NSTEAM_DRAFT_DIR=str(state / "drafts"))
    spec = importlib.util.spec_from_file_location("nsteam_pilot", script)
    n = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(n)

    def must(condition, why):
        if not condition:
            raise SystemExit("FAIL: " + why)

    must(not n.is_synced_folder(state), "pilot.py อยู่ในโฟลเดอร์ที่ซิงก์ (%s) โฟลเดอร์เก็บสถานะของการทดสอบ %s จะถูกซิงก์ไปอีกเครื่อง "
         "ให้คัดลอกโฟลเดอร์ Skill ทั้งชุดไปไว้ในโฟลเดอร์ของเครื่องนี้ที่อยู่นอก Drive แล้วรัน pilot.py จากที่นั่น" % (n.is_synced_folder(state), state))
    must(project != state and project not in state.parents and state not in project.parents,
         "โฟลเดอร์ทดสอบกับโฟลเดอร์ของ pilot.py ต้องแยกกัน: %s | %s" % (project, state))
    if a.step != "_wait":
        print("pilot-state (นอก Drive ลบได้เมื่อทดสอบเสร็จ):", state)

    def invoke(*args, code=SHARED, expected=0):
        env = dict(os.environ, NSTEAM_EMAIL=code.lower() + "@pilot.example", PYTHONIOENCODING="utf-8", PYTHONDONTWRITEBYTECODE="1")
        r = subprocess.run([sys.executable, "-B", str(script), "--project", str(project)] + list(args), env=env,
                           capture_output=True, encoding="utf-8", errors="replace")
        if expected is not None and r.returncode != expected:
            raise SystemExit("FAIL: %s rc=%s, expected=%s\n%s%s" % (" ".join(args), r.returncode, expected, r.stdout, r.stderr))
        return r

    def snapshot():
        n.forget(project)
        w = n.get_work(project, wid)
        raw = {}
        for d in n.scan_tracker(project)["dirs"][wid.casefold()]:
            for f in sorted(d.glob("*.jsonl")):
                for line in f.read_text(encoding="utf-8-sig").splitlines():
                    if line.strip():
                        e = json.loads(line)
                        raw.setdefault(e["id"], set()).add(n.canon(e))
        return w, raw

    def digest(obj):
        return hashlib.sha256(json.dumps(obj, sort_keys=True, ensure_ascii=True).encode("ascii")).hexdigest()[:16]

    try:
        return run(a, n, script, project, wid, actor, must, invoke, snapshot, digest)
    except n.Fail as e:
        print("FAIL: nsteam ปฏิเสธ: %s" % e)
        return 1


def run(a, n, script, project, wid, actor, must, invoke, snapshot, digest) -> int:
    if a.step == "setup":
        must(project.is_dir(), "ไม่พบโฟลเดอร์ %s ให้สร้างโฟลเดอร์ทดสอบว่างก่อน" % project)
        must(re.search(r"pilot|test", project.name, re.I), "ชื่อโฟลเดอร์ต้องมีคำว่า PILOT หรือ TEST (กันการรันในโครงการจริง): %s" % project.name)
        junk = {".DS_Store", "desktop.ini", "Thumbs.db", "Icon\r"}
        must(not [x for x in project.iterdir() if x.name not in junk], "setup ต้องเริ่มจากโฟลเดอร์ทดสอบว่าง ห้ามใช้โครงการจริง")
        invoke("init", "--new", "--name", NAME)
        for code in (SHARED, "MAC", "WIN"):
            invoke("register", "--code", code, "--roles", "FC", "--name", code, code=code)
        print("PASS setup | สมาชิก", sorted(m["code"] for m in n.load_team(project)))
        return 0

    must(n.project_config(project).get("name") == NAME, "ต้องใช้โครงการทดสอบที่สร้างด้วย setup เท่านั้น (ห้ามใช้โครงการจริง)")
    if a.step == "identity":
        mid, state, lock = n.machine_id(), n.state_dir(), n.lock_dir(project)
        must(not n.is_synced_folder(state), "โฟลเดอร์เก็บรหัสเครื่องอยู่ในโฟลเดอร์ที่ซิงก์: %s" % state)
        must(not n.is_synced_folder(lock), "โฟลเดอร์ล็อกอยู่ในโฟลเดอร์ที่ซิงก์: %s" % lock)
        must(n.machine_id() == mid, "รหัสเครื่องเปลี่ยนเมื่ออ่านซ้ำ")
        st = n.team_state(project)
        must(not st["problem"], "ยืนยันรายชื่อสมาชิกไม่ได้: %s" % st["problem"])
        print("machine-id", mid, "| host", n.host_name() or "-", "| state", state, "| lock_dir", lock)
        stored = n._read_machine_file(state / "machine-id")[2]
        must(not n.machine_fingerprint() or stored == n.machine_fingerprint(), "รหัสฮาร์ดแวร์ที่บันทึกในไฟล์รหัสเครื่องไม่ตรงกับเครื่องนี้")
        print("fingerprint:", "อ่านรหัสฮาร์ดแวร์ได้ และบันทึกค่าแฮชไว้กับรหัสเครื่องแล้ว (%s...)" % stored[:8] if stored
              else "อ่านรหัสฮาร์ดแวร์ไม่ได้ ระบบใช้ชื่อเครื่องเต็มแทน (ให้จดบรรทัดนี้ส่งกลับ)")
        print("project synced by:", n.is_synced_folder(project) or "(ไม่พบชื่อโฟลเดอร์ซิงก์ในพาธ ให้ตรวจว่าเป็นโฟลเดอร์ Drive จริง)")
        print("TEAM", sorted(m["code"] for m in st["members"]), "| skill", n.skill_version())
        print("PASS identity")
    elif a.step == "seed":
        invoke("track", "new", wid, "--title", wid)
        invoke("track", "issue", "add", wid, "--type", "task", "--title", "shared")
        if wid == "PILOT-A":
            # what the checks by eye need. The issues are written through append_events, the function behind
            # "track issue add", with the same fields that command writes: one write instead of 105 commands.
            invoke("track", "new", BULK, "--title", "รายการจำนวนมากสำหรับตรวจปุ่มแสดงอีก")
            me = n.member_by_code(n.load_team(project), SHARED)
            n.forget(project)
            n.append_events(project, me, "pilot", BULK, [
                {"kind": "issue.add", "issue": None, "type": "task", "title": "bulk-%03d" % i, "detail": "", "assignee": "",
                 "due": "", "severity": "medium", "source": ""} for i in range(1, BULK_N + 1)])
            invoke("dashboard")
            # one handoff that stays waiting: FC to the role TC, which nobody in the test team has
            r = invoke("handoff", "new", "--type", "FC-TC", "--work", wid, "--topic", "pilot-waiting")
            draft = next((x[len("DRAFT:"):].strip() for x in r.stdout.splitlines() if x.startswith("DRAFT:")), "")
            must(draft, "handoff new ไม่บอกไฟล์ร่าง: %s" % r.stdout)
            invoke("handoff", "send", draft)
        print("PASS seed", wid)
    elif a.step == "offline":
        w, raw = snapshot()
        must(len(raw) == 2 and len(w["issues"]) == 1, "ต้องหยุดซิงก์จากชุดตั้งต้นเดียวกัน (หลัง seed และก่อน offline ของเครื่องใด) พบ %d รายการ" % len(raw))
        invoke("track", "issue", "add", wid, "--type", "task", "--title", actor)
        invoke("track", "issue", "update", wid + "-SQA-02", "--note", "local-" + actor)
        invoke("track", "issue", "update", wid + "-SQA-01", "--detail", actor, "--note", "shared-" + actor, code=actor)
        # one new member per machine AND per round, registered while the other machine cannot see it
        new = "X" + wid[-1] + actor
        invoke("register", "--code", new, "--roles", "DEV", "--name", "new on %s round %s" % (actor, wid[-1]), code=new)
        print("PASS offline", wid, actor, "| สมาชิกใหม่", new)
    elif a.step == "check":
        page = project / "_claude" / n.DASH_NAME
        r = invoke("start")
        failed = [x for x in r.stdout.splitlines() if "ยังไม่ได้เขียนหน้าใหม่" in x or "สร้างหน้าไม่สำเร็จ" in x]
        must(not failed, "start สร้างหน้า Dashboard ใหม่ไม่ได้ หน้าที่มีอยู่อาจเป็นหน้าเก่า: %s" % " | ".join(failed))
        r = invoke("dashboard", expected=None)
        must(r.returncode == 0, "คำสั่ง dashboard สร้างหน้าใหม่ไม่ได้ (rc %s) หน้าที่มีอยู่อาจเป็นหน้าเก่า: %s"
             % (r.returncode, " | ".join(x for x in (r.stdout + r.stderr).splitlines() if x.strip())[:600]))
        must(page.is_file(), "ไม่พบ _claude/%s" % n.DASH_NAME)
        w, raw = snapshot()
        by_title = {i["title"]: i for i in w["issues"]}
        must(len(raw) == 10 and all(len(v) == 1 for v in raw.values()), "UUID หรือเนื้อหาไม่ครบ: พบ %d UUID (ต้องได้ 10)" % len(raw))
        must(len(w["history"]) == 10 and set(by_title) == {"MAC", "WIN", "shared"}, "ประวัติหรือ Issue ไม่ครบ: ประวัติ %d Issue %s" % (len(w["history"]), sorted(by_title)))
        must({i["id"] for i in by_title.values()} == {wid + "-SQA-" + s for s in ("01", "02", "02b")}, "รหัส Issue ที่ชนกันไม่ตรง: %s" % sorted(i["id"] for i in w["issues"]))
        for code in ("MAC", "WIN"):
            must([x["text"] for x in by_title[code]["notes"]] == ["local-" + code], "หมายเหตุอยู่ผิด Issue (%s)" % code)
        must({x["text"] for x in by_title["shared"]["notes"]} == {"shared-MAC", "shared-WIN"}, "หมายเหตุของ Issue กลางไม่ครบ")
        # the page must be equal to a fresh reading of the tracker and the handoffs: every work, every issue,
        # every field, and every other part of the data it carries. That, and nothing else, decides.
        text = page.read_text(encoding="utf-8")
        m = re.search(r'<script type="application/json" id="nsteam-data">(.*?)</script>', text, re.S)
        must(m, "หน้า Dashboard ไม่มีข้อมูลฝังอยู่ (ไฟล์อาจมาไม่ครบ)")
        data = json.loads(m[1])
        n.forget(project)
        # the weekly figures end on the day the page was built: the fresh reading uses that same day
        fresh = json.loads(json.dumps(n.build_dashboard_data(project, asof=(data.get("trend") or {}).get("asof")), ensure_ascii=False))
        diffs = []
        shown = {x["id"]: x for x in data.get("works", [])}
        for fw in fresh["works"]:
            pw = shown.pop(fw["id"], None)
            if pw is None:
                diffs.append("งาน %s ไม่อยู่บนหน้า" % fw["id"])
                continue
            for k in ("stage", "holder", "title", "stage_note", "evidence"):
                if pw.get(k) != fw.get(k):
                    diffs.append("งาน %s ช่อง %s: หน้า=%r ข้อมูล=%r" % (fw["id"], k, pw.get(k), fw.get(k)))
            pi = {i.get("id"): i for i in pw.get("issues", [])}
            for fi in fw["issues"]:
                got = pi.pop(fi["id"], None)
                if got is None:
                    diffs.append("Issue %s ไม่อยู่บนหน้า" % fi["id"])
                    continue
                for k in sorted(set(fi) | set(got), key=lambda k: (k not in ("type", "title", "assignee", "status", "notes"), k)):
                    if got.get(k) != fi.get(k):
                        diffs.append("Issue %s ช่อง %s: หน้า=%r ข้อมูล=%r" % (fi["id"], k, got.get(k), fi.get(k)))
            diffs += ["Issue %s อยู่บนหน้าแต่ไม่มีในข้อมูล" % k for k in pi]
            if pw.get("handoffs") != fw["handoffs"]:
                diffs.append("งาน %s: รายการ Handoff บนหน้าไม่ตรงกับไฟล์" % fw["id"])
            if not diffs and pw != fw:
                diffs.append("งาน %s: ข้อมูลส่วนอื่นบนหน้าไม่ตรง (%s)" % (fw["id"], ", ".join(sorted(k for k in set(pw) | set(fw) if pw.get(k) != fw.get(k)))))
        diffs += ["งาน %s อยู่บนหน้าแต่ไม่มีในข้อมูล" % k for k in shown]
        for part in sorted((set(data) | set(fresh)) - {"works"}):
            if data.get(part) != fresh.get(part):
                diffs.append("ส่วน %s บนหน้าไม่ตรงกับข้อมูล" % part)
        must(not diffs, "หน้า Dashboard ไม่ตรงกับ tracker (%d จุด): %s" % (len(diffs), " | ".join(diffs[:6])))
        # File times: no tolerance, and a warning only. The content above was equal, so the page is not an old
        # one; the times of files written on two machines are no order (clocks differ, a synced file keeps the
        # time of the machine that wrote it), and the page file is not rewritten when nothing in it changed.
        sources = [f for d in (n.tracker_dir(project), n.handoff_dir(project)) for f in d.rglob("*")
                   if f.is_file() and f.suffix.lower() in (".jsonl", ".md") and ".nsteam-tmp" not in f.name]
        newest = max(sources, key=lambda f: f.stat().st_mtime_ns)
        behind = newest.stat().st_mtime_ns - page.stat().st_mtime_ns
        if behind > 0:
            print("WARN: เวลาของไฟล์หน้า Dashboard เก่ากว่าไฟล์ข้อมูลล่าสุด %.3f วินาที (%s) เนื้อหาของหน้าตรงกับข้อมูลทุกช่องจึงไม่นับเป็น FAIL "
                  "ให้จดบรรทัดนี้ส่งกลับ และตรวจว่านาฬิกาของสองเครื่องตรงกัน" % (behind / 1e9, newest.relative_to(project).as_posix()))
        work = next(x for x in data["works"] if x["id"] == wid)
        # what the checks by eye need is on the page
        bulk = next((x for x in data["works"] if x["id"] == BULK), {"issues": []})
        n_open = sum(1 for i in bulk["issues"] if i["status"] != "closed")
        waiting = sum(1 for x in data["works"] for h in x["handoffs"] if h["status"] == n.ST_WAIT)
        must(n_open > 100, "ข้อมูลสำหรับตรวจปุ่มแสดงอีกไม่ครบ: %s มี Issue เปิด %d (ต้องเกิน 100) ให้ตรวจว่ารัน seed PILOT-A แล้วและซิงก์ครบ" % (BULK, n_open))
        must(waiting >= 1, "ไม่มี Handoff รอรับบนหน้า (seed PILOT-A สร้างไว้ 1 ใบ) ให้ตรวจว่าซิงก์ครบ")
        # the team: everybody who registered on either machine in this round is a member, and TEAM.md shows them
        st = n.team_state(project)
        want = {SHARED, "MAC", "WIN", "X" + wid[-1] + "MAC", "X" + wid[-1] + "WIN"}
        must(not st["problem"], "ยืนยันรายชื่อสมาชิกไม่ได้: %s" % st["problem"])
        must(want <= {m["code"] for m in st["members"]}, "สมาชิกหาย: %s" % sorted(want - {m["code"] for m in st["members"]}))
        rows = {m["code"] for m in n.parse_team((project / "_claude" / "TEAM.md").read_text(encoding="utf-8-sig"))}
        must(want <= rows, "TEAM.md ยังไม่แสดงสมาชิกครบ: ขาด %s" % sorted(want - rows))
        for h in work.get("handoffs", []):
            h.pop("ts", None)
        print("UUID", len(raw), "| history", len(w["history"]), "| detail", by_title["shared"]["detail"], "| issues", sorted(i["id"] for i in w["issues"]))
        print("events", digest(sorted(next(iter(v)) for v in raw.values())), "| page-work", digest(work), "| team", sorted(rows))
        print("page", "งาน %d | Issue %d | %s Issue เปิด %d | Handoff รอรับ %d | ขั้นของ %s %s" % (
            len(data["works"]), sum(len(x["issues"]) for x in data["works"]), BULK, n_open, waiting, wid, work["stage"]))
        print("files", [Path(f).name for f in w["files"]], "| copies", w["copies"])
        print("PASS check", wid)
    elif a.step == "dashboard":
        r = invoke("dashboard", expected=None)
        print(r.stdout.rstrip())
        must(r.returncode == 0, "คำสั่ง dashboard สร้างหน้าใหม่ไม่ได้ (rc %s) %s" % (r.returncode, r.stderr.strip()[:600]))
        print("PASS dashboard | เปิดไฟล์นี้ด้วยการดับเบิลคลิก:", project / "_claude" / n.DASH_NAME)
    elif a.step == "_wait":
        real = os.replace

        def wait_before_replace(src, dst):
            if Path(dst).name.endswith(".jsonl"):
                print("READY", flush=True)
                time.sleep(60)
            return real(src, dst)
        os.replace = wait_before_replace
        n.append_events(project, {"code": SHARED}, "codex", wid, [{"kind": "work.note", "text": "kill-test"}])
    elif a.step == "kill":
        root = n.tracker_dir(project) / wid
        before = {f.name: f.read_bytes() for f in root.glob("*.jsonl")}
        cmd = [sys.executable, "-B", str(Path(__file__).resolve()), str(project), "_wait", wid, actor, "--script", str(script)]
        with subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, encoding="utf-8", errors="replace") as child:
            try:
                line = child.stdout.readline().strip()
                must(line == "READY", "โปรเซสไปไม่ถึงจุดแทนไฟล์: %s %s" % (line, child.stderr.read() if child.poll() is not None else ""))
                child.kill()
                child.wait(timeout=10)
            finally:
                if child.poll() is None:
                    child.kill()
        time.sleep(0.3)
        must(before == {f.name: f.read_bytes() for f in root.glob("*.jsonl")}, "ข้อมูลเปลี่ยนทั้งที่โปรเซสถูกหยุดก่อนแทนไฟล์")
        os.environ["NSTEAM_LOCK_WAIT"] = "0"
        with n.local_lock(project, "track\n%s\n%s" % (wid, SHARED)):
            pass
        left = [f.name for f in root.iterdir() if "nsteam-tmp" in f.name]
        print("PASS kill", wid, "| ไฟล์ชั่วคราวที่ค้าง (ลบได้ ไม่ถูกนับ):", left or "ไม่มี")
    elif a.step == "held":
        must(os.name == "nt", "ขั้นนี้ต้องรันบน Windows (ทดสอบไฟล์ที่ถูกเปิดค้างแบบห้ามแชร์)")
        root = n.tracker_dir(project) / wid
        stream = root / (SHARED + "@" + n.machine_id() + ".jsonl")
        must(stream.exists(), "ยังไม่มีไฟล์ของเครื่องนี้ใน %s ให้รัน offline ของรอบนี้บนเครื่องนี้ก่อน" % wid)
        before = stream.read_bytes()
        env = dict(os.environ, NSTEAM_PROBE_STREAM=str(stream))
        ps = ("$f=[System.IO.File]::Open($env:NSTEAM_PROBE_STREAM,'Open','ReadWrite','None'); "
              "[Console]::WriteLine('READY'); Start-Sleep -Seconds 60; $f.Dispose()")
        with subprocess.Popen(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", ps], env=env,
                              stdout=subprocess.PIPE, text=True) as child:
            try:
                must(child.stdout.readline().strip() == "READY", "เปิดไฟล์แบบห้ามแชร์ไม่สำเร็จ")
                invoke("track", "note", wid, "sharing probe", expected=1)
            finally:
                child.kill()
                child.wait(timeout=10)
        must(stream.read_bytes() == before, "ข้อมูลเปลี่ยนระหว่างที่ Windows จับไฟล์")
        invoke("track", "note", wid, "sharing probe")
        after = stream.read_bytes()
        must(after.startswith(before) and len(after.splitlines()) == len(before.splitlines()) + 1, "ลองใหม่แล้วบันทึกไม่ครบหรือบันทึกซ้ำ")
        print("PASS held", wid)
    return 0


if __name__ == "__main__":
    sys.exit(main())
