"""บันทึกใส่ปุ๋ยและงานทั่วไป พร้อมสำเนาราคา/ข้อมูลแปลง"""
import json
from dataclasses import asdict, dataclass, replace
from datetime import date
from decimal import Decimal

from app.core.activities import FertilizerActivity, FertilizerUse, GeneralActivity
from app.core.calculations import PriceSnapshot
from app.core.plots import CropCount
from app.core.production import decode_tags, encode_tags
from app.core.journal import encode_journal, read_journal
from app.core.validate import ValidationError
from app.db import repo
from app.db.production_repo import resolve_tags
from app.db.journal_repo import remember_journal, resolve_journal
from app.db.database import atomic

TABLES = {"fertilizer": "fertilizer_activities", "general": "general_activities"}


@dataclass
class ActivityRecord:
    id: int
    profile_name: str
    plot_name: str
    total_cost: Decimal
    data: object


def get_activity(conn, kind, activity_id):
    table = TABLES[kind]
    row = conn.execute(f"SELECT * FROM {table} WHERE id=?", (activity_id,)).fetchone()
    if row is None:
        return None
    header = (row["profile_id"], row["plot_id"], date.fromisoformat(row["activity_date"]))
    if kind == "general":
        data = GeneralActivity(*header, row["activity_name"], Decimal(row["labor_cost"]),
                               Decimal(row["other_cost"]), row["note"], decode_tags(row["production_json"]), read_journal(row))
    else:
        items = []
        for item_row in conn.execute("SELECT snapshot_json FROM fertilizer_items WHERE activity_id=? ORDER BY id", (activity_id,)):
            d = json.loads(item_row["snapshot_json"])
            d["price"] = PriceSnapshot(Decimal(d["price"]["package_price"]), Decimal(d["price"]["package_size"]))
            d["target"] = CropCount(**d["target"])
            d["kg_per_tree"] = Decimal(d["kg_per_tree"])
            items.append(FertilizerUse(**d))
        data = FertilizerActivity(*header, tuple(items), row["note"], decode_tags(row["production_json"]), read_journal(row), Decimal(row["labor_cost"]))
    return ActivityRecord(row["id"], row["profile_name"], row["plot_name"], Decimal(row["total_cost"]), data)


def list_activities(conn, kind, profile_id, limit=100):
    return conn.execute(f"SELECT * FROM {TABLES[kind]} WHERE profile_id=? "
                        "ORDER BY activity_date DESC, id DESC LIMIT ?", (profile_id, limit)).fetchall()


def delete_activity(conn, kind, profile_id, activity_id):
    """ลบกิจกรรมในโปรไฟล์ที่ระบุ พร้อมรายการวัสดุแบบ transaction"""
    if kind not in TABLES:
        raise ValidationError("ประเภทกิจกรรมไม่ถูกต้อง")
    with atomic(conn):
        cursor = conn.execute(f"DELETE FROM {TABLES[kind]} WHERE id=? AND profile_id=?",
                              (activity_id, profile_id))
        if cursor.rowcount != 1:
            raise ValidationError("ไม่พบกิจกรรมในโปรไฟล์นี้")


def _context(conn, kind, data, activity_id):
    profile = repo.get_profile(conn, data.profile_id)
    plot = repo.get_plot(conn, data.plot_id)
    if not profile or not profile["active"] or not plot or not plot.active:
        raise ValidationError("โปรไฟล์หรือแปลงปิดใช้งาน กรุณาเปิดใช้งานก่อนบันทึก")
    if plot.profile_id != data.profile_id:
        raise ValidationError("แปลงไม่อยู่ในโปรไฟล์ที่เลือก")
    previous = get_activity(conn, kind, activity_id) if activity_id is not None else None
    if activity_id is not None and (not previous or previous.data.profile_id != data.profile_id):
        raise ValidationError("ไม่พบกิจกรรมในโปรไฟล์นี้")
    if previous and previous.data.plot_id != data.plot_id:
        raise ValidationError("กิจกรรมคนละแปลงต้องบันทึกเป็นกิจกรรมใหม่")
    return profile, plot, previous


def _save_header(conn, kind, data, result, activity_id, profile, plot, previous):
    fields = ["profile_id", "plot_id", "profile_name", "plot_name", "activity_date", "note", "raw_total", "total_cost"]
    values = [data.profile_id, data.plot_id, previous.profile_name if previous else profile["name"],
              previous.plot_name if previous else plot.data.name, data.activity_date.isoformat(), data.note,
              str(result.raw_total), str(result.total)]
    fields += ["production_json"]
    values += [encode_tags(resolve_tags(conn, data, previous.data if previous else None))]
    journal = resolve_journal(conn, data, previous.data if previous else None)
    fields += ["journal_json"]
    values += [encode_journal(journal)]
    if kind == "general":
        fields += ["activity_name", "labor_cost", "other_cost"]
        values += [data.activity_name.strip(), str(data.labor_cost), str(data.other_cost)]
    else:
        fields += ["labor_cost"]
        values += [str(data.labor_cost)]
    table = TABLES[kind]
    if activity_id is None:
        activity_id = conn.execute(f"INSERT INTO {table} ({','.join(fields)}) VALUES ({','.join('?' for _ in fields)})", values).lastrowid
        if data.journal is not None:
            remember_journal(conn, data.profile_id, journal)
        return activity_id
    conn.execute(f"UPDATE {table} SET {','.join(f'{f}=?' for f in fields)}, "
                 "updated_at=datetime('now', 'localtime') WHERE id=?", (*values, activity_id))
    return activity_id


def save_fertilizer_activity(conn, data, activity_id=None):
    result = data.validate()
    with conn:
        profile, plot, previous = _context(conn, "fertilizer", data, activity_id)
        if data.labor_cost is None:
            data = replace(data, labor_cost=previous.data.labor_cost if previous else Decimal("0"))
            result = data.validate()
        targets = {(c.crop_name, c.maturity, c.tree_count) for c in plot.data.crops}
        old_ids = set()
        if previous:
            targets.update((i.target.crop_name, i.target.maturity, i.target.tree_count) for i in previous.data.items)
            old_ids = {i.fertilizer_id for i in previous.data.items}
        for item in data.items:
            target = item.target
            if (target.crop_name, target.maturity, target.tree_count) not in targets:
                raise ValidationError("กลุ่มพืชเปลี่ยนแล้ว กรุณาเลือกกลุ่มจากแปลงใหม่")
            product = repo.get_fertilizer(conn, item.fertilizer_id)
            if not product or (not product.active and item.fertilizer_id not in old_ids):
                raise ValidationError("ปุ๋ยถูกลบหรือปิดใช้งาน กรุณาตรวจรายการปุ๋ย")
        activity_id = _save_header(conn, "fertilizer", data, result, activity_id, profile, plot, previous)
        conn.execute("DELETE FROM fertilizer_items WHERE activity_id=?", (activity_id,))
        for item, line in zip(data.items, result.lines):
            conn.execute("INSERT INTO fertilizer_items (activity_id, fertilizer_id, snapshot_json, quantity_kg, unit_price, raw_cost) "
                         "VALUES (?, ?, ?, ?, ?, ?)", (activity_id, item.fertilizer_id,
                         json.dumps(asdict(item), default=str, ensure_ascii=False), str(line.quantity), str(line.unit_price), str(line.raw_cost)))
    return activity_id


def save_general_activity(conn, data, activity_id=None):
    result = data.validate()
    with atomic(conn):
        profile, plot, previous = _context(conn, "general", data, activity_id)
        return _save_header(conn, "general", data, result, activity_id, profile, plot, previous)
