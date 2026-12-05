# netsuite-team-collab คู่มือสำหรับทีม

Skill นี้ช่วยให้ทีม NetSuite ของ iCE (FC, TC, DEV, PM) ทำงานร่วมกันผ่าน AI บนโฟลเดอร์โครงการเดียวกันที่ซิงก์ด้วย Google Drive, OneDrive หรือ SharePoint ทุกคนยังทำงานในไฟล์ Word, Excel, PDF และ PPT ตามเดิม ส่วน AI ดูแลชั้นข้อมูลบาง ๆ ในโฟลเดอร์ `_claude/` ให้ ได้แก่ รายชื่อทีม บันทึกส่งต่องาน สถานะงาน ทะเบียนเอกสาร และคำตัดสิน

ใช้ได้กับ Claude Code และ Codex ต้องมี Python 3 และ git ในเครื่อง (git ใช้ดึง Skill ประกอบจาก GitHub)

## 1. ติดตั้ง (ครั้งเดียวต่อเครื่อง)

ต้นฉบับอยู่ที่ GitHub: https://github.com/owh-hwo/netsuite-team-collab (Public รวม netsuite-team-collab และ netsuite-ice-dev-standard ไว้ใน Repository เดียว)

1. เปิด Terminal แล้วรัน
   - Mac:
     ```
     git clone https://github.com/owh-hwo/netsuite-team-collab.git
     python3 netsuite-team-collab/install.py
     ```
   - Windows: คำสั่งเดียวกัน ใช้ `python` แทน `python3`
2. หลังติดตั้งเสร็จ ลบโฟลเดอร์ที่ clone มาได้ ปิดแล้วเปิด Claude Code หรือ Codex ใหม่
3. ตัวติดตั้งคัดลอก Skill ไปที่ `~/.claude/skills/netsuite-team-collab` และ `~/.codex/skills/netsuite-team-collab` (ข้าม Codex ถ้าเครื่องไม่มี) แล้วติดตั้ง Skill ประกอบตามชุดด้านล่าง
4. ตัวติดตั้งตรวจแพ็กเกจ Python และ Chrome ที่ Skill ในชุดต้องใช้ แล้วบอกคำสั่งติดตั้งส่วนที่ขาด

ชุด Skill (รายการเต็มอยู่ใน `dependencies.json`)

| ชุด | ใช้กับ | Skill |
|---|---|---|
| core (ติดตั้งเสมอ) | ทุกบทบาท | netsuite-team-collab, grill-me, netsuite-custom-role-xml, netsuite-ai-connector-instructions |
| dev | TC และ DEV | netsuite-ice-dev-standard, netsuite-sdf-safe-guide, netsuite-suitescript-records-reference, netsuite-suitescript-upgrade, netsuite-sdf-project-documentation |
| consult | FC และ PM | slide-studio, thai-humanizer, diagram-design |

แหล่งที่มา
- netsuite-ice-dev-standard: อยู่ใน Repository เดียวกับ netsuite-team-collab
- grill-me: github.com/mattpocock/skills (MIT) ใช้ถามทีละข้อตอนตั้งค่าโครงการ
- netsuite-custom-role-xml: github.com/owh-hwo/netsuite-custom-role
- Skill ของ Oracle: github.com/oracle/netsuite-suitecloud-sdk (packages/agent-skills)
- slide-studio: github.com/owh-hwo/slide-studio-skill | thai-humanizer: github.com/owh-hwo/thai-humanizer | diagram-design: github.com/cathrynlavery/diagram-design
- ดึงจาก GitHub ไม่ได้ (ไม่มีเน็ต): Skill ที่ดึงไม่ได้จะแจ้งว่าติดตั้งไม่สำเร็จ ให้รันใหม่ตอนมีเน็ต (ถ้ารัน install.py จากโฟลเดอร์ Skill กลางใน Drive ที่มีสำเนา Skill ของ Oracle และ netsuite-custom-role-xml จะใช้สำเนานั้นแทน)
- Skill ที่มีอยู่เป็น Plugin ของ Claude Code แล้ว (เช่น thai-humanizer) จะข้าม ไม่ติดตั้งซ้ำ
- ของเดิมที่ไม่ได้ติดตั้งด้วยตัวติดตั้งนี้ จะถูกย้ายไป `~/.claude/skills-backup/` ไม่ลบ
- ทุก Skill ที่ติดตั้งมีไฟล์ `.nsteam-source.json` บอกแหล่งและ Commit ที่ได้

