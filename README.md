# netsuite-team-collab

Skills for NetSuite project teams (FC, TC, DEV, PM) who work through Claude Code or Codex
in one shared, synced project folder (Google Drive, OneDrive, SharePoint).

| Skill | What it does |
|---|---|
| `skills/netsuite-team-collab` | Team layer in `_claude/`: who is who, typed handoffs between roles, board, document register, central memory. Project setup by interview, one question at a time. |
| `skills/netsuite-ice-dev-standard` | Development standard: naming, file header, SuiteScript 2.1, Jest unit tests, Sandbox test evidence workbook before handing work to the FC. |

## ติดตั้ง (ครั้งเดียวต่อเครื่อง)

ต้องมี git และ Python 3

```
git clone https://github.com/owh-hwo/netsuite-team-collab.git
python3 netsuite-team-collab/install.py
```

Windows ใช้ `python` แทน `python3` ดูก่อนโดยไม่เขียนจริงด้วย `--dry-run`

ตัวติดตั้งวาง Skill ไว้ที่ `~/.claude/skills` และ `~/.codex/skills` และดึง Skill ประกอบจาก Repository ของเจ้าของแต่ละตัว

| ชุด | Skill |
|---|---|
| core (เสมอ) | netsuite-team-collab, grill-me (mattpocock/skills), netsuite-custom-role-xml (owh-hwo/netsuite-custom-role), netsuite-ai-connector-instructions (Oracle) |
| dev | netsuite-ice-dev-standard, netsuite-sdf-safe-guide, netsuite-suitescript-records-reference, netsuite-suitescript-upgrade, netsuite-sdf-project-documentation (Oracle) |
| consult | slide-studio (owh-hwo/slide-studio-skill), thai-humanizer (owh-hwo/thai-humanizer), diagram-design (cathrynlavery/diagram-design) |

## เริ่มใช้

1. ปิดแล้วเปิด Claude Code หรือ Codex ใหม่ ในโฟลเดอร์โครงการที่แชร์กับทีม (หรือโฟลเดอร์ว่างที่จะเป็นโครงการ)
2. พิมพ์ว่า `เริ่มงาน`
3. ถ้ายังไม่ได้ตั้งค่าโครงการ AI จะถามทีละข้อพร้อมคำตอบที่แนะนำ สรุปให้ยืนยัน แล้วสร้างโครงสร้างโฟลเดอร์ คัดลอก Skill ลง `.claude/skills` และ `.agents/skills` ของโครงการ ลงทะเบียนคุณ และเติม `_claude/PROJECT.md`
4. ถ้าตั้งค่าแล้ว AI จะถามชื่อ รหัส และบทบาทของคุณในครั้งแรก แล้วสรุปงานที่รออยู่

คู่มือเต็ม: `skills/netsuite-team-collab/README_TH.md` | เหตุผลการออกแบบ: `skills/netsuite-team-collab/DESIGN.md`

## ทดสอบ

```
python3 -m unittest discover -s skills/netsuite-team-collab/tests
python3 -m unittest discover -s skills/netsuite-ice-dev-standard/tests
```

MIT License. Skill ประกอบจากที่อื่นใช้สัญญาอนุญาตของเจ้าของแต่ละตัว
