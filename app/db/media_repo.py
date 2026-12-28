"""รูปทะเบียนเป็นไฟล์ immutable ข้าง DB อ้างด้วยพาธสัมพันธ์ ไม่เก็บในกิจกรรม"""
import json
import re
from pathlib import Path, PurePosixPath
from uuid import uuid4

from app.core.validate import ValidationError
from app.db.database import atomic

FILES = ("source.jpg", "image.jpg", "thumb.jpg")
KINDS = {"material": ("materials", "material_id"), "fertilizer": ("fertilizers", "fertilizer_id")}


def db_path(conn):
    raw = next(row[2] for row in conn.execute("PRAGMA database_list") if row[1] == "main")
    if not raw:
        raise ValidationError("การเก็บรูปต้องใช้ฐานข้อมูลที่บันทึกเป็นไฟล์")
    return Path(raw).resolve()


def asset_path(database, folder):
    parts = PurePosixPath(folder).parts
    if len(parts) != 2 or parts[0] != "farm_media" or not re.fullmatch(r"[0-9a-f]{32}", parts[1]):
        raise ValidationError("ตำแหน่งรูปในข้อมูลไม่ถูกต้อง")
    parent = Path(database).resolve().parent
    result = (parent / parts[0] / parts[1]).resolve()
    if not result.is_relative_to(parent) or result == parent:
        raise ValidationError("ตำแหน่งรูปอยู่นอกโฟลเดอร์ข้อมูล")
    return result


def list_photos(conn, kind):
    _, column = KINDS[kind]
    return {row[column]: dict(row) for row in conn.execute(f"SELECT * FROM catalog_images WHERE {column} IS NOT NULL")}


def get_photo(conn, kind, record_id):
    _, column = KINDS[kind]
    row = conn.execute(f"SELECT * FROM catalog_images WHERE {column}=?", (record_id,)).fetchone()
    return dict(row) if row else None


def photo_file(conn, info, name="image.jpg"):
    if name not in FILES:
        raise ValidationError("ชนิดไฟล์รูปไม่ถูกต้อง")
    return asset_path(db_path(conn), info["folder"]) / name


def check_current(conn, kind, record_id, expected):
    table, _ = KINDS[kind]
    if not conn.execute(f"SELECT 1 FROM {table} WHERE id=?", (record_id,)).fetchone():
        raise ValidationError("ไม่พบรายการในทะเบียน กรุณารีเฟรชรายการ")
    current = get_photo(conn, kind, record_id)
    if (current["asset_id"] if current else None) != expected:
        raise ValidationError("รูปถูกเปลี่ยนระหว่างเปิดหน้าต่าง กรุณาปิดแล้วเปิดหน้ารูปใหม่")


def save_photo(conn, kind, record_id, files, crop, *, expected=None):
    if conn.in_transaction:
        raise ValidationError("กรุณาบันทึกข้อมูลที่ค้างก่อนเปลี่ยนรูป")
    if set(files) != set(FILES) or any(not isinstance(data, bytes) or not data or len(data) > 32 * 1024 * 1024 for data in files.values()):
        raise ValidationError("ไฟล์รูปไม่ครบหรือมีขนาดใหญ่เกินไป")
    asset_id = uuid4().hex
    folder = f"farm_media/{asset_id}"
    target = asset_path(db_path(conn), folder)
    encoded = json.dumps(crop, allow_nan=False)
    try:
        with atomic(conn):
            check_current(conn, kind, record_id, expected)
            target.mkdir(parents=True, exist_ok=False)
            for name, data in files.items():
                (target / name).write_bytes(data)
            _, column = KINDS[kind]
            conn.execute(f"DELETE FROM catalog_images WHERE {column}=?", (record_id,))
            conn.execute(f"INSERT INTO catalog_images(asset_id,{column},folder,crop_json) VALUES(?,?,?,?)",
                         (asset_id, record_id, folder, encoded))
    except Exception:
        if target.is_dir():
            for name in FILES:
                (target / name).unlink(missing_ok=True)
            target.rmdir()
        raise
    # ไม่ลบไฟล์เก่าอัตโนมัติ: สำเนา DB/backup เดิมอาจยังอ้างอยู่
    # ZIP สำรองจะนำเฉพาะชุดรูปที่ยังอ้างอิงอยู่ไปด้วย
    return get_photo(conn, kind, record_id)


def remove_photo(conn, kind, record_id, *, expected=None):
    if conn.in_transaction:
        raise ValidationError("กรุณาบันทึกข้อมูลที่ค้างก่อนเปลี่ยนรูป")
    with atomic(conn):
        check_current(conn, kind, record_id, expected)
        _, column = KINDS[kind]
        conn.execute(f"DELETE FROM catalog_images WHERE {column}=?", (record_id,))
