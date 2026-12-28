"""ตารางกิจกรรมจาก snapshot เดิม ไม่มีข้อมูล GAP เพิ่มและไม่เปลี่ยนข้อมูลสวน"""
from dataclasses import dataclass
from decimal import Decimal, localcontext

from app.core.calculations import PRECISION
from app.core.journal import JournalContext
from app.core.plots import MATURITY_LABELS
from app.core.thaidate import format_be
from app.core.validate import plain_decimal

KIND_LABELS = {"spray": "พ่นยา", "fertilizer": "ใส่ปุ๋ย", "general": "กิจกรรมทั่วไป"}


@dataclass(frozen=True)
class PrintOptions:
    kinds: tuple = ("spray", "fertilizer")
    material_type: bool = False
    ingredients: bool = False
    prices: bool = False
    costs: bool = False
    labor: bool = False
    notes: bool = False


@dataclass(frozen=True)
class PrintSection:
    title: str
    headers: tuple
    rows: tuple  # one tuple of plain-text cells per activity


@dataclass(frozen=True)
class ActivityReport:
    profile_name: str
    owner_name: str
    scope: str
    count: int
    summary: str
    sections: tuple


def build_report(entries, options, profile_name, owner_name="", scope=""):
    selected = {(kind, record.id): (kind, record) for kind, record in entries if kind in options.kinds}
    ordered = sorted(selected.values(), key=lambda entry: (entry[1].data.activity_date, entry[0], entry[1].id))
    grouped = {}
    with localcontext() as context:
        context.prec = PRECISION
        total = sum((record.total_cost for _, record in ordered), Decimal("0"))
    for kind, record in ordered:
        data = record.data
        journal = data.journal or JournalContext()
        key = (journal.year, kind, journal.stage_id)
        group = grouped.setdefault(key, {"name": journal.stage_name or "ยังไม่ระบุระยะ", "entries": []})
        group["entries"].append(record)
    sections = []
    years = sorted({key[0] for key in grouped}, key=lambda year: (year is not None, year or 0), reverse=True)
    for year in years:
        for kind in KIND_LABELS:
            for key, group in grouped.items():
                if key[:2] != (year, kind):
                    continue
                heading = (f"ปีบันทึก {year}" if year else "ยังไม่ระบุปี") + " / " + KIND_LABELS[kind] + " / " + group["name"]
                headers = ["เลขที่", "วันที่ พ.ศ.", "แปลง"]
                if kind == "spray":
                    headers += ["น้ำ (ลิตร)"]
                headers += [{"spray": "วัสดุที่ใช้", "fertilizer": "ปุ๋ยที่ใช้", "general": "กิจกรรม"}[kind]]
                if options.labor:
                    headers += ["ค่าแรง (บาท)"]
                if options.costs:
                    if kind == "general":
                        headers += ["ค่าใช้จ่ายอื่น (บาท)"]
                    headers += ["ต้นทุน (บาท)"]
                if options.notes:
                    headers += ["หมายเหตุ"]
                rows = []
                for record in group["entries"]:
                    data = record.data
                    cells = [str(record.id), format_be(data.activity_date), record.plot_name]
                    if kind == "spray":
                        cells += [plain_decimal(data.water_liters)]
                    if kind == "general":
                        cells += [data.activity_name]
                    else:
                        cells += ["; ".join(material_summary(kind, data, item, options) for item in data.items)]
                    if options.labor:
                        cells += [f"{data.labor_cost:,.2f}"]
                    if options.costs:
                        if kind == "general":
                            cells += [f"{data.other_cost:,.2f}"]
                        cells += [f"{record.total_cost:,.2f}"]
                    if options.notes:
                        cells += [data.note]
                    rows.append(tuple(cells))
                sections.append(PrintSection(heading, tuple(headers), tuple(rows)))
    summary = f"{len(ordered)} กิจกรรม"
    if options.costs:
        summary += f" • ต้นทุนรวม {total:,.2f} บาท"
    return ActivityReport(profile_name, owner_name, scope, len(ordered), summary, tuple(sections))


def material_summary(kind, data, item, options):
    """ชื่อและปริมาณอยู่คู่กันในช่องเดียว รวมรายละเอียดที่ผู้ใช้เลือกไว้ต่อท้าย"""
    unit = item.unit if kind == "spray" else "กก."
    value = item.calculation.calculate(data.water_liters) if kind == "spray" else item.calculate()
    name = item.name + (" / " + item.formula if kind == "fertilizer" and item.formula else "")
    text = f"{name} - {plain_decimal(value.quantity)} {unit}"
    details = []
    if kind == "fertilizer":
        details += [f"{item.target.crop_name} / {MATURITY_LABELS[item.target.maturity]} / {item.tree_count:,} ต้น"]
    if options.material_type:
        details += [item.material_type if kind == "spray" else item.fertilizer_type]
    if options.ingredients and kind == "spray":
        details += ["สารสำคัญ: " + (" / ".join(filter(None, (item.ingredient_1, item.ingredient_2))) or "—")]
    if options.prices:
        details += [f"ราคา {value.unit_price:,.2f} บาท/{unit}"]
    if details:
        text += " (" + ", ".join(details) + ")"
    return text
