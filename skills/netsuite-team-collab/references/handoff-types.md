# Handoff types

File name: `YYYYMMDD-HHMM_<FROM>ถึง<TO>_<WORKID>_<topic>.md` in `_claude/handoff/`.
FROM is the sender's code. TO is a person code or a role (`FC`, `TC`, `DEV`, `PM`,
`ALL`). WORKID is `-` when there is none. `nsteam handoff new` builds the name.

| Type | From -> To | Meaning | Governance |
|---|---|---|---|
| `FC-TC` | FC -> TC | functional spec ready for technical design | Gate 1, Definition of Ready |
| `TC-DEV` | TC -> DEV | technical design ready to build | Gate 2, Definition of Ready |
| `DEV-TC` | DEV -> TC | review request | Gate 4 |
| `DEV-FC` | DEV -> FC | deployed to sandbox, developer-tested with evidence, ready for test | Gate 5 |
| `FC-DEV` | FC -> DEV | issue or bug found in testing | Gate 5 |
| `FC-PM` | FC -> PM | UAT sign-off and release request | Gate 6 |
| `PM-TC` | PM -> TC | deploy instruction | Gate 7 |
| `GENERAL` | any -> any | question or information | - |
| `REPLY` | answer to a file | created by `handoff reply` | - |

The sender's role is checked against the type and only warned about. `--to` overrides
the default receiving role.

## How the checklist works

- Each template has a checklist between `nsteam:checklist` markers. Tick `[x]` only when
  the information is written after the label or the referenced file exists.
- Not applicable: tick it and write "ไม่เกี่ยวข้อง" with the reason.
- `handoff send` rewrites the section "รายการที่ยังขาด" with every unticked label, so
  the receiver sees the gaps. It never blocks. `inbox`, `start` and the board show the
  count as `ขาด n/total`.
- Keep the markers and the header lines (`- **สถานะ:**` and the others) intact; the
  board is built by reading them.

## Checklist items per type

### FC->TC (15 ข้อ)

1. Business Requirement
2. Current Process และ Proposed Process
3. Business Owner
4. Acceptance Criteria
5. Affected Transaction
6. Affected Master Data
7. Affected Role และ Permission
8. Subsidiary, Location, Department, Class
9. Custom Form, Workflow และ Integration
10. Security Impact
11. Data Migration Impact
12. Expected Transaction Volume
13. Test Scenario
14. Risk Classification
15. Rollback Approach

### TC->DEV (17 ข้อ)

1. Technical Design
2. Object Inventory
3. Track
4. Script Type
5. Script ID และ Naming Convention
6. Dependency
7. Trigger Point
8. Execution Context
9. Governance Estimation
10. Error Handling และ Logging
11. Retry Mechanism และ Duplicate Prevention
12. Permission Model
13. Data Migration
14. Deployment Sequence
15. Rollback Strategy
16. Git Repository และ Branch
17. Unit Test ที่คาดหวัง

### DEV->TC (12 ข้อ)

1. Branch และ Pull Request
2. Commit
3. ผล SDF Validate หรือ Bundle Preview
4. ผล Unit Test และ Coverage
5. Static Analysis
6. Object ที่เปลี่ยน
7. Hard-coded Value
8. Log และข้อมูลสำคัญ
9. Governance Usage
10. Error Handling, Retry, Duplicate และ Recursive Trigger
11. Deployment Sequence และ deploy.xml
12. จุดที่ขอให้ผู้ตรวจดูเป็นพิเศษ

### DEV->FC (12 ข้อ)

1. Commit, Branch หรือ Tag
2. Sandbox ที่ Deploy และทดสอบ
3. สรุปผล Unit Test
4. ไฟล์หลักฐานผลทดสอบ (Unit Test Result)
5. รายการ FAIL และ Known Issue
6. การปรับรุ่น SuiteScript 2.0 เป็น 2.1
7. ข้อมูลทดสอบ
8. วิธีทดสอบ
9. สถานะ Script Deployment
10. ขอบเขตที่ทดสอบได้ และที่ยังไม่รวม
11. ข้อจำกัดที่ทราบ
12. Test Scenario ที่ควรรัน

