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
- `BOARD.md` and `DOCS.md` are generated and only rewritten when their content changes.
  A conflict copy of either one can be removed by anyone and regenerated.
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

## 5. Confidentiality

- The project folder may be projected to the customer. Internal notes, estimates,
  review comments and anything not meant for the customer go only in `_claude/` or a
  `_working/` folder.
- Never in `_claude/` (including handoffs): passwords, tokens, .env content, keys,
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
