# Work tracker and dashboard

The Requirement Log (Excel, a customer file) is the list of work. The tracker holds the
status of each item in that list, and the dashboard shows it on one page.

```
30-Design/<Requirement Log>.xlsx          list of work (REQ- GAP- CR-), written by the FC
_claude/tracker/<WORKID>/<CODE>@<machine>.jsonl   events of one person on one machine for one work ID, written only by nsteam
_claude/team-log/<CODE>@<machine>.jsonl   role changes of one person, written only by `register`
_claude/DASHBOARD.html                    generated page, internal, rebuilt on every change
```

## 1. Rules

- Change tracker data only through `track` commands. Never open a `.jsonl` file to edit
  it, never write it with a file tool, never edit `DASHBOARD.html`.
- A person's AI writes only that person's own file of the machine it runs on
  (`<CODE>@<machine>.jsonl`, the code from `TEAM.md`). It never edits, renames or deletes a file of somebody else, and never
  deletes a sync-conflict copy in `_claude/tracker/` (section 8).
- The row key is the work ID of the Requirement Log. `ISSUE-` remains a work ID prefix
  for standalone incidents. Do not invent work IDs.
- The script never writes the Requirement Log. Its Status column is updated by the FC,
  or by the AI when the user asks (as a new version if the customer holds the file).
- No passwords, tokens, keys, money or man-days in any tracker text. Every text is
  scanned before it is written: a line that looks like a secret is refused (exit code
  2, nothing written); money and man-day patterns print a warning. Reword and run again.
- Internal only. `_claude/` is never shown to the customer.

## 2. Storage: event files, folded on every read

Since 0.6.0 there is no file that several people write. Each work ID has a folder, and
in it one append-only file per person and machine (since 0.6.1):

```
_claude/tracker/REQ-001/SRP@k3m7qa2x.jsonl     SRP on one machine
_claude/tracker/REQ-001/SRP@p5w2n6yd.jsonl     SRP on a second machine
_claude/tracker/REQ-001/SRP.jsonl              written by 0.6.0: still read, never written again, never deleted
```

- `<machine>` is the machine ID: 8 characters of `a-z` and `2-7`, made at random on the
  first write and kept in `<state folder>/machine-id` (`~/.nsteam`, or
  `%LOCALAPPDATA%\nsteam` on Windows; per user, outside every synced folder;
  `NSTEAM_MACHINE_ID` overrides it). Do not copy that file to another machine.
- A machine writes only its own file. So a sync client that lets an incoming file
  replace a local one without keeping a "(1)" copy can no longer destroy what another
  machine of the same person wrote: the two machines never write the same file.
- A person code or work ID must be usable as a file name on Windows: not `CON`, `PRN`,
  `AUX`, `NUL`, `COM1` to `COM9`, `LPT1` to `LPT9` (any case, with or without an
  extension), no trailing dot or space, none of `<>:"/\|?*`. `register`, `track new`
  and every write refuse such a name.

Each line is one event, a JSON object:

```
{"v":1,"id":"<uuid4>","at":"2026-12-05T20:27:00+07:00","by":"SRP","machine":"k3m7qa2x","agent":"claude","work":"REQ-001","kind":"issue.add", ...}
```

| Field | Meaning |
|---|---|
| `v` | format version, 1 |
| `id` | UUID of the event. The same event (same `id`, same content) found in two files counts once |
| `at` | when: the real clock of the writer, ISO date and time to the second with its UTC offset. Shown to people and used for issue age and for the roles in force |
| `seq` | optional sort key, same format. Written only when the order must differ from `at`: the writer had read an event with a later time, or it is the 2nd, 3rd event of one command. Absent = same as `at` |
| `machine` | machine ID of the writer (0.6.1; information only) |
| `by` | person code of the writer. Must be the code the file is named after |
| `agent` | `claude`, `codex` or `unknown` |
| `work` | work ID. Must be the work ID of the folder |
| `kind` | what happened, see the table below; the rest of the object is its payload |

A line is never changed or removed after it was written. A correction is a new event.

| `kind` | Payload | Who may (checked by the command and again by the fold) |
|---|---|---|
| `work.create` | `title` `module` `type` `priority` `owner` `due` | any member |
| `work.set` | `set`: any of `title` `module` `type` `priority` `owner` `due` | PM |
| `work.note` | `text`, the latest progress note | any member |
| `issue.add` | `issue` (the ID), `type`, `title`, `detail`, `assignee`, `due`, `severity`, `source` | any member |
| `issue.update` | `ref`, `issue`, `set`: any of `title` `detail` `type` `severity` `assignee` `due` `source` `status` (`open` `doing` `blocked`) | any member |
| `issue.note` | `ref`, `issue`, `text` | any member |
| `issue.close` | `ref`, `issue`, `resolution` | assignee (the person, or a role the person holds), raiser, PM |
| `issue.reopen` | `ref`, `issue`, `text` (optional reason) | assignee, raiser, PM |
| `doc.add`, `doc.rm` | `path` from the project folder, `dtype` (`FS` `TD` `TEST` `REQ` `OTHER`), `label` | any member |
| `object.add`, `object.rm` | `object` (script ID, object ID, File Cabinet path), `otype`, `name`, `note` | any member |
| `stage.set` | `value`: `HOLD`, `CANCELLED` or `RESUME` | PM |

`ref` is the `id` of the `issue.add` event: an issue is identified by that, not by its
number, so later events follow the right issue whatever ID it is shown with.

How a write happens: take a lock on this machine (section 8), list the tracker folder
and the work folder, read every file of this person, add the line to the file of this
machine, write a temp file in the same folder, rename it over the own file. If any
listing or any file of this person cannot be read, the command stops ("ยังไม่บันทึก")
and no file is touched: a failed read never becomes an overwrite. Run it again later.

