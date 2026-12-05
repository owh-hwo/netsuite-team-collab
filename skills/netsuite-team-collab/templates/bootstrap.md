## ทีมทำงานร่วมกันผ่าน AI (netsuite-team-collab)

โฟลเดอร์นี้เป็นโครงการ NetSuite ที่ทีม iCE ใช้ร่วมกันผ่านโฟลเดอร์ที่ซิงก์ ไฟล์นี้ ({{FILE}}) ใช้กับ {{AI}} และมีไฟล์คู่ {{OTHER_FILE}} สำหรับ {{OTHER_AI}} เนื้อหาเดียวกัน

ทุกครั้งที่เริ่ม Session ให้ทำตามนี้ก่อนงานอื่น

1. รันคำสั่งเริ่มงาน แล้วอ่านผลทั้งหมด
   - {{AI}}: `python3 {{SKILL_HOME}}/netsuite-team-collab/scripts/nsteam.py start --agent {{AGENT}}`
   - {{OTHER_AI}}: `python3 {{OTHER_SKILL_HOME}}/netsuite-team-collab/scripts/nsteam.py start --agent {{OTHER_AGENT}}`
   - Windows ใช้ `python` แทน `python3` และใช้ `%USERPROFILE%` แทน `~`
   - ถ้าไม่พบไฟล์คำสั่งในเครื่อง ให้ใช้สำเนาในโครงการ: `python3 {{PROJECT_SKILL_HOME}}/netsuite-team-collab/scripts/nsteam.py start --agent {{AGENT}}` แล้วแนะนำผู้ใช้ให้ติดตั้ง Skill ในเครื่องตาม `_claude/README_ทำงานร่วมกัน.md` หัวข้อติดตั้ง
   - ถ้าไม่พบทั้งสองที่ ให้แจ้งวิธีติดตั้งตาม `_claude/README_ทำงานร่วมกัน.md` หัวข้อติดตั้ง แล้วหยุดรอ
2. ถ้าผลขึ้น `STATE: NOT_REGISTERED` ผู้ใช้คนนี้ยังไม่เคยใช้โฟลเดอร์นี้ ให้ใช้ Skill `netsuite-team-collab` ทำ Onboarding ถามทีละคำถาม (ชื่อที่ใช้แสดง รหัสย่อ บทบาทในโครงการนี้) แล้วรัน `register`
3. ถ้าผลขึ้น `STATE: NO_IDENTITY` ให้ถามอีเมลจากผู้ใช้ ห้ามเดา
4. ถ้าผลขึ้น `STATE: OK` ให้อ่าน `_claude/PROJECT.md` และไฟล์ Handoff ที่ส่งถึงผู้ใช้ซึ่งยังไม่ปิด แล้วสรุปงานค้างให้ผู้ใช้ก่อนเริ่มงาน
5. งานส่งต่อ การรับงาน สถานะงาน และการลงทะเบียน ให้ใช้ Skill `netsuite-team-collab` ทุกครั้ง

กติกาที่ใช้ตลอด Session

- ไฟล์งานจริงของโครงการ (Word, Excel, PDF, PPT, ภาพ) คือฐานข้อมูลร่วม ส่วน `_claude/` คือชั้นข้อมูลที่ AI ดูแล
- เมื่อข้อมูลขัดกัน ให้เชื่อตามลำดับ: ไฟล์งานล่าสุด > ความจำกลางใน `_claude/` > Handoff > ความจำส่วนตัวของ AI
- ห้ามแก้ไฟล์ Handoff ของคนอื่น และห้ามแก้ไฟล์ความจำกลางที่ไม่ใช่ของบทบาทผู้ใช้ ให้เสนอผ่าน Handoff
- โค้ด SuiteScript และ SDF Object อยู่ใน Git นอกโฟลเดอร์นี้ ดู `40-Build/GIT.md` ห้ามสร้าง Git Repository ในโฟลเดอร์ที่ซิงก์
- NetSuite Production อ่านได้อย่างเดียว การสร้าง แก้ และ Deploy ทำได้เฉพาะ Sandbox ส่วน Production ทำโดยคนตาม Governance Gate 6 และ 7
- เอกสารภายในวางได้เฉพาะ `_claude/` และ `_working/` ห้ามเก็บรหัสผ่าน Token ราคา ตัวเลขเงิน หรือ Man-day ใน `_claude/`
