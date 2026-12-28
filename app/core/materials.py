"""ข้อมูลและกฎตรวจทะเบียนวัสดุทางใบ"""
from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from app.core.validate import ValidationError, optional_text, parse_decimal, required_text
from app.core.calculations import spray_quantity, unit_price

FOLIAR_TYPES = (
    "สารป้องกันกำจัดแมลง",
    "สารป้องกันกำจัดโรค",
    "อาหารเสริมและฮอร์โมน",
    "ปุ๋ยและสารบำรุงทางดิน",
    "สารป้องกันกำจัดวัชพืช",
    "สารควบคุมการเติบโต",
    "อื่นๆ",
)
PACKAGE_UNITS = ("มล.", "กรัม")


@dataclass
class FoliarMaterialData:
    name: str
    material_type: str
    ingredient_1: str
    group_1: str
    ingredient_2: str
    group_2: str
    package_size: Decimal
    package_unit: str
    price: Decimal
    use_rate: Decimal
    use_rate_liters: Decimal
    note: str = ""

    @property
    def unit_price(self) -> Decimal:
        return unit_price(self.price, self.package_size)

    def amount_for_water(self, water_liters: Decimal) -> Decimal:
        return spray_quantity(self.use_rate, self.use_rate_liters, water_liters)


def build_foliar_material_data(name, material_type, ingredient_1="", group_1="",
                               ingredient_2="", group_2="", package_size="",
                               package_unit="", price="", use_rate="",
                               use_rate_liters="20", note="") -> FoliarMaterialData:
    label = required_text(name, "ชื่อวัสดุ", max_len=100)
    if material_type not in FOLIAR_TYPES:
        raise ValidationError("กรุณาเลือกประเภทวัสดุทางใบ")
    unit = required_text(package_unit, "หน่วยบรรจุ")
    if unit not in PACKAGE_UNITS:
        raise ValidationError("หน่วยบรรจุต้องเป็น มล. หรือ กรัม")
    size = parse_decimal(package_size, "ขนาดบรรจุ", min_value=Decimal("0"))
    if size == 0:
        raise ValidationError("ขนาดบรรจุต้องมากกว่า 0")
    cost = parse_decimal(price, "ราคา", min_value=Decimal("0"))
    rate = parse_decimal(use_rate, "อัตราการใช้", min_value=Decimal("0"))
    if rate == 0:
        raise ValidationError("อัตราการใช้ต้องมากกว่า 0")
    rate_liters = parse_decimal(use_rate_liters, "ปริมาณน้ำอ้างอิง", min_value=Decimal("0"))
    if rate_liters == 0:
        raise ValidationError("ปริมาณน้ำอ้างอิงต้องมากกว่า 0")
    return FoliarMaterialData(
        name=label,
        material_type=material_type,
        ingredient_1=optional_text(ingredient_1, "สารสำคัญชุดที่ 1", max_len=100),
        group_1=optional_text(group_1, "กลุ่มสารชุดที่ 1", max_len=60),
        ingredient_2=optional_text(ingredient_2, "สารสำคัญชุดที่ 2", max_len=100),
        group_2=optional_text(group_2, "กลุ่มสารชุดที่ 2", max_len=60),
        package_size=size,
        package_unit=unit,
        price=cost,
        use_rate=rate,
        use_rate_liters=rate_liters,
        note=optional_text(note, "หมายเหตุ"),
    )
