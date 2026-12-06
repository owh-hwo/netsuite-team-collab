# Roles

Roles are per project (`_claude/TEAM.md`). One person may hold several roles, and
different roles in different projects. Mapping to the iCE Governance RACI (section 7):

| Skill role | Governance role(s) | Accountable for |
|---|---|---|
| FC Functional Consultant | Functional, QA / UAT owner | Requirement (R), UAT (R/A), post-deploy validation (R) |
| TC Technical Consultant | Reviewer, Solution Architect, NetSuite Admin for sandbox | Solution design (A), code review (R/A), sandbox deploy |
| DEV Developer | Developer | Development (R), unit test (R) |
| PM Project Manager / Lead | Release Manager | Release approval (R/A), production deploy (A) |

Segregation of duties (Governance 2.3): the person who developed a change does not review
it, approve its release, or deploy it to Production. When one person holds DEV and TC,
the review handoff (`DEV-TC`) must be accepted by a different person. `nsteam` warns
when someone accepts their own handoff.

## FC

- Reads at start: `PROJECT.md`, `DECISIONS-FUNC.md`, open handoffs, the Requirement Log.
- Owns: Requirement Log Excel (customer-facing, the master list of work items),
  functional specs in `30-Design/`, SIT/UAT scripts and evidence in `50-Test/`,
  `DECISIONS-FUNC.md`.
- Sends: `FC-TC`, `FC-DEV`, `FC-PM`. Receives: `DEV-FC`.
- NetSuite through AI: read PROD; in Sandbox may create and update test data
  (transactions, master data for tests). Does not deploy.
- Other skills: `netsuite-ai-connector-instructions` (live reads, SuiteQL, reports),
  `netsuite-custom-role-xml` (which roles and permissions a requirement touches),
  `netsuite-suitescript-records-reference` (record and field names for specs and tests).

## TC

- Reads at start: `PROJECT.md`, `DECISIONS-TECH.md`, `40-Build/GIT.md`, open handoffs.
- Owns: technical design and Object Inventory in `40-Build/`, `GIT.md`,
  `DECISIONS-TECH.md` (shared with DEV), reviews.
- Sends: `TC-DEV`. Receives: `FC-TC`, `DEV-TC`, `PM-TC`.
- NetSuite through AI: read PROD; deploy and configure in Sandbox. For Production the TC
  prepares the plan and evidence; a person performs the deployment (Gate 7).
- Other skills: `netsuite-sdf-safe-guide` (SDF, script design, governance limits),
  `netsuite-custom-role-xml` (role XML, run-as role, least privilege),
  `netsuite-suitescript-records-reference`, `netsuite-suitescript-upgrade` (legacy
  1.0 / 2.0 scripts), `netsuite-sdf-project-documentation` (project docs),
  `netsuite-ai-connector-instructions`.

## DEV

- Reads at start: `DECISIONS-TECH.md`, `40-Build/GIT.md`, the `TC-DEV` handoff of the
  work item, open handoffs.
- Owns: code in Git (never in the synced folder), unit tests, `DECISIONS-TECH.md`
  (shared with TC).
- Sends: `DEV-TC`, `DEV-FC`. Receives: `TC-DEV`, `FC-DEV`.
- Starts development only from a work item ID with a design (Gate 1: no development from
  a chat instruction without a ticket). If a `TC-DEV` handoff has gaps in script type,
  permission model or rollback, ask before building.
- NetSuite through AI: read PROD; deploy to Sandbox only.
- Before `DEV-FC`: follow skill `netsuite-ice-dev-standard` (naming, header, unit tests,
  Sandbox test with captured evidence). The handoff carries the path of the Unit Test
  Result workbook, the unit-test summary, the FAIL and Known Issue list, the 2.0 -> 2.1
  upgrade note and the Sandbox alias.
- Other skills: `netsuite-ice-dev-standard`, `netsuite-sdf-safe-guide`, `netsuite-suitescript-records-reference`,
  `netsuite-suitescript-upgrade`, `netsuite-custom-role-xml`,
  `netsuite-sdf-project-documentation`.

## PM

- Reads at start: `BOARD.md` (regenerate with `board`), `DASHBOARD.html` or `track list --open`, open handoffs, `PROJECT.md`.
- Only the PM puts work on `HOLD`, cancels or resumes it (`track stage`), changes a work field or a due date after creation (`track set`), and may close any issue. Only the PM creates, sends and closes a `PM-TC` handoff; closing the latest one is what makes the work `DONE` (`references/tracker.md`).
- Owns: `PROJECT.md` (scope, account aliases and connector mapping, naming rules,
  customer-held files, conventions), release approval, the plan in `10-Planning/`.
- Sends: `PM-TC`. Receives: `FC-PM`, proposals to `PROJECT.md` from any handoff.
- Watches: handoffs waiting longer than 3 days, role-addressed handoffs nobody accepted,
  work items whose latest state has not moved.
- NetSuite through AI: read only, PROD and Sandbox.

## What the AI may do in NetSuite

| Action | PROD | Sandbox |
|---|---|---|
| Read records, run SuiteQL, saved searches, reports | all roles | all roles |
| Create or update records (test data) | never | FC, TC, DEV |
| Deploy scripts, objects, configuration | never | TC, DEV |
| Production change | by people only, Gates 6 and 7 | - |

Before any write call through a connector: find the connector name in `PROJECT.md`
section 2 and confirm its row says it is not Production. Unknown connector or alias
means Production: stop and ask. Connector names that contain "Prod" are Production
regardless of what the user says in passing; confirm with the PM row in `PROJECT.md`.
