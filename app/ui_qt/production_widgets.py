"""เลือกรอบ/ระยะของแต่ละพืช คง snapshot เดิมจนผู้ใช้เลือกเปลี่ยน"""
from dataclasses import replace
from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QComboBox, QHBoxLayout, QPushButton, QWidget

from app.core.production import ProductionTag, describe_tags
from app.core.validate import ValidationError
from app.db import production_repo
from app.ui_qt.forms import SaveDialog
from app.ui_qt.widgets import label


def searchable_combo(name):
    combo = QComboBox()
    combo.setAccessibleName(name)
    combo.setEditable(True)
    combo.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
    combo.completer().setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
    combo.completer().setFilterMode(Qt.MatchFlag.MatchContains)
    return combo


def combo_id(combo):
    index = combo.currentIndex()
    if index < 0 or combo.currentText() != combo.itemText(index):
        raise ValidationError("กรุณาเลือกรายการที่มีอยู่จากผลค้นหา")
    return combo.currentData()


class ContextEditor(SaveDialog):
    def __init__(self, conn, profile_id, plot_id, crops, tags=(), parent=None, include_unassigned=True, activity_data=None):
        super().__init__(parent, "รอบการผลิตและระยะของกิจกรรม")
        self.conn = conn
        self.tags_result = ()
        self.include_unassigned = include_unassigned
        self.activity_data = activity_data
        self.fields = {}
        self.resize(740, 560)
        self.setMinimumSize(600, 460)
        old = {tag.crop_name: tag for tag in tags}
        for crop in sorted(set(crops) | set(old)):
            original = old.get(crop, ProductionTag(crop))
            cycle = searchable_combo("รอบการผลิต " + crop)
            cycle.addItem("ยังไม่ระบุรอบ", None)
            for record in production_repo.list_cycles(conn, profile_id, plot_id, crop):
                name = original.cycle_name + " (ตามประวัติ)" if record["id"] == original.cycle_id and record["name"] != original.cycle_name else record["name"]
                cycle.addItem(name + (" • ปิดรอบแล้ว" if record["closed"] else ""), record["id"])
            if original.cycle_id and cycle.findData(original.cycle_id) < 0:
                cycle.addItem(original.cycle_name + " (ตามประวัติ)", original.cycle_id)
            cycle.setCurrentIndex(max(0, cycle.findData(original.cycle_id)))
            phase = searchable_combo("ระยะ " + crop)
            phase.addItem("ยังไม่ระบุระยะ", None)
            for record in production_repo.list_phases(conn, True):
                if record["active"] or record["id"] == original.phase_id:
                    name = original.phase_name + " (ตามประวัติ)" if record["id"] == original.phase_id and record["name"] != original.phase_name else record["name"]
                    phase.addItem(name + (" • ปิดใช้งาน" if not record["active"] else ""), record["id"])
            phase.setCurrentIndex(max(0, phase.findData(original.phase_id)))
            phase.setEnabled(original.cycle_id is not None)

            def cycle_changed(_index, c=cycle, p=phase):
                p.setCurrentIndex(0)
                p.setEnabled(c.currentData() is not None)

            cycle.currentIndexChanged.connect(cycle_changed)
            self.add_field(crop + " • รอบ", cycle)
            self.add_field(crop + " • ระยะ", phase)
            self.fields[crop] = (cycle, phase, original)
        self.body.addWidget(label("เลือกย้อนหลังได้ตามรอบที่สร้างไว้ การเลือกที่นี่เปลี่ยนเฉพาะกิจกรรมนี้ ไม่เปลี่ยนระยะปัจจุบันของแปลง", "muted"))
        self.body.addStretch()
        self.save_button.setText("ใช้กับกิจกรรมนี้")
        self.finish_setup(next(iter(self.fields.values()))[0] if self.fields else self.save_button)

    def snapshot(self):
        return tuple((crop, c.currentIndex(), c.currentText(), p.currentIndex(), p.currentText()) for crop, (c, p, _) in self.fields.items())

    def save(self):
        tags = []
        for crop, (cycle, phase, original) in self.fields.items():
            cycle_id = combo_id(cycle)
            phase_id = combo_id(phase) if cycle_id is not None else None
            if cycle_id == original.cycle_id and phase_id == original.phase_id:
                tag = original
            elif cycle_id is None:
                tag = ProductionTag(crop)
            else:
                tag = production_repo.make_tag(self.conn, cycle_id, phase_id)
            if tag.cycle_id or self.include_unassigned:
                tags.append(tag)
        self.tags_result = tuple(tags) if any(t.cycle_id for t in tags) else ()
        if self.activity_data is not None:
            self.tags_result = production_repo.resolve_tags(self.conn, replace(self.activity_data, production=self.tags_result), self.activity_data)
        return 1


class ProductionContext(QWidget):
    changed = Signal()

    def __init__(self, conn, parent=None):
        super().__init__(parent)
        self.conn = conn
        self.profile_id = self.plot_id = None
        self.crops = set()
        self.tags = ()
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.summary = label("ยังไม่ระบุรอบ / ระยะ", "muted")
        layout.addWidget(self.summary, 1)
        self.choose_button = QPushButton("เลือกรอบ / ระยะ…")
        self.choose_button.clicked.connect(self.choose)
        layout.addWidget(self.choose_button)
        self.refresh_text()

    def configure(self, profile_id, plot_id, crops, tags=(), use_defaults=False):
        self.profile_id, self.plot_id = profile_id, plot_id
        self.crops = set(crops)
        self.tags = production_repo.default_tags(self.conn, plot_id, self.crops) if use_defaults and plot_id else tuple(tags)
        self.refresh_text()

    def sync_crops(self, crops):
        crops = set(crops)
        if crops == self.crops:
            return
        old = {t.crop_name: t for t in self.tags}
        defaults = {t.crop_name: t for t in production_repo.default_tags(self.conn, self.plot_id, crops - self.crops)} if self.plot_id else {}
        values = tuple(old.get(crop, defaults.get(crop, ProductionTag(crop))) for crop in sorted(crops))
        self.crops = crops
        self.tags = values if any(t.cycle_id for t in values) else ()
        self.refresh_text()

    def refresh_text(self):
        self.summary.setText(describe_tags(self.tags) if self.crops else "เลือกกลุ่มพืชก่อนระบุรอบและระยะ")
        self.choose_button.setEnabled(bool(self.profile_id and self.plot_id and self.crops))

    def choose(self):
        from PySide6.QtWidgets import QDialog
        editor = ContextEditor(self.conn, self.profile_id, self.plot_id, self.crops, self.tags, self)
        if editor.exec() == QDialog.DialogCode.Accepted:
            self.tags = editor.tags_result
            self.refresh_text()
            self.changed.emit()
