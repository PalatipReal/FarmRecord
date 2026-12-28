"""จัดการรอบและระยะปัจจุบันของแปลง/พืช"""
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QCheckBox, QDialog, QHBoxLayout, QPlainTextEdit, QPushButton, QVBoxLayout, QWidget

from app.core.production import build_cycle
from app.core.thaidate import format_be, from_db
from app.db import production_repo, repo
from app.ui_qt.forms import SaveDialog, text_field
from app.ui_qt.production_widgets import searchable_combo, combo_id
from app.ui_qt.widgets import TableModel, label, table_view


class CycleEditor(SaveDialog):
    def __init__(self, conn, profile_id, record=None, parent=None):
        super().__init__(parent, "แก้ไขรอบการผลิต" if record else "เพิ่มรอบการผลิต")
        self.conn, self.profile_id = conn, profile_id
        self.cycle_id = record["id"] if record else None
        self.resize(730, 660)
        self.setMinimumSize(600, 500)
        self.plot = searchable_combo("แปลงของรอบ")
        plots = repo.list_plots(conn, profile_id, include_inactive=True)
        for plot in plots:
            self.plot.addItem(plot.data.name + (" (ปิดใช้งาน)" if not plot.active else ""), plot.id)
        if record:
            self.plot.setCurrentIndex(self.plot.findData(record["plot_id"]))
            self.plot.setEnabled(False)
        self.add_field("แปลง *", self.plot)
        self.crop = searchable_combo("พืชของรอบ")
        self.add_field("ชนิดพืช *", self.crop)
        self.plot.currentIndexChanged.connect(self.refresh_crops)
        self.refresh_crops()
        if record:
            if self.crop.findText(record["crop_name"]) < 0:
                self.crop.addItem(record["crop_name"], record["crop_name"])
            self.crop.setCurrentIndex(self.crop.findText(record["crop_name"]))
            self.crop.setEnabled(False)
        self.name = self.add_field("ชื่อรอบ *", text_field(record["name"] if record else "", "ชื่อรอบการผลิต"))
        self.name.setPlaceholderText("เช่น รอบเก็บเกี่ยว 2570")
        self.start = self.add_field("วันเริ่มรอบ พ.ศ. *", text_field(format_be(from_db(record["start_date"])) if record else "", "วันเริ่มรอบ พ.ศ."))
        self.end = self.add_field("วันสิ้นสุด พ.ศ.", text_field(format_be(from_db(record["end_date"])) if record else "", "วันสิ้นสุดรอบ พ.ศ."))
        self.start.setPlaceholderText("วว/ดด/ปปปป พ.ศ.")
        self.end.setPlaceholderText("เว้นว่างจนกว่าจะกำหนดสิ้นสุดรอบ")
        self.closed = QCheckBox("ปิดรอบแล้ว")
        self.closed.setChecked(bool(record["closed"]) if record else False)
        self.form.addRow("สถานะ", self.closed)
        self.note = QPlainTextEdit(record["note"] if record else "")
        self.note.setFixedHeight(80)
        self.add_field("หมายเหตุ", self.note)
        self.body.addWidget(label("รอบข้ามปีได้ ปิดรอบแล้วประวัติยังอยู่ครบ แต่จะไม่ใช้เป็นค่าเริ่มต้นของกิจกรรมใหม่", "muted"))
        self.body.addStretch()
        self.finish_setup(self.name)

    def refresh_crops(self, *_):
        self.crop.clear()
        plot = repo.get_plot(self.conn, self.plot.currentData()) if self.plot.currentData() else None
        if plot:
            for name in dict.fromkeys(c.crop_name for c in plot.data.crops):
                self.crop.addItem(name, name)

    def snapshot(self):
        return (self.plot.currentIndex(), self.crop.currentText(), self.name.text(), self.start.text(), self.end.text(), self.closed.isChecked(), self.note.toPlainText())

    def save(self):
        data = build_cycle(self.name.text(), self.crop.currentText(), self.start.text(), self.end.text(), self.closed.isChecked(), self.note.toPlainText())
        return production_repo.save_cycle(self.conn, self.profile_id, combo_id(self.plot), data, self.cycle_id)


class PhaseEditor(SaveDialog):
    def __init__(self, conn, record=None, parent=None):
        super().__init__(parent, "แก้ไขระยะ" if record else "เพิ่มระยะ")
        self.conn, self.record = conn, record
        self.resize(600, 360)
        self.setMinimumSize(500, 320)
        self.name = self.add_field("ชื่อระยะ *", text_field(record["name"] if record else "", "ชื่อระยะ"))
        self.active = QCheckBox("เปิดใช้งาน")
        self.active.setChecked(bool(record["active"]) if record else True)
        self.form.addRow("สถานะ", self.active)
        self.body.addWidget(label("เปลี่ยนชื่อระยะได้ ประวัติที่บันทึกไว้ยังแสดงชื่อเดิม", "muted"))
        self.finish_setup(self.name)

    def snapshot(self):
        return self.name.text(), self.active.isChecked()

    def save(self):
        return production_repo.save_phase(self.conn, self.name.text(), self.record["id"] if self.record else None, self.active.isChecked())


