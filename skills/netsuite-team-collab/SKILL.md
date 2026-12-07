---
name: netsuite-team-collab
description: >-
  Team collaboration layer for iCE NetSuite projects worked on by several people
  (FC, TC, DEV, PM) through AI in one shared synced folder (Google Drive, OneDrive,
  SharePoint). Use it at the start of every session in a project folder that has
  `_claude/TEAM.md` or an nsteam block in CLAUDE.md / AGENTS.md, and whenever the user
  wants to hand work over, receive work, see what is waiting, register in a project,
  set up or adopt a project folder, check the team board or the document register,
  record a team decision, or track work status, issues, due dates and the dashboard. Triggers on "handoff", "hand off", "ส่งต่องาน", "ส่งงาน",
  "รับงาน", "งานค้าง", "มีงานอะไรถึงฉัน", "ทีม", "เริ่มงาน", "ลงทะเบียน", "TEAM.md",
  "BOARD", "สถานะงาน", "init project", "เปิดโปรเจกต์", "ตั้งค่าโครงการ", "สร้างโครงการ",
  "สร้าง folder โครงการ", "ความจำกลาง", "ทะเบียนเอกสาร", "inbox", "skill ในโครงการ",
  "ติดตามงาน", "tracker", "dashboard", "issue", "bug", "งานค้างของฉัน", "เกินกำหนด".
---

# NetSuite Team Collaboration

One shared project folder, several people, each with their own AI. The project's real
files (Word, Excel, PDF, PPT, images) are the common data foundation. This skill maintains
a thin Markdown layer in `_claude/` on top of them: who is who, who holds what, what was
decided. Code lives in Git, outside the synced folder.

All mechanics are in one script. Python 3 standard library only, no network.

```
NS="python3 <this skill folder>/scripts/nsteam.py"     # Windows: python
```

Run it from inside the project folder (any depth), or pass `--project <folder>`.
Pass `--agent claude` or `--agent codex` to say which AI you are.

| Need | Command |
|---|---|
| Session start | `$NS start` |
| Who is at the keyboard | `$NS whoami` (email is masked; `--full` only when the user asks) |
| Register / update own row | `$NS register --name "<name>" --code <CODE> --roles FC,TC` |
| List the team | `$NS team` |
| New project folder | `$NS init --new --name "<project>"` |
| Existing project folder | `$NS init --adopt --name "<project>"` |
| Copy or refresh the skills inside the project (PM) | `$NS skills [--packs all]` / `$NS skills --list` |
| Draft a handoff | `$NS handoff new --type FC-TC --work REQ-012 --topic "<topic>" [--to <CODE or role>]` |
| Send the draft | `$NS handoff send "<draft file name>"` |
| Re-check a draft or file | `$NS handoff check "<file name>"` |
| Accept / answer | `$NS handoff reply --to-file "<file>" --status รับแล้ว --note "<text>" --send` |
| Close own handoff | `$NS handoff close "<file>"` |
| Update own statuses from replies | `$NS handoff sync` |
| What is waiting for me | `$NS inbox` |
| Regenerate the board | `$NS board` |
| Regenerate the document register | `$NS docs` |
| Forbidden-content check | `$NS scan <file>` or `$NS scan --text "<text>"` |
| Track a new work item (from a Requirement Log row) | `$NS track new REQ-012 --title "<title>" [--module --type --priority --owner --due]` |
| Change work fields (PM) | `$NS track set REQ-012 [--title --module --type --priority --owner --due]` |
| Hold, cancel, resume (PM) | `$NS track stage REQ-012 --set HOLD\|CANCELLED\|resume` |
| Progress note on a work item | `$NS track note REQ-012 "<text>"` |
| Look at tracked work | `$NS track list [--open] [--mine]` / `$NS track show REQ-012` |
| Work IDs with handoffs but not tracked | `$NS track sync` (writes nothing) |
| Add an issue | `$NS track issue add REQ-012 --type bug\|question\|task\|risk --title "<text>" [--detail --assignee --severity --due --source]` |
| Update / close / reopen an issue | `$NS track issue update REQ-012-SRP-02 --status doing --note "<text>"` / `$NS track issue close REQ-012-SRP-02 --resolution "<text>"` / `$NS track issue reopen REQ-012-SRP-02` |
| List open issues | `$NS track issue list [--mine] [--work REQ-012] [--all]` |
| Script / object IDs, document links | `$NS track object add REQ-012 --id <id> [--kind --name]` / `$NS track doc add REQ-012 --path "<project path>"` |
| Rebuild the dashboard page | `$NS dashboard` |

