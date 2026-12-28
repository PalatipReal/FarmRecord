"""กรอกโปรไฟล์โดยใช้ validation และ repository เดิม"""
from PySide6.QtWidgets import QPlainTextEdit

from app.core.plots import build_profile_data
from app.core.validate import ValidationError
from app.db import repo
from app.ui_qt.forms import SaveDialog, text_field


class ProfileEditor(SaveDialog):
    def __init__(self, conn, profile=None, parent=None):
        super().__init__(parent, "แก้ไขโปรไฟล์" if profile else "เพิ่มโปรไฟล์")
        self.conn = conn
        self.profile_id = profile["id"] if profile else None
        self.resize(620, 440)
        self.setMinimumSize(500, 380)
        self.name = self.add_field("ชื่อโปรไฟล์ *", text_field(profile["name"] if profile else "", "ชื่อโปรไฟล์"))
        self.name.setPlaceholderText("เช่น สวนบ้านนา")
        self.owner = self.add_field("ชื่อเจ้าของ", text_field(profile["owner_name"] if profile else "", "ชื่อเจ้าของ"))
        self.note = QPlainTextEdit(profile["note"] if profile else "")
        self.note.setAccessibleName("หมายเหตุโปรไฟล์")
        self.note.setMinimumHeight(90)
        self.add_field("หมายเหตุ", self.note)
        self.body.addStretch()
        self.finish_setup(self.name)

    def snapshot(self):
        return self.name.text(), self.owner.text(), self.note.toPlainText()

    def save(self):
        if self.profile_id is not None and repo.get_profile(self.conn, self.profile_id) is None:
            raise ValidationError("โปรไฟล์นี้ถูกลบแล้ว กรุณาปิดหน้าต่างและรีเฟรชรายการ")
        data = build_profile_data(*self.snapshot())
        return repo.save_profile(self.conn, data, self.profile_id)