ตัวเลือก
- `--dry-run` ดูว่าจะทำอะไร โดยไม่เขียนจริง
- `--packs core,consult` เลือกชุด (ค่าเริ่มต้น all ชุด core ติดตั้งเสมอ)
- `--no-dependencies` ติดตั้งเฉพาะ netsuite-team-collab
- `--deps` ติดตั้งแพ็กเกจ Python ที่ขาดให้ด้วย pip --user (ต้องมีเน็ต ไม่ติดตั้ง Chrome ให้)
- `--source-dir <โฟลเดอร์>` ใช้สำเนา Repository ในเครื่องแทน GitHub
- `--target claude` หรือ `--target codex` ติดตั้งเฉพาะตัวเดียว
- `--claude-dir <โฟลเดอร์>` และ `--codex-dir <โฟลเดอร์>` กำหนดปลายทางเอง

ปรับรุ่น: รันสองคำสั่งด้านบนอีกครั้ง (ถ้ายังมีโฟลเดอร์ที่ clone ไว้ ใช้ `git -C netsuite-team-collab pull` แล้วรัน `install.py`) AI จะเตือนตอนเริ่มงานเมื่อสำเนา Skill ในโครงการกับในเครื่องเป็นคนละรุ่น

## 2. ใช้ครั้งแรกในโครงการ

1. เปิด Terminal เข้าโฟลเดอร์โครงการ แล้วเปิด `claude` หรือ `codex`
2. พิมพ์ว่า "เริ่มงาน"
3. AI ดูจากบัญชีที่ล็อกอินว่าคุณเป็นใคร ถ้ายังไม่เคยใช้โฟลเดอร์นี้ AI จะถามทีละข้อ: ชื่อที่ใช้แสดง รหัสย่อ และบทบาทในโครงการนี้ แล้วเพิ่มแถวของคุณใน `_claude/TEAM.md`

ถ้าล็อกอิน AI ด้วย API Key (ไม่มีบัญชีผู้ใช้) ให้ตั้งตัวแปร `NSTEAM_EMAIL` เป็นอีเมลของตัวเองในเครื่อง เช่น เพิ่มบรรทัด `export NSTEAM_EMAIL=you@example.com` ในไฟล์ตั้งค่า Shell (Windows ใช้ `setx NSTEAM_EMAIL you@example.com`)

## 3. เปิดโครงการ (PM หรือ Lead ทำครั้งเดียวต่อโครงการ)

1. สร้างหรือเลือกโฟลเดอร์โครงการใน Drive ที่แชร์กับทีม เปิด Claude Code หรือ Codex ในโฟลเดอร์นั้น แล้วพิมพ์ว่า "เริ่มงาน"
2. AI ตรวจโฟลเดอร์ก่อน (ว่างหรือมีไฟล์ อยู่ในโฟลเดอร์ซิงก์หรือไม่) แล้วถามทีละข้อพร้อมคำตอบที่แนะนำ ได้แก่ โครงการใหม่หรือเดิม ชื่อโครงการ ลูกค้าและขอบเขต ชื่อ รหัส และบทบาทของคุณ NetSuite Account และ Connector คำนำหน้า ice หรือ xcust รหัสงาน Requirement Log ไฟล์ที่ลูกค้าถือแล้ว ชุด Skill และที่อยู่ Git (ตอบว่า "ตามที่แนะนำ" ได้ทุกข้อ)
3. AI สรุปคำตอบทั้งหมดให้ยืนยันก่อน แล้วจึงสร้าง
   - โครงการใหม่: โฟลเดอร์ `10-Planning` ถึง `99-Tools` และ `_claude/`
   - โครงการเดิม: เพิ่มเฉพาะ `_claude/` และบล็อกคำสั่งใน `CLAUDE.md` กับ `AGENTS.md` ไม่ย้ายและไม่เปลี่ยนชื่อไฟล์เดิม
   - คัดลอก Skill ชุดที่เลือกลง `.claude/skills/` (Claude Code) และ `.agents/skills/` (Codex) ในโครงการ ทุกคนที่เปิดโฟลเดอร์นี้จึงมี Skill ชุดเดียวกัน
   - ลงทะเบียนคุณใน `_claude/TEAM.md` และเติม `_claude/PROJECT.md` ตามคำตอบ