After the save, the page is rebuilt. These are two results: when the page cannot be
rebuilt, the command still ends with exit code 0, prints `บันทึกแล้ว <ID>` and a page
warning. Then run only `dashboard`. Never run the same command again: it would save
the same thing twice. As a guard, `track issue add` refuses an issue with the same type
and title that this machine added within the last 2 minutes (`มี Issue นี้แล้ว: <ID>`);
`--force` adds it anyway.

How every read happens (the fold), in `start`, `track show`, `track list`, `track issue
list`, `dashboard` and before every write:

1. Read every `*.jsonl` in the folder of the work ID: every machine's file, files of
   0.6.0, and sync-conflict copies, nested ones included (`SRP@k3m7qa2x (1).jsonl`,
   `SRP@k3m7qa2x (1) (2).jsonl`, `SRP-DESKTOP-AB12CD.jsonl`, and the files of a
   duplicated folder `REQ-001 (1)/` or `REQ-001 (1) (1)/`).
2. Drop an event whose `id` AND content were already seen. The same `id` with
   different content is not a duplicate: every version stays in its file, the fold
   uses the one with the earliest time (same time: the one whose text sorts first),
   records the others in the history as `duplicate-id`, and warns with file and line.
3. Sort by (`seq`, or `at` when there is no `seq`, as a moment in time; then `by`;
   then `id`) and apply in that order.

So the result is the same on every machine that has the same files, whatever order
they arrived in, and a conflict copy merges itself. There is no merge command.

- Two people change the same field: the later event wins (same second: the person
  code, then the event id, decides). The history shows both changes.
- A new event never sorts before any event its writer had read for that work ID, so
  an answer always comes after what it answers, also when clocks differ. Only `seq`
  moves for that; `at` stays the real time. A warning appears when an event is more
  than 5 minutes ahead of the clock of the reading machine, or when `seq` is more than
  5 minutes ahead of `at` (also printed by the command that wrote it). Edits made on
  two machines that had not synced are ordered by their clocks: keep clocks automatic.
- Bad data is skipped, never fatal. A line that cannot be parsed (for example a last
  line that was cut off), or whose fields have the wrong type (a list where text is
  expected), is skipped alone and named with file and line number. A file that
  cannot be read is skipped by name; the other files still count. The next append to a
  file with a cut-off last line starts on a new line and leaves the bad line as it is.
- An event that is not allowed is ignored by the fold and named in a warning: a
  `work.set` or `stage.set` by somebody without the PM role in `TEAM.md`, a close or
  reopen by somebody without that right, an event whose `by` is not the owner of the
  file, an event for another work ID, an event for an issue that is in no readable
  file.
- Membership and roles (0.6.3). Both are judged as of the time of the event (`at`),
  from the register events only:
  - A person code belongs for ever to the FIRST email that registered it, also after
    that person left or changed to another code. `register` refuses a code that
    another email ever held. A register event of another email for the code (written
    offline, or by 0.6.2) is ignored by the fold and named in a warning. So the role
    history of a code is the history of one person: a PM role given to "the same code"
    of somebody else certifies nothing.
  - For a code that has register events, membership and roles come ONLY from those
    events. A row of `TEAM.md` or of a sync copy never overrides them, whatever order
    the files sync in, and a leave event wins over any row.
  - What a member wrote while a member counts and stays counted after the person
    leaves or changes code. What is written under a code after its owner left does not
    count (the commands refuse it as soon as the leave has arrived; an event written
    before that on a machine that had not synced is left out when the leave arrives,
    with a warning).
  - An event dated before the first registration of its code (a clock that is behind)
    counts as written by a member without roles.
  - Rows of `TEAM.md` and its copies count only for a code with no register event that
    names a person (registered before 0.6.2, or put in by hand). Such a code follows
    the old rule: membership as `TEAM.md` says now, its roles for all time.
  - A sync copy of `TEAM.md`, or a log file, that cannot be read means membership is
    not confirmed: the page and `TEAM.md` are kept as they are (see below). The same
    holds when `_claude/` itself cannot be listed (0.6.4): nobody can then say whether
    a copy with more members lies there. `dashboard --accept-empty` publishes anyway.
  - The team fold (0.6.2). The record of membership is the register events. `register`
    appends a line
    `{"v":1,"at":...,"code":...,"email":...,"name":...,"since":...,"roles":[new],"prev":[old]}`
    to the person's OWN file `_claude/team-log/<CODE>@<machine>.jsonl`, the same rule
    as the tracker: nobody writes a file of somebody else, so two people who register
    at the same moment cannot lose each other. The latest event of an email says who
    that person is now (`"left":true`, written by `register --leave`, ends it).
    Two programs of one person on one machine (Claude and Codex) take turns through
    the lock of the machine, so both lines are kept.
  - `TEAM.md` is a view. `register` and `start` rebuild it under a lock of this
    machine: the row of everybody who has a register event is written from the events;
    every other row (registered before 0.6.2, or put in by hand) and every other line
    is kept as it is and is never dropped. Rows in a sync copy `TEAM (1).md` are read
    as well. The view is NOT rewritten when the fold cannot be confirmed (a log file,
    `TEAM.md` or a sync copy of it cannot be read, or `TEAM.md` is missing in a project
    that already has handoffs, tracker data or register events). At its end the view
    carries a copy of the register events (code, a mark of the person made from the
    email, moment, roles after and before, left; never the email itself) between
    `<!-- nsteam:team-log:begin ... -->` and `<!-- nsteam:team-log:end -->`. The copy
    counts like the log lines it was made from, so a `TEAM.md` that syncs in before
    the log files already says who owns a code, who left and when a role was given
    (0.6.3): a member who left is not brought back by a log that is still on its way.
  - When the register event cannot be written, `register` ends with 1, says so, and
    changes nothing. Running it again writes everything. When only the view cannot be
    written, the registration stands (exit 0, a warning) and the next `start` or
    `register` brings `TEAM.md` in line.
  - For a moment before a recorded change, the roles recorded as in force then apply.
    A role counts for what is written AFTER the moment it was given: in the very second
    of a change only the roles held both before and after apply (the first
    registration of a person is the exception). So a role given later never makes an
    older, rejected event valid: PM rights have no retroactive effect. A role taken
    away later does not undo what its holder did while having it. `register` waits for
    the next second before it ends when roles changed.
  - A row with no register event (before 0.6.1, or written by hand) has no history
    and is judged by `TEAM.md` as it is now, for all time. Change roles with
    `register`; a hand edit of a row that has register events is written back.
  - When membership cannot be confirmed (see above), the events of people who cannot
    be confirmed are left out, a warning says so, and no page is published (section 8).
  The same rule decides whether the author of a `PM-TC` handoff was a PM when it was
  sent.
