"""คำนวณปริมาณและต้นทุน โดยไม่ขึ้นกับหน้าจอหรือฐานข้อมูล

รับทศนิยมเป็น Decimal เท่านั้น ไม่รับ float; จำนวนต้นเป็น int
ใช้ความละเอียด 50 หลักระหว่างคำนวณ และปัดเงินด้วย ROUND_HALF_UP ตอนแสดง/รวมท้าย
"""
from __future__ import annotations

from dataclasses import dataclass, replace
from decimal import Decimal, DecimalException, ROUND_HALF_UP, localcontext
from typing import Iterable, Optional, Tuple

from app.core.validate import ValidationError

PRECISION = 50
MONEY_STEP = Decimal("0.01")


def _number(value: Decimal, label: str, positive: bool = False) -> Decimal:
    if not isinstance(value, Decimal):
        raise ValidationError(f"{label} ต้องส่งเป็น Decimal")
    if not value.is_finite() or value < 0 or (positive and value == 0):
        raise ValidationError(f"{label} ต้องเป็นตัวเลข{'มากกว่า 0' if positive else 'ไม่น้อยกว่า 0'}")
    return value


def round_money(value: Decimal) -> Decimal:
    _number(value, "ต้นทุน")
    with localcontext() as ctx:
        ctx.prec = PRECISION
        ctx.rounding = ROUND_HALF_UP
        return value.quantize(MONEY_STEP, rounding=ROUND_HALF_UP)


def unit_price(package_price: Decimal, package_size: Decimal) -> Decimal:
    _number(package_price, "ราคา")
    _number(package_size, "ขนาดบรรจุ", positive=True)
    with localcontext() as ctx:
        ctx.prec = PRECISION
        ctx.rounding = ROUND_HALF_UP
        return package_price / package_size


def spray_quantity(use_rate: Decimal, reference_liters: Decimal,
                   water_liters: Decimal) -> Decimal:
    _number(use_rate, "อัตราใช้", positive=True)
    _number(reference_liters, "น้ำอ้างอิง", positive=True)
    _number(water_liters, "น้ำที่ใช้จริง", positive=True)
    with localcontext() as ctx:
        ctx.prec = PRECISION
        ctx.rounding = ROUND_HALF_UP
        return use_rate * water_liters / reference_liters


def fertilizer_quantity(kg_per_tree: Decimal, tree_count: int) -> Decimal:
    _number(kg_per_tree, "ปริมาณปุ๋ยต่อต้น", positive=True)
    if type(tree_count) is not int or tree_count <= 0:
        raise ValidationError("จำนวนต้นต้องเป็นจำนวนเต็มมากกว่า 0")
    with localcontext() as ctx:
        ctx.prec = PRECISION
        ctx.rounding = ROUND_HALF_UP
        return kg_per_tree * Decimal(tree_count)


@dataclass(frozen=True)
class PriceSnapshot:
    """สำเนาราคา ณ วันที่ใช้ ไม่อ้างกลับไปยังทะเบียนที่อาจถูกแก้ไข

    เก็บราคาและขนาดเดิมด้วย เพื่อคิดต้นทุนจากอัตราส่วนโดยไม่ปัดราคาต่อหน่วยก่อน
    ขั้นบันทึกกิจกรรมต้องเก็บ snapshot นี้และราคาต่อหน่วยลงฐานข้อมูลด้วย
    """
    package_price: Decimal
    package_size: Decimal

    def __post_init__(self):
        _number(self.package_price, "ราคา")
        _number(self.package_size, "ขนาดบรรจุ", positive=True)

    @property
    def unit_price(self) -> Decimal:
        return unit_price(self.package_price, self.package_size)

    def cost(self, quantity: Decimal) -> Decimal:
        _number(quantity, "ปริมาณวัสดุ")
        with localcontext() as ctx:
            ctx.prec = PRECISION
            ctx.rounding = ROUND_HALF_UP
            return self.package_price * quantity / self.package_size


@dataclass(frozen=True)
class CostLine:
    quantity: Decimal
    unit_price: Decimal
    raw_cost: Decimal

    def __post_init__(self):
        _number(self.quantity, "ปริมาณวัสดุ")
        _number(self.unit_price, "ราคาต่อหน่วย")
        _number(self.raw_cost, "ต้นทุน")

    @property
    def display_cost(self) -> Decimal:
        return round_money(self.raw_cost)


