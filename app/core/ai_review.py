"""จัดข้อความก่อน/หลังจากข้อเสนอ ไม่บันทึกหรืออนุมัติข้อมูล"""
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal

from app.core.journal import JournalContext, describe_journal
from app.core.thaidate import format_be

REQUEST_STATUSES = {"pending": "รอตรวจ", "applied": "บันทึกแล้ว", "rejected": "ปฏิเสธแล้ว"}


def request_time(value):
    moment = datetime.fromisoformat(value).astimezone(timezone(timedelta(hours=7)))
    return format_be(moment.date()) + moment.strftime(" %H:%M:%S")


def request_title(request):
    if request["kind"] == "save_general":
        return ("แก้ไข" if request["before"] else "เพิ่ม") + "กิจกรรมทั่วไป — " + request["after"]["data"]["activity_name"]
    action = request["after"]
    verb = "ลบถาวร" if action["action"] == "delete" else "เปิดใช้งาน" if action["active"] else "ปิดใช้งาน"
    return verb + " — " + request["before"]["data"]["name"]


def request_preview(request):
    before, after = request["before"], request["after"]
    lines = [request_title(request), "สถานะ: " + REQUEST_STATUSES[request["status"]], "เลขคำขอ: " + request["id"],
             "สร้างเมื่อ: " + request_time(request["created_at"]), ""]
    if request["kind"] == "save_general":
        data = after["data"]
        lines += [f"โปรไฟล์: {after['profile_name']} (#{data['profile_id']})", f"แปลง: {after['plot_name']} (#{data['plot_id']})"]
        if after["activity_id"]:
            lines += [f"เลขกิจกรรมเดิม: #{after['activity_id']}"]
        for key, caption in (("activity_date", "วันที่จริง"), ("activity_name", "กิจกรรม"), ("labor_cost", "ค่าแรง"),
                             ("other_cost", "ค่าใช้จ่ายอื่น"), ("note", "หมายเหตุ")):
            def formatted(value):
                if key == "activity_date":
                    return format_be(date.fromisoformat(value))
                if key in ("labor_cost", "other_cost"):
                    return f"{Decimal(value):,.2f} บาท"
                return value or "—"
            value = formatted(data[key])
            if before and before["data"][key] != data[key]:
                value = formatted(before["data"][key]) + " → " + value
            lines += [caption + ": " + value]
        lines += ["ปีบันทึก / ระยะ: " + describe_journal(JournalContext(**(data.get("journal") or {})))]
        if before:
            lines += [f"ยอดเดิม: {Decimal(before['total_cost']):,.2f} บาท"]
        lines += [f"ยอดรวมหลังบันทึก: {Decimal(after['total_cost']):,.2f} บาท"]
    else:
        data = before["data"]
        size, unit = (data["package_size"], data["package_unit"]) if "package_size" in data else (data["package_kg"], "กก.")
        lines += [f"เลขทะเบียน: #{before['id']}", "ประเภท: " + data.get("material_type", data.get("fertilizer_type", "")),
                  f"ขนาด: {size} {unit}", f"ราคา: {Decimal(data['price']):,.2f} บาท",
                  "สถานะเดิม: " + ("ใช้งาน" if before["active"] else "ปิดใช้งาน")]
        if "formula" in data:
            lines += ["สูตร: " + (data["formula"] or "—")]
        if after["action"] == "delete":
            lines += ["ผลหลังยืนยัน: ลบทะเบียนรายการนี้ถาวร"]
        else:
            lines += ["ผลหลังยืนยัน: " + ("เปิดใช้งาน" if after["active"] else "ปิดใช้งาน")]
    if request["status"] == "applied" and request.get("result"):
        result = request["result"]
        lines += [f"เลขกิจกรรมที่บันทึก: #{result['activity_id']}" if "activity_id" in result else f"เลขทะเบียนที่ดำเนินการ: #{result['record_id']}"]
    return "\n".join(lines)
