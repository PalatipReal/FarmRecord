"""เลือกข้อมูลอ่านอย่างเดียว ดูตัวอย่าง คัดลอกหรือบันทึกให้ผู้ใช้นำไปแนบ AI"""
import logging
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import QSignalBlocker, Qt
from PySide6.QtGui import QStandardItem, QStandardItemModel
from PySide6.QtWidgets import (QAbstractItemView, QApplication, QCheckBox, QComboBox, QDialog, QFileDialog,
    QHBoxLayout, QHeaderView, QPlainTextEdit, QPushButton, QSplitter, QTableView, QVBoxLayout)

from app.core.activity_printing import KIND_LABELS
from app.core.ai_export import AIExportOptions, TZ, build_ai_export, export_json, export_markdown
from app.core.journal import describe_journal
from app.core.thaidate import format_be
from app.core.validate import ValidationError
from app.db.ai_export_file import save_text
from app.ui_qt.diagnostics import record_feedback
from app.ui_qt.forms import confirm
from app.ui_qt.widgets import label


class AIExportDialog(QDialog):
    def __init__(self, profile, entries, scope="", parent=None):
        super().__init__(parent)
        self.profile, self.scope = profile, scope
        self.entries = tuple({(kind, record.id): (kind, record) for kind, record in entries}.values())
        self.snapshot_at = datetime.now(TZ)
        self.checked = {(kind, record.id) for kind, record in self.entries}
        self.setWindowTitle("ส่งข้อมูลให้ AI")
        self.resize(940, 760)
        self.setMinimumSize(720, 560)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 24, 24, 16)
        layout.setSpacing(8)
        layout.addWidget(label("ส่งข้อมูลให้ AI", "heading"))
        layout.addWidget(label("สร้างไฟล์หรือคัดลอกข้อความ เพื่อนำไปแนบ AI ด้วยตนเอง", "muted"))
        layout.addWidget(label("สวน: " + profile["name"] + " • " + scope, "muted"))
        kinds = QHBoxLayout()
        kinds.addWidget(label("กิจกรรม"))
        self.kinds = {}
        available = {kind for kind, _ in self.entries}
        for kind, caption in KIND_LABELS.items():
            box = QCheckBox(caption)
            box.setChecked(kind in available)
            box.setEnabled(kind in available)
            if kind not in available:
                box.setToolTip("ไม่มีประเภทนี้ในผลค้นหาปัจจุบัน")
            box.toggled.connect(self.refresh_table)
            self.kinds[kind] = box
            kinds.addWidget(box)
        kinds.addStretch()
        layout.addLayout(kinds)
        fields = QHBoxLayout()
        self.fields = {}
        for key, caption in (("costs", "ต้นทุนและค่าแรง"), ("unit_prices", "ราคาต่อหน่วย"), ("notes", "หมายเหตุ")):
            box = QCheckBox(caption)
            box.toggled.connect(self.update_preview)
            self.fields[key] = box
            fields.addWidget(box)
        fields.addStretch()
        layout.addLayout(fields)
        controls = QHBoxLayout()
        controls.addWidget(label("รูปแบบ"))
        self.file_format = QComboBox()
        self.file_format.setAccessibleName("รูปแบบไฟล์ส่งข้อมูลให้ AI")
        self.file_format.addItem("Markdown (.md) — อ่านง่าย", "md")
        self.file_format.addItem("JSON (.json) — ข้อมูลเป็นโครงสร้าง", "json")
        self.file_format.currentIndexChanged.connect(self.update_preview)
        controls.addWidget(self.file_format)
        controls.addStretch()
        for caption, selected in (("เลือกทั้งหมด", True), ("ล้างที่เลือก", False)):
            button = QPushButton(caption)
            button.clicked.connect(lambda _checked, value=selected: self.check_all(value))
            controls.addWidget(button)
        layout.addLayout(controls)
        self.model = QStandardItemModel(self)
        self.table = QTableView()
        self.table.setAccessibleName("เลือกกิจกรรมส่งออกให้ AI")
        self.table.setModel(self.model)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setAlternatingRowColors(True)
        self.table.verticalHeader().hide()
        self.table.verticalHeader().setDefaultSectionSize(42)
        self.table.setMinimumHeight(110)
        self.model.itemChanged.connect(self.item_changed)
        self.preview = QPlainTextEdit()
        self.preview.setReadOnly(True)
        self.preview.setAccessibleName("ตัวอย่างข้อมูลที่จะส่งออกให้ AI")
        self.preview.setMinimumHeight(130)
        split = QSplitter(Qt.Orientation.Vertical)
        split.addWidget(self.table)
        split.addWidget(self.preview)
        split.setSizes([170, 300])
        layout.addWidget(split, 1)
        self.status = label("", "muted")
        layout.addWidget(self.status)
        self.error = label("", "error")
        self.error.hide()
        layout.addWidget(self.error)
        actions = QHBoxLayout()
        close = QPushButton("ปิด")
        close.clicked.connect(self.reject)
        actions.addWidget(close)
        actions.addStretch()
        self.copy_button = QPushButton("คัดลอกข้อความ")
        self.copy_button.clicked.connect(self.copy_text)
        self.save_button = QPushButton("บันทึกไฟล์…")
        self.save_button.setProperty("role", "primary")
        self.save_button.clicked.connect(self.save_file)
        for button in (self.copy_button, self.save_button):
            button.setAutoDefault(False)
            actions.addWidget(button)
        layout.addLayout(actions)
        self.refresh_table()

    def selected_entries(self):
        return tuple((kind, record) for kind, record in self.entries if self.kinds[kind].isChecked() and (kind, record.id) in self.checked)

    def document(self):
        options = AIExportOptions(kinds=tuple(kind for kind, box in self.kinds.items() if box.isChecked()),
                                  **{key: box.isChecked() for key, box in self.fields.items()})
        return build_ai_export(self.selected_entries(), options, self.profile["name"], self.scope, snapshot_at=self.snapshot_at, available_count=len(self.entries))

    def output_text(self):
        document = self.document()
        return export_json(document) if self.file_format.currentData() == "json" else export_markdown(document)

    def refresh_table(self, *_):
        if not hasattr(self, "model"):
            return
        with QSignalBlocker(self.model):
            self.model.clear()
            self.model.setHorizontalHeaderLabels(["ส่งออก", "วันที่ พ.ศ.", "กิจกรรม", "แปลง", "ปี / ระยะ"])
            for kind, record in sorted(self.entries, key=lambda pair: (pair[1].data.activity_date, pair[0], pair[1].id)):
                if not self.kinds[kind].isChecked():
                    continue
                check = QStandardItem()
                check.setCheckable(True)
                check.setCheckState(Qt.CheckState.Checked if (kind, record.id) in self.checked else Qt.CheckState.Unchecked)
                check.setData((kind, record.id), Qt.ItemDataRole.UserRole)
                caption = record.data.activity_name if kind == "general" else KIND_LABELS[kind]
                row = [check] + [QStandardItem(value) for value in (format_be(record.data.activity_date), caption, record.plot_name, describe_journal(record.data.journal))]
                for item in row:
                    item.setEditable(False)
                self.model.appendRow(row)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        self.table.horizontalHeader().setStretchLastSection(True)
        for column, width in enumerate((58, 112, 125, 135, 210)):
            self.table.horizontalHeader().resizeSection(column, width)
        self.update_preview()

    def item_changed(self, item):
        if item.column() == 0:
            key = tuple(item.data(Qt.ItemDataRole.UserRole))
            self.checked.add(key) if item.checkState() == Qt.CheckState.Checked else self.checked.discard(key)
            self.update_preview()

    def check_all(self, selected):
        with QSignalBlocker(self.model):
            for row in range(self.model.rowCount()):
                item = self.model.item(row, 0)
                key = tuple(item.data(Qt.ItemDataRole.UserRole))
                self.checked.add(key) if selected else self.checked.discard(key)
                item.setCheckState(Qt.CheckState.Checked if selected else Qt.CheckState.Unchecked)
        self.update_preview()

    def update_preview(self, *_):
        if not hasattr(self, "preview"):
            return
        count = len(self.selected_entries())
        self.copy_button.setEnabled(count > 0)
        self.save_button.setEnabled(count > 0)
        if count:
            try:
                text = self.output_text()
            except ValidationError as error:
                self.copy_button.setEnabled(False)
                self.save_button.setEnabled(False)
                self.preview.clear()
                self.fail(error)
                return
            self.preview.setPlainText(text[:120000] + ("\n\n[แสดงตัวอย่างเฉพาะส่วนต้น ไฟล์และข้อความที่คัดลอกมีข้อมูลครบ]" if len(text) > 120000 else ""))
        else:
            self.preview.setPlainText("เลือกกิจกรรมที่จะส่งออกอย่างน้อย 1 รายการ")
        self.status.setText(f"เลือกส่งออก {count} กิจกรรม • ข้อมูลที่บันทึกแล้ว ณ เวลาเปิดหน้าต่างนี้")
        self.error.hide()

    def fail(self, error):
        if not isinstance(error, ValidationError):
            logging.exception("Cannot export activity data for AI")
        message = str(error) if isinstance(error, ValidationError) else "บันทึกไฟล์ไม่ได้ กรุณาตรวจพื้นที่ว่างและสิทธิ์เขียน แล้วลองใหม่"
        self.error.setText(message)
        self.error.show()
        record_feedback(self, "ส่งข้อมูลให้ AI", message)

    def copy_text(self):
        try:
            QApplication.clipboard().setText(self.output_text())
            self.status.setText(f"คัดลอก {len(self.selected_entries())} กิจกรรมแล้ว นำไปวางในแชต AI ได้")
            self.error.hide()
        except ValidationError as error:
            self.fail(error)

    def save_file(self):
        try:
            text = self.output_text()
            extension = self.file_format.currentData()
            path, _ = QFileDialog.getSaveFileName(self, "ส่งออกข้อมูลให้ AI", "ข้อมูลสวนสำหรับAI." + extension,
                                                f"{'Markdown' if extension == 'md' else 'JSON'} (*.{extension})")
            if not path:
                return
            target = Path(path) if Path(path).suffix.lower() == "." + extension else Path(path + "." + extension)
            if str(target) != path and target.exists() and not confirm(self, "แทนที่ไฟล์ส่งออก", str(target), "แทนที่ไฟล์"):
                return
            save_text(target, text)
            self.status.setText("บันทึกแล้ว: " + str(target))
            self.error.hide()
        except (ValidationError, OSError) as error:
            self.fail(error)
