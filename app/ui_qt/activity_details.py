"""รายละเอียดจาก snapshot ของกิจกรรม ใช้ร่วมกันในรายการบันทึกและย้อนหลัง"""
from app.core.calculations import split_activity_costs
from app.ui_qt.detail_widgets import DetailDialog, card, field, section, text

from app.core.journal import describe_journal
from app.core.plots import MATURITY_LABELS
from app.core.production import describe_tags
from app.core.thaidate import format_be
from app.core.validate import plain_decimal


def detail_text(kind, record):
    data = record.data
    lines = [describe_journal(data.journal), f"วันที่จริง: {format_be(data.activity_date)}",
             f"โปรไฟล์: {record.profile_name}", f"แปลง: {record.plot_name}", f"เลขกิจกรรม: {record.id}", ""]
    if kind == "spray":
        lines += ["ประเภทกิจกรรม: พ่นยา", f"น้ำรวม: {plain_decimal(data.water_liters)} ลิตร", "พืช / ช่วงวัยที่พ่น:"]
        lines += [f"• {target.crop_name} / {MATURITY_LABELS[target.maturity]} / {target.tree_count:,} ต้น" for target in data.targets]
        lines += ["", "รายการวัสดุ:"]
        for item in data.items:
            calculation = item.calculation
            value = calculation.calculate(data.water_liters)
            mode = "แก้ปริมาณเอง" if calculation.manual_quantity is not None else "คำนวณอัตโนมัติ"
            lines += [f"• {item.name} — {item.material_type or 'ไม่ระบุประเภท'}",
                f"  อัตรา {plain_decimal(calculation.use_rate)} {item.unit} / น้ำ {plain_decimal(calculation.reference_liters)} ลิตร",
                f"  ปริมาณ {plain_decimal(value.quantity)} {item.unit} ({mode})",
                f"  ราคา {value.unit_price:,.2f} บาท/{item.unit} / ต้นทุน {value.display_cost:,.2f} บาท"]
            ingredients = [v for v in (item.ingredient_1, item.group_1, item.ingredient_2, item.group_2) if v]
            if ingredients:
                lines += ["  สารสำคัญ / กลุ่มสาร: " + " / ".join(ingredients)]
    elif kind == "fertilizer":
        lines += ["ประเภทกิจกรรม: ใส่ปุ๋ย", "รายการปุ๋ย:"]
        for item in data.items:
            value = item.calculate()
            lines += [f"• {item.name} / สูตร {item.formula or 'ไม่ระบุ'} — {item.fertilizer_type}",
                f"  {item.target.crop_name} / {MATURITY_LABELS[item.target.maturity]}",
                f"  อัตรา {plain_decimal(item.kg_per_tree)} กก./ต้น / ใช้จริง {item.tree_count:,} ต้น (ตามแปลง {item.target.tree_count:,} ต้น)",
                f"  ปริมาณ {plain_decimal(value.quantity)} กก. / ราคา {value.unit_price:,.2f} บาท/กก. / ต้นทุน {value.display_cost:,.2f} บาท"]
    else:
        lines += ["กิจกรรม: " + data.activity_name, f"ค่าแรง: {data.labor_cost:,.2f} บาท", f"ค่าใช้จ่ายอื่น: {data.other_cost:,.2f} บาท"]
    if kind in ("spray", "fertilizer"):
        lines += [f"ค่าแรง: {data.labor_cost:,.2f} บาท"]
    lines += ["", f"ต้นทุนรวม: {record.total_cost:,.2f} บาท", "หมายเหตุ: " + (data.note or "—")]
    if data.production:
        lines += ["", "ข้อมูลรอบที่เคยบันทึกไว้ในรุ่นก่อน:", describe_tags(data.production)]
    return "\n".join(lines)


