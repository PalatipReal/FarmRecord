"""ฟอร์มทะเบียนกลาง ใช้กฎ Decimal และ validation ของ core"""
from decimal import Decimal

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QComboBox, QHBoxLayout, QPlainTextEdit, QWidget

from app.core.calculations import unit_price
from app.core.fertilizers import FERTILIZER_TYPES, build_fertilizer_data
from app.core.materials import FOLIAR_TYPES, PACKAGE_UNITS, build_foliar_material_data
from app.core.validate import ValidationError, parse_decimal
from app.db import repo
from app.ui_qt.forms import SaveDialog, text_field
from app.ui_qt.widgets import label


def number_field(value="", name=""):
    field = text_field(str(value), name)
    field.setAlignment(Qt.AlignmentFlag.AlignRight)
    return field


class CatalogEditor(SaveDialog):
    def setup_common(self, conn, record, kinds):
        self.conn = conn
        self.record_id = record.id if record else None
        self.resize(720, 760)
        self.setMinimumSize(600, 520)
        data = record.data if record else None
        self.name = self.add_field("ชื่อวัสดุ / ชื่อการค้า *" if self.is_material else "ชื่อปุ๋ย / ชื่อการค้า *",
                                   text_field(data.name if data else "", "ชื่อวัสดุหรือปุ๋ย"))
        self.kind = QComboBox()
        self.kind.addItems(kinds)
        self.kind.setAccessibleName("ประเภทวัสดุหรือปุ๋ย")
        if data:
            self.kind.setCurrentText(data.material_type if self.is_material else data.fertilizer_type)
        self.add_field("ประเภท *", self.kind)

    def setup_price(self, data, size):
        self.size = number_field(size, "ขนาดบรรจุ")
        if self.is_material:
            package = QWidget()
            row = QHBoxLayout(package)
            row.setContentsMargins(0, 0, 0, 0)
            self.unit = QComboBox()
            self.unit.addItems(PACKAGE_UNITS)
            self.unit.setAccessibleName("หน่วยบรรจุ")
            self.unit.setCurrentText(data.package_unit if data else PACKAGE_UNITS[0])
            row.addWidget(self.size, 1)
            row.addWidget(self.unit)
            self.add_field("ขนาดบรรจุ *", package)
        else:
            self.add_field("ขนาดบรรจุ (กก.) *", self.size)
        self.price = self.add_field("ราคา (บาท) *", number_field(data.price if data else "", "ราคาบรรจุภัณฑ์ บาท"))
        self.preview = label("—", "heading")
        self.add_field("ราคาต่อหน่วย", self.preview)
        self.size.textChanged.connect(self.refresh_preview)
        self.price.textChanged.connect(self.refresh_preview)
        if self.is_material:
            self.unit.currentTextChanged.connect(self.refresh_preview)

    def setup_note(self, data):
        self.note = QPlainTextEdit(data.note if data else "")
        self.note.setAccessibleName("หมายเหตุวัสดุหรือปุ๋ย")
        self.note.setFixedHeight(90)
        self.add_field("หมายเหตุ", self.note)
        self.body.addWidget(label("ทะเบียนนี้ใช้ร่วมกันทุกโปรไฟล์", "muted"))
        self.body.addStretch()
        self.refresh_preview()
        self.finish_setup(self.name)

    def refresh_preview(self, *_):
        try:
            size = parse_decimal(self.size.text(), "ขนาดบรรจุ", min_value=Decimal("0"))
            price = parse_decimal(self.price.text(), "ราคา", min_value=Decimal("0"))
            value = unit_price(price, size)
        except ValidationError:
            self.preview.setText("—")
            return
        unit = self.unit.currentText() if self.is_material else "กก."
        self.preview.setText(f"{value:,.2f} บาท/{unit}")

    def require_existing(self, getter):
        if self.record_id is not None and getter(self.conn, self.record_id) is None:
            raise ValidationError("รายการนี้ถูกลบแล้ว กรุณาปิดหน้าต่างและรีเฟรชทะเบียน")


