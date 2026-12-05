# Evidence workbook (Unit Test Result)

The workbook is built by `nsdev.py evidence build` from files the run produced. Nobody
types results into Excel, so every row can be traced back to captured evidence.

```
$ND evidence template --work REQ-012 --script-id customscript_xcust_ue_so_approve \
    --account SB1 --pic DAN --cases 6 --out <repo>/test-evidence/REQ-012/results.json
... run the cases, fill results.json ...
$ND evidence check --results <...>/results.json --jest <repo>/test-evidence/jest-results.json \
    --coverage <repo>/test-evidence/coverage/coverage-summary.json --project <project folder>
$ND evidence build --results ... --jest ... --coverage ... --project <project folder>
```

Needs Python packages `openpyxl` and `Pillow`. If they are missing the command stops with
a message; ask the developer to install them, do not install silently.

## 1. Output file

- Folder: `<project folder>/50-Test/Unit Test/`. A project adopted without `50-Test` uses
  its own test folder from `PROJECT.md` section 7: pass it with `--out-dir`.
- Name: `<WORKID>_<scriptid>_Unit Test Result_VxxRyy_YYYYMMDD.xlsx`, with the first script
  ID of the results file. Example:
  `REQ-012_customscript_xcust_ue_so_approve_Unit Test Result_V00R01_20261204.xlsx`.
- Version: the team's `VxxRyy`. The first build is `V00R01`; each later build is the next
  R. V rises only when the PM releases to the customer: pass `--v <n>` then (R restarts at
  00). An existing file is never overwritten or edited.
- This is the only file this skill writes into the synced project folder.

## 2. Results JSON (`schema: nsdev-evidence/1`)

Template: `templates/evidence/results.template.json`. Filled example:
`templates/evidence/results.example.json`.

| Key | Meaning |
|---|---|
| `work_id` | work item, for example `REQ-012` |
| `script_ids` | script IDs under test; the first one names the file |
| `program_name` | text for the Program Name column (default: first script ID) |
| `customer` | customer name |
| `account_alias` | Sandbox alias from `PROJECT.md` |
| `account_is_sandbox` | `true` only after `sandbox-check` said OK |
| `sandbox_checked_from` | where that was confirmed |
| `pic` | code of the responsible human developer (TEAM.md) |
| `test_date` | `YYYY-MM-DD` |
| `plan_approved_by`, `plan_approved_at` | who approved the whole test plan, and when |
| `upgraded_from` | `"2.0"`, `"2.x"`, `"1.0"` or `null` |
| `unit_test.not_applicable_reason` | only when the work has no code to unit-test |
| `cases[]` | see below |

Case:

| Key | Meaning |
|---|---|
| `no` | 1, 2, 3 ... (also the name of the case sheet) |
| `title`, `steps[]`, `expected` | what is tested and what must happen |
| `kind` | positive, negative, edge, regression |
| `source` | where the case comes from (spec section, acceptance criterion) |
| `ui_facing` | `true` when a user sees the result on screen |
| `status` | `PASS`, `FAIL`, `KNOWN_ISSUE`, `NOT_RUN`, `BLOCKED` |
| `actual`, `executed_at` | what really happened, and when |
| `issue`, `root_cause`, `solution` | for FAIL, KNOWN_ISSUE, NOT_RUN, BLOCKED; for a bug-fix work item also the original issue |
| `evidence.records[]` | `type`, `id`, `action` (created, updated, read), `test_marker`, `note` |
| `evidence.fields[]` | `record`, `field`, `before`, `after` |
| `evidence.queries[]` | `sql`, `columns`, `rows`, `row_count` |
| `evidence.logs[]` | `time`, `level`, `title`, `details` |
| `evidence.screenshots[]` | `file` (relative to the results file), `caption` |
| `evidence.notes` | anything the reader needs, for example "execution log not reachable with this role" |

## 3. What the builder refuses (exit code 2, no file written)

| Rule | Why |
|---|---|
| PASS without `actual` or `executed_at` | it was not run |
| PASS without any data evidence (record, field values, query with result, log) | no evidence, no PASS |
| A query without its result | the SQL alone proves nothing |
| UI-facing PASS without a screenshot, or a screenshot file that does not exist | the user-visible result must be shown |
| FAIL / KNOWN_ISSUE / NOT_RUN / BLOCKED without `issue` | the FC must know what is wrong |
| A created or updated record while `account_is_sandbox` is not `true`, the alias is Production or missing in `PROJECT.md`, or no `plan_approved_by` | Production is read-only; writes need the approved plan |
| A record with action `deleted` | test data is not deleted |
| Text that says the work came from a tool or AI, in any cell | customer-visible document |
| Missing `work_id`, `script_ids`, `account_alias`, `pic`, `test_date`, or no cases | incomplete |

A created record without `TEST <WORKID>` in `test_marker` is a warning. The attribution
check can hit real data (a product or field whose name contains such a word): only then,
after the developer has looked at the listed cells, rebuild with `--confirm-terms`.

Do not change the JSON to get past a refusal. Run the case, or set the honest status.

## 4. Workbook layout

| Sheet | Content |
|---|---|
| `CASE` | header on row 2 as in the iCE template: No, Program Name, Issue, Root Cause, Solution, Test Case, Date, Ref., PIC, Status, Consult Test; then the added columns Work ID, Script ID, Account, Record IDs, Expected, Actual. `Ref.` links to the case sheet. `Status` is the developer's result. `Consult Test` is empty: the FC fills it |
| `SUMMARY` | work ID, scripts, customer, account, PIC, date, plan approver, unit-test line, Sandbox counts, gate, upgrade note, SHA-256 of the results file, list of FAIL and Known Issue |
| `UNIT TEST` | Jest totals, coverage (all files and per file), failures with messages, every test with its status |
| `TEST DATA` | every record created, updated or read: case, type, internal ID, action, marker |
| `1`, `2`, ... | one sheet per case: case facts, records, field values before and after, each verification query with its result, execution log lines, screenshots embedded below their captions |

File properties name the PIC as author. Paths from the developer's machine are removed
from the Jest data.

## 5. Gate

`evidence check` and `evidence build` print one of:

| Gate | Meaning | Handoff |
|---|---|---|
| `READY` | unit tests all pass, every case PASS | send |
| `READY_WITH_ISSUES` | unit tests pass; some cases FAIL or KNOWN_ISSUE, or coverage of all files is under 80 percent | send, with the list on the front of the handoff |
| `NOT_READY` | no unit-test result, a unit test fails, or a case is NOT_RUN or BLOCKED | do not send; `check` exits 3, `build --strict` exits 3 |

`build` still writes the workbook when the gate is `NOT_READY`, because a failed run is
also evidence; it is just not a handoff. `build` ends with a block of lines for the
`DEV-FC` checklist: sandbox alias, unit-test summary, Sandbox counts, path of the
workbook, FAIL and Known Issue list, upgrade note. Paste them into the handoff draft and
put FAIL and Known Issue also in section 1 of the handoff.
