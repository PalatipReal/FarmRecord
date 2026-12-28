"""เปิดฐานข้อมูลที่ผู้ใช้เลือก ไม่เติมข้อมูลจำลองในรุ่น EXE"""
from PySide6.QtWidgets import QDialog, QFileDialog, QPushButton, QVBoxLayout

from app.db.release_settings import user_folder
from app.ui_qt.widgets import label


class StartupDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.selection = None
        self.setWindowTitle("FarmRecord — เลือกข้อมูลสวน")
        self.resize(620, 360)
        self.setMinimumSize(500, 340)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 24, 24, 24)
        layout.setSpacing(16)
        layout.addWidget(label("เลือกข้อมูลสวนที่จะใช้งาน", "heading"))
        layout.addWidget(label("ใช้ไฟล์ .db เดิมได้โดยไม่ต้องย้ายข้อมูล โปรแกรมจะจำไฟล์ที่เปิดสำเร็จไว้สำหรับครั้งถัดไป", "muted"))
        existing = QPushButton("เปิดฐานข้อมูลเดิม…")
        existing.setProperty("role", "primary")
        existing.clicked.connect(self.open_existing)
        layout.addWidget(existing)
        new = QPushButton("สร้างฐานข้อมูลใหม่…")
        new.clicked.connect(self.create_new)
        layout.addWidget(new)
        layout.addWidget(label("เก็บไฟล์ข้อมูลและโฟลเดอร์ farm_media ไว้ด้วยกัน รูปสินค้าอยู่ภายนอกตัวโปรแกรม", "muted"))
        layout.addStretch()
        cancel = QPushButton("ปิด")
        cancel.clicked.connect(self.reject)
        layout.addWidget(cancel)

    def open_existing(self):
        path, _ = QFileDialog.getOpenFileName(self, "เลือกฐานข้อมูล FarmRecord เดิม", "", "ฐานข้อมูล SQLite (*.db);;ทุกไฟล์ (*)")
        if path:
            self.selection = path, False
            self.accept()

    def create_new(self):
        folder = user_folder()
        folder.mkdir(parents=True, exist_ok=True)
        path, _ = QFileDialog.getSaveFileName(self, "สร้างฐานข้อมูลสวนใหม่", str(folder / "farm.db"), "ฐานข้อมูล SQLite (*.db)")
        if path:
            self.selection = path if path.lower().endswith(".db") else path + ".db", True
            self.accept()


def choose_database():
    dialog = StartupDialog()
    try:
        dialog.exec()
        return dialog.selection
    finally:
        dialog.deleteLater()