- Warnings are shown by `dashboard`, `track show`, `track list`, on top of the page and
  by `start` (the first 5 and how many more).
- A file `_claude/tracker/<WORKID>.json` is the 0.5.x format. It is reported as not
  supported and ignored; nothing is migrated. Record that work ID again with `track new`.

Issue IDs are `<WORKID>-<CODE>-<NN>`, for example `REQ-001-SRP-01`: NN is the next
number of that person for that work ID, counted over all files of that person,
every machine and every conflict copy included. Two people can never take the same
ID. The only collision left is one person adding issues on two machines that had not
synced: the fold then keeps both issues, shows the later one with a letter
(`REQ-001-SRP-03b`; after `z` come `bb`, `bc` and so on; `a`, `i`, `l`, `o` are not
used) and warns. Nothing is lost; every ID the page shows works in the commands. Use
the ID as shown from then on.

## 3. Stage model

| No. | Stage key | Shown as | Done by | Starts when |
|---|---|---|---|---|
| 1 | `FC_SPEC` | Functional Spec | FC | no gate handoff yet |
| 2 | `TC_DESIGN` | Technical Design | TC | `FC-TC` sent |
| 3 | `DEV_BUILD` | พัฒนา | DEV | `TC-DEV` sent |
| 4 | `TC_REVIEW` | Review | TC | `DEV-TC` sent |
| 5 | `FC_TEST` | ทดสอบ | FC | `DEV-FC` sent |
| 5 | `DEV_FIX` | แก้ไขจากผลทดสอบ | DEV | `FC-DEV` sent (stays at step 5: still Gate 5) |
| 6 | `RELEASE` | อนุมัติ Release | PM | `FC-PM` sent |
| 7 | `DEPLOY` | Deploy | TC | `PM-TC` sent |
| 8 | `DONE` | เสร็จ | - | the latest `PM-TC` handoff is closed, by an author who is PM |
| - | `HOLD`, `CANCELLED` | พักงาน, ยกเลิก | - | set by the PM with `track stage` |

Position 5 is called "ทดสอบและแก้ไข" on the page; its cell shows the `FC_TEST` and
`DEV_FIX` counts apart.

- The stage is DERIVED on every read and stored nowhere. It is the stage of the latest
  gate handoff of the work ID. `GENERAL` and reply files do not move it. A handoff
  command writes nothing into the tracker; it only rebuilds the page.
- Nobody sets a stage by hand, with two exceptions that belong to the PM: `track stage
  <WORKID> --set HOLD` and `--set CANCELLED`. They stay until the PM runs `--set
  resume`, which hands the work back to its handoffs. There is no manual `DONE`.
- Latest means last sent, not last named. `handoff send` writes the moment of sending
  into the `วันที่` line of the file, to the second and (0.6.1) with the UTC offset of
  the sender: `2026-12-05 16:00:00 +07:00`. `handoff close` writes the `ปิดเมื่อ` line
  the same way. A line without an offset (a file written before 0.6.1) is read in the
  project time zone: `"timezone"` in `_claude/nsteam.json`, `+07:00` when it is not
  set (`init` writes it; change it only if the team's old files were written in
  another zone). Times are shown as the sender's clock had them; the order goes by the
  real moment. Ordering rule, used for the stage, the page, BOARD.md and replies alike:
  1. the moment sent (the time in the file name only for an old file whose date line
     has no time);
  2. within the same second, the kind: gate handoffs in pipeline order (`FC-TC`,
     `TC-DEV`, `DEV-TC`, `DEV-FC`, `FC-DEV`, `FC-PM`, `PM-TC`), then `GENERAL`, then
     reply files;
  3. a stable key: sender, receiver, work ID and topic without regard to case, then
     the exact file name.
