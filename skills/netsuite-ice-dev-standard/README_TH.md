# netsuite-ice-dev-standard คู่มือสำหรับผู้พัฒนา

Skill นี้ทำให้ AI (Claude Code และ Codex) ที่ช่วยผู้พัฒนา NetSuite ของ iCE ทำงานตามมาตรฐานเดียวกันทุกเครื่อง ได้แก่ การตั้งชื่อ Script และ Object ทุกชนิด Header ของไฟล์ นโยบายรุ่น SuiteScript การทำ Unit Test การทดสอบใน Sandbox พร้อมเก็บหลักฐาน และไฟล์ Unit Test Result ที่ต้องมีก่อนส่งงานให้ FC

ใช้คู่กับ Skill `netsuite-team-collab` (ทีม Handoff และโฟลเดอร์ `_claude/`) ต้องมี Python 3 และแพ็กเกจ `openpyxl` กับ `Pillow` สำหรับสร้างไฟล์ Excel ส่วน Unit Test ต้องมี Node.js ในเครื่อง

## 1. ขั้นตอนการทำงาน

```
ตอบคำถามก่อนเริ่มงาน -> ยืนยันชื่อ -> เขียนโค้ด -> Unit Test -> ทดสอบใน Sandbox และเก็บหลักฐาน
-> สร้างไฟล์ Unit Test Result -> ส่ง Handoff ให้ FC
```

1. พูดกับ AI ว่า "เริ่มพัฒนา REQ-012" AI จะถามทีละข้อ พร้อมคำตอบที่แนะนำ: รหัสงาน เป็นผลิตภัณฑ์ของ iCE หรืองานเฉพาะลูกค้า Module ประเภท Script ชื่อฟังก์ชันสั้น ไฟล์ใหม่หรือไฟล์เดิม แล้วแสดงตาราง Script ID และที่อยู่ไฟล์ให้ยืนยัน
2. AI เขียนโค้ดตามชื่อที่ยืนยัน ใส่ Header มาตรฐาน และเขียน Unit Test
3. คุณรัน `npm install` ครั้งเดียวใน Git Repository แล้ว AI รัน `npm test`
4. คุณ Deploy ไป Sandbox ตามวิธีปกติ
5. AI เสนอแผนทดสอบทั้งชุด (Record ที่จะสร้าง Query ที่จะรัน ภาพที่จะเก็บ) คุณอนุมัติครั้งเดียว แล้ว AI รันและเก็บหลักฐาน
6. AI สร้างไฟล์ Excel ใน `50-Test/Unit Test/` แล้วร่าง Handoff DEV-FC ให้

## 2. กติกาตั้งชื่อโดยสรุป

| สิ่งที่ตั้งชื่อ | รูปแบบ | ตัวอย่าง |
|---|---|---|
| Script | `customscript_<p>_<type>_<module>_<func>` | `customscript_xcust_ue_so_approve` |
| Deployment | `customdeploy_<p>_<type>_<module>_<func>` ต่อท้าย `_<suffix>` เมื่อมีหลาย Deployment | `customdeploy_xcust_ue_so_approve_inv` |
| ไฟล์ Script | `SuiteScripts/<p>_<module>_<feature>/<p>_<type>_<module>_<func>.js` | `SuiteScripts/xcust_so_approve/xcust_ue_so_approve.js` |
| ไฟล์ Library | `.../lib/<p>_lib_<module>_<name>.js` | `.../lib/xcust_lib_so_approve.js` |
| ไฟล์ Test | `__tests__/<ชื่อไฟล์ Script>.test.js` | `__tests__/xcust_ue_so_approve.test.js` |
| Field | `custbody` `custcol` `custentity` `custitem` ตามด้วย `_<p>_<name>` | `custbody_xcust_appr_level` |
| Custom Record | `customrecord_<p>_<module>_<name>` | `customrecord_xcust_so_appr_rule` |
| Field ของ Custom Record | `custrecord_<p>_<recabbr>_<name>` | `custrecord_xcust_apr_limit` |
| List | `customlist_<p>_<name>` | `customlist_xcust_appr_status` |
| Script Parameter | `custscript_<p>_<scriptabbr>_<name>` | `custscript_xcust_uesoappr_limit` |
| Saved Search | `customsearch_<p>_<module>_<name>` | `customsearch_xcust_so_pending` |
| Workflow | `customworkflow_<p>_<module>_<name>` | `customworkflow_xcust_so_appr` |
| Role | `customrole_<p>_<name>` | `customrole_xcust_sales_clerk` |
| Form | `custform_<p>_<rectype>_<name>` | `custform_xcust_salesorder_std` |