class ActivityDetails(DetailDialog):
    def __init__(self, kind, record, parent=None):
        super().__init__("รายละเอียดกิจกรรม", parent)
        data = record.data
        title = {"spray": "พ่นยา", "fertilizer": "ใส่ปุ๋ย"}.get(kind, "กิจกรรมทั่วไป")
        self.heading(f"{title} • {format_be(data.activity_date)}", f"{record.plot_name} • โปรไฟล์: {record.profile_name}")
        materials, labor = split_activity_costs(record.total_cost, data.labor_cost)
        self.totals([("ค่าใช้จ่ายอื่น" if kind == "general" else "ค่าวัสดุ", f"{materials:,.2f} บาท", False),
                     ("ค่าแรง", f"{labor:,.2f} บาท", False),
                     ("รวมทั้งหมด", f"{record.total_cost:,.2f} บาท", True)])
        self.body.addWidget(text(f"{describe_journal(data.journal)} • เลขกิจกรรม: {record.id}", "caption"))
        if kind == "spray":
            body = section(self.body, "กลุ่มพืชที่พ่น")
            for target in data.targets:
                body.addWidget(text(f"{target.crop_name} • {MATURITY_LABELS[target.maturity]} • {target.tree_count:,} ต้น"))
            field(body, "น้ำรวม", f"{plain_decimal(data.water_liters)} ลิตร")
        if kind in ("spray", "fertilizer"):
            self.body.addWidget(text(f"วัสดุที่ใช้ {len(data.items)} รายการ", "section"))
            for item in data.items:
                frame, body = card()
                self.body.addWidget(frame)
                if kind == "spray":
                    calc = item.calculation
                    value = calc.calculate(data.water_liters)
                    unit = item.unit
                    category = item.material_type or "ไม่ระบุประเภท"
                else:
                    value = item.calculate()
                    unit = "กก."
                    category = f"{item.fertilizer_type} • สูตร {item.formula or 'ไม่ระบุ'}"
                body.addWidget(text(item.name, "name"))
                body.addWidget(text(category, "caption"))
                field(body, "ปริมาณที่ใช้", f"{plain_decimal(value.quantity)} {unit}")
                field(body, "ราคาต่อหน่วย", f"{value.unit_price:,.2f} บาท/{unit}")
                body.addWidget(text(f"ต้นทุน {value.display_cost:,.2f} บาท", "amount"))
                if kind == "spray":
                    field(body, "อัตราใช้", f"{plain_decimal(calc.use_rate)} {unit} / น้ำ {plain_decimal(calc.reference_liters)} ลิตร")
                    field(body, "โหมดปริมาณ", "แก้ปริมาณเอง" if calc.manual_quantity is not None else "คำนวณอัตโนมัติ")
                    for index in (1, 2):
                        ingredient, group = getattr(item, f"ingredient_{index}"), getattr(item, f"group_{index}")
                        if ingredient or group:
                            field(body, f"สารสำคัญ / กลุ่มสาร {index}", f"{ingredient or 'ไม่ระบุ'} / {group or 'ไม่ระบุ'}")
                else:
                    field(body, "กลุ่มพืช", f"{item.target.crop_name} • {MATURITY_LABELS[item.target.maturity]}")
                    field(body, "อัตราใช้", f"{plain_decimal(item.kg_per_tree)} กก./ต้น")
                    field(body, "จำนวนต้น", f"ใช้จริง {item.tree_count:,} ต้น (ตามแปลง {item.target.tree_count:,} ต้น)")
            self.body.addWidget(text("ราคา ณ วันที่บันทึกกิจกรรม", "caption"))
        else:
            section(self.body, "งานที่ทำ").addWidget(text(data.activity_name, "name"))
        section(self.body, "หมายเหตุ").addWidget(text(data.note or "ไม่ได้ระบุ"))
        if data.production:
            section(self.body, "ข้อมูลรอบที่เคยบันทึกไว้ในรุ่นก่อน").addWidget(text(describe_tags(data.production)))