- DONE rule: DONE is shown only when it is certain. All of these must hold:
  - the latest gate handoff of the work ID is a `PM-TC`, and it is the LATEST `PM-TC`
    (an earlier round that was closed says nothing once a newer round exists);
  - that handoff is closed, and the file records when (the line `ปิดเมื่อ`). The time
    a file was last changed is never used;
  - its author had the PM role when it was sent.
  The DONE date is that close time. Reopening the handoff takes `DONE` away at the
  next read. `DONE` is NOT certified, the work shows `DEPLOY` with the note
  "ยังไม่รับรองว่า เสร็จ", and a warning names the work ID and the files, when:
  - two `PM-TC` handoffs of the work ID carry the same moment sent;
  - a `PM-TC` that is as new or newer was left out because its author had no PM role
    (the latest round cannot be identified);
  - a handoff file of the work ID could not be read, has no type line, a type that is
    cut off (`PM-`) or unknown, a date line that is no time (or a time that cannot be
    converted), or a name that cannot be parsed but contains the work ID (it may be a
    newer round; such a file is never skipped as if it were not there);
  - the closed latest `PM-TC` has no readable close time, or one that lies before the
    time it was sent. The PM reopens it (`handoff close <file> --status รับแล้ว`) and
    closes it again;
  - the author did not have the PM role at the moment of closing as well as at the
    moment of sending, judged from the role history (0.6.2) of the PERSON the code
    belongs to (0.6.3). A PM who lost the role or left the team and then closed from a
    machine that had not synced certifies nothing, also when somebody else has tried to
    register the same code as PM in between;
  - the person code of the sender or of the closer (the close line names the closer)
    was claimed by more than one email (0.6.4): a second registration of the code in
    the register log, whatever the order the files synced in, or a row of `TEAM.md` of
    another person with the code. A handoff file carries a code, not a person: two
    people who registered `SAM` before their machines synced can send and close each
    other's handoffs, and nobody can say afterwards who did. Every `PM-TC` of that
    code is affected, whenever it was sent. The warning names the work ID and the
    code. The way out: the real PM registers under a new code (`register --code`)
    and sends and closes a new `PM-TC` round;
  - the time zone of the project cannot be read (`_claude/nsteam.json` is there but
    cannot be read or parsed, or its `timezone` is not a UTC offset) AND a handoff of
    the work ID, or the close time, carries no offset of its own (0.6.2). A missing
    `nsteam.json`, or one without `timezone`, is the documented default `+07:00`.
  In the first two cases the PM sends a new `PM-TC` round and closes it. With no gate
  handoff, the work is never `DONE`. Work that will not be finished is `CANCELLED`.
- Only a PM creates, sends, closes or reopens a `PM-TC` handoff: `handoff new`,
  `handoff send` and `handoff close` refuse otherwise, also for the author. A `PM-TC`
  file whose author had no PM role when it was sent (hand copy, or `TEAM.md` edited
  by hand) is left out of the stage and named in a warning; when it is the newest
  round, `DONE` is not certified either (see the DONE rule).
- Holder: the receiving role while the handoff waits, the person who replied `รับแล้ว`
  once accepted, the author when the receiver reported it finished, and the person who
  accepted it after the handoff is closed. `HOLD` keeps the holder the handoffs give.
- A stage is a position, not an approval. The Governance gates are still passed by
  people. The page says for each earlier position whether a handoff of it is on file
  ("มี Handoff") or not ("ไม่พบ Handoff": the work skipped it). Position 1 counts as
  on file once the `FC-TC` handoff exists, position 8 once the DONE rule holds.

## 4. Commands

| Command | Who | Notes |
|---|---|---|
| `track new <WORKID> --title "<t>" [--module --type --priority --owner --due]` | any member | from a Requirement Log row. Refused when the work ID is already tracked |
| `track set <WORKID> [--title --module --type --priority --owner --due]` | PM | `--due -` clears the date |
| `track stage <WORKID> --set HOLD\|CANCELLED\|resume` | PM | every other stage comes from handoffs |
| `track note <WORKID> "<text>"` | any member | latest progress, kept in history |
| `track show <WORKID>`, `track list [--open] [--mine]` | anyone | read only |
| `track sync` | anyone | writes no tracker data. Names the work IDs that have handoffs but are not tracked, and rebuilds the page |
| `track issue add <WORKID> --type bug\|question\|task\|risk --title "<t>" [--detail --assignee <CODE or role> --severity --due --source "<where it came from>" --force]` | any member | prints the new ID, for example `REQ-012-SRP-03`. Refuses a repeat within 2 minutes unless `--force` |
| `track issue update <ISSUE-ID> [--status open\|doing\|blocked --note --assignee --severity --type --due --title --detail --source]` | any member | not for a closed issue's status: reopen it first |
| `track issue close <ISSUE-ID> --resolution "<result>"` | assignee (person, or a role the user holds), raiser, PM | |
| `track issue reopen <ISSUE-ID> [--note "<why>"]` | assignee, raiser, PM | |
| `track issue list [--mine] [--work <WORKID>] [--all]` | anyone | overdue first |
| `track object add <WORKID> --id <id> [--kind script\|deployment\|field\|record\|list\|role\|workflow\|search\|form\|file\|other --name --note]`, `track object rm <WORKID> --id <id>` | any member | same ID again updates the entry |
| `track doc add <WORKID> --path "<path from the project folder>" [--kind --label]`, `track doc rm <WORKID> --path "<path>"` | any member | kind is guessed from the name when omitted; the real file is never touched |
| `dashboard [--accept-empty]` | anyone | rebuilds the page; also runs after every command above that changes something, and in `start`. `--accept-empty` only when tracked work was really removed |

Removed in 0.6.0: `track merge` (nothing to merge), `track set --stage` and `--holder`
(the stage is derived; use `track stage`).

Issue types: `bug` a defect found in testing (an `FC-DEV` handoff, or a FAIL row in the
Unit Test Result workbook of `netsuite-ice-dev-standard`) | `question` an open question
or a decision someone has to make | `task` a task or a spike | `risk` a known issue or
an accepted risk (the Known Issue list of the evidence workbook belongs here).

When a command refuses for lack of permission, tell the user who can do it (the PM, the
assignee, the raiser). Do not use another person's identity and do not edit a file.

## 5. Daily use

- `start` prints one line: the user's open issues, how many are overdue, how many work
  items they hold. It warns when a handoff exists for a work ID that is not tracked.
  Tell the user both.
- Sending an `FC-DEV` handoff: also add each defect as a `bug` issue with the handoff
  file name as `--source`. Receiving `DEV-FC`: add each FAIL and Known Issue the
  developer listed (`bug`, `risk`).
- Finishing something: `track issue update <ID> --note "<result>"`, then close it if
  the user is the assignee, the raiser or the PM; otherwise leave it open and say who
  closes it.
- New script, deployment, custom field or record: `track object add` with the real ID.
  New released document version: `track doc add` the new file and `track doc rm` the
  old path (the page flags a link when a later `VxxRyy` exists in the same folder).
