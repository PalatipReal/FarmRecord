"""จัดการโปรไฟล์ รวมรายการปิดใช้งานโดยไม่เปลี่ยนโปรไฟล์ปัจจุบันจากการเลือกแถว"""
import logging
import sqlite3

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QCheckBox, QDialog, QHBoxLayout, QPushButton, QVBoxLayout

from app.core.validate import ValidationError
from app.db import repo
from app.ui_qt.forms import confirm, text_field
from app.ui_qt.profile_editor import ProfileEditor
from app.ui_qt.widgets import TableModel, label, table_view


class ProfileManager(QDialog):
    profiles_changed = Signal()

    def __init__(self, conn, current_id=None, parent=None):
        super().__init__(parent)
        self.conn = conn
        self.current_id = current_id
        self.selected_profile_id = None
        self.profiles = []
        self.setWindowTitle("จัดการโปรไฟล์และเจ้าของ")
        self.resize(880, 600)
        self.setMinimumSize(740, 520)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 24, 24, 24)
        layout.setSpacing(12)
        layout.addWidget(label("จัดการโปรไฟล์และเจ้าของ", "heading"))
        layout.addWidget(label("เลือกแถวเพื่อแก้ไข หรือกดใช้โปรไฟล์นี้เพื่อเปลี่ยนสวนที่กำลังใช้งาน", "muted"))
        toolbar = QHBoxLayout()
        self.search = text_field("", "ค้นหาโปรไฟล์หรือเจ้าของ")
        self.search.setPlaceholderText("ค้นหาโปรไฟล์หรือชื่อเจ้าของ")
        self.search.setClearButtonEnabled(True)
        toolbar.addWidget(self.search, 1)
        self.include_inactive = QCheckBox("รวมโปรไฟล์ที่ปิดใช้งาน")
        self.include_inactive.toggled.connect(self.reload)
        toolbar.addWidget(self.include_inactive)
        layout.addLayout(toolbar)
        self.model = TableModel(["ชื่อโปรไฟล์", "ชื่อเจ้าของ", "สถานะ"], self)
        self.table, self.proxy = table_view(self.model, self)
        self.table.setAccessibleName("รายการโปรไฟล์ทั้งหมด")
        self.table.sortByColumn(0, Qt.SortOrder.AscendingOrder)
        layout.addWidget(self.table, 1)
        self.summary = label("", "muted")
        layout.addWidget(self.summary)
        self.note = label("", "muted")
        layout.addWidget(self.note)
        actions = QHBoxLayout()
        self.add_button = QPushButton("เพิ่มโปรไฟล์")
        self.add_button.clicked.connect(self.add_profile)
        self.edit_button = QPushButton("แก้ไขโปรไฟล์")
        self.edit_button.clicked.connect(self.edit_profile)
        self.toggle_button = QPushButton("ปิดใช้งาน")
        self.toggle_button.clicked.connect(self.toggle_profile)
        self.delete_button = QPushButton("ลบโปรไฟล์…")
        self.delete_button.setProperty("role", "danger")
        self.delete_button.clicked.connect(self.delete_profile)
        for button in (self.add_button, self.edit_button, self.toggle_button, self.delete_button):
            button.setAutoDefault(False)
            actions.addWidget(button)
        layout.addLayout(actions)
        self.error_label = label("", "error")
        self.error_label.hide()
        layout.addWidget(self.error_label)
        footer = QHBoxLayout()
        footer.addStretch()
        close = QPushButton("ปิด")
        close.clicked.connect(self.reject)
        close.setAutoDefault(False)
        self.use_button = QPushButton("ใช้โปรไฟล์นี้")
        self.use_button.setProperty("role", "primary")
        self.use_button.clicked.connect(self.use_profile)
        footer.addWidget(close)
        footer.addWidget(self.use_button)
        layout.addLayout(footer)
        self.search.textChanged.connect(self.filter_profiles)
        self.table.selectionModel().selectionChanged.connect(self.update_selection)
        self.table.activated.connect(self.edit_profile)
        self.reload(select_id=current_id)

    def selected_profile(self):
        selected = self.table.selectionModel().selectedRows()
        if selected:
            row = self.proxy.mapToSource(selected[0]).row()
            return self.profiles[row]
        return None

    def reload(self, _checked=False, select_id=None):
        previous = self.selected_profile()
        target = select_id if select_id is not None else (previous["id"] if previous else self.current_id)
        self.profiles = list(repo.list_profiles(self.conn, self.include_inactive.isChecked()))
        self.model.replace([(p["name"], p["owner_name"], "ใช้งาน" if p["active"] else "ปิดใช้งาน") for p in self.profiles])
        self.filter_profiles(self.search.text())
        for row, profile in enumerate(self.profiles):
            if profile["id"] == target:
                index = self.proxy.mapFromSource(self.model.index(row, 0))
                if index.isValid():
                    self.table.selectRow(index.row())
                break
        self.update_selection()

    def filter_profiles(self, text):
        self.proxy.setFilterFixedString(text.strip())
        count = self.proxy.rowCount()
        self.summary.setText(f"แสดง {count} จาก {len(self.profiles)} โปรไฟล์" if count else "ไม่พบโปรไฟล์ ล้างคำค้นหา รวมที่ปิดใช้งาน หรือเพิ่มโปรไฟล์ใหม่")
        self.update_selection()

    def update_selection(self, *_):
        profile = self.selected_profile()
        for button in (self.edit_button, self.toggle_button, self.delete_button):
            button.setEnabled(profile is not None)
        self.use_button.setEnabled(bool(profile and profile["active"]))
        self.toggle_button.setText("ปิดใช้งาน" if profile is None or profile["active"] else "เปิดใช้งาน")
        self.note.setText("หมายเหตุ: " + (profile["note"] or "—") if profile else "เลือกโปรไฟล์จากตารางเพื่อจัดการ")

    def add_profile(self):
        dialog = ProfileEditor(self.conn, parent=self)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self.search.clear()
            self.reload(select_id=dialog.result_id)
            self.profiles_changed.emit()

    def edit_profile(self, *_):
        selected = self.selected_profile()
        if selected is None:
            return
        profile = repo.get_profile(self.conn, selected["id"])
        if profile is None:
            self.reload()
            return
        dialog = ProfileEditor(self.conn, profile, self)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self.search.clear()
            self.reload(select_id=dialog.result_id)
            self.profiles_changed.emit()

    def _mutate(self, operation, select_id=None):
        self.error_label.hide()
        try:
            operation()
        except ValidationError as error:
            self.error_label.setText(str(error))
            self.error_label.show()
            return False
        except sqlite3.Error:
            logging.exception("Cannot change Qt profile")
            self.error_label.setText("ทำรายการไม่ได้ กรุณาตรวจไฟล์ข้อมูลแล้วลองใหม่")
            self.error_label.show()
            return False
        self.reload(select_id=select_id)
        self.profiles_changed.emit()
        return True

    def toggle_profile(self):
        selected = self.selected_profile()
        profile = repo.get_profile(self.conn, selected["id"]) if selected else None
        if profile is None:
            self.reload()
            return
        active = bool(profile["active"])
        if active and not confirm(self, "ปิดใช้งานโปรไฟล์", f'ปิดใช้งาน "{profile["name"]}" หรือไม่?\n\nข้อมูลแปลง พืช และประวัติยังอยู่ครบ เปิดกลับได้โดยเลือก “รวมโปรไฟล์ที่ปิดใช้งาน”', "ปิดใช้งาน"):
            return
        self._mutate(lambda: repo.set_profile_active(self.conn, profile["id"], not active), profile["id"])

    def delete_profile(self):
        selected = self.selected_profile()
        profile = repo.get_profile(self.conn, selected["id"]) if selected else None
        if profile is None:
            self.reload()
            return
        if confirm(self, "ลบโปรไฟล์ถาวร", f'ลบโปรไฟล์ "{profile["name"]}" อย่างถาวรหรือไม่?\n\nแปลงและรายการพืชทั้งหมดใต้โปรไฟล์นี้จะถูกลบด้วย การลบย้อนกลับไม่ได้\nโปรไฟล์ที่มีประวัติกิจกรรมจะลบไม่ได้', "ลบโปรไฟล์ถาวร"):
            self._mutate(lambda: repo.delete_profile(self.conn, profile["id"]))

    def use_profile(self):
        selected = self.selected_profile()
        profile = repo.get_profile(self.conn, selected["id"]) if selected else None
        if profile and profile["active"]:
            self.selected_profile_id = profile["id"]
            self.accept()
        else:
            self.reload()
