"""ฟอร์มแปลงและกลุ่มพืช ใช้ Decimal/วันที่/validation จาก core เดิม"""
from PySide6.QtCore import QSignalBlocker, Qt
from PySide6.QtWidgets import (
    QComboBox, QCompleter, QGridLayout, QHBoxLayout, QPlainTextEdit,
    QPushButton, QWidget,
)

from app.core.plots import MATURITY_LABELS, build_plot_data
from app.core.thaidate import format_be
from app.core.validate import ValidationError, plain_decimal
from app.db import repo
from app.ui_qt.forms import SaveDialog, confirm, text_field
from app.ui_qt.widgets import TableModel, label, table_view


class PlotEditor(SaveDialog):
    def __init__(self, conn, profile_id, record=None, parent=None):
        super().__init__(parent, "แก้ไขแปลง" if record else "เพิ่มแปลง")
        self.conn = conn
        self.profile_id = profile_id
        self.plot_id = record.id if record else None
        self.resize(840, 840)
        self.setMinimumSize(700, 600)
        data = record.data if record else None
        area = data.area if data else None
        self.crop_rows = [(c.crop_name, c.maturity, str(c.tree_count)) for c in data.crops] if data else []
        self._editing_row = None
        self._editor_baseline = ("", "unspecified", "")
        profile = repo.get_profile(conn, profile_id)
        self.body.insertWidget(0, label("โปรไฟล์: " + (profile["name"] if profile else "ไม่พบโปรไฟล์"), "muted"))
        self.name = self.add_field("ชื่อแปลง *", text_field(data.name if data else "", "ชื่อแปลง"))
        area_widget = QWidget()
        area_layout = QHBoxLayout(area_widget)
        area_layout.setContentsMargins(0, 0, 0, 0)
        self.rai = text_field(str(area.rai) if area else "", "พื้นที่ไร่")
        self.ngan = text_field(str(area.ngan) if area else "", "พื้นที่งาน")
        self.wa = text_field(plain_decimal(area.wa) if area else "", "พื้นที่ตารางวา")
        for widget, unit in ((self.rai, "ไร่"), (self.ngan, "งาน"), (self.wa, "ตร.ว.")):
            widget.setMinimumWidth(60)
            widget.setAlignment(Qt.AlignmentFlag.AlignRight)
            area_layout.addWidget(widget, 1)
            unit_label = label(unit)
            unit_label.setBuddy(widget)
            area_layout.addWidget(unit_label)
        self.add_field("พื้นที่", area_widget)
        self.gap = self.add_field("เลขทะเบียน GAP", text_field(data.gap_no if data else "", "เลขทะเบียน GAP"))
        self.expiry = self.add_field("วันหมดอายุ GAP", text_field(format_be(data.gap_expiry) if data else "", "วันหมดอายุ GAP พ.ศ."))
        self.expiry.setPlaceholderText("วว/ดด/ปปปป พ.ศ. เช่น 31/12/2570")
        self.note = QPlainTextEdit(data.note if data else "")
        self.note.setAccessibleName("หมายเหตุแปลง")
        self.note.setFixedHeight(75)
        self.add_field("หมายเหตุ", self.note)
        self.body.addWidget(label("พืชและช่วงวัยในแปลง *", "heading"))
        self.body.addWidget(label("เลือกพืชเดิมหรือพิมพ์ชื่อใหม่ได้ แยกจำนวนต้นของพืชเดียวกันตามช่วงวัย", "muted"))
        self.crop_model = TableModel(["พืช", "ช่วงวัย / การเก็บเกี่ยว", "จำนวนต้น"], self)
        self.crop_table, self.crop_proxy = table_view(self.crop_model, self)
        self.crop_table.setAccessibleName("กลุ่มพืชในแปลง")
        self.crop_table.setMinimumHeight(160)
        self.crop_table.setSortingEnabled(False)
        self.crop_proxy.sort(-1)
        self.crop_table.selectionModel().selectionChanged.connect(self.load_crop_selection)
        self.body.addWidget(self.crop_table)
        grid = QGridLayout()
        self.crop_name = QComboBox()
        self.crop_name.setEditable(True)
        self.crop_name.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        names = repo.list_crop_names(conn)
        self.crop_name.addItems(names)
        self.crop_name.setCurrentIndex(-1)
        self.crop_name.setAccessibleName("ชื่อพืช เลือกหรือพิมพ์ใหม่")
        completer = QCompleter(names, self.crop_name)
        completer.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        completer.setFilterMode(Qt.MatchFlag.MatchContains)
        self.crop_name.setCompleter(completer)
        self.maturity = QComboBox()
        self.maturity.setAccessibleName("ช่วงวัยของพืช")
        for key, caption in MATURITY_LABELS.items():
            self.maturity.addItem(caption, key)
        self.count = text_field("", "จำนวนต้นของกลุ่มพืช")
        self.count.setAlignment(Qt.AlignmentFlag.AlignRight)
        self.count.setMaximumWidth(110)
        for column, (caption, widget) in enumerate((("พืช", self.crop_name), ("ช่วงวัย", self.maturity), ("จำนวนต้น", self.count))):
            caption_label = label(caption)
            caption_label.setBuddy(widget)
            grid.addWidget(caption_label, 0, column)
            grid.addWidget(widget, 1, column)
        grid.setColumnStretch(0, 2)
        grid.setColumnStretch(1, 3)
        self.body.addLayout(grid)
        buttons = QHBoxLayout()
        self.apply_button = QPushButton("เพิ่มกลุ่มพืช")
        self.apply_button.clicked.connect(self.apply_crop)
        self.new_button = QPushButton("เริ่มกลุ่มใหม่")
        self.new_button.clicked.connect(self.clear_crop_editor)
        self.remove_button = QPushButton("เอากลุ่มที่เลือกออก")
        self.remove_button.clicked.connect(self.remove_crop)
        for button in (self.apply_button, self.new_button, self.remove_button):
            button.setAutoDefault(False)
            buttons.addWidget(button)
        self.body.addLayout(buttons)
        self.count.returnPressed.connect(self.apply_crop)
        self.refresh_crops()
        self.finish_setup(self.name)

    def crop_input(self):
        return self.crop_name.currentText(), self.maturity.currentData(), self.count.text()

    def snapshot(self):
        return (self.name.text(), self.rai.text(), self.ngan.text(), self.wa.text(),
                self.gap.text(), self.expiry.text(), self.note.toPlainText(),
                tuple(self.crop_rows), self.crop_input() if self.crop_input() != self._editor_baseline else None)

    def refresh_crops(self, select_row=None):
        self.crop_model.replace([(name, MATURITY_LABELS[age], int(count)) for name, age, count in self.crop_rows])
        if select_row is not None:
            self.crop_table.selectRow(select_row)
        self.remove_button.setEnabled(bool(self.crop_table.selectionModel().selectedRows()))

    def load_crop_selection(self, *_):
        selected = self.crop_table.selectionModel().selectedRows()
        self.remove_button.setEnabled(bool(selected))
        if not selected:
            return
        row = self.crop_proxy.mapToSource(selected[0]).row()
        if self.crop_input_dirty() and not confirm(self, "เปลี่ยนกลุ่มพืช", "ข้อมูลกลุ่มพืชที่กำลังกรอกยังไม่ถูกเพิ่มหรือแก้ไขในตาราง ต้องการละทิ้งแล้วเลือกกลุ่มอื่นหรือไม่?", "ละทิ้งแล้วเลือกกลุ่มอื่น"):
            with QSignalBlocker(self.crop_table.selectionModel()):
                self.crop_table.clearSelection()
                if self._editing_row is not None:
                    previous = self.crop_proxy.mapFromSource(self.crop_model.index(self._editing_row, 0))
                    self.crop_table.selectRow(previous.row())
            self.remove_button.setEnabled(self._editing_row is not None)
            return
        self._editing_row = row
        name, age, count = self.crop_rows[row]
        self.crop_name.setCurrentText(name)
        self.maturity.setCurrentIndex(self.maturity.findData(age))
        self.count.setText(count)
        self._editor_baseline = self.crop_input()
        self.apply_button.setText("แก้กลุ่มที่เลือก")

    def crop_input_dirty(self):
        pending = self.crop_input()
        return pending != self._editor_baseline and bool(self._editing_row is not None or pending[0].strip() or pending[2].strip())

    def clear_crop_editor(self, _checked=False, force=False):
        if not force and self.crop_input_dirty() and not confirm(self, "เริ่มกลุ่มพืชใหม่", "มีค่ากลุ่มพืชที่ยังไม่ได้เพิ่มหรือแก้ไขในตาราง ต้องการละทิ้งแล้วเริ่มกลุ่มใหม่หรือไม่?", "เริ่มกลุ่มใหม่"):
            return
        self.crop_table.clearSelection()
        self._editing_row = None
        self.crop_name.setCurrentIndex(-1)
        self.crop_name.setEditText("")
        self.maturity.setCurrentIndex(0)
        self.count.clear()
        self._editor_baseline = self.crop_input()
        self.apply_button.setText("เพิ่มกลุ่มพืช")
        self.remove_button.setEnabled(False)

    def apply_crop(self):
        rows = list(self.crop_rows)
        candidate = self.crop_input()
        if self._editing_row is None:
            rows.append(candidate)
        else:
            rows[self._editing_row] = candidate
        try:
            # ใช้กฎเดิมในการตรวจชื่อ จำนวนต้น และกลุ่มซ้ำ
            checked = build_plot_data("ตรวจกลุ่มพืช", rows)
        except ValidationError as error:
            self.show_error(error)
            return False
        self.crop_rows = [(c.crop_name, c.maturity, str(c.tree_count)) for c in checked.crops]
        self.refresh_crops()
        self.clear_crop_editor(force=True)
        self.error_label.setVisible(False)
        return True

    def remove_crop(self):
        selected = self.crop_table.selectionModel().selectedRows()
        if not selected:
            return
        row = self.crop_proxy.mapToSource(selected[0]).row()
        del self.crop_rows[row]
        self.refresh_crops()
        self.clear_crop_editor(force=True)

    def save(self):
        profile = repo.get_profile(self.conn, self.profile_id)
        if profile is None:
            raise ValidationError("ไม่พบโปรไฟล์นี้ กรุณาปิดหน้าต่างและรีเฟรช")
        if self.plot_id is None and not profile["active"]:
            raise ValidationError("โปรไฟล์นี้ปิดใช้งานอยู่ กรุณาเปิดใช้งานก่อนเพิ่มแปลง")
        if self.plot_id is not None:
            existing = repo.get_plot(self.conn, self.plot_id)
            if existing is None or existing.profile_id != self.profile_id:
                raise ValidationError("แปลงนี้ถูกลบหรือเปลี่ยนแล้ว กรุณาปิดหน้าต่างและรีเฟรช")
        # รวมกลุ่มที่กำลังพิมพ์ก่อนบันทึก เพื่อไม่ทำข้อมูลช่วงวัย/จำนวนต้นตกหล่น
        if self.crop_input_dirty():
            if not self.apply_crop():
                return None
        data = build_plot_data(self.name.text(), self.crop_rows, self.rai.text(), self.ngan.text(),
                               self.wa.text(), self.gap.text(), self.expiry.text(), self.note.toPlainText())
        known = set(repo.list_crop_names(self.conn))
        new_names = list(dict.fromkeys(c.crop_name for c in data.crops if c.crop_name not in known))
        if new_names and not confirm(self, "เพิ่มพืชชนิดใหม่", "พืชต่อไปนี้ยังไม่มีในทะเบียน:\n" +
                                     "\n".join(new_names) + "\n\nตรวจชื่อแล้วเพิ่มพืชเหล่านี้หรือไม่?", "เพิ่มพืชและบันทึก"):
            return None
        return repo.save_plot(self.conn, self.profile_id, data, self.plot_id)