- Working on two machines: let the sync client finish before the first `track` command
  on the other machine. If it did not, nothing breaks as long as the client keeps both
  files; see the limits in section 8.

## 6. Backfill of an existing project

For a project that already has handoffs when the tracker arrives.

1. `track sync` (or the top of the page) lists the work IDs that have handoffs but are
   not tracked.
2. For each one read the Requirement Log row and run `track new <WORKID> --title ...
   --module ... --type ... --priority ... --owner ...`. Any member may do this. The
   stage and holder are there at once, from the handoffs.
3. Collect candidate issues. Read, for each work ID:
   - the latest gate handoff, section "งานค้างและขั้นต่อไป" (each line with an owner is a
     candidate `task`; a line waiting for an approval or an answer is a `question`),
   - unticked checklist items of open handoffs, and ticked items that still say
     `[TBD]`, `[รออนุมัติ]` or `[สมมติฐาน]`,
   - section "คำถามถึงผู้รับ" of handoffs without an answer (`question`),
   - `[เปิด]` and `[TBD]` lines of `DECISIONS-FUNC.md`, `DECISIONS-TECH.md` and
     `PROJECT.md` that name the work ID,
   - accepted limitations written in a design or a handoff (`risk`),
   - FAIL and Known Issue rows of the evidence workbook (`bug`, `risk`).
4. Show the user the list as a table: proposed type, title, assignee, due date, source.
   Add nothing before the user agrees. Drop what is already done.
5. `track issue add` for each agreed line. Put the original reference in the title
   (for example `S-01: ...`) and where it came from in `--source`. Do not copy the same
   point twice when a handoff and a DECISIONS file both mention it.
6. `track object add` for script and object IDs already decided (DECISIONS-TECH section
   3), `track doc add` for the latest Functional Spec, Technical Design and evidence.
7. `track show <WORKID>` and tell the user to open `_claude/DASHBOARD.html`.

## 7. Dashboard

- One HTML file with inline CSS and JavaScript and the data embedded as JSON
  (`schema` 3: `project`, `stages`, `steps`, `team`, `works`, `trend`, `untracked`,
  `broken`, `problems`, `warnings`, `notes`). `notes` holds sync notes where nothing is
  missing, such as an issue number used twice and given a letter; the page shows them in
  a grey box apart from `warnings`, and the CLI prints them as `หมายเหตุ:`. Temp files
  `.<name>.nsteam-tmp*` left by a killed write are removed by the next successful write
  of that file once they are older than 10 minutes. No network request of any kind, no
  web fonts, no library: the charts are inline SVG drawn by the page script. Open it by
  double-click from the synced folder on the machine (Finder or File Explorer). The
  Drive website shows the source text, not the page.
- Derived, read-only fields for the graphics (0.7.0). They change nothing in the
  tracker and follow from the same fold:
  - `trend`: `asof` (the day the page was built, from `NSTEAM_NOW`), `weeks` (8 windows
    of 7 days that end on `asof`, oldest first, each with `from`, `to`, `opened`,
    `closed`), `open_asof` and `open_7d_ago`. They are read from the history of each
    issue (`closes` per issue: every close that took effect, with the time it was
    opened again), not from its present state:
    - `opened`: issues raised in the window.
    - `closed`: issues closed in the window, whatever happened to them later. An issue
      that was opened again and closed again counts again in the window of the new
      close. Two closes of one issue inside one window count once, so the number is
      the number of rows the window's list shows (`#issues?cfrom=...&cto=...&closed=1`
      lists every issue with a close in the window, also one that is open again).
    - `open_7d_ago`: issues that existed and were open at the end of the day 7 days
      before `asof`. A reopened issue is open from the day it was reopened.
  - `stage_log` per work: the stays in order, each with `stage`, `pos`, `from`, `to`,
    `days`. The dates are the dates the handoffs were sent (`DONE`: the date the PM
    closed the last PM-TC; `HOLD` and `CANCELLED`: the date the PM set it). The last
    entry has no `to` and no `days`: the page counts those days from the reader's date.
    Days on hold are a stay of their own and never count into a stage: when the PM
    lets the work go on, the stage the handoffs give starts a new stay on that day
    (the same stage as before the hold shows as a second round). A handoff sent while
    the work is on hold starts no stay until then.
  - The same files and the same `NSTEAM_NOW` always give the same data.
    `build_dashboard_data(proj, asof=...)` pins the day, which `tools/pilot.py check`
    uses to compare a page with a fresh fold. Because `trend` ends on the build day,
    the first build on a new day rewrites the page.
- Four views and a work view, chosen by the part of the address after `#`, so the
  page works from `file://`, the browser's back and forward work, and a link opens a
  view with its filter:
  - `#overview` (default), `#works`, `#issues`, `#team`, `#REQ-012` (one work item;
    `#w-REQ-012` of older links still opens it).
  - Filters ride in the address, for example `#issues?type=bug&due=overdue`,
    `#issues?assignee=TEE&group=work`, `#works?stage=3`, `#works?view=board`,
    `#works?f=over&sort=-due`, `#overview?todo=wait&all=1`. Issue keys: `type`,
    `status`, `assignee`, `work`, `severity`, `due` (`overdue`, `week`, `later`,
    `none`), `q`, `closed`, `group` (`work`, `assignee`), `from` and `to` (raised
    between), `cfrom` and `cto` (closed between). Work keys: `view`, `stage` (1 to 8,
    `HOLD`, `CANCELLED`), `holder`, `f` (`active`, `over`, `wait`, `blocked`, `open`),
    `sort` (`id`, `stage`, `holder`, `due`, `issues`; a leading `-` reverses).
  - The tabs are links, the open one carries `aria-current="page"`. Every change of
    view moves the focus to the heading of the view. A filter changed inside a view
    updates the address without a new history step and without redrawing the view.
    Only the open view is in the document.
