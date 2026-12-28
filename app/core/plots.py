"""ข้อมูลโปรไฟล์และแปลง: ตรวจค่าที่กรอก (ไม่ขึ้นกับหน้าจอและฐานข้อมูล)"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import List, Optional, Sequence, Tuple

from app.core.thaidate import parse_be
from app.core.validate import (ValidationError, clean_text, optional_text,
                               parse_decimal, parse_int, plain_decimal, required_text)

NGAN_PER_RAI = 4
SQ_WA_PER_NGAN = 100
MATURITY_LABELS = {
    "unspecified": "ยังไม่ระบุ",
    "young": "ต้นเล็ก/ยังไม่พร้อมเก็บเกี่ยว",
    "bearing": "พร้อมเก็บเกี่ยว",
}


@dataclass
class ProfileData:
    name: str
    owner_name: str = ""
    note: str = ""


@dataclass
class Area:
    rai: int
    ngan: int
    wa: Decimal


@dataclass
class CropCount:
    crop_name: str
    tree_count: int
    maturity: str = "unspecified"


@dataclass
class PlotData:
    name: str
    crops: List[CropCount]
    area: Optional[Area] = None
    gap_no: str = ""
    gap_expiry: Optional[date] = None
    note: str = ""


def build_profile_data(name, owner_name="", note="") -> ProfileData:
    return ProfileData(
        name=required_text(name, "ชื่อโปรไฟล์", max_len=60),
        owner_name=optional_text(owner_name, "ชื่อเจ้าของ", max_len=100),
        note=optional_text(note, "หมายเหตุ"),
    )


def parse_area(rai_text, ngan_text, wa_text) -> Optional[Area]:
    """พื้นที่ ไร่-งาน-ตารางวา ถ้าไม่กรอกเลยคืนค่า None"""
    if not (clean_text(rai_text) or clean_text(ngan_text) or clean_text(wa_text)):
        return None
    rai = parse_int(rai_text, "พื้นที่ (ไร่)", min_value=0, allow_blank=True) or 0
    ngan = parse_int(ngan_text, "พื้นที่ (งาน)", min_value=0,
                     max_value=NGAN_PER_RAI - 1, allow_blank=True) or 0
    wa = parse_decimal(wa_text, "พื้นที่ (ตารางวา)", min_value=Decimal("0"),
                       allow_blank=True) or Decimal("0")
    if wa >= SQ_WA_PER_NGAN:
        raise ValidationError("พื้นที่ (ตารางวา) ต้องน้อยกว่า 100 เพราะ 100 ตารางวา = 1 งาน")
    if rai == 0 and ngan == 0 and wa == 0:
        return None
    return Area(rai, ngan, wa)


def format_area(area: Optional[Area]) -> str:
    if area is None:
        return ""
    parts = []
    if area.rai:
        parts.append(f"{area.rai:,} ไร่")
    if area.ngan:
        parts.append(f"{area.ngan} งาน")
    if area.wa:
        parts.append(f"{plain_decimal(area.wa)} ตร.ว.")
    return " ".join(parts)


def build_plot_data(name, crops: Sequence[Tuple[str, ...]], rai="", ngan="", wa="",
                    gap_no="", gap_expiry="", note="") -> PlotData:
    plot_name = required_text(name, "ชื่อแปลง", max_len=60)
    area = parse_area(rai, ngan, wa)
    gap = optional_text(gap_no, "เลขทะเบียน GAP", max_len=50)
    expiry = parse_be(gap_expiry, "วันหมดอายุ GAP", allow_blank=True)

    crop_list: List[CropCount] = []
    seen = set()
    for crop_row in crops:
        if len(crop_row) == 2:
            crop_name, count_text = crop_row
            maturity = "unspecified"
        elif len(crop_row) == 3:
            crop_name, maturity, count_text = crop_row
        else:
            raise ValidationError("ข้อมูลพืชในแปลงไม่ถูกต้อง")
        cname = required_text(crop_name, "ชื่อพืช", max_len=40)
        if maturity not in MATURITY_LABELS:
            raise ValidationError(f'สถานะของพืช "{cname}" ไม่ถูกต้อง')
        key = (cname, maturity)
        if key in seen:
            raise ValidationError(f'มีพืช "{cname}" สถานะ{MATURITY_LABELS[maturity]} ซ้ำในแปลงเดียวกัน')
        seen.add(key)
        count = parse_int(count_text, f"จำนวนต้น{cname}", min_value=1)
        crop_list.append(CropCount(cname, count, maturity))
    if not crop_list:
        raise ValidationError("กรุณาเพิ่มพืชในแปลงอย่างน้อย 1 ชนิด พร้อมจำนวนต้น")

    return PlotData(name=plot_name, crops=crop_list, area=area,
                    gap_no=gap, gap_expiry=expiry, note=optional_text(note, "หมายเหตุ"))
