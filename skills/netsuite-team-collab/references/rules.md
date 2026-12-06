# Rules

## 1. Sync safety (Google Drive, OneDrive, SharePoint)

- One handoff = one new file. A reply = a new file. Nobody edits another person's file.
  Shared files are split by owner so two people rarely write the same file.
- `nsteam` re-reads a file immediately before changing it and writes through a temp file
  and rename. When you edit a central memory file yourself, do the same: read it again
  right before the edit, change one section, save once.
- Sync-conflict copies have names containing `conflict`, ` (1)`, `-DESKTOP-` or
  `-LAPTOP-`. `start`, `board` and `docs` report them. When one appears: open both
  copies, tell the user what differs, let the owner of the file merge and remove the
  copy. Do not delete or merge it yourself for a file you do not own.
- Wait for the sync client to finish before `start` and before closing the machine. A
  handoff that the other side cannot see yet is usually a sync delay, not a tool error.
- `BOARD.md`, `DOCS.md` and `DASHBOARD.html` are generated and only rewritten when their
  content changes. A conflict copy of one of them can be removed by anyone and
  regenerated; `dashboard` removes conflict copies of `DASHBOARD.html` by itself.
- Tracker files (`_claude/tracker/<WORKID>/<CODE>@<machine>.jsonl`) and the register
  events (`_claude/team-log/<CODE>@<machine>.jsonl`, written by `register`) are data,
  not generated output: change them only through `track` and `register`, which write
  only the current user's own file. A conflict copy inside `_claude/tracker/` or
  `_claude/team-log/` is read and counted in by itself: never delete, rename or merge
  it, and do not report it as a problem.
- `TEAM.md` is a view of the register events plus the rows that exist only in it
  (0.6.2). Join, change name, code or roles, and leave only through `register`
  (`register --leave`). Do not edit the row of somebody who registered through the
  command, and never touch the block between the `nsteam:team-log` markers. Rows of
  people who registered before 0.6.2 stay as they are until that person runs
  `register` again. A copy `TEAM (1).md` is read too; leave it alone.
- A person code belongs for ever to the first email that registered it (0.6.3), also
  after that person left. `register` refuses a code another person ever held: offer
  another code, never reuse one. For a code with register events, a row of `TEAM.md`
  changes nothing: membership and roles come from the events, as of the time of each
  event, and what a member wrote before leaving stays counted.
- Nothing that belongs to ONE machine may lie in a synced folder: the machine ID and
  the lock files. Since 0.6.4 they live in ONE state folder per user: `~/.nsteam` on
  macOS and Linux, `%LOCALAPPDATA%\nsteam` on Windows (it does not roam), or
  `NSTEAM_STATE_DIR` (`NSTEAM_LOCK_DIR` moves the locks only). The folder is the same
  for every program of a user and does not follow `TMPDIR`: do not set
  `NSTEAM_LOCK_DIR` or `NSTEAM_STATE_DIR` for one program only. The
  tool refuses a folder under Google Drive, My Drive, Shared drives, CloudStorage,
  OneDrive, Dropbox, iCloud Drive or SharePoint, whatever the case of the name.
- The machine ID belongs to ONE computer (0.6.4). It is stored with a hash of the
  hardware identifier of the computer (macOS `IOPlatformUUID`, Windows `MachineGuid`,
  Linux `/etc/machine-id`; never the value itself). The computer name does not matter
  while that can be read: `mac`, `mac.local` and `mac-2` are one machine. Only when it
  cannot be read does the full computer name stand in, compared exactly after
  case-folding (`office-01` is not `office-01.branch`), with a warning. When a command
  says the machine ID was made on another computer, every write has stopped. Ask the
  user which it is before anything else: a copied home or state folder (delete
  `machine-id`) or really the same computer after a repair, a new system or, in the
  fallback, a new name (run that one command once with `NSTEAM_HOST_CONFIRM=1`).
  Never set that variable on your own, and never keep it set.
- Codex (0.6.4). In its default `workspace-write` sandbox Codex cannot write the state
  folder, so every tracker write would stop at the lock. `start` under Codex checks
  this first: it prints `STATE: CODEX_SETUP`, the three steps and the exact block for
  `~/.codex/config.toml` with the real path of this machine, and exits with code 1
  (`install.py` prints the same block ahead of time). Show the user that text word
  for word. NEVER edit `config.toml` yourself and never move the state folder into
  the project to get around it: the user adds
  `[sandbox_workspace_write]` / `writable_roots = ["<state folder>"]` (into the
  existing table when there is one), then starts a NEW Codex session.
- `DONE` is shown only with proof: the latest `PM-TC` round is unambiguous and closed
  with a readable close time, every handoff of the work ID has a complete type and
  time, the project time zone is readable where a stamp has no offset, the author
  was PM both when sending and when closing, and the person code of the sender and of
  the closer was never claimed by a second email (0.6.4: a code used by two people
  certifies nothing; the real PM registers a new code and sends a new round). Otherwise the page shows Deploy and a
  warning names the work ID. Do not work around it; fix what the warning names.
