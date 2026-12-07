# Pilot check: Mac + Windows on one synced test folder

**USE AN EMPTY TEST PROJECT. NEVER A REAL CUSTOMER PROJECT.** The script creates members
named SQA, MAC, WIN, XAMAC, XAWIN, XBMAC and XBWIN, the work IDs PILOT-A, PILOT-B and
PILOT-BULK (105 open issues) and one waiting handoff, kills its own writers and holds
files open. `setup` refuses a folder that is not empty or whose name
does not contain `PILOT` or `TEST`; every other step refuses a project that `setup` did
not create. Delete the test folder when the check is done.

The steps below are in Thai for the people who run them. Script: `tools/pilot.py`
(Python 3 standard library only). It writes in two places only: the test folder you
name, and its own state folder `<folder of pilot.py>/.pilot-state/<computer name>/`
(machine ID, lock files, handoff drafts; every step sets `NSTEAM_STATE_DIR`,
`NSTEAM_LOCK_DIR` and `NSTEAM_DRAFT_DIR` to it and prints its path). Nothing goes to
`~/.nsteam` (`%LOCALAPPDATA%\nsteam` on Windows) or the temp folder. Every command of the
test goes through `pilot.py` (the `probe` shortcut below), the page rebuild of step 7
included: a command typed by hand would use the state folder of the user instead. **`pilot.py` and its state folder must sit OUTSIDE
Drive** and every other synced folder: run it from the installed skill
(`~/.claude/skills/...`) or from a local copy. It refuses to run from a synced folder.

---

## ก่อนเริ่ม

- ใช้ **โฟลเดอร์ทดสอบว่าง** ใน Google Drive ที่ทั้งสองเครื่องซิงก์ถึง ตั้งชื่อให้มีคำว่า PILOT หรือ TEST เช่น `nsteam-pilot-test` **ห้ามใช้โฟลเดอร์โครงการของลูกค้า**
- ติดตั้ง Skill รุ่นเดียวกัน (0.6.5 ขึ้นไป) และ Python 3 ทั้งสองเครื่อง
- **โฟลเดอร์ของ Skill ที่มี `tools/pilot.py` ต้องอยู่นอก Drive** (และนอกโฟลเดอร์ที่ซิงก์ทุกชนิด) เพราะสคริปต์เก็บรหัสเครื่อง ไฟล์ล็อก และร่าง Handoff ของการทดสอบไว้ที่ `tools/.pilot-state/<ชื่อเครื่อง>/` ข้างตัวสคริปต์ สคริปต์พิมพ์พาธนี้ทุกขั้น และไม่ทำงานถ้าตัวเองอยู่ในโฟลเดอร์ที่ซิงก์ ลบโฟลเดอร์ `.pilot-state` ได้เมื่อทดสอบเสร็จ
- ตั้ง Drive ให้เก็บโฟลเดอร์ทดสอบไว้ใช้แบบออฟไลน์ทั้งสองเครื่อง และเปิดนาฬิกาอัตโนมัติ
- ล้างตัวแปรที่ใช้จำลองออกก่อน: `NSTEAM_MACHINE_ID` `NSTEAM_NOW` `NSTEAM_TZ` `NSTEAM_HOSTNAME` `NSTEAM_FINGERPRINT` `NSTEAM_HOST_CONFIRM` การทดสอบนี้ต้องใช้รหัสเครื่องที่โปรแกรมสร้างเอง (สคริปต์ตั้ง `NSTEAM_STATE_DIR` `NSTEAM_LOCK_DIR` และ `NSTEAM_DRAFT_DIR` ให้เอง ค่าที่ตั้งไว้ก่อนจะถูกแทน)
- การทดสอบนี้ไม่เขียนอะไรลง `~/.nsteam` (บน Windows คือ `%LOCALAPPDATA%\nsteam`) และโฟลเดอร์ชั่วคราวของเครื่อง หลังทดสอบเสร็จตรวจได้ว่าไม่มีไฟล์ใหม่ในสองที่นี้ **ทุกคำสั่งของการทดสอบต้องสั่งผ่าน `probe` เท่านั้น** ห้ามเรียกสคริปต์หลักของ Skill ด้วยมือระหว่างทดสอบ เพราะจะไปใช้โฟลเดอร์สถานะของผู้ใช้แทน `.pilot-state`
- ถ้ารันการทดสอบจากใน Codex (โหมด workspace-write) ให้เพิ่มทางเต็มของ `tools/.pilot-state` ในรายการ `writable_roots` ของ `~/.codex/config.toml` ก่อน (ดูหัวข้อ Codex ใน `README_TH.md`) แล้วเริ่มเซสชันใหม่ วิธีที่ง่ายกว่าคือรันจาก Terminal ปกติ

