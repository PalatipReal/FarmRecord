"""ทะเบียนปุ๋ยทางดิน: ตัวเลขเก็บและคำนวณด้วย Decimal"""
from __future__ import annotations

import re
from dataclasses import dataclass
from decimal import Decimal
from typing import Optional

from app.core.validate import ValidationError, clean_text, optional_text, parse_decimal, required_text
from app.core.calculations import unit_price

FERTILIZER_TYPES = ("ปุ๋ยเคมี", "ปุ๋ยอินทรีย์", "ปุ๋ยอินทรีย์เคมี", "สารบำรุง/ปรับปรุงดิน", "อื่นๆ")


def normalize_formula(value) -> str:
    text = clean_text(value)
    text = text.replace("–", "-").replace("—", "-")
    return re.sub(r"\s*-\s*", "-", text)


@dataclass
class FertilizerData:
    name: str
    fertilizer_type: str
    formula: str
    package_kg: Decimal
    price: Decimal
    rate_per_tree: Optional[Decimal] = None
    note: str = ""

    @property
    def unit_price(self) -> Decimal:
        return unit_price(self.price, self.package_kg)


def build_fertilizer_data(name, fertilizer_type, formula="", package_kg="",
                          price="", rate_per_tree="", note="") -> FertilizerData:
    name = required_text(name, "ชื่อปุ๋ย/ชื่อการค้า", max_len=100)
    if fertilizer_type not in FERTILIZER_TYPES:
        raise ValidationError("กรุณาเลือกประเภทปุ๋ย")
    size = parse_decimal(package_kg, "ขนาดบรรจุ (กก.)", min_value=Decimal("0"))
    if size == 0:
        raise ValidationError("ขนาดบรรจุต้องมากกว่า 0")
    price = parse_decimal(price, "ราคา (บาท)", min_value=Decimal("0"))
    rate = parse_decimal(rate_per_tree, "อัตราอ้างอิง (กก./ต้น)",
                         min_value=Decimal("0"), allow_blank=True)
    if rate == 0:
        raise ValidationError("อัตราอ้างอิงต้องมากกว่า 0 หรือเว้นว่าง")
    formula = normalize_formula(optional_text(formula, "สูตรปุ๋ย", max_len=60))
    return FertilizerData(name, fertilizer_type, formula, size,
                          price, rate, optional_text(note, "หมายเหตุ"))
