#!/usr/bin/env python3
"""Synthetic project for looking at the dashboard page: many work IDs, many issues, several weeks of history.

    python3 tools/synth.py <empty or new folder> [--works 100] [--issues 500] [--end 2026-12-07] [--seed 7]

It builds a project in <folder>/project through the commands and functions of scripts/nsteam.py (init, register,
track, handoff new / send / reply / close, append_events), with the clock (NSTEAM_NOW) moved forward step by
step over 8 weeks that end on --end. The result has several people, work in every stage, work on hold and
cancelled, overdue work and issues, handoffs that nobody accepted yet, and closed issues, so every chart of
the page has something to draw. The same arguments always give the same project.

It writes ONLY inside the folder it is given: the project, and the state, lock, draft and home folders the
script needs (<folder>/state, <folder>/home). It never touches ~/.nsteam and never reads the hardware of the
machine. Open the page afterwards with NSTEAM_NOW set to the end date, or simply look at
<folder>/project/_claude/DASHBOARD.html.

Standard library only. Used by the tests and for screenshots; it is not part of the daily commands.
"""
from __future__ import annotations

import argparse
import contextlib
import datetime as dt
import importlib.util
import io
import os
import random
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
NSTEAM = HERE.parent / "scripts" / "nsteam.py"
TEAM = [("FON", "ฝน", "FC"), ("NOK", "นก", "FC"), ("TEE", "ธี", "TC"), ("ART", "อาร์ต", "TC"),
        ("DAN", "แดน", "DEV"), ("MAI", "ใหม่", "DEV"), ("BOM", "บอม", "DEV"), ("PIM", "พิม", "PM")]
CHAIN = ["FC-TC", "TC-DEV", "DEV-TC", "DEV-FC", "FC-DEV", "DEV-FC", "FC-PM", "PM-TC"]
SENDER = {"FC": "FC", "TC": "TC", "DEV": "DEV", "PM": "PM"}
# how far a work item gets: number of handoffs of CHAIN that are sent, and what happens after
PLAN = [("FC_SPEC", 0, 10), ("TC_DESIGN", 1, 12), ("DEV_BUILD", 2, 18), ("TC_REVIEW", 3, 8), ("FC_TEST", 4, 10),
        ("DEV_FIX", 5, 6), ("RELEASE", 7, 6), ("DEPLOY", 8, 6), ("DONE", 8, 18), ("HOLD", 2, 4), ("CANCELLED", 1, 2)]
MODULES = ["AR", "AP", "GL", "Inventory", "Purchasing", "Fixed Asset", "Tax", "Manufacturing"]
TITLES = ["อนุมัติใบสั่งขายหลายชั้น", "รายงานภาษีซื้อ", "ฟอร์มใบแจ้งหนี้", "นำเข้ายอดยกมา", "ตัดสต็อกอัตโนมัติ", "กระทบยอดธนาคาร",
          "ใบสำคัญจ่าย", "ตั้งหนี้จากใบรับสินค้า", "ค่าเสื่อมราคารายเดือน", "ใบลดหนี้", "ปิดงวดบัญชี", "โอนสินค้าระหว่างคลัง",
          "ใบเสนอราคา", "วงเงินเครดิตลูกค้า", "หัก ณ ที่จ่าย", "ต้นทุนการผลิต"]
ISSUE_TEXT = {"bug": ["ยอดรวมไม่ตรง", "บันทึกแล้วขึ้นข้อผิดพลาด", "ฟิลด์ไม่แสดง", "พิมพ์ฟอร์มแล้วตัวเลขเพี้ยน", "สิทธิ์ไม่ครบ"],
              "question": ["ยืนยันเงื่อนไขการอนุมัติ", "ใช้บัญชีใดตั้งหนี้", "ต้องรองรับหลายสกุลเงินหรือไม่", "ใครเป็นผู้อนุมัติ"],
              "task": ["เตรียมข้อมูลทดสอบ", "เขียน Unit Test", "ทำ Spike เรื่อง Saved Search", "ปรับ Deployment"],
              "risk": ["ข้อมูลเก่าไม่ครบ", "ขึ้นกับ Bundle ภายนอก", "Governance ใกล้เต็ม"]}


