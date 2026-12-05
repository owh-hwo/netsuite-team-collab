# Handoff: {{TOPIC}}

- **สถานะ:** {{STATUS}}
- **ประเภท:** {{TYPE}} | {{TYPE_TITLE}} | {{GATE}}
- **วันที่:** {{DATE}}
- **ผู้เขียน:** {{FROM_NAME}} ({{FROM_CODE}})
- **ส่งต่อให้:** {{TO}}
- **รหัสงาน:** {{WORK}}
- **ตอบไฟล์:** {{REPLY_TO}}
- **ตอบว่า:** {{ACK}}

เอกสารภายใน iCE ห้ามส่งลูกค้า | สถานะแก้ได้เฉพาะผู้เขียนไฟล์นี้ | ผู้รับตอบเป็นไฟล์ใหม่ ไม่แก้ไฟล์นี้

## 1. สรุปสิ่งที่ส่งต่อ

- <ระบุ สิ่งที่ให้พัฒนา และขอบเขตที่ไม่รวม>

## 2. เช็กลิสต์ก่อนส่ง (Governance Gate 2 และ Definition of Ready)

ติ๊ก [x] เมื่อมีข้อมูลแล้ว และเขียนข้อมูลหรือทางอ้างอิงไฟล์ต่อท้าย ข้อที่ไม่เกี่ยวข้องให้ติ๊กแล้วเขียนว่า ไม่เกี่ยวข้อง พร้อมเหตุผล

<!-- nsteam:checklist:begin -->
- [ ] **Technical Design:** <ระบุ ไฟล์ใน 40-Build/Tech Design พร้อมรุ่น และผลอนุมัติตามระดับความเสี่ยง>
- [ ] **Object Inventory:** <ระบุ รายการ Object ที่สร้างหรือแก้ หรือไฟล์ใน 40-Build/Object Inventory>
- [ ] **Track:** <ระบุ SDF หรือ SuiteBundle>
- [ ] **Script Type:** <ระบุ เช่น User Event, Map/Reduce, Suitelet>
- [ ] **Script ID และ Naming Convention:** <ระบุ เช่น customscript_ice_<module>_<function> ตามกติกาใน PROJECT.md>
- [ ] **Dependency:** <ระบุ Feature, Object หรือ Script อื่นที่ต้องมีก่อน>
- [ ] **Trigger Point:** <ระบุ จุดที่ Script ทำงาน เช่น beforeSubmit ของ Record ใด>
- [ ] **Execution Context:** <ระบุ เช่น UI, CSV Import, REST, Scheduled>
- [ ] **Governance Estimation:** <ระบุ ประมาณการ Usage Unit และวิธีรับมือเมื่อใกล้เพดาน>
- [ ] **Error Handling และ Logging:** <ระบุ วิธีจัดการข้อผิดพลาด และระดับ Log>
- [ ] **Retry Mechanism และ Duplicate Prevention:** <ระบุ วิธีทำซ้ำอย่างปลอดภัย และกันรายการซ้ำ>
- [ ] **Permission Model:** <ระบุ Run-as Role, Audience และสิทธิ์ขั้นต่ำ>
- [ ] **Data Migration:** <ระบุ งานข้อมูลที่ต้องทำคู่กัน>
- [ ] **Deployment Sequence:** <ระบุ ลำดับ Deploy และ Account เป้าหมายตามชื่อย่อ>
- [ ] **Rollback Strategy:** <ระบุ วิธีถอยกลับทางเทคนิค>
- [ ] **Git Repository และ Branch:** <ระบุ ตาม 40-Build/GIT.md และชื่อ Branch ที่ให้ใช้>
- [ ] **Unit Test ที่คาดหวัง:** <ระบุ Logic ที่ต้องมี Unit Test>
<!-- nsteam:checklist:end -->

## 3. รายการที่ยังขาด (ตรวจอัตโนมัติ ผู้รับโปรดทราบ)

<!-- nsteam:missing:begin -->
- ยังไม่ได้ตรวจ
<!-- nsteam:missing:end -->

## 4. ไฟล์อ้างอิง

- <ระบุ ทางอ้างอิงนับจากโฟลเดอร์โครงการ พร้อมรุ่น VxxRyy หรือ Link ของ Git>

## 5. งานค้างและขั้นต่อไป

- <ระบุ งาน> | ผู้รับ: <รหัสบุคคลหรือบทบาท> | กำหนด: <วันที่>

## 6. สิ่งที่พบ (ข้อเท็จจริงและหลักฐาน)

- <ระบุ ข้อเท็จจริง> | ที่มา: <เอกสาร หน้า หรือ Record ใน NetSuite ระบุ Account ด้วยชื่อย่อ เช่น SB1>

## 7. เสนอขึ้นความจำกลาง

เจ้าของไฟล์ความจำกลางเป็นผู้ตัดสินและแก้ไฟล์เอง (PROJECT.md: PM | DECISIONS-FUNC.md: FC | DECISIONS-TECH.md: TC และ DEV)

- ไม่มี

## 8. คำถามถึงผู้รับ

- ไม่มี
