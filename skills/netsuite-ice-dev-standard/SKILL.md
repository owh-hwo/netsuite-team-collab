---
name: netsuite-ice-dev-standard
description: >-
  iCE Consulting standard for NetSuite development done by or with an AI: naming of
  scripts, deployments, files and every custom object (prefix ice or xcust, type code,
  module code, SDF length limits), the standard file header with work ID and revision
  history, the rule that every touched SuiteScript 2.0 file is upgraded to 2.1, Jest unit
  tests, AI-run Sandbox testing with captured evidence, and the Unit Test Result Excel
  workbook that must exist before work is handed to the Functional Consultant. Use it
  before writing or changing any SuiteScript or SDF object in an iCE project, and whenever
  the user asks to name something, add a header, write or run unit tests, test in
  Sandbox, capture results, or prepare the DEV to FC handoff. Triggers on "ตั้งชื่อ script",
  "script id", "naming", "มาตรฐาน iCE", "header", "unit test", "jest", "ทดสอบ",
  "ผลทดสอบ", "test evidence", "capture", "เริ่มพัฒนา", "พัฒนา script", "แก้ script",
  "upgrade 2.1", "xcust", "customscript", "custbody", "Unit Test Result", "ส่งให้ FC ทดสอบ".
---

# iCE NetSuite Development Standard

One standard for every developer and every AI: the same names, the same header, the same
tests, the same evidence. This skill decides HOW iCE names, documents and proves work.
It does not teach SuiteScript: the code itself is written with the other NetSuite skills
(section 9).

```
ND="python3 <this skill folder>/scripts/nsdev.py"     # Windows: python
```

| Need | Command |
|---|---|
| Facts for the interview | `$ND context --project <project folder>` |
| Lists: prefixes, type codes, modules, limits | `$ND name list` |
| Script ID, deployment ID, file and test path | `$ND name script --prefix xcust --type ue --module so --func approve` |
| ID of any other object | `$ND name object --kind custbody --prefix xcust --name appr_level` |
| Classify existing IDs | `$ND name check <id> ...` (`--strict` for new IDs) |
| Standard header | `$ND header --type ue --script-id <id> --work REQ-012 --author <CODE> [--file <f>]` |
| Add a revision line | `$ND header-revise --file <f> --work ISSUE-021 --author <CODE> --change "<text>"` |
| Lint the source tree | `$ND check <repo>/src --git-base main --work REQ-012` |
| Jest files and test skeletons | `$ND scaffold-tests --dest <repo> --script src/FileCabinet/SuiteScripts/...js` |
| Is this account a Sandbox | `$ND sandbox-check --alias SB1 --project <project folder>` |
| Empty results file for a test run | `$ND evidence template --work REQ-012 --script-id <id> --account SB1 --pic <CODE> --cases 6 --out <file>` |
| Validate results, show the gate | `$ND evidence check --results <file> --jest <file> --coverage <file>` |
| Build the workbook | `$ND evidence build --results <file> --jest <file> --coverage <file> --project <project folder>` |

The project folder is the synced team folder with `_claude/` (skill `netsuite-team-collab`).
The repo is the Git repository outside the synced folder. Both are needed; they are never
the same folder.

## 1. Workflow

```
intake interview -> names confirmed -> code -> unit test -> Sandbox test and capture
-> evidence workbook -> DEV-FC handoff
```

Do the steps in order. Do not write code before step 2 is confirmed. Do not hand off
before the workbook exists.

## 2. Intake interview (always, before any development)

Interview the developer before touching code: ONE question at a time, each with a
recommended answer, wait for the answer. Run `context` first and read the `TC-DEV`
handoff, `_claude/PROJECT.md` and `_claude/DECISIONS-TECH.md` to pre-fill recommendations.
Questions and how to derive each recommendation: `references/intake-interview.md`.

1. Work ID (REQ-, GAP-, CR-, ISSUE-). No work ID, no development (Governance Gate 1).
2. iCE product or customer customization -> prefix `ice` or `xcust`.
3. Module code, from the fixed list plus the project's additions. Not in the list: ask.
4. Script type or types.
5. Short function name.
6. New files, or which existing files will be touched (and their API version).
7. Show the proposed script IDs, deployment IDs, object IDs, file paths and test paths
   from `name script` / `name object`, with lengths. Get an explicit confirmation.
