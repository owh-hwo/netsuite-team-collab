# Project setup interview (grill)

Used when `start` prints `STATE: NO_PROJECT`. The goal is a project folder the whole
team can use from day one: folder structure, `_claude/`, the user registered, the skill
copies in the project, and a `PROJECT.md` with real answers instead of `[TBD]`.

Style: the grill-me way. Ask ONE question at a time, in Thai, business-formal and plain.
Every question carries your recommended answer and a one-line reason, so the user can
reply "ตามที่แนะนำ". Read what `start` printed and look at the folder before asking;
never ask what the folder or the session already tells you. Resolve dependencies in
order: a later question may change or drop once an earlier one is answered.

Create nothing before the summary in step 3 is confirmed. If the user stops half way,
nothing has been written and the interview can start again.

## 1. Check before asking

From the `start` output:

| `start` says | Do |
|---|---|
| Home folder or disk root | Stop. Ask the user to open the AI inside the project folder. |
| `โฟลเดอร์ซิงก์: ไม่พบ` | Warn that teammates will not see this folder. Recommend moving it into the shared drive first; continue only if the user says it is a personal trial. |
| items exist, recommends `--adopt` | Existing project: adopt mode. Never move or rename anything. |
| folder empty, recommends `--new` | New project: standard iCE layout. |
| folder has `_claude/` from another system | Stop and ask the team lead (init refuses without `--force`). |

Also note which NetSuite connectors this session can see (tool names such as
`mcp__claude_ai_<Name>__...`). Use them only as suggestions; the user confirms which one
belongs to this project. Never call a connector during setup.

## 2. Questions, in this order

| # | Ask | Recommended answer | Feeds |
|---|---|---|---|
| 1 | New project or existing project folder | what `start` recommended | `init --new` / `--adopt` |
| 2 | Project name as the team will see it | the folder name | `--name`, PROJECT.md heading |
| 3 | Customer and scope in one or two sentences, and what is out of scope | none, ask | PROJECT.md 1 |
| 4 | Your display name, short code, roles in this project (FC TC DEV PM) | account name; initials; the person setting up is usually PM | `register` |
| 5 | NetSuite accounts: alias, Production or not, connector name in the AI | PROD = Production read-only, SB1 = Sandbox; suggest connectors seen in the session | PROJECT.md 2 |
| 6 | Naming prefix: `ice` (iCE product) or `xcust` (customer customization) | `xcust` for a customer project | PROJECT.md 5 |
| 7 | Work ID prefixes | REQ- GAP- CR- ISSUE- | PROJECT.md 4 |
| 8 | Where the Requirement Log is, or create it later | `30-Design/` (new) or the file found in the folder (adopt) | PROJECT.md 4 |
| 9 | Files the customer already holds that must never be overwritten | none for a new project; list candidates found (adopt) | PROJECT.md 6 |
| 10 | Skill packs to copy into the project: core always, dev (TC DEV), consult (FC PM slides) | `all` | `--skills` |
| 11 | Where the code Git repository is (outside the synced folder) | `[TBD]`, the TC fills `40-Build/GIT.md` later | GIT.md |

Skip a question when the answer is already known (for example the user named the project
in the request). Ask question 4 in three parts only if the user does not answer all three
at once. For question 5, an alias that the user cannot classify is treated as Production.

## 3. Confirm, then build

Show one summary of every answer, then ask once: "ยืนยันตามนี้หรือไม่". After yes:

```
$NS init --new --name "<name>" --skills <packs>        # or --adopt
$NS register --name "<name>" --code <CODE> --roles <roles>
$NS start
```

Then, as the PM (or for the PM), fill `_claude/PROJECT.md` sections 1, 2, 4, 5 and 6 in
place with the answers, each tagged `[<CODE> <date>]` and `[ยืนยัน]`; anything unknown
stays `[TBD]` or `[เปิด]`. Do not rewrite the whole file. Run `$NS scan` on it.

Finish by telling the user, in a few lines:

- the folder that was created and that teammates should open the AI in it and type
  "เริ่มงาน" (they will be asked name, code and roles);
- which skills are now in `.claude/skills` and `.agents/skills`, and that each person
  should still install the skills on their machine once (`git clone` +
  `install.py`, see `_claude/README_ทำงานร่วมกัน.md`);
- what is still `[TBD]` in PROJECT.md.

## 4. Updating the skill copies later

The PM runs `$NS skills` (same packs as before) after installing a newer version on
their machine, or `$NS skills --packs core,dev` to change the set. `$NS skills --list`
compares the project copies with the machine. Folders in `.claude/skills` that nsteam
did not create are never overwritten.
