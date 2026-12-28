"""ช่องปีบันทึกและระยะต่อกิจกรรม ไม่ต้องสร้างรอบก่อนใช้งาน"""
from dataclasses import replace

from PySide6.QtCore import QSignalBlocker, Qt
from PySide6.QtWidgets import QComboBox, QDialog, QHBoxLayout, QPushButton, QWidget

from app.core.journal import JournalContext, parse_year
from app.core.validate import ValidationError
from app.db import journal_repo, production_repo
from app.ui_qt.forms import SaveDialog


def combo_value(combo):
    index = combo.currentIndex()
    if index < 0 or combo.currentText() != combo.itemText(index):
        raise ValidationError("กรุณาเลือกรายการที่มีอยู่จากผลค้นหา")
    return combo.currentData()


class JournalFields(QWidget):
    def __init__(self, conn, parent=None):
        super().__init__(parent)
        self.conn = conn
        self.profile_id = None
        self._original = JournalContext()
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)
        self.year = QComboBox()
        self.year.setEditable(True)
        self.year.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        self.year.setAccessibleName("ปีบันทึก พ.ศ.")
        self.year.setMinimumWidth(115)
        self.year.setMaximumWidth(150)
        self.year.setToolTip("ปีของสมุดบันทึก ใช้ต่อเนื่องจนเก็บเกี่ยว เปลี่ยนได้โดยไม่ขึ้นกับปีของวันที่จริง")
        layout.addWidget(self.year)
        self.stage = QComboBox()
        self.stage.setEditable(True)
        self.stage.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        self.stage.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.stage.setMinimumContentsLength(12)
        self.stage.setAccessibleName("ระยะของกิจกรรม")
        self.stage.completer().setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        self.stage.completer().setFilterMode(Qt.MatchFlag.MatchContains)
        layout.addWidget(self.stage, 1)
        manage = QPushButton("จัดการระยะ…")
        manage.clicked.connect(self.manage_stages)
        layout.addWidget(manage)
        self.set_context(None, JournalContext())

    def set_context(self, profile_id, value):
        self.profile_id = profile_id
        self._original = value or JournalContext()
        with QSignalBlocker(self.year), QSignalBlocker(self.stage):
            self.year.clear()
            self.year.addItem("ยังไม่ระบุปี", None)
            years = set(journal_repo.list_years(self.conn, profile_id)) if profile_id else set()
            if self._original.year is not None:
                years.add(self._original.year)
            for year in sorted(years, reverse=True):
                self.year.addItem(str(year), year)
            self.year.setCurrentIndex(max(0, self.year.findData(self._original.year)))
            self.refresh_stages(self._original.stage_id)

    def refresh_stages(self, wanted=None):
        self.stage.clear()
        self.stage.addItem("ยังไม่ระบุระยะ", None)
        for phase in production_repo.list_phases(self.conn, True):
            if phase["active"] or phase["id"] == self._original.stage_id:
                name = self._original.stage_name if phase["id"] == self._original.stage_id else phase["name"]
                self.stage.addItem(name, phase["id"])
        if self._original.stage_id is not None and self.stage.findData(self._original.stage_id) < 0:
            self.stage.addItem(self._original.stage_name, self._original.stage_id)
        self.stage.setCurrentIndex(max(0, self.stage.findData(wanted)))

    def snapshot(self):
        return self.year.currentText(), self.stage.currentData(), self.stage.currentText()

    def context(self, require_year=True):
        year = parse_year(self.year.currentText(), allow_unknown=not require_year)
        stage_id = combo_value(self.stage)
        name = self.stage.currentText() if stage_id is not None else ""
        return JournalContext(year, stage_id, name)

    def load_default(self, profile_id, current_year):
        self.set_context(profile_id, journal_repo.default_journal(self.conn, profile_id, current_year))

    def manage_stages(self):
        from app.ui_qt.production_page import PhaseManager
        selected = self.stage.currentData()
        PhaseManager(self.conn, self).exec()
        self.refresh_stages(selected)


class JournalEditor(SaveDialog):
    def __init__(self, conn, profile_id, data, parent=None):
        super().__init__(parent, "แก้ปีบันทึกและระยะ")
        self.conn, self.data = conn, data
        self.context_result = None
        self.resize(720, 340)
        self.setMinimumSize(600, 300)
        self.fields = JournalFields(conn, self)
        self.fields.set_context(profile_id, data.journal)
        self.add_field("ปีบันทึก / ระยะ", self.fields)
        from app.ui_qt.widgets import label
        self.body.addWidget(label("แก้เฉพาะปีบันทึกและระยะ วันที่จริง วัสดุ ปริมาณ และต้นทุนของกิจกรรมยังคงเดิม", "muted"))
        self.body.addStretch()
        self.finish_setup(self.fields.year)

    def snapshot(self):
        return self.fields.snapshot()

    def save(self):
        value = self.fields.context(require_year=False)
        self.context_result = journal_repo.resolve_journal(self.conn, replace(self.data, journal=value), self.data)
        return 1