class PhaseManager(QDialog):
    def __init__(self, conn, parent=None):
        super().__init__(parent)
        self.conn = conn
        self.setWindowTitle("จัดการชื่อระยะ")
        self.resize(760, 520)
        self.setMinimumSize(600, 420)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 24, 24, 24)
        layout.addWidget(label("ระยะของพืช", "heading"))
        self.model = TableModel(["ชื่อระยะ", "สถานะ"], self)
        self.table, self.proxy = table_view(self.model, self)
        layout.addWidget(self.table, 1)
        actions = QHBoxLayout()
        add = QPushButton("เพิ่มระยะ")
        add.clicked.connect(self.add)
        self.edit = QPushButton("แก้ไข / เปิดปิดระยะ")
        self.edit.clicked.connect(self.edit_selected)
        actions.addWidget(add)
        actions.addWidget(self.edit)
        actions.addStretch()
        close = QPushButton("ปิด")
        close.clicked.connect(self.accept)
        actions.addWidget(close)
        layout.addLayout(actions)
        self.table.selectionModel().selectionChanged.connect(lambda *_: self.edit.setEnabled(bool(self.table.selectionModel().selectedRows())))
        self.table.activated.connect(self.edit_selected)
        self.reload()

    def reload(self):
        self.records = production_repo.list_phases(self.conn, True)
        self.model.replace([(r["name"], "ใช้งาน" if r["active"] else "ปิดใช้งาน") for r in self.records])
        self.edit.setEnabled(False)

    def add(self):
        if PhaseEditor(self.conn, parent=self).exec() == QDialog.DialogCode.Accepted:
            self.reload()

    def edit_selected(self, *_):
        selected = self.table.selectionModel().selectedRows()
        if selected:
            record = self.records[self.proxy.mapToSource(selected[0]).row()]
            if PhaseEditor(self.conn, record, self).exec() == QDialog.DialogCode.Accepted:
                self.reload()


class DefaultEditor(SaveDialog):
    def __init__(self, conn, cycle, parent=None):
        super().__init__(parent, "กำหนดรอบและระยะปัจจุบัน")
        self.conn, self.cycle = conn, cycle
        self.resize(650, 390)
        self.setMinimumSize(540, 340)
        self.body.insertWidget(0, label(cycle["crop_name"] + " • " + cycle["name"], "heading"))
        self.phase = searchable_combo("ระยะปัจจุบัน")
        self.phase.addItem("ยังไม่ระบุระยะ", None)
        for phase in production_repo.list_phases(conn):
            self.phase.addItem(phase["name"], phase["id"])
        default = production_repo.get_default(conn, cycle["plot_id"], cycle["crop_name"])
        if default and default["cycle_id"] == cycle["id"]:
            self.phase.setCurrentIndex(max(0, self.phase.findData(default["phase_id"])))
        self.add_field("ระยะปัจจุบัน", self.phase)
        self.body.addWidget(label("ใช้เป็นค่าเริ่มต้นเมื่อเริ่มกิจกรรมใหม่ ประวัติเก่าและแบบร่างที่กำลังแก้จะไม่ถูกเปลี่ยนตาม", "muted"))
        self.finish_setup(self.phase)

    def snapshot(self):
        return self.phase.currentIndex(), self.phase.currentText()

    def save(self):
        production_repo.set_default(self.conn, self.cycle["id"], combo_id(self.phase))
        return self.cycle["id"]


