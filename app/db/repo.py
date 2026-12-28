"""อ่าน/เขียนข้อมูลโปรไฟล์ แปลง และพืช"""
from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import List, Optional

from app.core.materials import FoliarMaterialData
from app.core.fertilizers import FertilizerData, normalize_formula
from app.core.plots import Area, CropCount, PlotData, ProfileData
from app.core.thaidate import from_db, to_db
from app.core.validate import ValidationError
from app.db.database import atomic


# ---------------- โปรไฟล์ ----------------
def list_profiles(conn, include_inactive: bool = False):
    where = "" if include_inactive else "WHERE active = 1"
    return conn.execute(f"SELECT * FROM profiles {where} ORDER BY active DESC, name").fetchall()


def get_profile(conn, profile_id: int):
    return conn.execute("SELECT * FROM profiles WHERE id = ?", (profile_id,)).fetchone()


def save_profile(conn, data: ProfileData, profile_id: Optional[int] = None) -> int:
    dup = conn.execute("SELECT 1 FROM profiles WHERE name = ? AND id <> ?",
                       (data.name, profile_id or 0)).fetchone()
    if dup:
        raise ValidationError(f'มีโปรไฟล์ชื่อ "{data.name}" อยู่แล้ว กรุณาใช้ชื่ออื่น')
    with conn:
        if profile_id is None:
            cur = conn.execute(
                "INSERT INTO profiles (name, owner_name, note) VALUES (?, ?, ?)",
                (data.name, data.owner_name, data.note))
            profile_id = cur.lastrowid
        else:
            conn.execute(
                "UPDATE profiles SET name = ?, owner_name = ?, note = ? WHERE id = ?",
                (data.name, data.owner_name, data.note, profile_id))
    return profile_id


def set_profile_active(conn, profile_id: int, active: bool) -> None:
    with conn:
        conn.execute("UPDATE profiles SET active = ? WHERE id = ?", (1 if active else 0, profile_id))


def delete_profile(conn, profile_id: int) -> None:
    """ลบโปรไฟล์และข้อมูลแปลง/พืชที่อยู่ภายใต้โปรไฟล์อย่างถาวร"""
    with conn:
        for table in ("spray_activities", "fertilizer_activities", "general_activities"):
            if conn.execute(f"SELECT 1 FROM {table} WHERE profile_id = ? LIMIT 1", (profile_id,)).fetchone():
                raise ValidationError("โปรไฟล์นี้มีประวัติกิจกรรมแล้ว กรุณาปิดใช้งานแทนการลบ")
        plot_ids = [row[0] for row in conn.execute(
            "SELECT id FROM plots WHERE profile_id = ?", (profile_id,)).fetchall()]
        if plot_ids:
            placeholders = ",".join("?" for _ in plot_ids)
            conn.execute(f"DELETE FROM plot_crops WHERE plot_id IN ({placeholders})", plot_ids)
            conn.execute(f"DELETE FROM plots WHERE id IN ({placeholders})", plot_ids)
        conn.execute("DELETE FROM profiles WHERE id = ?", (profile_id,))
        conn.execute("DELETE FROM settings WHERE key = 'last_profile_id' AND value = ?",
                     (str(profile_id),))


# ---------------- พืช ----------------
def list_crop_names(conn) -> List[str]:
    rows = conn.execute("SELECT name FROM crops WHERE active = 1 ORDER BY id")
    return [r["name"] for r in rows]


def _crop_id(conn, name: str) -> int:
    row = conn.execute("SELECT id FROM crops WHERE name = ?", (name,)).fetchone()
    if row:
        return row["id"]
    return conn.execute("INSERT INTO crops (name) VALUES (?)", (name,)).lastrowid


# ---------------- แปลง ----------------
@dataclass
class PlotRecord:
    id: int
    profile_id: int
    active: bool
    data: PlotData


def _load_crops(conn, plot_id: int) -> List[CropCount]:
    rows = conn.execute(
        "SELECT c.name, pc.tree_count, pc.maturity FROM plot_crops pc "
        "JOIN crops c ON c.id = pc.crop_id WHERE pc.plot_id = ? ORDER BY pc.id",
        (plot_id,))
    return [CropCount(r["name"], r["tree_count"], r["maturity"]) for r in rows]


def _to_record(conn, row) -> PlotRecord:
    area = None
    if row["area_rai"] is not None:
        area = Area(row["area_rai"], row["area_ngan"], Decimal(row["area_wa"]))
    data = PlotData(name=row["name"], crops=_load_crops(conn, row["id"]), area=area,
                    gap_no=row["gap_no"], gap_expiry=from_db(row["gap_expiry"]), note=row["note"])
    return PlotRecord(row["id"], row["profile_id"], bool(row["active"]), data)


