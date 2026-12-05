# Header and version policy

## 1. The header

One JSDoc block at the top of the file. The NetSuite tags stay in the same block, first.

```
/**
 * @NApiVersion 2.1
 * @NScriptType UserEventScript
 * @NModuleScope SameAccount
 *
 * Script ID   : customscript_xcust_ue_so_approve
 * File        : xcust_ue_so_approve.js
 * Work ID     : REQ-012, ISSUE-021
 * Customer    : ACME
 * Author      : DAN (Dan)
 * Description : Two-level approval on Sales Order
 *
 * Revision History
 * Date       | Author | Work ID | Change
 * 2026-12-04 | DAN | REQ-012 | Initial version
 * 2026-12-20 | DAN | ISSUE-021 | Fix approver lookup when the department is empty
 */
```

| Line | Rule |
|---|---|
| Script ID | the script record ID. A library has no script record: `- (library module)` |
| File | the file name as it is (an existing file keeps its legacy name) |
| Work ID | every work item that changed the file, in order |
| Customer | the customer name from `PROJECT.md`; for an iCE product write the product name |
| Author | code and name of the responsible human developer from `_claude/TEAM.md`. The person, not the tool that typed the code |
| Description | one line, what the script does for the business |
| Revision History | one line per change: date, author code, work ID, what changed. Newest last |

Commands:

```
$ND header --type ue --script-id customscript_xcust_ue_so_approve --work REQ-012 \
    --author DAN --desc "Two-level approval on Sales Order" --project <project folder> [--file <path>]
$ND header-revise --file <path> --work ISSUE-021 --author DAN --change "<what changed>" --project <project folder>
```

- Without `--file` the header is printed. With `--file`: a missing file is created with
  the header; an existing file gets the iCE lines inserted into its `@NApiVersion` block
  (BOM and line endings are kept); a file that already has the header is left unchanged.
- `--author` is looked up in `TEAM.md`; a code that is not registered is refused. Without
  `--author` the tool uses the `NSTEAM_EMAIL` identity. Customer comes from `PROJECT.md`
  unless `--customer` is given.
- `header-revise` adds one line and adds the work ID to the `Work ID` line. Running it
  twice with the same text changes nothing.
- The tool refuses author, description or change text that says a tool or AI did the
  work. The header is customer-visible: write what changed, not how it was produced.
- Keep the existing Author / Revision History of a legacy file. Insert the standard header
  and leave the old comment below it; do not delete history.
- `@NModuleScope`: `SameAccount` by default. Use `Public` only when the Technical Design
  says the module is called from another bundle or SuiteApp.

`nsdev.py check` verifies: header present, work ID present, script ID matches the file
name (standard-named files), and for files touched in this work a revision line with the
current work ID (`--touched` or `--git-base`, with `--work`).

How `check` knows what is new: a file with a standard name is always held to the standard.
`--git-base <ref>` (for example `main`) adds what Git knows: files added since the ref or
not yet tracked are new (strict rules, including the name), files modified since the ref
are touched (must be 2.1, must have the header and the revision line). Without Git, name
them with `--new <files>` and `--touched <files>`. Everything else is legacy and only
reported.

## 2. Version policy: touch a 2.0 file, upgrade it to 2.1

iCE policy, decided by the team lead: every time a SuiteScript 2.0 file is touched, it is
upgraded to 2.1 in the same work item. The lead's reason: 2.0 is expected to become
obsolete around 2028, and upgrading file by file as work passes through is cheaper than a
late mass migration. This is an iCE planning assumption, not an Oracle announcement; do
not quote it to a customer as an Oracle fact.

Rules:

1. New files are always `@NApiVersion 2.1`.
2. Touching a file marked `2.0` or `2.x`: upgrade it to `2.1` with skill
   `netsuite-suitescript-upgrade` (its 2.0/2.x -> 2.1 guidance and breaking-change list)
   before or together with the functional change. A `1.0` file: migrate with the same
   skill first.
3. Keep the upgrade and the functional change in separate commits when possible, so the
   reviewer can read each.
4. Revision line for the upgrade: `Upgrade SuiteScript 2.0 to 2.1`.
5. The whole file is regression-tested, not only the changed part: unit tests for every
   exported entry point, and Sandbox cases that exercise every entry point and every
   deployment of the script. Set `"upgraded_from": "2.0"` in the results JSON.
6. The DEV-FC handoff states the upgrade and the regression result, so the FC also
   retests the old behaviour.
7. Things to check after an upgrade (details in the upgrade skill): a Client Script and
   every library it loads must all be 2.1-safe for the browser; libraries shared with
   files that are still 2.0 keep working, but list them; `2.x` resolved to 2.0 or 2.1 by
   account preference, so behaviour may already differ between accounts.
8. Not touching a file means not upgrading it. Do not upgrade neighbours "while there".
   If the upgrade is too risky for this work item (for example a large shared library),
   stop and ask the TC; the exception is recorded in `DECISIONS-TECH.md`.

`check` reports untouched 2.0 / 2.x / 1.0 files as `UPGRADE` (information) and touched
ones as `ERROR`.