class MaterialEditor(CatalogEditor):
    is_material = True

    def __init__(self, conn, record=None, parent=None):
        super().__init__(parent, "แก้ไขวัสดุทางใบ" if record else "เพิ่มวัสดุทางใบ")
        self.setup_common(conn, record, FOLIAR_TYPES)
        self.resize(760, 820)
        data = record.data if record else None
        self.ingredient_1 = self.add_field("สารสำคัญชุดที่ 1", text_field(data.ingredient_1 if data else "", "สารสำคัญชุดที่ 1"))
        self.group_1 = self.add_field("กลุ่มสารชุดที่ 1", text_field(data.group_1 if data else "", "กลุ่มสารชุดที่ 1"))
        self.ingredient_2 = self.add_field("สารสำคัญชุดที่ 2", text_field(data.ingredient_2 if data else "", "สารสำคัญชุดที่ 2"))
        self.group_2 = self.add_field("กลุ่มสารชุดที่ 2", text_field(data.group_2 if data else "", "กลุ่มสารชุดที่ 2"))
        self.setup_price(data, data.package_size if data else "")
        rate_box = QWidget()
        row = QHBoxLayout(rate_box)
        row.setContentsMargins(0, 0, 0, 0)
        self.rate = number_field(data.use_rate if data and data.use_rate > 0 else "", "อัตราการใช้")
        self.rate_unit = label(self.unit.currentText())
        self.unit.currentTextChanged.connect(self.rate_unit.setText)
        self.water = number_field(data.use_rate_liters if data else "20", "ปริมาณน้ำอ้างอิง ลิตร")
        row.addWidget(self.rate, 1)
        row.addWidget(self.rate_unit)
        row.addWidget(label("ต่อน้ำ"))
        row.addWidget(self.water, 1)
        row.addWidget(label("ลิตร"))
        self.add_field("อัตราการใช้ *", rate_box)
        self.body.addWidget(label("ขนาดบรรจุใช้ มล. หรือกรัม เช่น ขวด 1 ลิตร กรอก 1,000 มล. อัตราใช้ต้องใช้หน่วยเดียวกับขนาดบรรจุ", "muted"))
        self.setup_note(data)

    def snapshot(self):
        return (self.name.text(), self.kind.currentText(), self.ingredient_1.text(), self.group_1.text(),
                self.ingredient_2.text(), self.group_2.text(), self.size.text(), self.unit.currentText(),
                self.price.text(), self.rate.text(), self.water.text(), self.note.toPlainText())

    def save(self):
        self.require_existing(repo.get_material)
        data = build_foliar_material_data(*self.snapshot())
        return repo.save_material(self.conn, data, self.record_id)


class FertilizerEditor(CatalogEditor):
    is_material = False

    def __init__(self, conn, record=None, parent=None):
        super().__init__(parent, "แก้ไขปุ๋ยทางดิน" if record else "เพิ่มปุ๋ยทางดิน")
        self.setup_common(conn, record, FERTILIZER_TYPES)
        data = record.data if record else None
        self.formula = self.add_field("สูตรปุ๋ย", text_field(data.formula if data else "", "สูตรปุ๋ย"))
        self.formula.setPlaceholderText("เช่น 15-15-15; ปุ๋ยไม่มีสูตรเว้นว่างได้")
        self.setup_price(data, data.package_kg if data else "")
        self.rate = self.add_field("อัตราอ้างอิง (กก./ต้น)", number_field(data.rate_per_tree if data and data.rate_per_tree is not None else "", "อัตราอ้างอิง กิโลกรัมต่อต้น"))
        self.rate.setPlaceholderText("เว้นว่างได้ ปรับตามพืชและช่วงวัยตอนบันทึกกิจกรรม")
        self.setup_note(data)

    def snapshot(self):
        return (self.name.text(), self.kind.currentText(), self.formula.text(), self.size.text(),
                self.price.text(), self.rate.text(), self.note.toPlainText())

    def save(self):
        self.require_existing(repo.get_fertilizer)
        data = build_fertilizer_data(*self.snapshot())
        return repo.save_fertilizer(self.conn, data, self.record_id)
