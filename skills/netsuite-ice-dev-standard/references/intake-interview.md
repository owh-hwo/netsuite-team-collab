# Intake interview

Run this before any development work, every time, also for a "small fix". One question
at a time. Each question carries a recommended answer and the reason for it. Wait for the
answer before the next question. Speak Thai to the developer.

Before the first question, collect what is already known:

```
$ND context --project <project folder>
```

and read, when they exist: the `TC-DEV` handoff of the work item (and the `FC-TC` one it
answers), `_claude/PROJECT.md`, `_claude/DECISIONS-TECH.md`, the Functional Spec and
Technical Design they point to, and the existing code in the repo. Never ask for something
these already answer: state it as the recommendation and ask for confirmation.

## Questions

| # | Question | How to derive the recommendation |
|---|---|---|
| 1 | Work ID | From the `TC-DEV` handoff (`รหัสงาน`) or the branch name. Prefixes are in `PROJECT.md` section 4 (default REQ-, GAP-, CR-, ISSUE-). If there is none: stop. Development needs a ticket (Governance Gate 1). Do not invent one. |
| 2 | iCE product or customer customization | `naming-prefix` in `DECISIONS-TECH.md`; else the repo (an iCE product repo or bundle -> `ice`; a customer project -> `xcust`). Reusable across customers -> `ice`. |
| 3 | Module | The record or process the work serves, mapped to the list in `naming.md` section 4 plus `module-code` lines of the project. Integration work is `int` even when it posts invoices. A library used by several modules is `com`. If nothing fits, ask whether to add a project code. |
| 4 | Script type or types | From the Technical Design (Script Type, Trigger Point). If the design is silent, propose the lightest type that meets the requirement and say why (for example User Event for validation on save, Map/Reduce for volume). Several types are normal: list all. |
| 5 | Short function name | A verb or noun phrase from the requirement title, 4 to 12 characters, no ticket number, no customer name. Check the room with `name script`. |
| 6 | New files or existing files | Search the repo for the feature. Existing files keep their names. For each file to be touched report its `@NApiVersion`: 2.0 or 2.x means an upgrade to 2.1 is part of this work and the whole file needs regression tests. Say this now, because it changes the test plan and the effort. |
| 7 | Other objects | From the Object Inventory of the design: fields, records, lists, parameters, searches, workflows, roles, forms. Name each with `name object`. |
| 8 | Confirm the names | Show one table: object, ID, length/limit, file path, test path, new or existing. Ask for an explicit yes. Change what the developer changes and show the table again. |
| 9 | Test plan | Unit tests: which logic goes into `lib/` and what the cases are. Sandbox: which account alias (from `context`, must be production=no), the case list derived from Acceptance Criteria and Test Scenario plus negative and edge cases, which cases are UI-facing. The plan with exact records and queries is approved later, just before the run (`sandbox-test-capture.md`). |

## After the interview

- Write the confirmed names and the decisions (prefix, module, types) into
  `_claude/DECISIONS-TECH.md` section 3 when the user has role TC or DEV there; follow that
  file's editing rules (one section in place, status tag, who and when). Otherwise put them
  in the handoff section "เสนอขึ้นความจำกลาง".
- If the Technical Design names IDs that break this standard or exceed a limit, do not
  silently change them: tell the developer, propose the standard ID, and report the
  difference to the TC in the `DEV-TC` handoff.
- No project folder (work outside a team project): ask the same questions, ask who the
  responsible developer is (code and name for the header) and which account is the
  Sandbox. Without a `PROJECT.md` that lists the account as not Production, do not write
  to NetSuite.

## Example

```
AI:  รหัสงานของงานนี้คือ REQ-012 ตาม Handoff ของ TEE วันที่ 3 ธ.ค. ใช่หรือไม่
     (แนะนำ: REQ-012)
DEV: ใช่
AI:  งานนี้เป็นงานเฉพาะลูกค้า ACME จึงใช้คำนำหน้า xcust ตาม DECISIONS-TECH.md
     ยืนยันหรือไม่ (แนะนำ: xcust)
DEV: ยืนยัน
AI:  Module ของงานคือ so (Sales and Order to Cash) เพราะ Script ทำงานบน Sales Order
     (แนะนำ: so)
...
AI:  สรุปชื่อที่เสนอ
     | Object | ID | ความยาว | ไฟล์ |
     | User Event | customscript_xcust_ue_so_approve | 32/40 | SuiteScripts/xcust_so_approve/xcust_ue_so_approve.js |
     | Deployment | customdeploy_xcust_ue_so_approve | 32/40 | - |
     | Library | - | - | SuiteScripts/xcust_so_approve/lib/xcust_lib_so_approve.js |
     | Body Field | custbody_xcust_appr_level | 25/38 | - |
     ยืนยันชื่อทั้งหมดนี้หรือไม่
```