def list_plots(conn, profile_id: int, include_inactive: bool = False) -> List[PlotRecord]:
    where = "" if include_inactive else "AND active = 1"
    rows = conn.execute(
        f"SELECT * FROM plots WHERE profile_id = ? {where} ORDER BY active DESC, name",
        (profile_id,)).fetchall()
    return [_to_record(conn, r) for r in rows]


def get_plot(conn, plot_id: int) -> Optional[PlotRecord]:
    row = conn.execute("SELECT * FROM plots WHERE id = ?", (plot_id,)).fetchone()
    return _to_record(conn, row) if row else None


def save_plot(conn, profile_id: int, data: PlotData, plot_id: Optional[int] = None) -> int:
    dup = conn.execute("SELECT 1 FROM plots WHERE profile_id = ? AND name = ? AND id <> ?",
                       (profile_id, data.name, plot_id or 0)).fetchone()
    if dup:
        raise ValidationError(f'โปรไฟล์นี้มีแปลงชื่อ "{data.name}" อยู่แล้ว กรุณาใช้ชื่ออื่น')
    a = data.area
    area_values = (a.rai, a.ngan, str(a.wa)) if a else (None, None, None)
    with conn:
        if plot_id is None:
            cur = conn.execute(
                "INSERT INTO plots (profile_id, name, area_rai, area_ngan, area_wa, "
                "gap_no, gap_expiry, note) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (profile_id, data.name, *area_values, data.gap_no,
                 to_db(data.gap_expiry), data.note))
            plot_id = cur.lastrowid
        else:
            conn.execute(
                "UPDATE plots SET name = ?, area_rai = ?, area_ngan = ?, area_wa = ?, "
                "gap_no = ?, gap_expiry = ?, note = ? WHERE id = ?",
                (data.name, *area_values, data.gap_no, to_db(data.gap_expiry),
                 data.note, plot_id))
        conn.execute("DELETE FROM plot_crops WHERE plot_id = ?", (plot_id,))
        for crop in data.crops:
            conn.execute(
                "INSERT INTO plot_crops (plot_id, crop_id, maturity, tree_count) "
                "VALUES (?, ?, ?, ?)",
                (plot_id, _crop_id(conn, crop.crop_name), crop.maturity, crop.tree_count))
    return plot_id


def set_plot_active(conn, plot_id: int, active: bool) -> None:
    with conn:
        conn.execute("UPDATE plots SET active = ? WHERE id = ?", (1 if active else 0, plot_id))


def delete_plot(conn, profile_id: int, plot_id: int) -> None:
    """ลบแปลงที่ไม่มีประวัติ พร้อมกลุ่มพืชใน transaction เดียวกัน"""
    with atomic(conn):
        if not conn.execute("SELECT 1 FROM plots WHERE id = ? AND profile_id = ?",
                            (plot_id, profile_id)).fetchone():
            raise ValidationError("ไม่พบแปลงในโปรไฟล์นี้ กรุณารีเฟรชรายการ")
        for table in ("spray_activities", "fertilizer_activities", "general_activities"):
            if conn.execute(f"SELECT 1 FROM {table} WHERE plot_id = ? LIMIT 1", (plot_id,)).fetchone():
                raise ValidationError("แปลงนี้มีประวัติกิจกรรมแล้ว กรุณาปิดใช้งานแทนการลบ")
        conn.execute("DELETE FROM plot_crops WHERE plot_id = ?", (plot_id,))
        conn.execute("DELETE FROM plots WHERE id = ? AND profile_id = ?", (plot_id, profile_id))


# ---------------- วัสดุทางใบ ----------------
@dataclass
class MaterialRecord:
    id: int
    active: bool
    data: FoliarMaterialData


def _material_record(row) -> MaterialRecord:
    data = FoliarMaterialData(
        name=row["name"],
        material_type=row["material_type"],
        ingredient_1=row["ingredient_1"],
        group_1=row["group_1"],
        ingredient_2=row["ingredient_2"],
        group_2=row["group_2"],
        package_size=Decimal(row["package_size"]),
        package_unit=row["package_unit"],
        price=Decimal(row["price"]),
        use_rate=Decimal(row["use_rate"]),
        use_rate_liters=Decimal(row["use_rate_liters"]),
        note=row["note"],
    )
    return MaterialRecord(row["id"], bool(row["active"]), data)


def list_materials(conn, include_inactive: bool = False) -> List[MaterialRecord]:
    where = "" if include_inactive else "WHERE active = 1"
    rows = conn.execute(f"SELECT * FROM materials {where} ORDER BY active DESC, name, package_size")
    return [_material_record(row) for row in rows]


def get_material(conn, material_id: int) -> Optional[MaterialRecord]:
    row = conn.execute("SELECT * FROM materials WHERE id = ?", (material_id,)).fetchone()
    return _material_record(row) if row else None