8. Agree the test plan: unit-test scope, Sandbox account, the test cases (section 6).

Record the confirmed names in `_claude/DECISIONS-TECH.md` section 3 when the user owns that
file (TC or DEV), otherwise propose them through the handoff.

## 3. Naming

Full rules, tables, limits and examples: `references/naming.md`.

- Script: `customscript_<p>_<type>_<module>_<func>`; deployment:
  `customdeploy_<p>_<type>_<module>_<func>`, plus `_<suffix>` when one script has several
  deployments. `<p>` is `ice` or `xcust`.
- File name = script ID without `customscript_`:
  `SuiteScripts/<p>_<module>_<feature>/<p>_<type>_<module>_<func>.js`. Libraries:
  `.../lib/<p>_lib_<module>_<name>.js`. Tests: `__tests__/<file name>.test.js`.
- Other objects: `custbody|custcol|custentity|custitem_<p>_<name>`,
  `customrecord_<p>_<module>_<name>`, `custrecord_<p>_<recabbr>_<name>`,
  `customlist_<p>_<name>`, `custscript_<p>_<scriptabbr>_<name>`,
  `customsearch_<p>_<module>_<name>`, `customworkflow_<p>_<module>_<name>`,
  `customrole_<p>_<name>`, `custform_<p>_<rectype>_<name>`, and the rest in the reference.
- Lowercase a-z, 0-9 and `_` only. Always get the ID from `name script` or `name object`:
  the tool checks the SDF length limit (40 for scripts and deployments, 38 for body and
  item fields, 37 for column fields, 19 for custom segments). When an ID is too long,
  shorten the name with the developer. Never truncate silently.
- New files and new objects only. NEVER rename an existing file, script ID or object ID:
  renaming breaks deployments, saved searches, workflows and integrations. Existing names
  are reported as LEGACY and stay.

## 4. Header and version

Details and the header text: `references/header-and-version.md`.

- Every new file gets the standard header from `header`: script ID, file, work ID,
  customer, author, description, revision history. Keep `@NApiVersion`, `@NScriptType`
  and `@NModuleScope` in the same JSDoc block.
- Every change adds one revision line with `header-revise` (date, author code, work ID,
  change). An existing file touched for the first time gets the header inserted; its
  name does not change.
- Author is the responsible human developer from `_claude/TEAM.md`. Never an AI.
- iCE version policy: every time a SuiteScript 2.0 (or 2.x) file is touched, upgrade it to
  2.1 using skill `netsuite-suitescript-upgrade`. Because the whole file changes, the
  whole file is regression-tested, not only the changed part, and the handoff says so.
  A 1.0 file is upgraded the same way before it is changed.

## 5. Unit tests

Details: `references/unit-testing.md`.

- Jest with `@oracle/suitecloud-unit-testing`. Business logic goes into `lib/` modules;
  entry-point files stay thin. Tests live in `__tests__/`, named after the script file.
- `scaffold-tests` writes `package.json`, `jest.config.js` and a skeleton per script. It
  never overwrites and never installs. The developer runs `npm install` once in the repo.
- Tests run in the Git repo, never inside the synced project folder.
- Coverage of critical logic: at least 80 percent, and assertions that would fail if the
  rule changed. Coverage alone is not the measure.
- `npm run test:evidence` writes `test-evidence/jest-results.json` and
  `test-evidence/coverage/coverage-summary.json` for the workbook.
- Replace every `it.todo` in a skeleton. A skeleton is not a test.

## 6. Sandbox test and capture

Details, tool flow and query patterns: `references/sandbox-test-capture.md`.

1. Derive the cases from the Acceptance Criteria and Test Scenario (Functional Spec,
   `FC-TC` handoff) and the Technical Design (`TC-DEV`). Add negative and edge cases. For
   an upgraded file add regression cases for every entry point of the file.
2. Run `sandbox-check`. Any other result than `SANDBOX: OK` means read only: do not
   create or update anything. Production is read-only for the AI.
3. Show the developer the whole plan once: every case, every record to create or update
   (type, key values, the `TEST <WORKID>` marker), every SuiteQL query to run, every
   screen to capture. Get one explicit approval for the whole plan and record who approved
   and when. Anything outside the approved plan needs a new approval.