กำหนดคำสั่งย่อใน Terminal ของ Mac แทนพาธด้วยพาธจริงของเครื่องนั้น

```sh
SKILL_DIR="$HOME/.claude/skills/netsuite-team-collab"
PILOT_DIR="/absolute/path/to/Google Drive/nsteam-pilot-test"
probe() { python3 -B "$SKILL_DIR/tools/pilot.py" "$PILOT_DIR" "$@"; }
```

กำหนดใน PowerShell ของ Windows

```powershell
$SkillDir = "$env:USERPROFILE\.claude\skills\netsuite-team-collab"
$PilotDir = 'G:\My Drive\nsteam-pilot-test'
function probe { py -3 -B "$SkillDir\tools\pilot.py" $PilotDir @args }
```

ทุกขั้นที่ผ่านจะพิมพ์ `PASS ...` ขั้นที่ไม่ผ่านพิมพ์ `FAIL: ...` พร้อมสาเหตุ และคืนค่าไม่เป็น 0 เก็บข้อความที่พิมพ์ทุกขั้นไว้ส่งกลับ

## ขั้นตอน

**ก่อนรัน `check` ทุกครั้ง** ให้ดูว่าไฟล์ของอีกเครื่องมาถึงจริง ไม่ใช่ดูแค่ไอคอนว่าซิงก์เสร็จ: ใน `_claude/team-log/` ต้องมีไฟล์ของสมาชิกใหม่ทั้งสองเครื่องของรอบนั้น (`XAMAC@...` กับ `XAWIN@...` หรือ `XBMAC@...` กับ `XBWIN@...`) Google Drive โหมด Mirror ที่มีไฟล์จำนวนมากสแกนทั้ง My Drive ใหม่ทุกครั้งที่เปิดซิงก์ จึงอาจใช้เวลา 5 ถึง 10 นาที ถ้ากดหยุดและเปิดซ้ำก่อนสแกนเสร็จจะเริ่มนับใหม่ ถ้าใช้ได้ ให้ Windows ใช้โหมด Stream และตั้งโฟลเดอร์ทดสอบให้ใช้แบบออฟไลน์ได้

บน Windows เก็บผลลง Desktop ด้วยคำสั่งที่ใช้ได้แม้ Desktop ถูกย้ายไปไว้ใน OneDrive:

```powershell
$Log = Join-Path ([Environment]::GetFolderPath('Desktop')) 'nsteam-pilot-windows.log'
```

1. **ตั้งต้น** Mac รัน `probe setup` ครั้งเดียว รอ Drive ซิงก์เสร็จทั้งสองเครื่อง
2. **ตัวตนของเครื่อง** รัน `probe identity` สองรอบบนแต่ละเครื่อง ตรวจว่า
   - `machine-id` เหมือนเดิมเมื่อรันซ้ำ และ **ต่างกัน** ระหว่างสองเครื่อง
   - `pilot-state` `state` และ `lock_dir` อยู่ใต้ `tools/.pilot-state/<ชื่อเครื่อง>/` ของ Skill และอยู่นอก Drive
   - `TEAM` เป็น `['MAC', 'SQA', 'WIN']` เหมือนกันทั้งสองเครื่อง
   - บรรทัด `fingerprint:` บอกว่าอ่านรหัสฮาร์ดแวร์ได้ (Mac อ่าน `IOPlatformUUID` Windows อ่าน `MachineGuid` ระบบเก็บเฉพาะค่าแฮช) ถ้าบอกว่าอ่านไม่ได้ ระบบจะใช้ชื่อเครื่องเต็มแทน ให้จดบรรทัดนี้ส่งกลับ
   - `project synced by` บอกชื่อโปรแกรมซิงก์ (ถ้าไม่บอก ให้จดพาธของโฟลเดอร์ทดสอบส่งกลับ)