class ProductionPage(QWidget):
    def __init__(self, conn, app_window):
        super().__init__(app_window)
        self.conn, self.app_window = conn, app_window
        self.profile_id = None
        self.records = []
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 24, 24, 16)
        layout.setSpacing(12)
        heading = QHBoxLayout()
        heading.addWidget(label("รอบการผลิตและระยะ", "title"), 1)
        choose = QPushButton("เลือกโปรไฟล์…")
        choose.clicked.connect(app_window.choose_profile)
        heading.addWidget(choose)
        layout.addLayout(heading)
        self.profile_label = label("", "banner")
        layout.addWidget(self.profile_label)
        filters = QHBoxLayout()
        self.search = text_field("", "ค้นหารอบ แปลง หรือพืช")
        self.search.setPlaceholderText("ค้นหาชื่อรอบ แปลง หรือพืช")
        filters.addWidget(self.search, 1)
        self.closed = QCheckBox("รวมรอบที่ปิดแล้ว")
        self.closed.setChecked(True)
        filters.addWidget(self.closed)
        self.add_button = QPushButton("เพิ่มรอบ…")
        self.add_button.setProperty("role", "primary")
        self.add_button.clicked.connect(self.add)
        filters.addWidget(self.add_button)
        layout.addLayout(filters)
        self.model = TableModel(["แปลง", "พืช", "รอบการผลิต", "เริ่ม พ.ศ.", "สิ้นสุด พ.ศ.", "สถานะ"], self)
        self.table, self.proxy = table_view(self.model, self)
        layout.addWidget(self.table, 1)
        self.summary = label("", "muted")
        layout.addWidget(self.summary)
        self.current_summary = label("", "muted")
        layout.addWidget(self.current_summary)
        self.error = label("", "error")
        self.error.hide()
        layout.addWidget(self.error)
        actions = QHBoxLayout()
        self.edit_button = QPushButton("แก้ไข / ปิดรอบ…")
        self.edit_button.clicked.connect(self.edit)
        self.default_button = QPushButton("กำหนดรอบ / ระยะปัจจุบัน…")
        self.default_button.clicked.connect(self.set_current)
        actions.addWidget(self.edit_button)
        actions.addWidget(self.default_button)
        actions.addStretch()
        phases = QPushButton("จัดการชื่อระยะ…")
        phases.clicked.connect(self.manage_phases)
        actions.addWidget(phases)
        layout.addLayout(actions)
        self.search.textChanged.connect(self.filter_rows)
        self.closed.toggled.connect(self.refresh)
        self.table.selectionModel().selectionChanged.connect(self.update_selection)
        self.table.activated.connect(self.edit)
        self.refresh()

    def profile_changed(self, profile_id):
        if profile_id != self.profile_id:
            self.profile_id = profile_id
            self.search.clear()
        self.refresh()

    def refresh(self, *_, select_id=None):
        previous = self.selected()
        target = select_id if select_id is not None else previous["id"] if previous else None
        profile = repo.get_profile(self.conn, self.profile_id) if self.profile_id else None
        self.profile_label.setText("โปรไฟล์: " + (profile["name"] if profile else "ยังไม่เลือกโปรไฟล์"))
        self.add_button.setEnabled(profile is not None)
        self.records = list(production_repo.list_cycles(self.conn, self.profile_id, include_closed=self.closed.isChecked())) if self.profile_id else []
        self.model.replace([(r["plot_name"], r["crop_name"], r["name"], format_be(from_db(r["start_date"])),
                             format_be(from_db(r["end_date"])), "ปิดรอบ" if r["closed"] else "เปิดรอบ") for r in self.records])
        self.filter_rows()
        for index, record in enumerate(self.records):
            if record["id"] == target:
                mapped = self.proxy.mapFromSource(self.model.index(index, 0))
                if mapped.isValid():
                    self.table.selectRow(mapped.row())
        self.error.hide()

    def filter_rows(self, *_):
        self.proxy.setFilterFixedString(self.search.text().strip())
        self.summary.setText(f"แสดง {self.proxy.rowCount()} รอบ • รอบข้ามปีได้ แต่ละแปลงและพืชกำหนดระยะปัจจุบันแยกกัน" if self.proxy.rowCount() else "ยังไม่พบรอบการผลิต กดเพิ่มรอบเพื่อเริ่ม หรือเปลี่ยนคำค้นหา")
        self.update_selection()

    def selected(self):
        rows = self.table.selectionModel().selectedRows()
        return self.records[self.proxy.mapToSource(rows[0]).row()] if rows else None

    def update_selection(self, *_):
        record = self.selected()
        self.edit_button.setEnabled(record is not None)
        self.default_button.setEnabled(record is not None and not record["closed"])
        current = production_repo.get_default(self.conn, record["plot_id"], record["crop_name"]) if record else None
        if current and current["cycle_id"] == record["id"]:
            self.current_summary.setText(record["name"] + " • รอบปัจจุบัน • ระยะ: " + (current["phase_name"] or "ยังไม่ระบุ"))
        elif record:
            self.current_summary.setText(record["name"] + " • ยังไม่ได้กำหนดเป็นรอบปัจจุบัน")
        else:
            self.current_summary.setText("เลือกแถวเพื่อแก้ไขหรือกำหนดรอบและระยะปัจจุบัน")

    def add(self):
        if self.profile_id and not repo.list_plots(self.conn, self.profile_id, include_inactive=True):
            self.error.setText("เพิ่มแปลงและข้อมูลพืชในหน้าแปลงและเจ้าของก่อนสร้างรอบการผลิต")
            self.error.show()
            return
        if self.profile_id and CycleEditor(self.conn, self.profile_id, parent=self).exec() == QDialog.DialogCode.Accepted:
            self.refresh()

    def edit(self, *_):
        selected = self.selected()
        record = production_repo.get_cycle(self.conn, selected["id"]) if selected else None
        if record and CycleEditor(self.conn, self.profile_id, record, self).exec() == QDialog.DialogCode.Accepted:
            self.refresh()

    def set_current(self):
        record = self.selected()
        if record and DefaultEditor(self.conn, record, self).exec() == QDialog.DialogCode.Accepted:
            self.refresh()

    def manage_phases(self):
        PhaseManager(self.conn, self).exec()
        self.refresh()
