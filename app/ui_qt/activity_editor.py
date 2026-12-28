"""แก้ข้อมูลเต็มของกิจกรรมจากประวัติ โดยใช้ฟอร์มและกฎเดียวกับหน้าบันทึก"""
from PySide6.QtWidgets import QDialog, QVBoxLayout

from app.core.validate import ValidationError
from app.ui_qt.activity_navigation import ACTIVITY_LABELS
from app.ui_qt.other_activity_page import OtherActivityPage
from app.ui_qt.spray_page import SprayPage
from app.ui_qt.widgets import label


class ActivityEditor(QDialog):
    def __init__(self, conn, app_window, kind, profile_id, activity_id, parent=None):
        super().__init__(parent)
        self.setWindowTitle(f"แก้ไข{ACTIVITY_LABELS[kind]} #{activity_id}")
        self.resize(1000, 780)
        self.setMinimumSize(740, 580)
        self.result_id = None
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 16, 0, 0)
        heading = label(f"แก้ไข{ACTIVITY_LABELS[kind]} #{activity_id}", "heading")
        heading.setContentsMargins(24, 0, 24, 0)
        layout.addWidget(heading)
        self.page = SprayPage(conn, app_window, editor=True) if kind == "spray" else OtherActivityPage(conn, app_window, kind, editor=True)
        layout.addWidget(self.page)
        self.page.profile_changed(profile_id)
        if not self.page.load_activity(activity_id):
            self.deleteLater()
            raise ValidationError("ไม่พบกิจกรรมในโปรไฟล์นี้ กรุณารีเฟรชรายการ")
        self.page.activity_saved.connect(self.saved)
        self.page.cancel_edit.connect(self.reject)

    def saved(self, activity_id):
        self.result_id = activity_id
        self.accept()

    def reject(self):
        if self.page.confirm_discard("ปิดหน้าต่างแก้ไขกิจกรรม"):
            super().reject()