3. **รอบ A: Mac ซิงก์ก่อน**
   1. Mac รัน `probe seed PILOT-A` (สร้างงาน PILOT-A กับ Issue กลาง และข้อมูลสำหรับตรวจด้วยคน: งาน `PILOT-BULK` ที่มี Issue เปิด 105 รายการ กับ Handoff รอรับ 1 ใบจาก SQA ถึงบทบาท TC) รอซิงก์เสร็จทั้งคู่ แล้ว **กดหยุดซิงก์ทั้งสองเครื่อง**
   2. Mac รัน `probe offline PILOT-A MAC` และ Windows รัน `probe offline PILOT-A WIN` แต่ละเครื่องเพิ่ม Issue ด้วยรหัสคนเดียวกัน (SQA) ใช้สมาชิกคนละคนแก้ช่องเดียวกันของ Issue กลาง และลงทะเบียนสมาชิกใหม่ของรอบนี้เครื่องละคน (`XAMAC` และ `XAWIN`)
   3. เปิดซิงก์ **Mac ก่อน** รออัปโหลดเสร็จ แล้วเปิด Windows รอจน Drive ทั้งคู่รายงานว่าซิงก์ครบ
   4. รัน `probe check PILOT-A` ทั้งสองเครื่อง ต้องได้ `UUID 10 | history 10` Issue สามรายการลงท้าย `01` `02` `02b` และ `team` มี `XAMAC` กับ `XAWIN` ครบ ค่า `events` `page-work` และ `detail` ต้อง **ตรงกันทั้งสองเครื่อง** (ถ้า `page-work` ต่างกัน ให้รัน check ซ้ำหลังซิงก์นิ่ง) บรรทัด `page` ต้องบอก `PILOT-BULK Issue เปิด 105` และ `Handoff รอรับ 1` จดผล `files` และ `copies` ไว้ ถ้า Drive ไม่สร้างไฟล์ `(1)` เกณฑ์ยังเท่าเดิม ห้ามลบไฟล์สำเนา
      - `check` สั่ง `start` และ `dashboard` เอง แล้วเทียบข้อมูลที่ฝังใน `DASHBOARD.html` กับการรวมข้อมูลติดตามใหม่ ทุก Issue ทุกช่อง (ประเภท ชื่อ ผู้รับผิดชอบ สถานะ หมายเหตุ และช่องอื่น) ขั้นของทุกงาน และรายการ Handoff
      - ได้ `FAIL` เมื่อ `start` หรือ `dashboard` สร้างหน้าใหม่ไม่ได้ (ข้อความบอกสาเหตุ) หรือเมื่อข้อมูลที่ฝังในหน้าต่างจากการรวมข้อมูลใหม่แม้จุดเดียว (ข้อความบอกช่องที่ต่าง) เกณฑ์ตัดสินว่าหน้าเป็นหน้าเก่าหรือไม่คือเนื้อหา ไม่ใช่เวลาของไฟล์
      - เวลาของไฟล์ไม่มีค่าผ่อนผัน: ถ้าไฟล์หน้าเก่ากว่าไฟล์ข้อมูลหรือ Handoff ล่าสุดแม้เสี้ยววินาที `check` พิมพ์บรรทัด `WARN:` แต่ไม่นับเป็น FAIL เพราะเนื้อหาตรวจแล้วว่าตรงทุกช่อง เวลาของไฟล์จากสองเครื่องใช้เรียงลำดับไม่ได้ (นาฬิกาต่างกัน ไฟล์ที่ซิงก์มาเก็บเวลาของเครื่องต้นทาง) และระบบไม่เขียนไฟล์หน้าใหม่เมื่อเนื้อหาไม่เปลี่ยน ให้จดบรรทัด `WARN:` ส่งกลับและตรวจนาฬิกาของสองเครื่อง
