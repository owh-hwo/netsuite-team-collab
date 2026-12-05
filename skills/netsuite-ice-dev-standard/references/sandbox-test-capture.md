# Sandbox test and capture

The AI runs the developer test in the Sandbox and captures what happened, so that every
PASS in the workbook points at real evidence. Data first; screenshots only for what a
user sees on screen.

## 1. Preconditions

1. The code under test is deployed to the Sandbox by the developer's normal route (SDF
   deploy from the repo). Note the commit.
2. Unit tests pass on that commit (`npm run test:evidence`).
3. `$ND sandbox-check --alias <ALIAS> --project <project folder>` prints `SANDBOX: OK`.
   The alias and its connector come from `_claude/PROJECT.md` section 2. Any other
   result: read only. An account or connector that is not in the table is Production.
   Production is read-only for the AI (team rule and Governance 2.4).
4. Use the connector that `PROJECT.md` maps to that alias. Check once that the connector
   really is that account (for example the account or session information tool of the
   connector) before the first write. If it does not match: stop and tell the developer.

## 2. Test cases

Sources, in this order: Acceptance Criteria and Test Scenario of the Functional Spec (or
the `FC-TC` handoff), Technical Design and "Unit Test ที่คาดหวัง" of the `TC-DEV` handoff,
then the code. For every acceptance criterion at least one positive case. Then add:

- negative cases: the rule must reject or skip
- edge cases: boundaries, empty values, other subsidiary / currency / role where relevant
- what a mock cannot prove: real save, workflow trigger, permission of the deployment's
  role, GL impact, governance on a realistic volume, schedule or Map/Reduce stages
- regression cases for every entry point and deployment when the file was upgraded to 2.1
  or when shared code changed

Give each case: number, title, kind (positive, negative, edge, regression), source,
steps, expected result, and whether it is UI-facing. The developer reviews the list
before the run and may add, change or drop cases.

## 3. One approval for the whole plan

`netsuite-ai-connector-instructions` requires user confirmation before a SuiteQL query and
before any create or update. Do not ask case by case. Show the complete plan once:

```
แผนทดสอบ REQ-012 ใน SB1 (Sandbox) | Script: customscript_xcust_ue_so_approve

| กรณี | สิ่งที่จะทำใน NetSuite | Record ที่จะสร้างหรือแก้ | เครื่องหมาย |
| 1 | สร้าง Sales Order ลูกค้า 1427 ยอด 150,000 | salesorder ใหม่ 1 ใบ | memo = TEST REQ-012 |
| 2 | แก้ memo ของใบจากกรณี 1 | salesorder ใบเดิม | - |

SuiteQL ที่จะรัน (อ่านอย่างเดียว)
Q1: SELECT t.id, t.tranid, t.custbody_xcust_appr_level, BUILTIN.DF(t.status) FROM transaction t WHERE t.id = ?
Q2: ...
ภาพหน้าจอ: ไม่มี (งานนี้ไม่มีส่วนที่ผู้ใช้เห็นบนหน้าจอ)
ข้อมูลทดสอบจะไม่ถูกลบหลังทดสอบ

อนุมัติแผนนี้ทั้งหมดหรือไม่
```

- The plan lists every record to create or update (type, key values, marker), every
  query, every screen to capture.
- One explicit yes covers the whole plan. Record it in the results JSON:
  `plan_approved_by` (developer code) and `plan_approved_at`.
- Anything outside the plan (another record, another query, a retry that creates new
  data) needs a new approval. A failed step is not permission to improvise.
- Never: delete or void records, change configuration or other people's data, run
  anything in Production, send email or call external systems unless the plan says so.

## 4. Running a case and what to capture

Start from `evidence template` and fill the results JSON as each case runs. Raw results
live in the repo at `test-evidence/<WORKID>/` (results JSON, `shots/`), not in the synced
folder.

| Evidence | How | Goes into |
|---|---|---|
| Account alias | from `PROJECT.md`, confirmed by `sandbox-check` | `account_alias`, `account_is_sandbox`, `sandbox_checked_from` |
| Record type and internal ID | result of the connector's create / update / get record tool | `evidence.records[]` with `action` created, updated or read |
| Field values before and after | get the record before the action and after it; keep only the fields the case is about | `evidence.fields[]` |
| Verification query and result | the connector's SuiteQL tool, exactly the approved query; store the SQL text, columns, rows and row count | `evidence.queries[]` |
| Script execution log | where the role can reach it: a saved search or SuiteQL on the script execution log filtered by script and time, or the log lines the developer copies from the deployment's Execution Log tab | `evidence.logs[]` |
| Screenshot | only UI-facing cases, through Claude in Chrome on the Sandbox URL; save as PNG under `shots/<case>-<nn>.png` | `evidence.screenshots[]` |
| When it ran | local time when the step finished | `executed_at` |
| What happened | the observed result in words, not a copy of "expected" | `actual` |

Rules while running:

- Follow the tool order and SuiteQL safety rules of `netsuite-ai-connector-instructions`
  (record tools before SuiteQL where they suffice, row limits, no assumptions about
  column names: check metadata first).
- Wait for asynchronous work before verifying: a User Event `afterSubmit`, a workflow, a
  Map/Reduce or Scheduled run. Poll the status with a read; record the wait in `notes`.
- If the execution log cannot be reached, say so in `notes`. Do not write log lines that
  were not seen.
- A case that could not be run stays `NOT_RUN` or `BLOCKED` with the reason in `issue`.
  A case that ran and did not meet the expectation is `FAIL` with the real `actual`. A
  behaviour the team accepts for now is `KNOWN_ISSUE` with the reason and the follow-up
  work ID. Only a case that really ran here and met the expectation, with its evidence
  captured, is `PASS`.
- After a fix, rerun the case and build a new workbook revision; do not edit an old result
  into PASS.

## 5. Screenshots (UI-facing work only)

UI-facing: Client Script behaviour, Suitelet pages, custom forms and fields a user sees, a
button or message a User Event adds to a form, printed PDF and email templates.

1. The developer is logged in to the Sandbox in Chrome with the test role. The AI does not
   log in or handle credentials.
2. Check that the URL is the Sandbox account before acting; a production URL: stop.
3. Capture the state that proves the case: the field after the client rule fired, the
   Suitelet result page, the error message of a negative case, the first page of the PDF.
4. One to three images per case. The record ID or document number should be visible.
5. Do not capture unrelated personal or financial data; crop or pick another view.

A server-side case (User Event without UI, Map/Reduce, Scheduled, RESTlet) needs no
screenshot: its data evidence is stronger than a picture.

## 6. Test data

- Put `TEST <WORKID>` (for example `TEST REQ-012`) where the record type allows: `memo` on
  transactions, the name or a comment on entities, items and custom records, or
  `externalid`. Write the place into `test_marker` (`memo = TEST REQ-012`). If a record
  cannot carry the marker, say why in the record's `note`.
- Never write that the data came from an AI or a tool - not in memo, name, comments or
  any field. The marker names the work item only.
- Do not delete test data after the run. The FC retests on it and the IDs are evidence.
  Every created or updated record is listed on the `TEST DATA` sheet.
- Use realistic values from the test scenario (customer, item, amounts). No real personal
  data beyond what the Sandbox already holds.
- Find earlier test data of the work item by the marker before creating more.