## 1. Session start (every session)

Run `start` first and act on the first line.

| First line | What to do |
|---|---|
| `STATE: OK` | Read `_claude/PROJECT.md`. Read every handoff listed for the user, together with its reply files. Tell the user briefly what is waiting, then continue with their request. |
| `STATE: NOT_REGISTERED` | Run onboarding (section 2). |
| `STATE: NO_IDENTITY` | Ask the user for their email. Never guess. Re-run with env `NSTEAM_EMAIL=<email>` and tell them to set it permanently (README_TH.md). |
| `STATE: NO_PROJECT` | Run the project setup interview (section 6, `references/project-setup.md`). Create nothing until the user confirms the summary. |
| `STATE: CODEX_SETUP` (exit code 1) | Codex may not write the local state folder. Show the user the printed steps and config block word for word; never edit `config.toml` yourself (`rules.md` 1). |

Relay every line under `คำเตือน:` to the user. Do not fix sync-conflict copies or `.git` folders yourself; see `references/rules.md`.

Identity is the AI account of the machine: Claude Code `~/.claude.json`
(`oauthAccount.emailAddress`), Codex `~/.codex/auth.json` (id_token payload), or the
override `NSTEAM_EMAIL`. Never print the full email unless the user asks.

## 2. Onboarding a newcomer

Ask ONE question at a time, wait for each answer:

1. Display name the team will see (suggest the account name if `start` showed one).
2. Short code used in handoff file names: 1 to 12 letters or digits, no spaces, not
   FC/TC/DEV/PM/ALL, not in the list `start` printed (a code is never reused). Thai is OK.
3. Role(s) in THIS project: FC, TC, DEV, PM. More than one is fine. Roles are per project.

Then `register`, then `start` again. Registration needs no approval. `TEAM.md` is built
from each person's own register events: change or leave (`--leave`) only via `register`.

## 3. Sending work (handoff)

1. Pick the type. Details and checklists: `references/handoff-types.md`.

   | Type | Meaning | Gate |
   |---|---|---|
   | `FC-TC` | functional spec ready for design | Gate 1, DoR |
   | `TC-DEV` | technical design ready to build | Gate 2, DoR |
   | `DEV-TC` | review request | Gate 4 |
   | `DEV-FC` | deployed to sandbox, developer-tested with evidence, ready for test | Gate 5 |
   | `FC-DEV` | issue or bug from testing | Gate 5 |
   | `FC-PM` | UAT sign-off, release request | Gate 6 |
   | `PM-TC` | deploy instruction | Gate 7 |
   | `GENERAL` | question or information, any to any (`--to` required) | - |

2. `handoff new`. `--to` defaults to the receiving role of the type; give a person code
   to address one person, or `ALL`. `--work` is the work item ID from the Requirement Log
   (REQ-, GAP-, CR-, ISSUE-); use it whenever one exists, it ties the board together.
3. The command prints a DRAFT path outside the synced folder. Fill the draft there:
   replace every `<ระบุ ...>`, tick `[x]` on checklist items you have real information
   for and write the information or a file path after it. Leave items you do not have
   unticked. Do not invent content to make the checklist look complete; ask the user.
   Paths are relative to the project folder. Refer to NetSuite accounts by alias.
4. `handoff send`. It lists unticked items inside the file for the receiver (warning
   only, never blocks) and scans for forbidden content. If it refuses because a line
   looks like a secret (exit code 2): remove the line and send again. Use
   `--confirm-sensitive` only after showing the user the flagged lines and getting an
   explicit yes in this conversation.