def load():
    spec = importlib.util.spec_from_file_location("nsteam_synth", NSTEAM)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def build(out: Path, works: int = 100, issues: int = 500, end: str = "2026-12-07", seed: int = 7, weeks: int = 8) -> Path:
    """Build the project and return its folder. Raises RuntimeError when a command of the script fails."""
    out = Path(out).resolve()
    proj = out / "project"
    if proj.exists():
        raise RuntimeError("มีโครงการอยู่แล้วที่ %s ให้ใช้โฟลเดอร์ใหม่" % proj)
    proj.mkdir(parents=True)
    rnd = random.Random(seed)
    last = dt.datetime.fromisoformat(end + "T17:00")
    first = dt.datetime.combine(last.date() - dt.timedelta(days=7 * weeks), dt.time(0))
    keep = dict(os.environ)
    for k in [k for k in os.environ if k.startswith("NSTEAM_")]:
        del os.environ[k]
    os.environ.update(NSTEAM_HOME=str(out / "home"), NSTEAM_STATE_DIR=str(out / "state"), NSTEAM_LOCK_DIR=str(out / "state" / "locks"),
                      NSTEAM_DRAFT_DIR=str(out / "state" / "drafts"), NSTEAM_FINGERPRINT="synth-hardware", NSTEAM_MACHINE_ID="synth2a7",
                      NSTEAM_TZ="+07:00", NSTEAM_AGENT="claude", PYTHONDONTWRITEBYTECODE="1")
    (out / "home").mkdir(exist_ok=True)
    ns = load()
    quiet_page = ns.after_handoff_change
    try:
        def run(code, when, *args):
            os.environ["NSTEAM_NOW"] = when.strftime("%Y-%m-%dT%H:%M:%S")
            if code:
                os.environ["NSTEAM_EMAIL"] = code.lower() + "@synth.example"
            else:
                os.environ.pop("NSTEAM_EMAIL", None)
            ns.forget(proj)
            o, e = io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(o), contextlib.redirect_stderr(e):
                rc = ns.main(["--project", str(proj)] + [str(a) for a in args])
            if rc != 0:
                raise RuntimeError("nsteam %s -> %s\n%s\n%s" % (" ".join(str(a) for a in args), rc, o.getvalue(), e.getvalue()))
            return o.getvalue()

        def events(code, when, wid, *payloads):
            os.environ["NSTEAM_NOW"] = when.strftime("%Y-%m-%dT%H:%M:%S")
            os.environ["NSTEAM_EMAIL"] = code.lower() + "@synth.example"
            ns.forget(proj)
            me = ns.member_by_code(ns.load_team(proj), code)
            with contextlib.redirect_stdout(io.StringIO()):
                return ns.append_events(proj, me, "claude", wid, list(payloads))

        t0 = first - dt.timedelta(days=1)
        run("", t0, "init", "--new", "--name", "โครงการตัวอย่าง (ข้อมูลสังเคราะห์)")
        for n, (code, name, role) in enumerate(TEAM):
            run(code, t0 + dt.timedelta(minutes=n + 1), "register", "--name", name, "--code", code, "--roles", role)
        # the page and the board are rebuilt once at the end, not after every one of several hundred handoffs
        ns.after_handoff_change = lambda *a, **k: None
        by_role = {}
        for code, _, role in TEAM:
            by_role.setdefault(role, []).append(code)
        plan = []
        for stage, depth, share in PLAN:
            plan += [(stage, depth)] * max(1, round(share * works / 100))
        while len(plan) < works:
            plan.append(("DEV_BUILD", 2))
        plan = plan[:works]
        rnd.shuffle(plan)
        span = (last - first).days
        actions = []         # (moment, order, function)
        work_info = []

        def at(day, minute):
            return first + dt.timedelta(days=day, hours=9, minutes=minute)

        for n in range(1, works + 1):
            wid = "REQ-%03d" % n
            stage, depth = plan[n - 1]
            people = {r: rnd.choice(by_role[r]) for r in by_role}
            gaps = [rnd.randint(3, 8) for _ in range(depth + 1)]
            start = rnd.randint(0, max(0, span - sum(gaps) - 1))
            due = at(start + rnd.randint(18, 60), 0).date().isoformat() if rnd.random() < 0.85 else ""
            title = "%s %s" % (rnd.choice(TITLES), rnd.choice(["", "ระยะที่ 2", "สำหรับสาขา", "ตามข้อกำหนดใหม่", ""]))
            fc = people["FC"]
            actions.append((at(start, n % 50), len(actions), lambda wid=wid, fc=fc, title=title, due=due, w=at(start, n % 50): events(
                fc, w, wid, {"kind": "work.create", "title": title.strip(), "module": rnd.choice(MODULES), "type": rnd.choice(["Customize", "Report", "Form", "Integration"]),
                             "priority": rnd.choice(["High", "Medium", "Medium", "Low"]), "owner": fc, "due": due})))
            day = start
            waiting = rnd.random() < 0.16        # the latest handoff stays unaccepted
            for k in range(depth):
                day += gaps[k]
                kind = CHAIN[k]
                frm, to = kind.split("-")
                last_one = k == depth - 1
                actions.append((at(day, n % 50 + k), len(actions), ("handoff", wid, kind, people[frm], people[to], at(day, n % 50 + k),
                                                                 not (last_one and waiting and stage not in ("DONE", "HOLD", "CANCELLED")),
                                                                 stage == "DONE" and last_one, k)))
            if stage in ("HOLD", "CANCELLED"):
                day += gaps[depth]
                actions.append((at(day, n % 50 + 30), len(actions), lambda wid=wid, stage=stage, w=at(day, n % 50 + 30): events(
                    people_pm, w, wid, {"kind": "stage.set", "value": stage})))
            work_info.append((wid, start, people))
        people_pm = by_role["PM"][0]

        # issues: spread over the work items, raised between the start of the work and the end
        types = ["bug"] * 40 + ["question"] * 22 + ["task"] * 28 + ["risk"] * 10
        for k in range(issues):
            wid, start, people = work_info[k % works] if k < works * 2 else rnd.choice(work_info)
            day = rnd.randint(start, span)
            kind = rnd.choice(types)
            raiser = rnd.choice([people["FC"], people["TC"], people["DEV"]])
            roll = rnd.random()
            assignee = rnd.choice(list(people.values())) if roll < 0.72 else rnd.choice(["DEV", "TC", "FC"]) if roll < 0.9 else ""
            due = (at(day, 0) + dt.timedelta(days=rnd.randint(4, 24))).date().isoformat() if rnd.random() < 0.8 else ""
            fate = rnd.random()
            moment = at(day, 60 + k % 400)
            actions.append((moment, len(actions), ("issue", wid, raiser, moment, {
                "kind": "issue.add", "issue": None, "type": kind, "title": "%s (%s)" % (rnd.choice(ISSUE_TEXT[kind]), wid), "detail": "",
                "assignee": assignee, "due": due, "severity": rnd.choice(["low", "medium", "medium", "high", "high", "critical"]),
                "source": rnd.choice(["", "", "S-%02d ใน Tech Design" % rnd.randint(1, 9), "ผลทดสอบรอบ %d" % rnd.randint(1, 3)])},
                fate, rnd.randint(1, 12), rnd.random())))

        actions.sort(key=lambda a: (a[0], a[1]))
        late = []            # follow-ups that are scheduled while the actions run
        files = {}

        def handoff(wid, kind, frm, to, when, accept, close, k):
            text = run(frm, when, "handoff", "new", "--type", kind, "--work", wid, "--topic", "%s รอบ %d" % (kind, k + 1),
                       "--to", to if accept else kind.split("-")[1])
            draft = Path(re.search(r"^DRAFT: (.+)$", text, re.M).group(1))
            body = draft.read_text(encoding="utf-8")
            # a draft is sent only with its checklist filled in: tick every box, as a person would after checking
            draft.write_text(body.replace("- [ ]", "- [x]"), encoding="utf-8")
            run(frm, when + dt.timedelta(minutes=2), "handoff", "send", draft.name)
            name = sorted(p.name for p in (proj / "_claude" / "handoff").iterdir() if "_%s_" % wid in p.name)[-1]
            files[(wid, k)] = name
            if accept:
                t = when + dt.timedelta(hours=rnd.randint(2, 30))
                late.append((min(t, last), ("reply", to, name)))
                if close:
                    late.append((min(t + dt.timedelta(days=rnd.randint(1, 4)), last), ("close", frm, name)))

        def issue(wid, raiser, when, payload, fate, days, roll):
            ev = events(raiser, when, wid, payload)[0]
            ref, iid = ev["id"], ev["issue"]
            t = when + dt.timedelta(days=days, minutes=5)
            if t > last:
                return
            if fate < 0.55 and t > when:
                late.append((t, ("event", raiser, wid, {"kind": "issue.close", "ref": ref, "issue": iid, "resolution": "แก้ไขและตรวจแล้ว"})))
                if roll < 0.06 and t + dt.timedelta(days=2) < last:
                    late.append((t + dt.timedelta(days=2), ("event", raiser, wid, {"kind": "issue.reopen", "ref": ref, "issue": iid, "text": "ยังพบอาการเดิม"})))
            elif fate < 0.68 and t > when:
                late.append((t, ("event", raiser, wid, {"kind": "issue.update", "ref": ref, "issue": iid, "set": {"status": "blocked"}})))
            elif fate < 0.85 and t > when:
                late.append((t, ("event", raiser, wid, {"kind": "issue.update", "ref": ref, "issue": iid, "set": {"status": "doing"}})))

        def do_late(until):
            late.sort(key=lambda x: x[0])
            while late and late[0][0] <= until:
                t, a = late.pop(0)
                if a[0] == "reply":
                    run(a[1], t, "handoff", "reply", "--to-file", a[2], "--status", "รับแล้ว", "--note", "รับงานแล้ว", "--send")
                elif a[0] == "close":
                    run(a[1], t, "handoff", "close", a[2])
                else:
                    events(a[1], t, a[2], a[3])

        for moment, _, a in actions:
            do_late(moment)
            if callable(a):
                a()
            elif a[0] == "handoff":
                handoff(*a[1:])
            else:
                issue(*a[1:])
        do_late(last)
        ns.after_handoff_change = quiet_page
        run(people_pm, last, "board")
        run(people_pm, last, "dashboard")
    finally:
        ns.after_handoff_change = quiet_page
        for k in [k for k in os.environ if k.startswith("NSTEAM_")]:
            del os.environ[k]
        os.environ.update({k: v for k, v in keep.items() if k.startswith("NSTEAM_")})
    return proj


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="สร้างโครงการตัวอย่างสำหรับดูหน้า Dashboard (เขียนเฉพาะในโฟลเดอร์ที่ระบุ)")
    ap.add_argument("folder")
    ap.add_argument("--works", type=int, default=100)
    ap.add_argument("--issues", type=int, default=500)
    ap.add_argument("--end", default="2026-12-07")
    ap.add_argument("--seed", type=int, default=7)
    a = ap.parse_args(argv)
    try:
        proj = build(Path(a.folder), a.works, a.issues, a.end, a.seed)
    except RuntimeError as e:
        print("ERROR: %s" % e, file=sys.stderr)
        return 1
    print("PROJECT: %s" % proj)
    print("PAGE: %s" % (proj / "_claude" / "DASHBOARD.html"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