4. **รอบ B: Windows ซิงก์ก่อน** ทำข้อ 3 ซ้ำโดยเปลี่ยนเป็น `PILOT-B` และเปิดซิงก์ Windows ก่อน Mac จดผลแยกจากรอบ A รอบนี้ลงทะเบียนสมาชิกใหม่คนละชุดกับรอบ A (`XBMAC` และ `XBWIN`) จึงทดสอบลำดับซิงก์กลับด้านกับเหตุการณ์ลงทะเบียนใหม่จริง `team` ต้องมีครบทั้ง 4 รหัส `seed PILOT-B` ไม่สร้าง PILOT-BULK และ Handoff ซ้ำ
5. **หยุดโปรเซสกลางคัน** หยุดซิงก์ทั้งคู่ชั่วคราว รัน `probe kill PILOT-B MAC` บน Mac และ `probe kill PILOT-B WIN` บน Windows โปรแกรมรอจนเขียนไฟล์ชั่วคราวเสร็จ หยุดโปรเซสก่อนแทนไฟล์จริง ตรวจข้อมูลเดิมทุกไบต์ และขอล็อกใหม่โดยไม่รอ ทั้งคู่ต้องได้ `PASS kill`
6. **ไฟล์ที่ Windows จับอยู่** (ทำหลังจาก `check PILOT-B` ผ่านทั้งสองเครื่องแล้วเท่านั้น และขั้นที่ 5 ก็เช่นกัน) บน Windows รัน `probe held PILOT-B WIN` ขั้นนี้เปิดไฟล์เหตุการณ์แบบห้ามแชร์ ตรวจว่าคำสั่งล้มโดยไฟล์เดิมอยู่ครบ แล้วปล่อยไฟล์และบันทึกได้ครั้งเดียว ต้องได้ `PASS held` (ขั้นนี้เพิ่มเหตุการณ์ที่ 11 ใน PILOT-B จึงต้องรัน check ของรอบ B ให้เสร็จก่อน)
7. **เปิดหน้า** เปิดซิงก์ทั้งสองเครื่อง รอครบ สั่ง `probe dashboard` บนแต่ละเครื่อง (ขั้นนี้สร้างหน้าใหม่โดยใช้โฟลเดอร์ `.pilot-state` ชุดเดียวกับขั้นอื่น ต้องได้ `PASS dashboard`) แล้วเปิด `_claude/DASHBOARD.html` จาก Finder และ File Explorer ด้วยการดับเบิลคลิก ตรวจว่า
   - งาน PILOT-A และ PILOT-B มี Issue 3 รายการ และ PILOT-B มีความคืบหน้า `sharing probe` งาน PILOT-A อยู่ขั้นที่ 2 (TC ออกแบบ) ตาม Handoff ที่ส่งไว้
   - ตาราง Issue มีรายการเปิดเกิน 100 (งาน PILOT-BULK 105 รายการ) จึงต้องเห็นปุ่ม "แสดงอีก" กดแล้วแถวเพิ่มและโฟกัสไปที่แถวแรกที่เพิ่ม ตัวอย่างพิมพ์ต้องแสดงครบทุกแถว
   - ลิงก์ แป้นพิมพ์ (Tab, Enter) และตัวอย่างพิมพ์ทำงาน
   - ยอด "Handoff รอรับ" เป็น 1 กดแล้วเห็น Handoff `pilot-waiting` ของ PILOT-A ปุ่ม "รอรับ Handoff" ถูกกดค้าง หัวตารางบอก "เฉพาะ รอรับ Handoff" และกลับได้ด้วยปุ่ม "ทั้งหมด" (ข้อความ "กำลังกรอง:" กับปุ่มกลับแยกต่างหากจะแสดงเฉพาะเมื่อผลที่กรองว่าง)
   - ถ้ามีหมายเหตุรหัส Issue ซ้ำ (`02b`) ต้องอยู่ในกรอบสีเทา "หมายเหตุการซิงก์" ไม่ใช่กรอบคำเตือนสีเหลือง
   - ใช้ VoiceOver บน Mac และ NVDA บน Windows อ่านชื่อตาราง หัวคอลัมน์ และสถานะตัวกรอง
