"""ข้อมูลกิจกรรมพ่นยาและสำเนาวัสดุ ณ วันที่ใช้"""
from dataclasses import dataclass, replace
from datetime import date
from decimal import Decimal
from typing import Optional, Tuple

from app.core.calculations import PriceSnapshot, SprayLine, calculate_spray, include_labor
from app.core.plots import CropCount, MATURITY_LABELS
from app.core.production import ProductionTag, validate_tags
from app.core.journal import JournalContext, validate_journal
from app.core.validate import ValidationError, optional_text, required_text


@dataclass(frozen=True)
class SprayItem:
    material_id: int
    name: str
    unit: str
    calculation: SprayLine
    material_type: str = ""
    ingredient_1: str = ""
    group_1: str = ""
    ingredient_2: str = ""
    group_2: str = ""

    @classmethod
    def from_material(cls, record):
        d = record.data
        return cls(record.id, d.name, d.package_unit,
                   SprayLine(d.use_rate, d.use_rate_liters, PriceSnapshot(d.price, d.package_size)),
                   d.material_type, d.ingredient_1, d.group_1, d.ingredient_2, d.group_2)

    def reuse_with_material(self, record):
        """คงสูตรและปริมาณแก้เอง แต่ใช้ราคาทะเบียนปัจจุบันสำหรับกิจกรรมใหม่"""
        if not record or record.id != self.material_id or not record.active:
            raise ValidationError(f'วัสดุ "{self.name}" ถูกลบหรือปิดใช้งาน กรุณาเปิดใช้งานหรือเอาออกจากชุดก่อนใช้ซ้ำ')
        d = record.data
        if d.package_unit != self.unit:
            raise ValidationError(f'วัสดุ "{self.name}" เปลี่ยนหน่วยแล้ว กรุณาเอาออกและเพิ่มใหม่ก่อนใช้ชุดซ้ำ')
        return replace(self, name=d.name, material_type=d.material_type,
                       ingredient_1=d.ingredient_1, group_1=d.group_1,
                       ingredient_2=d.ingredient_2, group_2=d.group_2,
                       calculation=replace(self.calculation, price=PriceSnapshot(d.price, d.package_size)))


@dataclass(frozen=True)
class SprayActivity:
    profile_id: int
    plot_id: int
    activity_date: date
    water_liters: Decimal
    targets: Tuple[CropCount, ...]
    items: Tuple[SprayItem, ...]
    note: str = ""
    production: Optional[Tuple[ProductionTag, ...]] = None
    journal: Optional[JournalContext] = None
    labor_cost: Optional[Decimal] = None  # client รุ่นเดิมไม่ส่งมา: repository คงค่าเดิมเมื่อแก้

    def validate(self):
        validate_tags(self.production)
        validate_journal(self.journal)
        if type(self.profile_id) is not int or self.profile_id <= 0:
            raise ValidationError("กรุณาเลือกโปรไฟล์")
        if type(self.plot_id) is not int or self.plot_id <= 0:
            raise ValidationError("กรุณาเลือกแปลง")
        if type(self.activity_date) is not date:
            raise ValidationError("วันที่กิจกรรมไม่ถูกต้อง")
        optional_text(self.note, "หมายเหตุ")
        if not self.targets:
            raise ValidationError("กรุณาเลือกพืช/ช่วงวัยที่พ่นอย่างน้อย 1 กลุ่ม")
        keys = set()
        for target in self.targets:
            required_text(target.crop_name, "ชื่อพืช", max_len=40)
            key = (target.crop_name, target.maturity)
            if (target.maturity not in MATURITY_LABELS or type(target.tree_count) is not int
                    or target.tree_count <= 0 or key in keys):
                raise ValidationError("ข้อมูลกลุ่มพืชไม่ถูกต้องหรือซ้ำกัน")
            keys.add(key)
        if not self.items:
            raise ValidationError("กรุณาเพิ่มวัสดุอย่างน้อย 1 รายการ")
        ids = set()
        for item in self.items:
            if type(item.material_id) is not int or item.material_id <= 0 or item.material_id in ids:
                raise ValidationError("วัสดุไม่ถูกต้องหรือมีวัสดุซ้ำในถังเดียวกัน")
            required_text(item.name, "ชื่อวัสดุ")
            if item.unit not in ("มล.", "กรัม"):
                raise ValidationError("หน่วยวัสดุไม่ถูกต้อง")
            ids.add(item.material_id)
        return include_labor(calculate_spray(self.water_liters, [item.calculation for item in self.items]), self.labor_cost)
