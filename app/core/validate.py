"""ตรวจและแปลงค่าที่ผู้ใช้กรอก (ไม่ขึ้นกับหน้าจอและฐานข้อมูล)"""
from __future__ import annotations

from decimal import Decimal, InvalidOperation


class ValidationError(Exception):
    """ข้อมูลที่กรอกไม่ถูกต้อง ข้อความเป็นภาษาไทย พร้อมแสดงให้ผู้ใช้"""


def clean_text(value) -> str:
    return "" if value is None else str(value).strip()


def required_text(value, label: str, max_len: int = 100) -> str:
    text = clean_text(value)
    if not text:
        raise ValidationError(f"กรุณากรอก{label}")
    if len(text) > max_len:
        raise ValidationError(f"{label} ยาวเกินไป (ไม่เกิน {max_len} ตัวอักษร)")
    return text


def optional_text(value, label: str, max_len: int = 500) -> str:
    text = clean_text(value)
    if len(text) > max_len:
        raise ValidationError(f"{label} ยาวเกินไป (ไม่เกิน {max_len} ตัวอักษร)")
    return text


def _number_text(value) -> str:
    return clean_text(value).replace(",", "")


def parse_int(value, label: str, min_value=None, max_value=None, allow_blank=False):
    text = _number_text(value)
    if not text:
        if allow_blank:
            return None
        raise ValidationError(f"กรุณากรอก{label}")
    try:
        number = int(text)
    except ValueError:
        raise ValidationError(f"{label} ต้องเป็นจำนวนเต็ม เช่น 120") from None
    if min_value is not None and number < min_value:
        raise ValidationError(f"{label} ต้องไม่น้อยกว่า {min_value}")
    if max_value is not None and number > max_value:
        raise ValidationError(f"{label} ต้องไม่เกิน {max_value}")
    return number


def parse_decimal(value, label: str, min_value=None, max_value=None, allow_blank=False):
    text = _number_text(value)
    if not text:
        if allow_blank:
            return None
        raise ValidationError(f"กรุณากรอก{label}")
    bad = ValidationError(f"{label} ต้องเป็นตัวเลข เช่น 25 หรือ 25.5")
    if "e" in text.lower():
        raise bad
    try:
        number = Decimal(text)
    except InvalidOperation:
        raise bad from None
    if not number.is_finite():
        raise bad
    if min_value is not None and number < min_value:
        raise ValidationError(f"{label} ต้องไม่น้อยกว่า {min_value}")
    if max_value is not None and number > max_value:
        raise ValidationError(f"{label} ต้องไม่เกิน {max_value}")
    return number


def plain_decimal(value: Decimal) -> str:
    """แสดง Decimal แบบไม่มีศูนย์ท้าย เช่น 50.50 -> 50.5"""
    text = format(value, "f")
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return text