def material_cost(quantity: Decimal, price: PriceSnapshot) -> CostLine:
    return CostLine(quantity, price.unit_price, price.cost(quantity))


@dataclass(frozen=True)
class SprayLine:
    use_rate: Decimal
    reference_liters: Decimal
    price: PriceSnapshot
    manual_quantity: Optional[Decimal] = None

    def __post_init__(self):
        _number(self.use_rate, "อัตราใช้", positive=True)
        _number(self.reference_liters, "น้ำอ้างอิง", positive=True)
        if self.manual_quantity is not None:
            _number(self.manual_quantity, "ปริมาณที่แก้เอง")

    def with_manual_quantity(self, quantity: Decimal) -> "SprayLine":
        return replace(self, manual_quantity=quantity)

    def reset_quantity(self) -> "SprayLine":
        return replace(self, manual_quantity=None)

    def calculate(self, water_liters: Decimal) -> CostLine:
        _number(water_liters, "น้ำที่ใช้จริง", positive=True)
        quantity = self.manual_quantity
        if quantity is None:
            quantity = spray_quantity(self.use_rate, self.reference_liters, water_liters)
        return material_cost(quantity, self.price)


@dataclass(frozen=True)
class CalculationTotal:
    lines: Tuple[CostLine, ...]
    raw_total: Decimal
    total: Decimal


def total_cost(lines: Iterable[CostLine]) -> CalculationTotal:
    rows = tuple(lines)
    with localcontext() as ctx:
        ctx.prec = PRECISION
        ctx.rounding = ROUND_HALF_UP
        raw = sum((line.raw_cost for line in rows), Decimal("0"))
    return CalculationTotal(rows, raw, round_money(raw))


def calculate_spray(water_liters: Decimal, lines: Iterable[SprayLine]) -> CalculationTotal:
    _number(water_liters, "น้ำที่ใช้จริง", positive=True)
    return total_cost(line.calculate(water_liters) for line in lines)


def include_labor(materials: CalculationTotal, labor_cost: Optional[Decimal]) -> CalculationTotal:
    """รวมค่าแรงครั้งเดียว เก็บ lines เฉพาะวัสดุให้ตรงกับรายการย่อยเดิม"""
    labor = Decimal("0") if labor_cost is None else labor_cost
    _number(labor, "ค่าแรง")
    combined = total_cost((*materials.lines, CostLine(Decimal("1"), labor, labor)))
    return replace(combined, lines=materials.lines)


def spray_labor_cost(water_liters: Decimal, rate_per_liter: Decimal) -> Decimal:
    """ค่าแรงพ่นยาจากน้ำจริง ปัดเป็นเงินครั้งเดียวหลังคูณ"""
    _number(water_liters, "น้ำรวม (ลิตร)", positive=True)
    _number(rate_per_liter, "ค่าแรงต่อลิตร")
    try:
        with localcontext() as ctx:
            ctx.prec = PRECISION
            return round_money(water_liters * rate_per_liter)
    except DecimalException:
        raise ValidationError("น้ำรวมหรือค่าแรงต่อลิตรมากเกินกว่าจะคำนวณได้") from None


def split_activity_costs(total: Decimal, labor: Decimal):
    """แยกยอดแสดงผลให้รวมกลับได้เท่ายอดกิจกรรมที่บันทึกเสมอ

    ปัดค่าแรงเป็นสตางค์ก่อนแล้วหักจากยอดรวม เศษปัดเงินจึงอยู่ฝั่ง
    วัสดุ/ค่าใช้จ่ายอื่น โดยไม่เปลี่ยนยอดรวมเดิมของประวัติ
    """
    total, labor = round_money(total), round_money(labor)
    if labor > total:
        raise ValidationError("ค่าแรงมากกว่าต้นทุนรวม กรุณาตรวจข้อมูลกิจกรรม")
    with localcontext() as ctx:
        ctx.prec = PRECISION
        return total - labor, labor


def calculate_fertilizer(kg_per_tree: Decimal, tree_count: int,
                         price: PriceSnapshot) -> CostLine:
    return material_cost(fertilizer_quantity(kg_per_tree, tree_count), price)