- Overview, top to bottom: what the page could not read | five figures (tracked work,
  open issues with the change against 7 days before the build, overdue issues, waiting
  handoffs, done) | "ต้องตามวันนี้" (5 rows, "ดูทั้งหมด" adds the rest) | work per stage |
  issues opened and closed per week | open issues by type and due date | open issues
  per person. Every figure and every chart mark is a link to the work or issue view
  with the matching filter. A total of 0 opens that list empty, with a line that says
  so, names the filter and offers a button back; it never falls back to showing
  everything (a person or work ID without issues stays a filter). A due-date filter
  lists open issues only, also when closed issues are shown. A weekly column of 0 is
  no link and no tab stop; its number is on the chart and in the chart's table. After
  every change of view the focus is on the heading of the view.
- "ต้องตามวันนี้" lists overdue issues and work, blocked issues, what is due today,
  handoffs nobody has accepted and handoffs waiting for their author to close. Each row
  gives the ID, what has to be done, whom to chase and the days waiting or overdue.
  When the item sits with a role, the row says "รอคนรับจาก DEV" and names the members
  who hold that role.
- Works view: a table (default) or a board, by a toggle. The choice is kept in
  localStorage where the browser allows it and always in the address. Table: one row
  per work with the 8-step strip, sort by column, filter by list, stage and holder,
  100 rows at a time. Board: 8 columns, one per step, at most 8 cards each, then
  "อีก N งาน", which opens the table filtered to that step. The remembered board is
  for the plain `#works` only: an address with a filter (`f`, `stage`, `holder`) and
  no `view=` opens the table, so every figure and chart mark that leads to the works
  view shows exactly the rows it counted. `view=board` with a filter applies the
  filter to the board, the stage filter included. An overdue card has an
  amber left edge and an amber due line ("ส่ง 10 พ.ย. 69 | เกิน 12 วัน"), no filled block. Below about 900 px only
  the table is offered. `HOLD` and `CANCELLED` are a line under the board.
- Work view: header (ID, title, stage, holder, due with days left or overdue, module,
  type, priority) | the stage timeline from `stage_log`: one row per step, a bar per
  stay that starts on the entry date and is as long as the days spent there (the
  open stay runs to today, a 0-day stay keeps a minimum width, steps not reached
  say "ยังไม่ถึง" and have no bar), with "ดูเป็นตาราง" | issues of the work with open, overdue and closed counts |
  handoffs, newest first, with links | documents and objects | history, the latest 20
  and "ดูเพิ่ม". "พิมพ์งานนี้" prints this view alone: a one-work status report.
- Issue view: the filters, a one-row bar of the filtered open issues by due date (each
  part filters), then the table, optionally grouped by work or by assignee with a
  count and a small bar by type per group. "ครบกำหนดภายใน 7 วัน" means due today up to
  7 days ahead. Due filters never include closed issues. The result line gives "พบ"
  (rows that match) and "แสดงแล้ว" (rows in the table now) apart.
- Team view: one card per person (roles, work held, open issues with a bar by type,
  overdue, handoffs waiting for them), then one card per role for what was sent to a
  role and not taken yet. Most overdue first. The name opens that person's issues.
- Dates are shown as `10 พ.ย. 69` (day, short Thai month, 2-digit Buddhist year; week
  labels `2 พ.ย.`) by one formatter that reads the ISO text and uses no locale data.
  The ISO date is in `title` and `datetime`; data, addresses, sort and filters stay ISO.
- Charts: blue, teal, amber and grey from the iCE set; the four issue types are one
  blue ramp and keep their shapes. No red, no pie or donut, no dark mode. Every chart
  prints its numbers, has a one-sentence summary and "ดูเป็นตาราง".
- Coverage: work and issue totals count tracked work only. "Handoff รอรับ" and the
  chase list count every readable handoff that names a work ID: tracked work, work IDs
  not tracked yet (row marked "ยังไม่ถูกติดตาม") and work IDs whose tracker folder
  could not be read (row marked "อ่านข้อมูลติดตามไม่ได้"). The page does not read the
  Requirement Log, and says so.
- The page shows what the files say at the moment it is built. There is no saved
  stage that could lag behind: a work whose `DONE` cannot be certified says why.
- Overdue and "days in the current step" are computed from the date of the machine
  that opens the page, and again when the page comes back into view on a later day.
  The weekly chart and the 7-day change are as of the build day, and say so.
- Printing prints the open view with every row that matches, not only the loaded
  ones. "พิมพ์ทุกส่วน" on the overview prints the four views, each from a new page.
  A4 landscape.
- A handoff command prints the handoff result first. If the page then fails, that is a
  separate line (`DASHBOARD: สร้างหน้าไม่สำเร็จ ...`) which says the handoff went
  through: do not send it again, run `dashboard` later.
- Document links are relative (`../40-Build/...`), percent-encoded, and work on macOS
  and Windows as long as the page stays in `_claude/` of the synced project folder.
- `tools/synth.py <folder>` builds a synthetic project (100 work IDs, 500 issues,
  8 weeks) for looking at the page. It writes only inside the folder it is given.

## 8. Sync safety and limits

- Across machines there is no lock and none is needed: nobody writes a file that
  another person writes. What two people do at the same time lands in two files.