- `<p>` คือ `ice` สำหรับผลิตภัณฑ์และของใช้ซ้ำของ iCE (iCE Tax, Lease, Bundle) และ `xcust` สำหรับงานเฉพาะลูกค้า
- `<type>`: ue cs sl mr ss rl wa pl mu bi si และรหัส Plug-in (ดูรายการเต็มด้วยคำสั่ง `name list`)
- `<module>`: gl ap ar po so inv fa tax wht cm bud lease mfg int rpt com admin เพิ่มรหัสของโครงการได้ใน `_claude/DECISIONS-TECH.md` ด้วยบรรทัด `- module-code: <รหัส> = <ความหมาย>`
- ใช้ตัวพิมพ์เล็ก a-z ตัวเลข และ `_` เท่านั้น Script ID และ Deployment ID ยาวรวมไม่เกิน 40 ตัวอักษร Field ของ Transaction Body และ Item ไม่เกิน 38 Column ไม่เกิน 37 (ตัวเลขจาก SDF Metadata ของ SuiteCloud CLI) เครื่องมือตรวจความยาวให้ทุกครั้ง
- ใช้กับของใหม่เท่านั้น ห้ามเปลี่ยนชื่อไฟล์ Script ID หรือ Object เดิม เพราะ Deployment และการอ้างอิงจะเสีย

## 3. Header และรุ่น SuiteScript

- ไฟล์ใหม่ทุกไฟล์มี Header มาตรฐาน: Script ID ชื่อไฟล์ รหัสงาน ลูกค้า ผู้เขียน คำอธิบาย และ Revision History
- ทุกครั้งที่แก้ไฟล์ เพิ่ม Revision 1 บรรทัด: วันที่ รหัสผู้เขียน รหัสงาน สิ่งที่แก้
- ผู้เขียนคือผู้พัฒนาที่รับผิดชอบงาน ตามที่ลงทะเบียนใน `_claude/TEAM.md`
- นโยบายของ iCE: ทุกครั้งที่แตะไฟล์ SuiteScript 2.0 ให้ปรับเป็น 2.1 ในงานเดียวกัน และทดสอบ Regression ทั้งไฟล์ ไม่ใช่เฉพาะส่วนที่แก้

## 4. Unit Test

- ใช้ Jest กับ `@oracle/suitecloud-unit-testing` Test อยู่ใน Git Repository เท่านั้น ห้ามรันในโฟลเดอร์ที่ซิงก์
- แยก Business Logic ไว้ในไฟล์ `lib/` ส่วนไฟล์ Script หลักให้บางที่สุด
- Coverage ของ Logic สำคัญอย่างน้อย 80% แต่ Coverage ไม่ใช่ตัววัดคุณภาพเพียงอย่างเดียว
- คำสั่ง: `npm test` ระหว่างพัฒนา และ `npm run test:evidence` เพื่อส่งออกผลสำหรับไฟล์หลักฐาน

## 5. ทดสอบใน Sandbox และไฟล์หลักฐาน

- AI ตรวจจาก `_claude/PROJECT.md` ก่อนว่า Account เป้าหมายเป็น Sandbox ถ้าไม่ใช่ AI จะไม่เขียนข้อมูล Production อ่านได้อย่างเดียว
- คุณอนุมัติแผนทดสอบทั้งชุดครั้งเดียว สิ่งที่อยู่นอกแผนต้องขออนุมัติใหม่
- หลักฐานหลักเป็นข้อมูล: Account ประเภท Record และ Internal ID ค่า Field ก่อนและหลัง Query ตรวจสอบพร้อมผล และ Log ของ Script ส่วนภาพหน้าจอเก็บเฉพาะงานที่ผู้ใช้เห็นบนจอ (Client Script, Suitelet, Form, PDF)
- ข้อมูลทดสอบใส่ `TEST <รหัสงาน>` ใน memo ชื่อ หรือ External ID ตามชนิด Record ไม่ลบหลังทดสอบ และ Internal ID ทุกตัวอยู่ในไฟล์หลักฐาน
- ไฟล์หลักฐานชื่อ `<รหัสงาน>_<scriptid>_Unit Test Result_VxxRyy_YYYYMMDD.xlsx` ใช้โครงเดียวกับแม่แบบ Unit Test Result ของ iCE ช่อง Consult Test เว้นไว้ให้ FC
- กรณีที่ไม่ได้รันจริงและไม่มีหลักฐาน จะระบุ PASS ไม่ได้ เครื่องมือปฏิเสธการสร้างไฟล์

