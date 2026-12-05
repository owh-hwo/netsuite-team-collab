# GIT ที่อยู่ของ Source Code โครงการ {{PROJECT_NAME}}

> เอกสารภายใน iCE ห้ามส่งลูกค้า | เจ้าของไฟล์: TC | สร้างเมื่อ {{DATE}}

Git Repository คือ Source of Truth ของ SuiteScript และ SDF Object (Governance ข้อ 2.1) โฟลเดอร์ที่ซิงก์นี้เก็บเฉพาะตัวชี้และ Release Snapshot

- ห้ามสร้างหรือ Clone Git Repository ในโฟลเดอร์ที่ซิงก์ (Google Drive, OneDrive, SharePoint) ให้ Clone ไว้ในเครื่องนอกโฟลเดอร์นี้
- ห้ามใส่ Token หรือข้อมูลเข้าระบบในไฟล์นี้

| เรื่อง | ค่า |
|---|---|
| Repository URL | [TBD] |
| Branch หลัก | main [สมมติฐาน] |
| รูปแบบชื่อ Branch | `feature/<รหัสงาน>-<คำอธิบายสั้น>` |
| รูปแบบ Tag ของ Release | `vX.Y.Z` [สมมติฐาน] |
| ผู้ตรวจ Pull Request | [TBD] (ต้องไม่ใช่ผู้พัฒนา) |

Release Snapshot: เมื่อ Release ผ่านแล้ว ให้วางสำเนา Package ที่ Deploy พร้อม Tag ไว้ที่ `40-Build/Release Snapshot/<Tag>/` เพื่อใช้อ้างอิง ไม่ใช้พัฒนาต่อ
