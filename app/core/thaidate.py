"""วันที่แบบไทย: กรอก/แสดง วว/ดด/ปปปป พ.ศ.  เก็บในฐานข้อมูลเป็น ค.ศ. YYYY-MM-DD"""
from __future__ import annotations

import re
from datetime import date
from typing import Optional

from app.core.validate import ValidationError, clean_text

BE_OFFSET = 543
_SPLIT = re.compile(r"[/\-.]")


def format_be(value: Optional[date]) -> str:
    if value is None:
        return ""
    return f"{value.day:02d}/{value.month:02d}/{value.year + BE_OFFSET}"


def parse_be(value, label: str = "วันที่", allow_blank: bool = False) -> Optional[date]:
    text = clean_text(value)
    if not text:
        if allow_blank:
            return None
        raise ValidationError(f"กรุณากรอก{label}")
    parts = [p.strip() for p in _SPLIT.split(text)]
    if len(parts) != 3 or not all(p.isdigit() for p in parts):
        raise ValidationError(f"{label} ต้องอยู่ในรูปแบบ วว/ดด/ปปปป เช่น 15/03/2568")
    day, month, year = (int(p) for p in parts)
    if not 2400 <= year <= 2700:
        raise ValidationError(f"{label}: กรุณากรอกปีเป็น พ.ศ. 4 หลัก เช่น 2568")
    try:
        return date(year - BE_OFFSET, month, day)
    except ValueError:
        raise ValidationError(f"{label}: ไม่มีวันที่ {text} ในปฏิทิน") from None


def to_db(value: Optional[date]) -> Optional[str]:
    return value.isoformat() if value else None


def from_db(text: Optional[str]) -> Optional[date]:
    return date.fromisoformat(text) if text else None