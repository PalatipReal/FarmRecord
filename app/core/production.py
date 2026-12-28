"""รอบการผลิตและระยะพืช แยกจากช่วงวัยต้นและปีปฏิทิน"""
import json
from dataclasses import asdict, dataclass
from datetime import date
from decimal import Decimal, localcontext
from typing import Optional

from app.core.calculations import PRECISION
from app.core.thaidate import parse_be
from app.core.validate import ValidationError, optional_text, required_text

DEFAULT_PHASES = (
    "ฟื้นฟูต้นหลังเก็บเกี่ยว", "ทำใบชุดที่ 1", "ทำใบชุดที่ 2", "ทำใบชุดที่ 3",
    "สะสมอาหาร / เตรียมสร้างตาดอก", "ทำดอก / เปิดตาดอก",
    "เร่งลูก / ขยายผล / สะสมน้ำหนัก", "เก็บเกี่ยว",
)


@dataclass(frozen=True)
class ProductionTag:
    crop_name: str
    cycle_id: Optional[int] = None
    cycle_name: str = ""
    phase_id: Optional[int] = None
    phase_name: str = ""


@dataclass(frozen=True)
class CycleData:
    name: str
    crop_name: str
    start_date: date
    end_date: Optional[date] = None
    closed: bool = False
    note: str = ""


def build_cycle(name, crop_name, start_be, end_be="", closed=False, note=""):
    start = parse_be(start_be, "วันเริ่มรอบ")
    end = parse_be(end_be, "วันสิ้นสุดรอบ", allow_blank=True)
    if end is not None and end < start:
        raise ValidationError("วันสิ้นสุดรอบต้องไม่ก่อนวันเริ่มรอบ")
    if closed and end is None:
        raise ValidationError("กรุณาระบุวันสิ้นสุดก่อนปิดรอบ")
    return CycleData(required_text(name, "ชื่อรอบการผลิต", max_len=100),
                     required_text(crop_name, "ชนิดพืช", max_len=40), start, end, bool(closed),
                     optional_text(note, "หมายเหตุ"))


def validate_tags(tags):
    if tags is None:
        return
    if not isinstance(tags, tuple):
        raise ValidationError("รอบและระยะต้องเป็นชุดข้อมูล ProductionTag")
    seen = set()
    for tag in tags:
        if not isinstance(tag, ProductionTag):
            raise ValidationError("ข้อมูลรอบและระยะไม่ถูกต้อง")
        name = required_text(tag.crop_name, "ชนิดพืช", max_len=40)
        if name in seen:
            raise ValidationError("ระบุรอบซ้ำสำหรับพืชเดียวกันในกิจกรรมนี้")
        seen.add(name)
        for value in (tag.cycle_id, tag.phase_id):
            if value is not None and (type(value) is not int or value <= 0):
                raise ValidationError("รหัสรอบหรือระยะไม่ถูกต้อง")
        if tag.phase_id is not None and tag.cycle_id is None:
            raise ValidationError("กรุณาเลือกรอบก่อนเลือกระยะ")
        if tag.cycle_id is not None:
            required_text(tag.cycle_name, "ชื่อรอบ", max_len=100)
        if tag.phase_id is not None:
            required_text(tag.phase_name, "ชื่อระยะ", max_len=100)


def encode_tags(tags):
    return json.dumps([asdict(tag) for tag in tags], ensure_ascii=False)


def decode_tags(text):
    return tuple(ProductionTag(**value) for value in json.loads(text))


def describe_tags(tags):
    if not tags:
        return "ยังไม่ระบุรอบ / ระยะ"
    return "\n".join(f"{tag.crop_name}: {tag.cycle_name or 'ยังไม่ระบุรอบ'} / {tag.phase_name or 'ยังไม่ระบุระยะ'}" for tag in tags)


def matches_tags(tags, cycle_id=None, phase_id=None, crop_name=""):
    candidates = tags or (ProductionTag(""),)
    return any((cycle_id is None or (tag.cycle_id or 0) == cycle_id)
               and (phase_id is None or (tag.phase_id or 0) == phase_id)
               and (not crop_name or tag.crop_name == crop_name) for tag in candidates)


def summarize_production(rows):
    """แยกกิจกรรมร่วมออกจากรอบเดียว ไม่กระจายต้นทุนซ้ำไปทุก tag"""
    groups = {}
    with localcontext() as context:
        context.prec = PRECISION
        for row in rows:
            tags = row.get("production", ())
            if len(tags) > 1:
                key, label = ("shared",), "กิจกรรมร่วมหลายพืช / รอบ"
            elif tags:
                tag = tags[0]
                key = ("single", row.get("plot_id"), tag.crop_name, tag.cycle_id, tag.phase_id)
                label = (row.get("plot_name", "") + " • " if row.get("plot_name") else "") + describe_tags(tags)
            else:
                key, label = ("unknown",), "ยังไม่ระบุรอบ / ระยะ"
            group = groups.setdefault(key, {"label": label, "count": 0, "total_cost": Decimal("0")})
            group["count"] += 1
            group["total_cost"] += row["total_cost"]
    return list(groups.values())
