"""กิจกรรมใส่ปุ๋ยและงานทั่วไป ไม่ขึ้นกับหน้าจอ/ฐานข้อมูล"""
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Optional, Tuple

from app.core.calculations import PriceSnapshot, CostLine, calculate_fertilizer, total_cost, include_labor
from app.core.plots import CropCount, MATURITY_LABELS
from app.core.production import ProductionTag, validate_tags
from app.core.journal import JournalContext, validate_journal
from app.core.validate import ValidationError, optional_text, required_text


def validate_header(profile_id, plot_id, activity_date, note):
    if type(profile_id) is not int or profile_id <= 0:
        raise ValidationError("กรุณาเลือกโปรไฟล์")
    if type(plot_id) is not int or plot_id <= 0:
        raise ValidationError("กรุณาเลือกแปลง")
    if type(activity_date) is not date:
        raise ValidationError("วันที่กิจกรรมไม่ถูกต้อง")
    optional_text(note, "หมายเหตุ")


@dataclass(frozen=True)
class FertilizerUse:
    fertilizer_id: int
    name: str
    formula: str
    fertilizer_type: str
    price: PriceSnapshot
    target: CropCount
    kg_per_tree: Decimal
    tree_count: int

    @classmethod
    def from_catalog(cls, record, target, kg_per_tree, tree_count):
        d = record.data
        return cls(record.id, d.name, d.formula, d.fertilizer_type,
                   PriceSnapshot(d.price, d.package_kg), target, kg_per_tree, tree_count)

    def calculate(self):
        required_text(self.name, "ชื่อปุ๋ย")
        required_text(self.target.crop_name, "ชื่อพืช", max_len=40)
        if (type(self.fertilizer_id) is not int or self.fertilizer_id <= 0
                or self.target.maturity not in MATURITY_LABELS
                or type(self.target.tree_count) is not int or self.target.tree_count <= 0):
            raise ValidationError("ข้อมูลปุ๋ยหรือกลุ่มพืชไม่ถูกต้อง")
        return calculate_fertilizer(self.kg_per_tree, self.tree_count, self.price)


@dataclass(frozen=True)
class FertilizerActivity:
    profile_id: int
    plot_id: int
    activity_date: date
    items: Tuple[FertilizerUse, ...]
    note: str = ""
    production: Optional[Tuple[ProductionTag, ...]] = None
    journal: Optional[JournalContext] = None
    labor_cost: Optional[Decimal] = None

    def validate(self):
        validate_tags(self.production)
        validate_journal(self.journal)
        validate_header(self.profile_id, self.plot_id, self.activity_date, self.note)
        if not self.items:
            raise ValidationError("กรุณาเพิ่มปุ๋ยและกลุ่มพืชอย่างน้อย 1 รายการ")
        keys = [(i.fertilizer_id, i.target.crop_name, i.target.maturity) for i in self.items]
        if len(set(keys)) != len(keys):
            raise ValidationError("ปุ๋ยชนิดเดียวกันในกลุ่มพืชเดียวกันซ้ำ กรุณาแก้รายการเดิม")
        return include_labor(total_cost(item.calculate() for item in self.items), self.labor_cost)


@dataclass(frozen=True)
class GeneralActivity:
    profile_id: int
    plot_id: int
    activity_date: date
    activity_name: str
    labor_cost: Decimal = Decimal("0")
    other_cost: Decimal = Decimal("0")
    note: str = ""
    production: Optional[Tuple[ProductionTag, ...]] = None
    journal: Optional[JournalContext] = None

    def validate(self):
        validate_tags(self.production)
        validate_journal(self.journal)
        validate_header(self.profile_id, self.plot_id, self.activity_date, self.note)
        required_text(self.activity_name, "ชื่อกิจกรรม", max_len=100)
        # CostLine ตรวจชนิด Decimal/ค่าจำกัด และรวมด้วยความละเอียดเดียวกับค่าวัสดุ
        return total_cost((CostLine(Decimal("1"), self.labor_cost, self.labor_cost),
                           CostLine(Decimal("1"), self.other_cost, self.other_cost)))