- On one machine, the same person can run two commands at once (Claude and Codex, or
  two terminals), and both append to the same own file. A lock on that machine makes
  them take turns. It covers only "read own file, append, rename", so it is held for
  a moment.
  - It is a lock of the operating system on an open file (0.6.1): `flock` on macOS
    and Linux, `msvcrt.locking` on Windows. The system gives it back the moment the
    process that holds it ends, however it ends. There is no owner record, no age and
    no breaking of a lock: a lock is held exactly as long as its holder runs.
  - The lock files are empty files in ONE fixed local folder per user (0.6.3):
    `<state folder>/locks`. The state folder (0.6.4) is `~/.nsteam` on macOS and Linux,
    `%LOCALAPPDATA%\nsteam` on Windows, or `NSTEAM_STATE_DIR`; the machine ID lies in
    the same folder, so a sandbox needs ONE writable path. The folder does not depend on `TMPDIR`
    or the temp folder: Claude and Codex of one person are started with different temp
    folders, and with 0.6.2 each took a lock of its own. The same folder holds every
    lock: tracker files, the page, `TEAM.md` and the register log. The files are named
    by a hash of project path, work ID and person code. They stay there; they are never
    deleted or renamed.
  - `NSTEAM_LOCK_DIR` moves the folder (every program of the user on that machine must
    then be given the same value). It must be an absolute path, outside the
    project AND outside the whole synced folder the project lives in (a folder next
    to the project in the same Drive is refused), and not in any other synced folder.
    Anything else is refused with nothing written. The default folder is judged the
    same way.
  - Synced folders (0.6.2) are told by the name of a part of the real path, whatever
    its case, after symlinks are resolved: `Google Drive`, `GoogleDrive-<account>`,
    `My Drive`, `Shared drives`, `CloudStorage`, `OneDrive...`, `Dropbox`,
    `iCloud Drive`, `Mobile Documents`, `SharePoint`.
- The machine ID (0.6.2). `<state folder>/machine-id` holds the ID, the name of the
  computer (`host=...`) and a hash of its hardware identifier (`fp=...`, 0.6.4).
  - On Windows, 0.6.3 kept the file in `%USERPROFILE%\.nsteam`. The first command of
    0.6.4 that needs the ID takes it over into `%LOCALAPPDATA%\nsteam` unchanged (the
    event files of the machine stay its own), renames the old file to
    `machine-id.moved-to-localappdata` and says so.
  - The folder must not be synced (same detector): the command stops and says to set
    `NSTEAM_STATE_DIR` to an absolute local folder.
  - First creation is all or nothing: a temp file is written and flushed, then given
    the real name without replacing a file that is there. An empty or unusable file
    (left by a command that died; no event was ever written with it) is put aside as
    `machine-id.unusable-...`, a new ID is made, and a warning says so.
  - The file belongs to one computer, and the hardware says which (0.6.4). The
    identifier is read with the standard library: `IOPlatformUUID` from
    `ioreg -rd1 -c IOPlatformExpertDevice` on macOS, `MachineGuid` under
    `HKLM\SOFTWARE\Microsoft\Cryptography` (`winreg`) on Windows, `/etc/machine-id` on
    Linux. Only a SHA-256 hash of it (32 hex characters) is stored. When the stored
    hash is not that of this computer, nothing is written until the user says which
    it is. A home or state folder copied from another machine: delete `machine-id`,
    this machine gets its own ID. The same machine (repaired, system installed
    again): run once with `NSTEAM_HOST_CONFIRM=1`. The computer name plays no part
    then: `mac`, `mac.local` and `mac-2` with one fingerprint are one machine, and a
    copy on a computer with the same name is still noticed. Read commands still work.
  - Fallback. When the identifier cannot be read (or the file is from 0.6.3 and has
    none yet), the FULL computer name decides, compared exactly after case-folding:
    `OFFICE-01` is not `OFFICE-02`, `office-01` is not `office-01.branch` (0.6.3 let
    a missing domain through). A warning says that the stronger check is not there.
    A file of 0.6.3 gets the hash added the first time the name matches.
  - Codex (0.6.4). Its default sandbox (`workspace-write`) lets it write the project
    and the temp folder only, so the state folder cannot be written and every tracker
    write stops at the lock. `start`, when the agent is Codex, tries the state folder
    (and the lock folder when `NSTEAM_LOCK_DIR` moved it) first. When it cannot write,
    it prints `STATE: CODEX_SETUP`, what to do, and the exact text for
    `~/.codex/config.toml` with the absolute path of this machine, then exits with 1:
    `[sandbox_workspace_write]` and `writable_roots = ["/Users/<name>/.nsteam"]`
    (Windows: `writable_roots = ['C:\Users\<name>\AppData\Local\nsteam']`, a TOML
    literal string). The user creates the folder, adds the block (or adds the path to
    an existing `writable_roots`), and starts a new Codex session. The tool never
    edits `config.toml`. A write that is refused for lack of permission under Codex
    ends with the same text, and `install.py` prints it after installing for Codex.
- A writer remembers what the first reading of the command saw. When the tracker
  folder, the folder of the work ID or a file of the writer was there and is gone under
  the lock, the command stops and writes nothing: a folder that a sync client moved
  away for a moment is not a new work item (0.6.2).
  - The lock covers "list the folders, read the own files, append, rename".
  - A command waits up to 15 seconds (`NSTEAM_LOCK_WAIT`), then stops with a message
    and writes nothing: run it again. `NSTEAM_LOCK_STALE` no longer exists.
- The page has a lock of its own on the machine. Under it everything is read again
  from disk, the page is built and put in place, so the page written last is never an
  older picture. NO page is written, the existing page stays, the command says so, and
  the data that was appended is safe, when
  - that lock cannot be taken, or `_claude/tracker/` cannot be listed;
  - membership cannot be confirmed (`TEAM.md` missing or unreadable, a sync copy of
    it or a register log unreadable): the issues of everybody who cannot be confirmed
    would vanish;
  - the handoffs cannot be confirmed (0.6.3): `_claude/handoff/` is missing or cannot
    be listed (`init` creates it, so it is only ever gone for a moment) in a project
    that has had handoffs. The signs of that, in this order: the existing page shows
    at least one handoff, or is there but cannot be read; `_claude/BOARD.md` names a
    handoff file, or is there but cannot be read; the tracker names a handoff file
    (source, detail or note of an issue, a document path). Without any of these signs
    the page is written;
  - the new page would show no work ID, or no issue, although the existing page shows
    some (issues are never deleted, so this means files have not arrived);
  - the existing page cannot be read AND the new page would show no work ID or no
    issue, unless everything was read without a gap and `_claude/tracker/` is there.
  `dashboard --accept-empty` when the work really is gone. Run `dashboard` later.