Items 2 to 6 come from the developer's test evidence, built with skill
`netsuite-ice-dev-standard` (`nsdev.py evidence build` prints the lines to paste): the
Sandbox alias, the unit-test summary, the path of the Unit Test Result workbook in
`50-Test/Unit Test/`, every FAIL and Known Issue (repeat them in section 1 of the handoff
so the FC sees them first), and whether a SuiteScript 2.0 file was upgraded to 2.1 (then
the whole file was regression-tested and the FC should retest the old behaviour too).
Still a warning only: a missing item is listed for the receiver, never blocks the send.

### FC->DEV (10 ข้อ)

1. Account
2. Role ที่ใช้
3. ขั้นตอนทำซ้ำ
4. ผลที่คาดหวัง
5. ผลที่เกิดจริง
6. Record ที่เกี่ยวข้อง
7. ภาพหน้าจอหรือหลักฐาน
8. ความรุนแรงและผลกระทบ
9. ความถี่
10. รุ่นที่ทดสอบ

### FC->PM (17 ข้อ)

1. Approved Change Request
2. Approved Solution Design
3. Pull Request Approval
4. ผล Unit Test
5. ผล SIT
6. ผล Regression Test
7. UAT Sign-off
8. Issue ที่ยังเปิด
9. Release Note
10. Object Inventory
11. Deployment Plan
12. Rollback Plan
13. Data Migration Plan
14. Production Validation Checklist
15. Deployment Window ที่เสนอ
16. CAB Approval ตาม Risk Level
17. Artifact Version

### PM->TC (12 ข้อ)

1. Release ที่อนุมัติ
2. Artifact Version
3. Account เป้าหมาย
4. Deployment Window
5. Deployment Plan และลำดับ
6. Rollback Plan และเกณฑ์ตัดสินใจถอย
7. การสำรองก่อน Deploy
8. Production Smoke Test
9. รายการเฝ้าระวัง
10. Business Owner ยืนยันผล
11. ที่เก็บ Deployment Evidence
12. ช่วง Hypercare และ Exit Criteria

## Sections of every handoff

1. สรุปสิ่งที่ส่งต่อ | 2. เช็กลิสต์ก่อนส่ง | 3. รายการที่ยังขาด (generated) |
4. ไฟล์อ้างอิง | 5. งานค้างและขั้นต่อไป | 6. สิ่งที่พบ (facts with source) |
7. เสนอขึ้นความจำกลาง | 8. คำถามถึงผู้รับ. `GENERAL` has no checklist sections.

## Example

FON (FC) hands a spec to the TC role; TEE accepts; later reports back.

```
$NS handoff new --type FC-TC --work REQ-012 --topic "อนุมัติใบสั่งขาย 2 ชั้น"
   DRAFT: <temp>/20261201-0900_FONถึงTC_REQ-012_อนุมัติใบสั่งขาย 2 ชั้น.md
   (fill the draft, tick what is known)
$NS handoff send "20261201-0900_FONถึงTC_REQ-012_อนุมัติใบสั่งขาย 2 ชั้น.md"
   SENT ... | เช็กลิสต์: มี 12 จาก 15 ข้อ | ขาด: Expected Transaction Volume; ...

# TEE's session: start lists the file under "Handoff ถึงคุณหรือบทบาทของคุณ"
$NS handoff reply --to-file "20261201-0900_FONถึงTC_REQ-012_อนุมัติใบสั่งขาย 2 ชั้น.md" \
    --status รับแล้ว --note "รับงาน ขอ Expected Transaction Volume ภายในวันศุกร์" --send

# FON's session: start lists it under "ไฟล์ของคุณที่มีคำตอบ"
$NS handoff sync                      # own file becomes รับแล้ว
$NS handoff close "20261201-0900_FONถึงTC_REQ-012_อนุมัติใบสั่งขาย 2 ชั้น.md"   # when finished
```

Reply options: `--status รับแล้ว` accept | `--status ปิด` report finished |
no `--status` = a question or longer answer that waits for the other side |
`--needs-answer` keeps an accepting reply open in the author's inbox.