4. ปรับสำเนา Skill ในโครงการภายหลัง (PM): พูดว่า "ปรับ Skill ในโครงการ" หรือ "ดูรุ่น Skill ในโครงการ"

## 4. กิจวัตรประจำวัน

ทุกบทบาท: เปิด AI ในโฟลเดอร์โครงการ พูดว่า "เริ่มงาน" AI จะบอกว่ามีงานอะไรส่งถึงคุณ และมีคำเตือนอะไร

### FC

- "มีงานอะไรถึงฉัน"
- "ส่งงาน REQ-012 ให้ TC เรื่องอนุมัติใบสั่งขาย 2 ชั้น ใช้ไฟล์ Functional Spec รุ่นล่าสุด"
- "DEV แจ้งว่าพร้อมทดสอบ REQ-012 แล้ว รับงานนี้"
- "แจ้ง Bug ให้ DEV: ยอดภาษีใน Invoice ไม่ตรง พบใน SB1 ขั้นตอนตามนี้"
- "UAT ของ CR-003 ผ่านแล้ว ส่งขอ Release ให้ PM"
- "บันทึกคำตัดสิน Functional ของ REQ-012 ลงความจำกลาง"

### TC

- "รับงาน Functional Spec ของ REQ-012"
- "ส่ง Technical Design ของ REQ-012 ให้ DEV ชื่อ <รหัส>"
- "DEV ขอ Review REQ-012 รับงานนี้ แล้วตอบผลตรวจ"
- "PM สั่ง Deploy CR-003 เตรียมแผนและรายการตรวจให้หน่อย" (การ Deploy Production ทำโดยคน)
- "บันทึกคำตัดสิน Technical เรื่อง Script Type ของ REQ-012"

### DEV

- "มีงานอะไรถึงฉัน" แล้ว "รับงาน REQ-012"
- "พัฒนา REQ-012 เสร็จแล้ว ส่งขอ Review ให้ TC" (ระบุ Branch และ Link ของ Pull Request)
- "Deploy REQ-012 ไป SB1 แล้ว ส่งให้ FC ทดสอบ" (ต้องมีไฟล์ Unit Test Result ใน `50-Test/Unit Test/` ก่อน ตาม Skill `netsuite-ice-dev-standard` และ Handoff จะระบุ Sandbox ที่ทดสอบ สรุปผล Unit Test ทางอ้างอิงไฟล์หลักฐาน รายการ FAIL และ Known Issue และการปรับรุ่น 2.0 เป็น 2.1)
- "ตอบ Bug ISSUE-021 ว่าแก้แล้ว"

### PM

- "ขอดู BOARD" หรือ "งานไหนค้างเกิน 3 วัน"
- "REQ-012 ตอนนี้อยู่ที่ใคร"
- "อนุมัติ Release CR-003 แล้ว ส่งคำสั่ง Deploy ให้ TC"
- "ปรับทะเบียนเอกสาร"
- "เพิ่ม Sandbox SB2 ใน PROJECT.md"

## 5. กติกาสั้น ๆ