## 6. ก่อนส่งให้ FC

- Unit Test ผ่านทั้งหมด
- กรณีทดสอบใน Sandbox ผ่าน หรือระบุชัดว่า FAIL หรือ Known Issue ทั้งในไฟล์หลักฐานและหน้าแรกของ Handoff
- Handoff DEV-FC ระบุ: Sandbox ที่ทดสอบ สรุปผล Unit Test ทางอ้างอิงไฟล์หลักฐาน รายการ FAIL และ Known Issue และการปรับรุ่น 2.0 เป็น 2.1 (ถ้ามี)

## 7. ข้อห้าม

1. ห้ามระบุในที่ที่ลูกค้าเห็นได้ว่างานทำหรือทดสอบโดย AI ได้แก่ Header ของโค้ด ไฟล์หลักฐาน Record ใน NetSuite และข้อมูลทดสอบ ผู้เขียนและ PIC คือผู้พัฒนาที่รับผิดชอบ (บันทึกภายในใน `_claude/` กล่าวถึง AI ได้ตามปกติ ส่วนข้อความ Commit ใน Git เป็นไปตามการตั้งค่าของแต่ละคน)
2. ห้ามเขียนข้อมูลใน Production ผ่าน AI
3. ห้ามเปลี่ยนชื่อของเดิม และห้ามลบข้อมูลทดสอบ
4. ห้ามวางโค้ดหรือ `node_modules` ในโฟลเดอร์ที่ซิงก์

## 8. คำสั่งที่ใช้บ่อย (AI รันให้ หรือรันเองก็ได้)

```
python3 "<โฟลเดอร์ Skill>/scripts/nsdev.py" name list
python3 "<โฟลเดอร์ Skill>/scripts/nsdev.py" name script --prefix xcust --type ue --module so --func approve
python3 "<โฟลเดอร์ Skill>/scripts/nsdev.py" check <repo>/src --git-base main --work REQ-012
python3 "<โฟลเดอร์ Skill>/scripts/nsdev.py" evidence build --results <ไฟล์ผล> --jest <ไฟล์ jest> --coverage <ไฟล์ coverage> --project <โฟลเดอร์โครงการ>
```

Windows ใช้ `python` แทน `python3`

## 9. ปัญหาที่พบบ่อย

| อาการ | วิธีแก้ |
|---|---|
| แจ้งว่าต้องใช้ openpyxl และ Pillow | รัน `python3 -m pip install openpyxl Pillow` |
| Script ID ยาวเกิน 40 | ย่อชื่อฟังก์ชันร่วมกับ AI ห้ามตัดท้ายเอง |
| Module ที่ต้องการไม่มีในรายการ | ให้ TC เพิ่มบรรทัด `- module-code:` ใน `DECISIONS-TECH.md` |
| สร้างไฟล์หลักฐานไม่ได้เพราะ PASS ไม่มีหลักฐาน | รันกรณีนั้นจริงแล้วเก็บหลักฐาน หรือเปลี่ยนสถานะเป็น NOT_RUN, FAIL หรือ KNOWN_ISSUE พร้อมเหตุผล |
| เครื่องมือแจ้งว่า Account เป็น Production | ตรวจตาราง Account ใน `PROJECT.md` ข้อ 2 ให้ PM เพิ่ม Sandbox ถ้ายังไม่มี |
| `npm test` แจ้งว่าไม่พบ jest | รัน `npm install` ใน Git Repository ก่อน (ครั้งเดียว) |

## 10. สำหรับผู้ดูแล Skill

- ทดสอบ: `python3 -m unittest discover -s tests -v` ในโฟลเดอร์ต้นฉบับ (ใช้โฟลเดอร์ชั่วคราว ไม่แตะโครงการจริง)
- ติดตั้ง: คัดลอกโฟลเดอร์นี้ไปที่ `~/.claude/skills/netsuite-ice-dev-standard` และ `~/.codex/skills/netsuite-ice-dev-standard` (รุ่นนี้ยังไม่มีตัวติดตั้งอัตโนมัติ)
- ออกรุ่นใหม่: แก้ไฟล์ `VERSION` แล้วแจ้งทีมให้คัดลอกใหม่
- เมื่อ SuiteCloud CLI ออกรุ่นใหม่ ให้ตรวจขีดจำกัดความยาวใน `references/naming.md` ข้อ 7 อีกครั้ง
- เหตุผลของการออกแบบอยู่ใน `DESIGN.md`