5. Tell the user the file name and what is still missing.

`DEV-FC` needs the developer's test evidence: Sandbox alias, unit-test summary, path of
the Unit Test Result workbook, FAIL and Known Issue list (also in section 1), and the
SuiteScript 2.0 -> 2.1 upgrade note. They come from skill `netsuite-ice-dev-standard`;
if that work has not been done, say so instead of ticking the items.

## 4. Receiving and answering

- Never edit a handoff file written by someone else. Answer with a new file:
  `handoff reply --to-file "<file>"`.
- Accept: `--status รับแล้ว --note "<short text>" --send`. For a handoff addressed to a
  role, the first person who replies รับแล้ว owns the work.
- Report finished: `--status ปิด --note "<result>" --send`. The author then closes it.
- Ask back or give a long answer: omit `--send`, fill the reply draft, `handoff send`.
- The author updates the status of their own files only: `handoff sync` after others
  replied, `handoff close "<file>"` when the matter is finished.
- When the checklist of a received handoff has gaps, tell the user what is missing and
  let them decide: start anyway, or reply asking for it.

## 5. Central memory and precedence

When sources disagree: latest working file > central memory > handoff > personal memory.

| File | Owner (may edit) | Holds |
|---|---|---|
| `_claude/PROJECT.md` | PM | scope, account aliases and connectors, naming rules, customer-held files, folder map, conventions |
| `_claude/DECISIONS-FUNC.md` | FC | functional decisions |
| `_claude/DECISIONS-TECH.md` | TC, DEV | technical decisions |

`start` prints which of these the user may edit. For any other file, put the proposal in
the handoff section "เสนอขึ้นความจำกลาง" and let the owner decide. When editing as owner:
re-read the file immediately before, change only the relevant section in place, never
rewrite the whole file, tag `[ผู้ตัดสิน วันที่]`, mark status with `[ยืนยัน]`,
`[สมมติฐาน]`, `[เปิด]` or `[TBD]`. `BOARD.md`, `DOCS.md` and `DASHBOARD.html` are generated: never edit them.

## 6. Setting up a project

Grill first: follow `references/project-setup.md`. One question at a time, each with
your recommended answer (the `grill-me` way): new or existing folder, name, customer
and scope, the user's name/code/roles, NetSuite accounts and connectors, naming prefix,
work ID prefixes, Requirement Log, customer-held files, skill packs, Git location. Show
one summary, get a yes, then run init with `--skills`, register, and fill `PROJECT.md`.

- New project: `init --new`. Creates `10-Planning` to `99-Tools`, `_claude/`, and the
  bootstrap block in `CLAUDE.md` and `AGENTS.md`.
- Existing project (files already there): `init --adopt`. Creates only `_claude/` and
  the bootstrap block, and drafts a folder map into `PROJECT.md`. It never moves or
  renames anything. Do not reorganise an adopted project.
- Both are idempotent and never overwrite an existing file. An existing `CLAUDE.md` or
  `AGENTS.md` keeps its content; only the block between the nsteam markers is managed.
- After init: register the user, then help the PM fill `PROJECT.md` (account aliases and
  which connector is PROD first). Layout details: `references/folder-layout.md`.
- Skills in the project: `init --skills <packs>` or later `skills` (PM only) copies the
  chosen packs from this machine into `.claude/skills/` (Claude Code) and
  `.agents/skills/` (Codex), so anyone opening the folder has the same skills. Each
  person still installs once per machine (`git clone` the repo, run `install.py`); a
  machine-level skill with the same name takes precedence in Claude Code. `start` warns
  when the project copy and the machine differ in version.

## 7. Hard rules

1. NetSuite Production is read-only for the AI, for every role. Create, update and deploy
   only in accounts that `PROJECT.md` lists as not Production. If the alias or connector
   is not in `PROJECT.md`, treat it as Production and ask. Production changes are made
   by people under Governance Gates 6 and 7.
2. Code and SDF objects live in Git outside the synced folder (`40-Build/GIT.md` holds
   the pointer). Never run `git init` or clone inside the project folder.