1. ส่งงาน 1 ครั้ง ได้ไฟล์ใหม่ 1 ไฟล์ใน `_claude/handoff/` ตอบกลับก็เป็นไฟล์ใหม่ ห้ามแก้ไฟล์ของคนอื่น
2. ผู้รับเป็นบุคคลหรือบทบาทก็ได้ ถ้าส่งถึงบทบาท คนแรกที่ตอบว่า รับแล้ว เป็นเจ้าของงาน
3. เช็กลิสต์ตามประเภทงานเป็นการเตือน ไม่กันการส่ง ข้อที่ขาดจะแสดงในไฟล์ให้ผู้รับเห็น
4. สถานะ รอรับ | รับแล้ว | ปิด ผู้เขียนไฟล์เป็นคนปรับของตัวเอง
5. ความจำกลางแยกเจ้าของ: `PROJECT.md` (PM) | `DECISIONS-FUNC.md` (FC) | `DECISIONS-TECH.md` (TC และ DEV) คนอื่นเสนอผ่าน Handoff
6. เมื่อข้อมูลขัดกัน เชื่อตามลำดับ: ไฟล์งานล่าสุด > ความจำกลาง > Handoff > ความจำส่วนตัวของ AI
7. โค้ดอยู่ใน Git นอกโฟลเดอร์ที่ซิงก์ โฟลเดอร์นี้เก็บเฉพาะตัวชี้ที่ `40-Build/GIT.md`
8. NetSuite Production อ่านได้อย่างเดียวผ่าน AI สร้าง แก้ และ Deploy ได้เฉพาะ Sandbox
9. เอกสารภายในวางเฉพาะ `_claude/` และ `_working/` ห้ามเก็บรหัสผ่าน Token ราคา ตัวเลขเงิน หรือ Man-day ใน `_claude/`
10. พบไฟล์ชื่อมีคำว่า conflict หรือ (1) หรือ -DESKTOP- ให้แจ้งเจ้าของไฟล์ ห้ามลบเอง

## 6. ปัญหาที่พบบ่อย

| อาการ | วิธีแก้ |
|---|---|
| AI บอกว่าไม่พบไฟล์คำสั่ง | เครื่องนี้ยังไม่ได้ติดตั้ง ให้ทำตามข้อ 1 (git clone แล้วรัน install.py) |
| AI บอกว่าไม่รู้ว่าใครใช้งาน | ตั้งค่า `NSTEAM_EMAIL` ตามข้อ 2 |
| อีกฝ่ายไม่เห็นไฟล์ที่ส่ง | รอให้โฟลเดอร์ซิงก์ครบ และตรวจบนเว็บของ Drive |
| ส่งไม่ได้เพราะพบข้อความคล้ายความลับ | ลบบรรทัดนั้นออกจากไฟล์ร่าง ถ้าไม่ใช่ความลับจริงให้ยืนยันกับ AI |
| ใช้รหัสผิดตอนลงทะเบียน | พูดว่า "แก้ข้อมูลลงทะเบียนของฉัน" (ไฟล์ Handoff เดิมยังใช้รหัสเก่า) |

## 7. สำหรับผู้ดูแล Skill

- ทดสอบ: `python3 -m unittest discover -s tests -v` ในโฟลเดอร์ของ Skill (ใช้โฟลเดอร์ชั่วคราว ไม่แตะโครงการจริง)
- ออกรุ่นใหม่: แก้ไฟล์ `VERSION` Commit และ Push ขึ้น GitHub แล้วแจ้งทีมให้ติดตั้งใหม่ และให้ PM แต่ละโครงการปรับสำเนา Skill ในโครงการ
- Repository ต้องอยู่นอกโฟลเดอร์ที่ซิงก์ (ห้ามมี `.git` ใน Drive) โฟลเดอร์ Skill กลางใน Drive เป็นสำเนาสำรองสำหรับติดตั้งตอนไม่มีเน็ต
- เหตุผลของการออกแบบอยู่ใน `DESIGN.md`
