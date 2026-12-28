"""บันทึกพ่นยาแบบ transaction พร้อมสำเนาราคาและกลุ่มพืช"""
import json
from dataclasses import asdict, dataclass, replace
from datetime import date
from decimal import Decimal

from app.core.calculations import PriceSnapshot, SprayLine
from app.core.plots import CropCount
from app.core.production import decode_tags, encode_tags
from app.core.journal import encode_journal, read_journal
from app.core.spraying import SprayActivity, SprayItem
from app.core.validate import ValidationError
from app.db import repo
from app.db.production_repo import resolve_tags
from app.db.journal_repo import remember_journal, resolve_journal
from app.db.database import atomic


@dataclass
class SprayRecord:
    id: int
    profile_name: str
    plot_name: str
    total_cost: Decimal
    data: SprayActivity


def _item_from_json(text):
    d = json.loads(text)
    c = d.pop("calculation")
    p = c["price"]
    calculation = SprayLine(Decimal(c["use_rate"]), Decimal(c["reference_liters"]),
                            PriceSnapshot(Decimal(p["package_price"]), Decimal(p["package_size"])),
                            Decimal(c["manual_quantity"]) if c["manual_quantity"] is not None else None)
    return SprayItem(calculation=calculation, **d)


def get_activity(conn, activity_id):
    row = conn.execute("SELECT * FROM spray_activities WHERE id = ?", (activity_id,)).fetchone()
    if row is None:
        return None
    targets = tuple(CropCount(r["crop_name"], r["tree_count"], r["maturity"]) for r in conn.execute(
        "SELECT * FROM spray_targets WHERE activity_id = ? ORDER BY rowid", (activity_id,)))
    items = tuple(_item_from_json(r["snapshot_json"]) for r in conn.execute(
        "SELECT snapshot_json FROM spray_items WHERE activity_id = ? ORDER BY id", (activity_id,)))
    data = SprayActivity(row["profile_id"], row["plot_id"], date.fromisoformat(row["activity_date"]),
                         Decimal(row["water_liters"]), targets, items, row["note"], decode_tags(row["production_json"]), read_journal(row), Decimal(row["labor_cost"]))
    return SprayRecord(row["id"], row["profile_name"], row["plot_name"], Decimal(row["total_cost"]), data)


def list_activities(conn, profile_id, limit=100):
    """รายการล่าสุดเพื่อเปิดแก้ไข; หน้าค้นย้อนหลังเต็มรูปแบบทำในขั้น 7"""
    return conn.execute(
        "SELECT * FROM spray_activities WHERE profile_id = ? "
        "ORDER BY activity_date DESC, id DESC LIMIT ?", (profile_id, limit)).fetchall()


def delete_activity(conn, profile_id, activity_id):
    """ลบกิจกรรมพ่นยาและรายการย่อยภายใน transaction เดียว"""
    with atomic(conn):
        cursor = conn.execute("DELETE FROM spray_activities WHERE id=? AND profile_id=?",
                              (activity_id, profile_id))
        if cursor.rowcount != 1:
            raise ValidationError("ไม่พบกิจกรรมในโปรไฟล์นี้")


def save_activity(conn, data, activity_id=None):
    result = data.validate()
    with atomic(conn):
        profile = repo.get_profile(conn, data.profile_id)
        plot = repo.get_plot(conn, data.plot_id)
        if not profile or not profile["active"] or not plot or not plot.active:
            raise ValidationError("โปรไฟล์หรือแปลงปิดใช้งานอยู่ กรุณาเปิดใช้งานก่อนบันทึก")
        if plot.profile_id != data.profile_id:
            raise ValidationError("แปลงไม่อยู่ในโปรไฟล์ที่เลือก")
        previous = get_activity(conn, activity_id) if activity_id is not None else None
        if activity_id is not None and (not previous or previous.data.profile_id != data.profile_id):
            raise ValidationError("ไม่พบกิจกรรมในโปรไฟล์นี้")
        if previous and previous.data.plot_id != data.plot_id:
            raise ValidationError("พ่นคนละแปลงต้องบันทึกเป็นกิจกรรมใหม่ กรุณาใช้ชุดนี้กับแปลงอื่น")
        if data.labor_cost is None:
            data = replace(data, labor_cost=previous.data.labor_cost if previous else Decimal("0"))
            result = data.validate()
        allowed_targets = {(c.crop_name, c.maturity, c.tree_count) for c in plot.data.crops}
        if previous and previous.data.plot_id == data.plot_id:
            allowed_targets.update((c.crop_name, c.maturity, c.tree_count) for c in previous.data.targets)
        if any((c.crop_name, c.maturity, c.tree_count) not in allowed_targets for c in data.targets):
            raise ValidationError("กลุ่มพืชในแปลงเปลี่ยนแล้ว กรุณาเลือกแปลงและกลุ่มพืชใหม่")
        old_ids = {item.material_id for item in previous.data.items} if previous else set()
        for item in data.items:
            material = repo.get_material(conn, item.material_id)
            if not material or (not material.active and item.material_id not in old_ids):
                raise ValidationError("วัสดุที่เพิ่มถูกลบหรือปิดใช้งาน กรุณาตรวจรายการวัสดุ")
        profile_name = previous.profile_name if previous else profile["name"]
        plot_name = previous.plot_name if previous and previous.data.plot_id == data.plot_id else plot.data.name
        production = resolve_tags(conn, data, previous.data if previous else None)
        journal = resolve_journal(conn, data, previous.data if previous else None)
        creating = activity_id is None
        values = (data.profile_id, data.plot_id, profile_name, plot_name,
                  data.activity_date.isoformat(), str(data.water_liters), data.note,
                  str(result.raw_total), str(result.total), encode_tags(production), encode_journal(journal), str(data.labor_cost))
        if activity_id is None:
            cur = conn.execute(
                "INSERT INTO spray_activities (profile_id, plot_id, profile_name, plot_name, "
                "activity_date, water_liters, note, raw_total, total_cost, production_json, journal_json, labor_cost) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", values)
            activity_id = cur.lastrowid
        else:
            conn.execute(
                "UPDATE spray_activities SET profile_id=?, plot_id=?, profile_name=?, plot_name=?, "
                "activity_date=?, water_liters=?, note=?, raw_total=?, total_cost=?, production_json=?, journal_json=?, labor_cost=?, "
                "updated_at=datetime('now', 'localtime') WHERE id=?", (*values, activity_id))
            conn.execute("DELETE FROM spray_targets WHERE activity_id=?", (activity_id,))
            conn.execute("DELETE FROM spray_items WHERE activity_id=?", (activity_id,))
        for target in data.targets:
            conn.execute("INSERT INTO spray_targets VALUES (?, ?, ?, ?)",
                         (activity_id, target.crop_name, target.maturity, target.tree_count))
        for item, line in zip(data.items, result.lines):
            snapshot = json.dumps(asdict(item), default=str, ensure_ascii=False)
            conn.execute(
                "INSERT INTO spray_items (activity_id, material_id, snapshot_json, quantity, unit_price, raw_cost) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (activity_id, item.material_id, snapshot, str(line.quantity), str(line.unit_price), str(line.raw_cost)))
        if creating and data.journal is not None:
            remember_journal(conn, data.profile_id, journal)
    return activity_id