def save_material(conn, data: FoliarMaterialData,
                  material_id: Optional[int] = None) -> int:
    values = (data.name, data.material_type, data.ingredient_1, data.group_1,
              data.ingredient_2, data.group_2, str(data.package_size),
              data.package_unit, str(data.price), str(data.use_rate),
              str(data.use_rate_liters), data.note)
    with conn:
        if material_id is None:
            cur = conn.execute(
                "INSERT INTO materials (name, material_type, ingredient_1, group_1, "
                "ingredient_2, group_2, package_size, package_unit, price, use_rate, "
                "use_rate_liters, note) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", values)
            material_id = cur.lastrowid
        else:
            conn.execute(
                "UPDATE materials SET name = ?, material_type = ?, ingredient_1 = ?, "
                "group_1 = ?, ingredient_2 = ?, group_2 = ?, package_size = ?, "
                "package_unit = ?, price = ?, use_rate = ?, use_rate_liters = ?, "
                "note = ? WHERE id = ?",
                (*values, material_id))
    return material_id


def set_material_active(conn, material_id: int, active: bool) -> None:
    with atomic(conn):
        conn.execute("UPDATE materials SET active = ? WHERE id = ?",
                     (1 if active else 0, material_id))


def delete_material(conn, material_id: int) -> None:
    """ลบวัสดุที่ยังไม่มีรายการใช้งานอ้างอิงอย่างถาวร"""
    with atomic(conn):
        if conn.execute("SELECT 1 FROM spray_items WHERE material_id = ? LIMIT 1", (material_id,)).fetchone():
            raise ValidationError("วัสดุนี้มีประวัติใช้งานแล้ว กรุณาปิดใช้งานแทนการลบ")
        conn.execute("DELETE FROM materials WHERE id = ?", (material_id,))


# ---------------- ปุ๋ยทางดิน ----------------
@dataclass
class FertilizerRecord:
    id: int
    active: bool
    data: FertilizerData


def _fertilizer_record(row) -> FertilizerRecord:
    data = FertilizerData(
        row["name"], row["fertilizer_type"], row["formula"],
        Decimal(row["package_kg"]), Decimal(row["price"]),
        Decimal(row["rate_per_tree"]) if row["rate_per_tree"] is not None else None,
        row["note"],
    )
    return FertilizerRecord(row["id"], bool(row["active"]), data)


def list_fertilizers(conn, include_inactive=False, search="") -> List[FertilizerRecord]:
    where = "" if include_inactive else "WHERE active = 1"
    rows = conn.execute(f"SELECT * FROM fertilizers {where} ORDER BY active DESC, name, id")
    query = normalize_formula(search).casefold()
    result = []
    for row in rows:
        record = _fertilizer_record(row)
        d = record.data
        text = " ".join((d.name, d.fertilizer_type, d.formula, d.note)).casefold()
        if query in text:
            result.append(record)
    return result


def get_fertilizer(conn, fertilizer_id: int) -> Optional[FertilizerRecord]:
    row = conn.execute("SELECT * FROM fertilizers WHERE id = ?", (fertilizer_id,)).fetchone()
    return _fertilizer_record(row) if row else None


def save_fertilizer(conn, data: FertilizerData, fertilizer_id: Optional[int] = None) -> int:
    values = (data.name, data.fertilizer_type, data.formula, str(data.package_kg),
              str(data.price), str(data.rate_per_tree) if data.rate_per_tree is not None else None,
              data.note)
    with conn:
        if fertilizer_id is None:
            cur = conn.execute(
                "INSERT INTO fertilizers (name, fertilizer_type, formula, package_kg, "
                "price, rate_per_tree, note) VALUES (?, ?, ?, ?, ?, ?, ?)", values)
            fertilizer_id = cur.lastrowid
        else:
            conn.execute(
                "UPDATE fertilizers SET name = ?, fertilizer_type = ?, formula = ?, "
                "package_kg = ?, price = ?, rate_per_tree = ?, note = ? WHERE id = ?",
                (*values, fertilizer_id))
    return fertilizer_id


def set_fertilizer_active(conn, fertilizer_id: int, active: bool) -> None:
    with atomic(conn):
        conn.execute("UPDATE fertilizers SET active = ? WHERE id = ?", (int(active), fertilizer_id))


def delete_fertilizer(conn, fertilizer_id: int) -> None:
    with atomic(conn):
        if conn.execute("SELECT 1 FROM fertilizer_items WHERE fertilizer_id=? LIMIT 1", (fertilizer_id,)).fetchone():
            raise ValidationError("ปุ๋ยนี้มีประวัติใช้งานแล้ว กรุณาปิดใช้งานแทนการลบ")
        conn.execute("DELETE FROM fertilizers WHERE id = ?", (fertilizer_id,))
