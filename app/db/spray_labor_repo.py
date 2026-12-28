"""จำค่าแรงต่อลิตรแยกโปรไฟล์เมื่อบันทึกสำเร็จ ไม่แก้ค่าแรงของประวัติเก่า"""
from decimal import Decimal

from app.core.validate import ValidationError, parse_decimal, plain_decimal
from app.db.database import atomic, get_setting
from app.db import spray_repo, repo


def default_rate(conn, profile_id):
    raw = get_setting(conn, f"spray_labor_rate:{profile_id}") if profile_id else None
    try:
        return parse_decimal(raw, "ค่าแรงต่อลิตร", min_value=Decimal("0"), allow_blank=True)
    except ValidationError:
        return None  # preference เสียไม่ควรทำให้เปิดข้อมูลกิจกรรมไม่ได้


def save_activity(conn, data, activity_id=None, *, rate=None, remember=False, price_material_ids=()):
    if rate is not None:
        rate = parse_decimal(rate, "ค่าแรงต่อลิตร", min_value=Decimal("0"))
    with atomic(conn):
        saved_id = spray_repo.save_activity(conn, data, activity_id)
        items = {item.material_id: item for item in data.items}
        for material_id in price_material_ids:
            item = items.get(material_id)
            record = repo.get_material(conn, material_id)
            if item is None or record is None:
                raise ValidationError("ไม่พบวัสดุที่แก้ราคา กรุณาตรวจทะเบียน")
            price = item.calculation.price
            if record.data.package_size != price.package_size or record.data.package_unit != item.unit:
                raise ValidationError("ขนาดหรือหน่วยบรรจุในทะเบียนเปลี่ยนแล้ว กรุณาเลือกวัสดุใหม่ก่อนแก้ราคา")
            value = parse_decimal(str(price.package_price), "ราคาต่อบรรจุภัณฑ์", min_value=Decimal("0"))
            conn.execute("UPDATE materials SET price = ? WHERE id = ?", (plain_decimal(value), material_id))
        if remember:
            conn.execute("INSERT INTO settings(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                         (f"spray_labor_rate:{data.profile_id}", plain_decimal(rate) if rate is not None else ""))
    return saved_id