4. Run it. Data first: account alias, record type and internal ID, field values before
   and after, the verification query with its result, script execution log lines where
   reachable. Screenshots (through Claude in Chrome) only for what a user sees on
   screen: Client Script, Suitelet, custom form, printed PDF or template.
5. Write each result into the results JSON as it happens, not from memory afterwards.
6. Test data: put `TEST <WORKID>` in memo, name or external reference as fits the record.
   Do not delete test data; every record ID goes into the workbook.

## 7. Evidence workbook

Details and the JSON schema: `references/evidence-workbook.md`.

- `evidence build` creates `<WORKID>_<scriptid>_Unit Test Result_VxxRyy_YYYYMMDD.xlsx` in
  the project's `50-Test/Unit Test/` (or `--out-dir` in an adopted project). It never
  overwrites: each build is a new R revision.
- Sheet `CASE` keeps the columns of the iCE template and adds Work ID, Script ID,
  Account, Record IDs, Expected, Actual. `Consult Test` stays empty for the FC. One sheet
  per case holds the data evidence and screenshots. `UNIT TEST` holds the Jest result.
- The builder refuses a PASS row that has no captured evidence. Do not work around it:
  run the case, or mark it NOT_RUN, FAIL or KNOWN_ISSUE with the reason.

## 8. Gate before the DEV-FC handoff

- All unit tests pass. Every Sandbox case is PASS, or is marked FAIL or KNOWN_ISSUE in the
  workbook AND on the front of the handoff. `evidence check` prints the gate:
  `READY`, `READY_WITH_ISSUES` or `NOT_READY` (exit code 3).
- `check` on the source tree reports no ERROR.
- Then create the handoff with `netsuite-team-collab` (`handoff new --type DEV-FC`). Paste
  the block that `evidence build` prints into the checklist: sandbox alias, unit-test
  summary, path of the workbook, FAIL and Known Issue list, upgrade note.

## 9. Which skill does what

| Work | Skill |
|---|---|
| Writing SuiteScript and SDF object XML, governance, pitfalls | `netsuite-sdf-safe-guide` |
| Converting 1.0 / 2.0 / 2.x to 2.1 | `netsuite-suitescript-upgrade` |
| Field IDs and record types | `netsuite-suitescript-records-reference` |
| Role XML, run-as role, least privilege | `netsuite-custom-role-xml` |
| Reading and writing through the NetSuite connector | `netsuite-ai-connector-instructions` |
| Project documentation | `netsuite-sdf-project-documentation` |
| Team, handoffs, `_claude/`, `50-Test/` | `netsuite-team-collab` |

Where another skill proposes a name (for example a script ID built from the file name, or
truncation to fit 40 characters), the iCE naming in this skill wins.

## 10. Hard rules

1. Never mark a case PASS unless it was really run in this work and its evidence was
   captured. No evidence, no PASS.
2. No AI attribution anywhere the customer can see: code headers and comments, the
   evidence workbook, NetSuite records, test data, file properties. Author and PIC are the
   responsible human developer. Never write that something was made or tested by an AI.
   Internal notes in `_claude/` may mention AI normally. Git commit messages follow each
   person's own settings; this skill does not decide them.
3. Production is read-only. Write only in an account that `PROJECT.md` lists as not
   Production, after `sandbox-check`. An unlisted account counts as Production.
4. Never rename existing files, script IDs or object IDs. Never delete test data.
5. Code and tests live in Git outside the synced folder. Only the evidence workbook goes
   into the project folder.
6. Human-facing text in Thai, business-formal and plain. Generated documents use keyboard
   characters only: "->", "-", " | ".
7. Do not invent a work ID, a module code or a type code. Ask.

## References

- `references/intake-interview.md` - the questions and how to derive each recommendation
- `references/naming.md` - all naming rules, type codes, module codes, limits, examples
- `references/header-and-version.md` - header text, revision lines, the 2.1 policy
- `references/unit-testing.md` - Jest setup, structure, mocks, coverage, evidence export
- `references/sandbox-test-capture.md` - plan approval, connector and browser flow, test data
- `references/evidence-workbook.md` - results JSON, validation rules, workbook layout, gate
- `README_TH.md` - guide for developers; `DESIGN.md` - why
