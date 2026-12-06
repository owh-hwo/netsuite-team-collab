# Folder layout

## New projects (`init --new`)

| Folder | Holds | Typical owner |
|---|---|---|
| `10-Planning/` | plan, charter, meeting decks, minutes | PM |
| `20-Analysis/` | requirements gathered, As-Is, customer inputs | FC |
| `30-Design/` | functional specs, gap analysis, Requirement Log | FC |
| `40-Build/` | `Tech Design/`, `Object Inventory/`, `GIT.md`, `Release Snapshot/` | TC, DEV |
| `50-Test/` | `Unit Test/` developer test evidence (Unit Test Result workbooks, written by DEV), `SIT/`, `UAT/` scripts and results, `Evidence/` screenshots | FC |
| `60-Deploy/` | `Release/` (release notes, deployment evidence), `Cutover/`, `Data Migration/` | PM, TC |
| `70-Support/` | `Hypercare/`, post go-live issues | all |
| `90-Admin/` | internal admin, `_archive/` for files moved out | PM |
| `99-Tools/` | project scripts and generators (not SuiteScript) | TC |
| `_claude/` | the AI layer, internal only | see below |

`_claude/` contents: `TEAM.md`, `PROJECT.md`, `DECISIONS-FUNC.md`, `DECISIONS-TECH.md`,
`handoff/`, `tracker/` (one folder per work ID with one event file per person and machine, changed only
through `track` commands, see `references/tracker.md`), `team-log/` (role changes, written by `register`), generated `BOARD.md`, `DOCS.md` and `DASHBOARD.html` (the one-page
work status, opened by double-click), `README_ทำงานร่วมกัน.md`, `nsteam.json`
(mode and project name; do not edit), `_backup/` (copies of CLAUDE.md / AGENTS.md taken
before the bootstrap block was inserted).

## Rules

- `_working/` inside any phase folder holds internal drafts. Everything outside
  `_claude/` and `_working/` may be seen by the customer on a shared screen.
- Version names `VxxRyy`: V rises when the PM confirms a customer release, R is the
  internal revision and resets to 00 when V rises; a trailing `YYYYMMDD` is the issue
  date. One live file per folder level; older revisions go to `_working/` or a
  `Backup` folder, except files the customer already holds.
- Never delete project files. To remove something, move it to
  `90-Admin/_archive/_รอยืนยัน_<date>/` after the PM agrees.
- Work item IDs (`REQ-`, `GAP-`, `CR-`, `ISSUE-`, or the prefixes `PROJECT.md` section 4
  defines) appear in handoff names, branch names, commit messages and test evidence.
  The Requirement Log stays the master list; the AI does not invent IDs. Each work ID
  gets one status folder `_claude/tracker/<WORKID>/`.
- `40-Build/GIT.md` is a pointer: repository URL, branch convention, reviewers. No
  `.git` folder anywhere in the synced tree. `start` and `init` warn when they find one;
  tell the user and the TC, do not move or delete it yourself.

## Existing projects (`init --adopt`)

- Creates `_claude/` and the bootstrap block in `CLAUDE.md` and `AGENTS.md`. Nothing else.
- Never moves, renames or deletes an existing file or folder, and does not create the
  phase folders. The existing structure stays the structure.
- Drafts a folder map into `PROJECT.md` section 7 with a guessed phase per folder marked
  `[สมมติฐาน]`. Help the PM confirm it and fill the "ใช้ทำอะไร" column.
- When a handoff template mentions a standard folder (for example `50-Test/Evidence`),
  use the equivalent folder from that map.
- A project that already runs its own shared-memory system (for example the team's earlier reference project) keeps it; do not run
  `init` there.

## Document register (`docs`)

`_claude/DOCS.md` lists real files per top-level folder: for each `VxxRyy` family only
the latest file, with a count of older revisions; `_working` files are marked internal;
images are counted per folder; sync-conflict copies and items outside the layout are
listed at the end. `99-Tools` and `_claude` are not registered file by file. Regenerate
it after adding or releasing documents. It is an index only: when it disagrees with the
real files, the files win.
