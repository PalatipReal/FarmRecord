"""เพิ่ม/แก้รายการปุ๋ยต่อกลุ่มพืช ใช้ snapshot และสูตรจาก core"""
from dataclasses import replace

from PySide6.QtWidgets import QDialog, QHBoxLayout, QPushButton, QWidget

from app.core.activities import FertilizerUse
from app.core.plots import MATURITY_LABELS
from app.core.validate import ValidationError, parse_decimal, parse_int, plain_decimal
from app.db import repo
from app.ui_qt.activity_pickers import FertilizerPicker
from app.ui_qt.forms import SaveDialog, text_field
from app.ui_qt.journal_fields import combo_value
from app.ui_qt.journal_history import filter_combo
from app.ui_qt.widgets import label


class FertilizerUseEditor(SaveDialog):
    def __init__(self, conn, targets, item=None, parent=None, existing_keys=()):
        super().__init__(parent, "แก้รายการปุ๋ย" if item else "เพิ่มปุ๋ยและกลุ่มพืช")
        self.conn, self.original = conn, item
        self.product = None
        self.item_result = None
        self.existing_keys = set(existing_keys)
        self.resize(740, 540)
        self.setMinimumSize(600, 480)
        product_row = QWidget()
        product_layout = QHBoxLayout(product_row)
        product_layout.setContentsMargins(0, 0, 0, 0)
        self.product_label = label("ยังไม่เลือกปุ๋ย")
        product_layout.addWidget(self.product_label, 1)
        choose = QPushButton("เลือกปุ๋ย…")
        choose.clicked.connect(self.choose_fertilizer)
        product_layout.addWidget(choose)
        self.add_field("ปุ๋ย *", product_row)
        self.target = filter_combo("กลุ่มพืชและช่วงวัยที่ใส่ปุ๋ย")
        candidates = list(targets)
        if item and item.target not in candidates:
            candidates.insert(0, item.target)
        for value in candidates:
            self.target.addItem(f"{value.crop_name} • {MATURITY_LABELS[value.maturity]} • {value.tree_count:,} ต้น", value)
        self.add_field("กลุ่มพืช / ช่วงวัย *", self.target)
        self.dose = self.add_field("กก. / ต้น *", text_field(plain_decimal(item.kg_per_tree) if item else "", "อัตราปุ๋ย กก. ต่อต้น"))
        self.count = self.add_field("จำนวนต้นที่ใส่จริง *", text_field(str(item.tree_count) if item else "", "จำนวนต้นที่ใส่ปุ๋ยจริง"))
        self.preview = label("เลือกปุ๋ยและกรอกอัตราเพื่อดูปริมาณรวมกับต้นทุน", "banner")
        self.body.addWidget(self.preview)
        self.body.addWidget(label("ปุ๋ยเดียวกันใช้ได้หลายกลุ่มพืช โดยกำหนดอัตราและจำนวนต้นต่างกันได้", "muted"))
        self.body.addStretch()
        self.target.currentIndexChanged.connect(self.target_changed)
        self.dose.textChanged.connect(self.update_preview)
        self.count.textChanged.connect(self.update_preview)
        if item:
            self.target.setCurrentIndex(self.target.findData(item.target))
            self.count.setText(str(item.tree_count))
            self.update_product_label()
        else:
            self.target_changed()
        self.update_preview()
        self.finish_setup(choose)

    def snapshot(self):
        return (self.product.id if self.product else None, self.target.currentText(), self.dose.text(), self.count.text())

    def choose_fertilizer(self):
        picker = FertilizerPicker(self.conn, self.product.id if self.product else self.original.fertilizer_id if self.original else None, self)
        if picker.exec() == QDialog.DialogCode.Accepted:
            try:
                self.select_fertilizer(picker.selected_id)
            except ValidationError as error:
                self.show_error(error)

    def select_fertilizer(self, fertilizer_id):
        product = repo.get_fertilizer(self.conn, fertilizer_id)
        if not product or not product.active:
            raise ValidationError("ปุ๋ยนี้ปิดใช้งานหรือถูกลบแล้ว กรุณาเลือกใหม่")
        self.product = product
        if not self.dose.text().strip() and product.data.rate_per_tree is not None:
            self.dose.setText(plain_decimal(product.data.rate_per_tree))
        self.update_product_label()
        self.update_preview()

    def update_product_label(self):
        if self.product:
            d = self.product.data
            self.product_label.setText(f"{d.name} • {d.formula or 'ไม่ระบุสูตร'} • {plain_decimal(d.package_kg)} กก.\n{d.fertilizer_type} • {d.unit_price:,.2f} บาท/กก.")
        elif self.original:
            i = self.original
            self.product_label.setText(f"{i.name} • {i.formula or 'ไม่ระบุสูตร'}\n{i.fertilizer_type} • ใช้ราคาที่บันทึกไว้")

    def target_changed(self, *_):
        value = self.target.currentData()
        if value:
            self.count.setText(str(value.tree_count))
        self.update_preview()

    def value(self):
        target = combo_value(self.target)
        if target is None:
            raise ValidationError("กรุณาเลือกกลุ่มพืช")
        dose = parse_decimal(self.dose.text(), "อัตรา กก. / ต้น")
        count = parse_int(self.count.text(), "จำนวนต้นที่ใส่จริง", min_value=1)
        if self.product:
            current = repo.get_fertilizer(self.conn, self.product.id)
            if not current or not current.active:
                raise ValidationError("ปุ๋ยนี้ปิดใช้งานหรือถูกลบแล้ว กรุณาเลือกใหม่")
            item = FertilizerUse.from_catalog(self.product, target, dose, count)
        elif self.original:
            item = replace(self.original, target=target, kg_per_tree=dose, tree_count=count)
        else:
            raise ValidationError("กรุณาเลือกปุ๋ย")
        item.calculate()
        return item

    def update_preview(self, *_):
        try:
            value = self.value().calculate()
        except ValidationError as error:
            self.preview.setText(str(error))
        else:
            self.preview.setText(f"รวม {plain_decimal(value.quantity)} กก. • ต้นทุน {value.display_cost:,.2f} บาท")

    def save(self):
        item = self.value()
        if (item.fertilizer_id, item.target.crop_name, item.target.maturity) in self.existing_keys:
            raise ValidationError("ปุ๋ยเดียวกันในกลุ่มพืชเดียวกันซ้ำ กรุณาแก้รายการเดิม")
        self.item_result = item
        return 1