8. **ชุดทดสอบของ Skill** รันจากโฟลเดอร์ต้นฉบับของ Skill (สำเนาที่ติดตั้งไม่มีโฟลเดอร์ tests) บน Mac `python3 -m unittest discover -s tests -v` บน Windows `py -3 -m unittest discover -s tests -v` จดจำนวนที่ผ่าน ล้ม และข้าม

## สิ่งที่ต้องส่งกลับ

- ข้อความที่พิมพ์ของทุกขั้นจากทั้งสองเครื่อง (identity, check รอบ A และ B, kill, held, dashboard) รวมบรรทัด `WARN:` และ `fingerprint:`
- รายชื่อไฟล์ใน `_claude/tracker/PILOT-A/` `_claude/tracker/PILOT-B/` และ `_claude/team-log/` ของทั้งสองเครื่อง รวมไฟล์ที่ชื่อมี `(1)`
- รายชื่อไฟล์ใน `tools/.pilot-state/<ชื่อเครื่อง>/` ของทั้งสองเครื่อง และคำยืนยันว่าไม่มีโฟลเดอร์ `~/.nsteam` (Mac) หรือ `%LOCALAPPDATA%\nsteam` (Windows) เกิดขึ้นจากการทดสอบ
- ผลชุดทดสอบบน Windows และภาพหน้าจอของหน้า Dashboard จากทั้งสองเครื่อง
- สิ่งที่เห็นต่างจากที่เขียนไว้ แม้ขั้นนั้นจะได้ PASS

## สิ่งที่การทดสอบนี้ยืนยัน และไม่ได้ยืนยัน

| ยืนยัน | ขั้น |
|---|---|
| รหัสเครื่องคงที่ ต่างกันต่อเครื่อง และไม่อยู่ในโฟลเดอร์ซิงก์ | 2 |
| อ่านรหัสฮาร์ดแวร์ของเครื่องจริงได้ทั้ง Mac และ Windows | 2 |
| คนเดียวเขียนจากสองเครื่องขณะออฟไลน์แล้วไม่มีอะไรหายหรือซ้ำ ไม่ว่าเครื่องใดซิงก์ก่อน | 3, 4 |
| สองเครื่องลงทะเบียนสมาชิกใหม่พร้อมกันแล้วไม่มีใครหาย ทั้งสองลำดับซิงก์ | 3, 4 |
| หน้า Dashboard ตรงกับข้อมูลติดตามทุกช่องบนทั้งสองเครื่อง และไม่ใช่หน้าเก่า | 3, 4, 7 |
| ชุดทดสอบเขียนเฉพาะในโฟลเดอร์ทดสอบและโฟลเดอร์ `.pilot-state` ของตัวเอง ทุกขั้นรวมขั้นที่ 7 | 2, 7 |
| ปุ่ม "แสดงอีก" และคิว Handoff รอรับ ทำงานกับข้อมูลจริง | 7 |
| โปรเซสที่ถูกหยุดไม่ทำให้ไฟล์เสียและไม่ค้างล็อก (`flock` และ `msvcrt.locking` ของจริง) | 5 |
| ไฟล์ที่ Windows เปิดค้างทำให้คำสั่งล้มอย่างปลอดภัย และลองใหม่ได้ครั้งเดียว | 6 |

ไม่ได้ยืนยัน: OneDrive และ SharePoint, เครื่องที่นาฬิกาคลาดเคลื่อน, Home ที่ถูกคัดลอกข้ามเครื่อง, ทีมที่มีเครื่องรุ่น 0.6.2 หรือเก่ากว่าปนอยู่ และโฟลเดอร์สถานะค่าเริ่มต้น (`~/.nsteam` หรือ `%LOCALAPPDATA%\nsteam`) รวมการย้ายรหัสเครื่องของรุ่น 0.6.3 บน Windows และการตั้งค่า `writable_roots` ของ Codex เพราะชุดทดสอบนี้ใช้โฟลเดอร์ของตัวเอง การใช้ Claude กับ Codex พร้อมกันบนเครื่องเดียวต้องลองแยกต่างหากหลังการทดสอบนี้