- When a command says a page or `TEAM.md` was NOT rewritten, the old file is still
  there on purpose (also when `_claude/handoff/` or a copy of `TEAM.md` cannot be read,
  0.6.3, or `_claude/` itself cannot be listed, 0.6.4). Wait for the sync and run `dashboard` (or `start`). Use
  `dashboard --accept-empty` only after the user confirms the data really is gone.
- Handoff drafts live outside the synced folder (system temp, or `NSTEAM_DRAFT_DIR`)
  so that half-written files never reach other people.

## 2. Precedence

Latest working file > central memory (`PROJECT.md`, `DECISIONS-*.md`) > handoff >
personal AI memory. Central memory is a summary of the current state, not history. When
it disagrees with the latest working file, believe the file, tell the owner, and propose
the correction.

## 3. Editing central memory

- Owners: `PROJECT.md` PM | `DECISIONS-FUNC.md` FC | `DECISIONS-TECH.md` TC and DEV.
- Not an owner: write the proposal in the handoff section "เสนอขึ้นความจำกลาง" and
  address the handoff to the owner role.
- Owner edits: one section in place, never a full rewrite; tag each changed item
  `[ผู้ตัดสิน วันที่]`, for example `[TEE 2026-12-04]`; status `[ยืนยัน]` confirmed fact
  or decision, `[สมมติฐาน]` untested assumption, `[เปิด]` open question, `[TBD]` no
  information yet; update the "ปรับล่าสุด" date in the file header.
- Keep entries short and point to the real file and version for detail.

## 4. Handoff status

- Status line at the top of each file: `รอรับ`, `รับแล้ว`, `ปิด`. Only the author of the
  file changes it (`handoff sync`, `handoff close`).
- The receiver states acceptance or completion in a reply file (`ตอบว่า`). The board
  already counts a handoff as accepted once such a reply exists, even before the author
  syncs the status line.
- Addressed to a role: the first person whose reply says `รับแล้ว` owns it. A second
  acceptance is reported as a warning; the two people talk before duplicating work.
- Addressed to `ALL`: stays in everyone's inbox until they reply or the author closes it.
- Handoffs waiting more than 3 days are flagged for the PM.
- The stage and holder of a work item are worked out from its handoffs on every read
  (`references/tracker.md` section 3); a handoff command writes nothing into the
  tracker. Only a PM creates, sends or closes a `PM-TC` handoff.

## 5. Confidentiality

- The project folder may be projected to the customer. Internal notes, estimates,
  review comments and anything not meant for the customer go only in `_claude/` or a
  `_working/` folder.
- Never in `_claude/` (including handoffs and tracker texts): passwords, tokens, .env content, keys,
  login details, contract price, money amounts of the engagement, man-days.
- `scan` levels: lines that look like secrets block `handoff send` (exit code 2) until
  removed, or until the user confirms explicitly and `--confirm-sensitive` is used.
  Money and man-day patterns only warn (exit code 1 from `scan`), because test data
  legitimately contains amounts; engagement price and effort are still forbidden.
- Refer to NetSuite accounts by alias (`PROD`, `SB1`). No account IDs with credentials,
  no login URLs with tokens.
- Do not print a team member's full email in chat unless the user asks.

## 6. NetSuite access through AI

- Production: read only, for every role. No create, update, delete, deploy, file upload
  or record action against a Production account, even when the user asks in passing.
  Explain that Production changes go through Gate 6 (release approval) and Gate 7
  (deployment by a person), and offer to prepare the `FC-PM` or `PM-TC` handoff.
- Sandbox: FC may create and update test data; TC and DEV may deploy.
- The alias-to-connector table is `PROJECT.md` section 2. A connector that is not in
  the table is treated as Production.

## 7. Governance mapping

| Gate | What must exist | Where it shows up here |
|---|---|---|
| 1 Change Request and Requirement | ticket with requirement, impact, acceptance criteria | work item ID, `FC-TC` |
| 2 Solution Design | design approved for the risk level | `TC-DEV` |
| 3 Development | code in Git, naming convention | Git, `GIT.md` |
| 4 Peer Review | PR approved by someone other than the developer | `DEV-TC` and its reply |
| 5 Testing | unit, SIT, regression, UAT | `DEV-FC` with the Unit Test Result workbook in `50-Test/Unit Test/`, `FC-DEV`, `50-Test/` |
| 6 Release Approval | sign-offs, release note, plans | `FC-PM` |
| 7 Deployment and Hypercare | deployment by a person, evidence, smoke test | `PM-TC`, `60-Deploy/`, `70-Support/` |

Checklists warn and never block: the receiver sees what is missing and decides. The
human gates (approval, sign-off, production deployment) are never replaced by a handoff.

## 8. Emergency change (Governance section 11)

An emergency production fix is a human process: incident ticket, approval, backup,
minimum fix, record of who and when, smoke test, monitoring. The AI does not apply the
fix. It can help write the record as a `GENERAL` handoff with an `ISSUE-` work item, and
must remind the team of the closing steps: bring the change back into Git, pass a
retrospective pull request, redeploy so that source and Production match, and write the
root cause analysis.