3. Internal material goes only in `_claude/` and `_working/`; the folder may be shown to
   the customer on screen.
4. Never write passwords, tokens, .env content, contract price, money or man-days into
   `_claude/`. Run `scan` when unsure.
5. Never overwrite files listed as customer-held in `PROJECT.md`; create a new version.
6. Generated documents and templates use keyboard characters only: "->" and " | ", no
   special arrows, bullets, long dashes or emoji.
7. Write human-facing text in Thai, business-formal and plain.

## 8. Work tracker and dashboard

Each work ID has a folder `_claude/tracker/<WORKID>/` with one append-only event file
per person and machine (`<CODE>@<machine>.jsonl`). Every read folds all files, so nobody
writes a file that somebody else, or another machine, writes. The Requirement Log stays the list of work;
the tracker never writes the Excel file. Format, rules, limits and the backfill
procedure: `references/tracker.md`.

- Change tracker data only through `track` commands. Never edit a `.jsonl` file or
  `DASHBOARD.html` by hand, and never write them with a file tool. Your commands write
  only the file of the current user.
- New row in the Requirement Log: `track new` with title, module, type, priority and
  owner copied from that row. Any member may do this.
- The stage and the holder are worked out from the handoffs on every read and stored
  nowhere. Nobody sets a stage by hand. The PM alone may put work on `HOLD`, cancel it,
  or let it go on (`track stage <WORKID> --set HOLD|CANCELLED|resume`).
- `DONE` comes only from the latest `PM-TC` handoff of the work ID: closed with a close
  time by an author who was PM when sending AND closing. Only a PM creates, sends or
  closes one. When anything is not certain, the page shows Deploy and a warning says why
  ("ยังไม่รับรอง"); pass it on, never work around it.
- Issue types: `bug` (defect from testing, an `FC-DEV` handoff, a FAIL in the evidence
  workbook), `question` (open question or pending decision), `task` (task or spike),
  `risk` (known issue or accepted risk). IDs carry the raiser: `REQ-012-SRP-01`.
- Any registered member adds issues, notes, objects and documents. Closing or reopening
  an issue: its assignee, its raiser, or the PM. Work fields after creation, `HOLD` and
  `CANCELLED`: PM. When the command refuses, do not work around it; tell the user who
  can do it.
- When you find an open point while working (handoff section 5, an unticked checklist
  item, an `[เปิด]` line), show it to the user and add it as an issue after they agree.
- Every tracker or handoff change rebuilds `_claude/DASHBOARD.html`: one self-contained
  page (views ภาพรวม งาน Issue ทีม; `DASHBOARD.html#REQ-012` opens one work), internal only, opened by double-click. `start` prints
  the user's open and overdue issues; tell the user. "บันทึกแล้ว <ID>" with a page
  warning means the data IS saved: run only `dashboard`, never the same command again.
- Copies and old files inside `_claude/tracker/` (`SRP@x (1).jsonl`, `SRP.jsonl`) are counted in
  automatically. Never delete, rename or merge them; there is no merge command.
- Warnings of the fold (a skipped line, an event that was not allowed, an issue ID
  shown with a letter such as `REQ-012-SRP-03b`) are for the user: pass them on.
- "กำลังถูกใช้โดยอีกคำสั่งหนึ่ง": run it again. Synced-folder or `machine-id` (other computer) error: ask the user (`rules.md` 1).

## References

- `references/project-setup.md` - the setup interview: questions, recommended answers, build steps
- `references/roles.md` - what each role does, reads, may do in NetSuite, and which
  other NetSuite skills to use for the actual work
- `references/handoff-types.md` - every type, its gate, checklist and an example
- `references/folder-layout.md` - layout, what goes where, `_working`, adopt mode
- `references/tracker.md` - work tracker: event files and the fold, stage model, commands,
  permissions, backfill of an existing project, dashboard, sync limits
- `references/rules.md` - sync safety, precedence, memory editing, confidentiality,
  NetSuite access, emergency change; `references/pilot-check.md` - two-machine test
- `README_TH.md` - guide for people (install, daily routine); `DESIGN.md` - why