- A work folder that exists but cannot be listed or looked at is shown as unreadable
  ("อ่านข้อมูลติดตามไม่ได้"), never as "not tracked yet"; its handoffs stay in the queue.
- Handoff age is whole 24-hour days between the moment sent (stamp with its UTC
  offset) and now, in the commands and in the page. Ten seconds are 0 days whatever
  the two calendars say; "waiting more than 3 days" starts after 96 hours.
- The page is a picture of the files that had arrived on the machine that built it,
  at the time it was built; it says so in its header and footer. `start` rebuilds it
  whenever what the local files say differs from the page (it compares content, not
  file times: a file that syncs in late keeps the time it was written elsewhere). The page is written through a temp file and a rename, and only
  when something other than its time stamp changed.
- Sync-conflict copies in `_claude/tracker/` (`SRP@k3m7qa2x (1).jsonl`, a folder
  `REQ-001 (1)`) and files of 0.6.0 (`SRP.jsonl`) are data. They are read and counted like any
  other file. `start` and `dashboard` mention how many exist, for information. Never
  delete, rename or edit them; there is nothing to do.
- Conflict copies of `DASHBOARD.html` carry nothing of their own: `dashboard`, `start`
  and any tracker change delete them and rebuild the page. Only a name that is
  certainly such a copy is deleted, matched as a whole and only with the extension
  `.html`: `DASHBOARD (N).html` with digits only, repeated as in
  `DASHBOARD (1) (2).html`, and `DASHBOARD-DESKTOP-AB12CD.html`. Any other file is
  never touched: `DASHBOARD (1).htm`, `DASHBOARD (conflict budget).html`,
  `DASHBOARD-budget (1).html`, `DASHBOARD_old.html`. These are the only files a command
  deletes.

Known limits:

1. Files of 0.6.0. `<CODE>.jsonl` was written by every machine of a person. What a
   sync client overwrote there before the upgrade cannot be recovered. From 0.6.1 on
   that file is only read. Every machine of the team must run 0.6.1 before the team
   works together: a machine still on 0.6.0 goes on writing the old file, and does not
   know `seq` or the offset in handoff times.
2. A file that has not arrived yet is not counted yet. The page shows what is on the
   machine that built it; a page that syncs in from another machine can be older than
   the local data until `start` or `dashboard` runs.
3. Clocks. Edits of the same field made on two machines that had not synced are
   ordered by their clocks; the machine whose clock is ahead wins although the other
   edit was made later. Both stay in the history. A difference of more than 5 minutes
   from the reading machine's clock is reported; a smaller one is not.
4. Permissions are rules in the commands and in the fold, not file-system protection.
   The register events are written by each person for themselves, so they are as
   trustworthy as the team is. A row of `TEAM.md` without register events has no
   history: its roles apply to past events too. Every machine must run 0.6.2: a
   machine on 0.6.1 edits `TEAM.md` directly, and a name or code it changes for
   somebody who has register events is written back.
5. Removing an old row that has no register event hides the events of that code (the
   files stay; they count again when the code is a member again). Leaving
   (`register --leave`) or changing a person code no longer hides what was written
   before (0.6.3). A person code can never be given to another person; a code that was
   registered by mistake stays bound to the email that registered it.
6. A stray `PM-TC` file that is newer than the real round keeps the work from being
   certified `DONE` until the PM removes it or sends a new round. A handoff file whose
   name cannot be parsed and does not contain a work ID blocks nothing.
7. The repeat guard of `track issue add` looks at the events of this machine in every
   file of the person (own file, sync copies, a file of 0.6.0) and at 2 minutes.
   Other commands have no guard: run twice, they add a second history line, not a
   second issue.
8. Synced folders are recognised by the names listed above. Another sync product, or
   a folder that is synced without such a name in its path (Desktop and Documents with
   iCloud turned on, a renamed Drive folder), is not recognised: keep the state folder
   (machine ID and lock files) out of them. A copied state folder is not noticed on a
   machine with the same hardware identifier (a cloned virtual machine or disk image:
   `MachineGuid` and `/etc/machine-id` are copied with the system), nor, where the
   identifier cannot be read, on a machine with the same full computer name.
9. Files only grow. A work ID with thousands of events is still small (about 300
   bytes per event), but there is no compaction.
10. The lock assumes one home folder per user per machine, on a local disk. Two
    operating-system users who share one synced folder path on one machine have
    separate lock folders, and so has a program that is started with another
    `NSTEAM_HOME`, `NSTEAM_STATE_DIR` or `NSTEAM_LOCK_DIR` than the others, or that is
    not allowed to write in the state folder (a sandbox): it stops with a message, it
    does not write without a lock. For Codex the message is the setup above.
13. A person code that two emails claimed (0.6.4) certifies no `DONE` any more, for
    any `PM-TC` of that code, old rounds included: the real PM has to take a new code
    and run a new round. Anybody who registers somebody's code on a machine that has
    not synced can cause this; it fails in the safe direction and a warning says so.
    On the machine that knows only one of the two registrations nothing can be seen
    until the register log arrives.
12. Register events are as trustworthy as the team: the person mark in the copy inside
    `TEAM.md` is made from the email and is no proof of identity. Somebody who left and
    still writes on a machine that has not received the leave is accepted there; those
    events are left out everywhere once the leave arrives. A line of the copy written
    by 0.6.2 names no person and is read as a change of the owner of its code.
11. Not yet run on real Windows or against a real two-machine Google Drive sync. The
    tests run the `msvcrt.locking` branch against a stand-in module only. The real
    check is `tools/pilot.py`, step by step in `references/pilot-check.md`.
