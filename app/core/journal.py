"""สมุดรายปี: หนึ่งกิจกรรมมีปีบันทึกและระยะเดียว วันที่จริงเป็นอิสระจากปีบันทึก"""
import json
from decimal import Decimal, localcontext
from dataclasses import asdict, dataclass
from typing import Optional

from app.core.production import decode_tags
from app.core.calculations import PRECISION, split_activity_costs
from app.core.validate import ValidationError, required_text


@dataclass(frozen=True)
class JournalContext:
    year: Optional[int] = None
    stage_id: Optional[int] = None
    stage_name: str = ""


def parse_year(value, allow_unknown=False):
    text = str(value or "").strip()
    if allow_unknown and text in ("", "ยังไม่ระบุปี"):
        return None
    if len(text) != 4 or not text.isdecimal() or not 2400 <= int(text) <= 2700:
        raise ValidationError("ปีบันทึกต้องเป็น พ.ศ. 4 หลัก เช่น 2569")
    return int(text)


def validate_journal(value):
    if value is None:
        return
    if not isinstance(value, JournalContext):
        raise ValidationError("ข้อมูลปีบันทึกและระยะไม่ถูกต้อง")
    if value.year is not None and (type(value.year) is not int or not 2400 <= value.year <= 2700):
        raise ValidationError("ปีบันทึกต้องเป็น พ.ศ. 4 หลัก")
    if value.stage_id is not None:
        if type(value.stage_id) is not int or value.stage_id <= 0:
            raise ValidationError("รหัสระยะไม่ถูกต้อง")
        required_text(value.stage_name, "ชื่อระยะ", max_len=100)
    elif value.stage_name:
        raise ValidationError("กรุณาเลือกระยะจากรายการ")


def encode_journal(value):
    return json.dumps(asdict(value), ensure_ascii=False)


def read_journal(row):
    raw = json.loads(row["journal_json"])
    if raw:
        return JournalContext(**raw)
    # รักษาระยะที่เคยบันทึกไว้อย่างชัดเจน แต่ไม่เดาปีจากชื่อรอบหรือวันที่
    tags = decode_tags(row["production_json"])
    phases = {(tag.phase_id, tag.phase_name) for tag in tags}
    if len(phases) == 1:
        stage_id, stage_name = next(iter(phases))
        if stage_id is not None:
            return JournalContext(None, stage_id, stage_name)
    return JournalContext()


def describe_journal(value):
    value = value or JournalContext()
    return (f"ปี {value.year}" if value.year else "ยังไม่ระบุปี") + " • " + (value.stage_name or "ยังไม่ระบุระยะ")


def group_journal(rows):
    """ยอดจากกิจกรรมจริงครั้งเดียว หัวปี/ระยะเป็นยอดย่อยสำหรับแสดงผล"""
    years = {}
    ordered = sorted(rows, key=lambda row: (row["activity_date"], row["kind"], row["id"]))
    with localcontext() as context:
        context.prec = PRECISION
        for row in ordered:
            journal = row.get("journal") or JournalContext()
            year = years.setdefault(journal.year, {"year": journal.year, "count": 0, "total": Decimal("0"), "stages": {}})
            non_labor, labor = split_activity_costs(row["total_cost"], row.get("labor_cost", Decimal("0")))
            year["count"] += 1
            year["total"] += row["total_cost"]
            year["non_labor_cost"] = year.get("non_labor_cost", Decimal("0")) + non_labor
            year["labor_cost"] = year.get("labor_cost", Decimal("0")) + labor
            stage = year["stages"].setdefault(journal.stage_id, {"stage_id": journal.stage_id,
                "name": journal.stage_name or "ยังไม่ระบุระยะ", "count": 0, "total": Decimal("0"), "rows": []})
            stage["count"] += 1
            stage["total"] += row["total_cost"]
            stage["non_labor_cost"] = stage.get("non_labor_cost", Decimal("0")) + non_labor
            stage["labor_cost"] = stage.get("labor_cost", Decimal("0")) + labor
            stage["rows"].append({**row, "sequence": year["count"], "non_labor_cost": non_labor, "labor_cost": labor})
    result = []
    for key in sorted(years, key=lambda value: (value is not None, value or 0), reverse=True):
        value = years[key]
        result.append({**value, "stages": list(value["stages"].values())})
    return result
