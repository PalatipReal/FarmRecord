"""ส่วนร่วมของฟอร์ม: ข้อผิดพลาดใกล้ปุ่มบันทึก และยืนยันก่อนละทิ้งแบบร่าง"""
import logging
import sqlite3

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog, QFormLayout, QHBoxLayout, QLineEdit, QMessageBox,
    QPushButton, QScrollArea, QVBoxLayout, QWidget,
)

from app.core.validate import ValidationError
from app.ui_qt.widgets import label
from app.ui_qt.diagnostics import record_feedback


def confirm(parent, title, message, action="ยืนยัน"):
    box = QMessageBox(parent)
    box.setWindowTitle(title)
    box.setTextFormat(Qt.TextFormat.PlainText)
    box.setText(message)
    box.setIcon(QMessageBox.Icon.Question)
    proceed = box.addButton(action, QMessageBox.ButtonRole.AcceptRole)
    cancel = box.addButton("ยกเลิก", QMessageBox.ButtonRole.RejectRole)
    box.setDefaultButton(cancel)
    box.setEscapeButton(cancel)
    box.exec()
    return box.clickedButton() == proceed


def text_field(text="", accessible_name=""):
    entry = QLineEdit(text)
    entry.setAccessibleName(accessible_name)
    return entry


class SaveDialog(QDialog):
    def __init__(self, parent, title):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.result_id = None
        self._initial_state = None
        self._saving = False
        outer = QVBoxLayout(self)
        outer.setContentsMargins(24, 24, 24, 24)
        outer.setSpacing(12)
        outer.addWidget(label(title, "heading"))
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        page = QWidget()
        self.body = QVBoxLayout(page)
        self.body.setContentsMargins(0, 0, 6, 0)
        self.body.setSpacing(12)
        scroll.setWidget(page)
        outer.addWidget(scroll, 1)
        self.form = QFormLayout()
        self.form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
        self.form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        self.form.setHorizontalSpacing(16)
        self.form.setVerticalSpacing(12)
        self.body.addLayout(self.form)
        self.error_label = label("", "error")
        self.error_label.setVisible(False)
        outer.addWidget(self.error_label)
        buttons = QHBoxLayout()
        buttons.addWidget(label("* ต้องกรอก", "muted"))
        buttons.addStretch()
        cancel = QPushButton("ยกเลิก")
        cancel.clicked.connect(self.reject)
        self.save_button = QPushButton("บันทึก")
        self.save_button.setProperty("role", "primary")
        # Enter ในฟอร์มพืชต้องไม่บันทึกทั้งแปลงโดยไม่ตั้งใจ
        self.save_button.setAutoDefault(False)
        cancel.setAutoDefault(False)
        self.save_button.clicked.connect(self.submit)
        buttons.addWidget(cancel)
        buttons.addWidget(self.save_button)
        outer.addLayout(buttons)

    def add_field(self, caption, widget):
        caption_label = label(caption)
        caption_label.setBuddy(widget)
        self.form.addRow(caption_label, widget)
        return widget

    def finish_setup(self, first_field):
        self._initial_state = self.snapshot()
        first_field.setFocus()

    def show_error(self, message):
        self.error_label.setText(str(message))
        self.error_label.setVisible(True)
        record_feedback(self, "ตรวจข้อมูลในฟอร์ม", message)

    def submit(self):
        if self._saving:
            return
        self._saving = True
        self.save_button.setEnabled(False)
        self.error_label.setVisible(False)
        try:
            result = self.save()
            if result is not None:
                self.result_id = result
                self.accept()
        except ValidationError as error:
            self.show_error(error)
        except sqlite3.Error:
            logging.exception("Cannot save Qt form")
            self.show_error("บันทึกไม่ได้ กรุณาตรวจว่าไฟล์ข้อมูลไม่ถูกล็อก แล้วลองใหม่ ข้อมูลที่กรอกยังอยู่")
        finally:
            self._saving = False
            self.save_button.setEnabled(True)

    def reject(self):
        if self._initial_state is not None and self.snapshot() != self._initial_state:
            if not confirm(self, "ละทิ้งข้อมูลที่แก้ไข", "มีข้อมูลที่ยังไม่บันทึก ต้องการละทิ้งแล้วปิดหน้าต่างนี้หรือไม่?", "ละทิ้งข้อมูล"):
                return
        super().reject()

    def snapshot(self):
        raise NotImplementedError

    def save(self):
        raise NotImplementedError
