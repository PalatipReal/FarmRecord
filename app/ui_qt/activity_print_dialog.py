"""เลือกกิจกรรม/คอลัมน์ก่อนพิมพ์ ตารางจากข้อมูลที่บันทึกแล้วเท่านั้น"""
import logging
from pathlib import Path

from PySide6.QtCore import QSignalBlocker, Qt
from PySide6.QtGui import QStandardItem, QStandardItemModel
from PySide6.QtPrintSupport import QPrintDialog, QPrinterInfo, QPrintPreviewDialog
from PySide6.QtWidgets import (
    QAbstractItemView, QCheckBox, QComboBox, QDialog, QFileDialog, QGridLayout,
    QHBoxLayout, QHeaderView, QPushButton, QTableView, QVBoxLayout,
)

from app.core.activity_printing import KIND_LABELS, PrintOptions, build_report
from app.core.journal import describe_journal
from app.core.thaidate import format_be
from app.core.validate import ValidationError
from app.ui_qt.activity_print_document import export_pdf, make_printer, paint_report
from app.ui_qt.diagnostics import record_feedback
from app.ui_qt.widgets import label
from app.ui_qt.forms import confirm


class ActivityPrintDialog(QDialog):
    def __init__(self, profile, entries, scope="", parent=None):
        super().__init__(parent)
        self.profile, self.entries, self.scope = profile, entries, scope
        self.checked = {(kind, record.id) for kind, record in entries}
        self.setWindowTitle("พิมพ์ตารางกิจกรรม")
        self.resize(1000, 760)
        self.setMinimumSize(740, 600)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 24, 24, 16)
        layout.setSpacing(8)
        layout.addWidget(label("พิมพ์ตารางกิจกรรม", "heading"))
        layout.addWidget(label("สวน: " + profile["name"] + " • " + scope, "muted"))
        types = QHBoxLayout()
        types.addWidget(label("เลือกกิจกรรม"))
        self.kinds = {}
        for kind, caption in KIND_LABELS.items():
            box = QCheckBox(caption)
            box.setChecked(kind != "general")
            box.toggled.connect(self.refresh_table)
            self.kinds[kind] = box
            types.addWidget(box)
        types.addStretch()
        layout.addLayout(types)
        columns = QGridLayout()
        self.fields = {}
        for index, (key, caption, checked) in enumerate((
            ("material_type", "ประเภทวัสดุ", False), ("ingredients", "สารสำคัญ (พ่นยา)", False), ("notes", "หมายเหตุ", False),
            ("prices", "ราคาต่อหน่วย", False), ("costs", "ต้นทุนและยอดรวม", False), ("labor", "ค่าแรง", False),
        )):
            box = QCheckBox(caption)
            box.setChecked(checked)
            self.fields[key] = box
            columns.addWidget(box, index // 3, index % 3)
        layout.addLayout(columns)
        self.fields["costs"].setToolTip("ยอดรวมกิจกรรมรวมค่าแรง แม้ไม่แสดงค่าแรงแยก")
        for key in ("material_type", "ingredients", "prices"):
            self.fields[key].setToolTip("แสดงรายละเอียดต่อท้ายวัสดุแต่ละตัวในช่องเดียวกัน")
        controls = QHBoxLayout()
        controls.addWidget(label("กระดาษ A4"))
        self.orientation = QComboBox()
        self.orientation.setAccessibleName("แนวกระดาษพิมพ์กิจกรรม")
        self.orientation.addItem("แนวนอน", True)
        self.orientation.addItem("แนวตั้ง", False)
        controls.addWidget(self.orientation)
        controls.addStretch()
        select_all = QPushButton("เลือกทั้งหมด")
        select_all.clicked.connect(lambda: self.check_all(True))
        clear = QPushButton("ล้างที่เลือก")
        clear.clicked.connect(lambda: self.check_all(False))
        controls.addWidget(select_all)
        controls.addWidget(clear)
        layout.addLayout(controls)
        self.model = QStandardItemModel(self)
        self.table = QTableView()
        self.table.setAccessibleName("ติ๊กกิจกรรมที่จะพิมพ์")
        self.table.setModel(self.model)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setAlternatingRowColors(True)
        self.table.verticalHeader().hide()
        self.table.verticalHeader().setDefaultSectionSize(42)
        self.table.setMinimumHeight(130)
        self.model.itemChanged.connect(self.item_changed)
        layout.addWidget(self.table, 1)
        self.summary = label("", "heading")
        layout.addWidget(self.summary)
        self.error = label("", "error")
        self.error.hide()
        layout.addWidget(self.error)
        actions = QHBoxLayout()
        close = QPushButton("ปิด")
        close.clicked.connect(self.reject)
        actions.addWidget(close)
        actions.addStretch()
        self.preview_button = QPushButton("ดูตัวอย่าง")
        self.preview_button.clicked.connect(self.preview)
        self.pdf_button = QPushButton("บันทึก PDF…")
        self.pdf_button.clicked.connect(self.save_pdf)
        self.print_button = QPushButton("พิมพ์…")
        self.print_button.setProperty("role", "primary")
        self.print_button.clicked.connect(self.print_report)
        for button in (self.preview_button, self.pdf_button, self.print_button):
            button.setAutoDefault(False)
            actions.addWidget(button)
        layout.addLayout(actions)
        self.refresh_table()

    def options(self):
        return PrintOptions(kinds=tuple(kind for kind, box in self.kinds.items() if box.isChecked()),
                            **{key: box.isChecked() for key, box in self.fields.items()})

    def selected_entries(self):
        return tuple((kind, record) for kind, record in self.entries if self.kinds[kind].isChecked() and (kind, record.id) in self.checked)

    def report(self):
        entries = self.selected_entries()
        if not entries:
            raise ValidationError("กรุณาเลือกประเภทและติ๊กกิจกรรมที่จะพิมพ์อย่างน้อย 1 รายการ")
        return build_report(entries, self.options(), self.profile["name"], self.profile["owner_name"], self.scope)

    def refresh_table(self, *_):
        if not hasattr(self, "model"):
            return
        with QSignalBlocker(self.model):
            self.model.clear()
            self.model.setHorizontalHeaderLabels(["พิมพ์", "วันที่ พ.ศ.", "กิจกรรม", "แปลง", "ปี / ระยะ"])
            for kind, record in sorted(self.entries, key=lambda entry: (entry[1].data.activity_date, entry[0], entry[1].id)):
                if not self.kinds[kind].isChecked():
                    continue
                check = QStandardItem()
                check.setCheckable(True)
                check.setCheckState(Qt.CheckState.Checked if (kind, record.id) in self.checked else Qt.CheckState.Unchecked)
                check.setData((kind, record.id), Qt.ItemDataRole.UserRole)
                title = record.data.activity_name if kind == "general" else KIND_LABELS[kind]
                items = [check] + [QStandardItem(value) for value in (format_be(record.data.activity_date), title, record.plot_name, describe_journal(record.data.journal))]
                for item in items:
                    item.setEditable(False)
                    item.setToolTip(f"{item.text()}\nเลขกิจกรรม #{record.id}")
                self.model.appendRow(items)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        self.table.horizontalHeader().setStretchLastSection(True)
        for column, width in enumerate((60, 120, 160, 155, 250)):
            self.table.horizontalHeader().resizeSection(column, width)
        self.update_count()

    def item_changed(self, item):
        if item.column() != 0:
            return
        key = tuple(item.data(Qt.ItemDataRole.UserRole))
        self.checked.add(key) if item.checkState() == Qt.CheckState.Checked else self.checked.discard(key)
        self.update_count()

    def check_all(self, selected):
        for row in range(self.model.rowCount()):
            self.model.item(row, 0).setCheckState(Qt.CheckState.Checked if selected else Qt.CheckState.Unchecked)

    def update_count(self):
        count = len(self.selected_entries())
        self.summary.setText(f"เลือกพิมพ์ {count} กิจกรรม")
        for button in (self.preview_button, self.pdf_button, self.print_button):
            button.setEnabled(count > 0)

    def show_error(self, error):
        if not isinstance(error, ValidationError):
            logging.exception("Cannot print activity table")
        message = str(error) if isinstance(error, ValidationError) else "พิมพ์หรือบันทึก PDF ไม่ได้ กรุณาตรวจเครื่องพิมพ์และสิทธิ์เขียนไฟล์ แล้วลองใหม่"
        self.error.setText(message)
        self.error.show()
        record_feedback(self, "พิมพ์ตารางกิจกรรม", message)

    def preview(self):
        try:
            report = self.report()
            printer = make_printer(self.orientation.currentData(), pdf=True)
            dialog = QPrintPreviewDialog(printer, self)
            dialog._printer = printer  # ให้เครื่องพิมพ์อยู่จน Qt ทำลายหน้าต่าง preview
            dialog.setWindowTitle("ตัวอย่างตารางกิจกรรม")
            dialog.resize(1000, 760)
            def paint(device):
                try:
                    paint_report(device, report)
                except ValidationError as error:
                    self.show_error(error)
                    dialog.reject()
            dialog.paintRequested.connect(paint)
            try:
                dialog.exec()
            finally:
                dialog.paintRequested.disconnect(paint)
                dialog.deleteLater()
        except (ValidationError, OSError) as error:
            self.show_error(error)

    def save_pdf(self):
        try:
            report = self.report()
            path, _ = QFileDialog.getSaveFileName(self, "บันทึกตารางกิจกรรมเป็น PDF", "ตารางกิจกรรม.pdf", "PDF (*.pdf)")
            if not path:
                return
            target = Path(path) if Path(path).suffix.lower() == ".pdf" else Path(path + ".pdf")
            if str(target) != path and target.exists() and not confirm(self, "แทนที่ PDF เดิม", str(target), "แทนที่ไฟล์"):
                return
            result, pages = export_pdf(report, target, self.orientation.currentData())
            self.error.hide()
            self.summary.setText(f"บันทึก PDF แล้ว • {pages} หน้า • {result.name}")
        except (ValidationError, OSError) as error:
            self.show_error(error)

    def print_report(self):
        try:
            report = self.report()
            if not QPrinterInfo.availablePrinters():
                raise ValidationError("ยังไม่พบเครื่องพิมพ์ เลือกบันทึก PDF หรือเพิ่มเครื่องพิมพ์ใน Windows ก่อน")
            printer = make_printer(self.orientation.currentData())
            dialog = QPrintDialog(printer, self)
            dialog._printer = printer
            try:
                if dialog.exec() == QDialog.DialogCode.Accepted:
                    paint_report(printer, report)
                    self.error.hide()
                    self.summary.setText("ส่งคำสั่งพิมพ์แล้ว")
            finally:
                dialog.deleteLater()
        except (ValidationError, OSError) as error:
            self.show_error(error)
