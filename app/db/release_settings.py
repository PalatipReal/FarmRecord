"""ตำแหน่งข้อมูลของรุ่น EXE แยกจากชุดโปรแกรม ไม่คัดลอก DB สวน"""
import json
import os
import tempfile
from pathlib import Path

from app.core.validate import ValidationError
from app.db.database import open_db


def user_folder():
    override = os.environ.get("FARMRECORD_HOME")
    if override:
        return Path(override).expanduser().resolve()
    return Path(os.environ.get("LOCALAPPDATA", Path.home())) / "FarmRecord"


def remembered_database(folder=None):
    try:
        data = json.loads(((folder or user_folder()) / "startup.json").read_text(encoding="utf-8"))
        path = Path(data["database"])
        return path if path.is_absolute() and path.is_file() else None
    except (OSError, ValueError, KeyError, TypeError):
        return None


def remember_database(path, folder=None):
    folder = folder or user_folder()
    folder.mkdir(parents=True, exist_ok=True)
    descriptor, temporary = tempfile.mkstemp(prefix="startup-", suffix=".tmp", dir=folder)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
            json.dump({"database": str(Path(path).resolve())}, stream, ensure_ascii=False)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, folder / "startup.json")
    finally:
        Path(temporary).unlink(missing_ok=True)


def open_release_database(path, *, create=False):
    target = Path(path).expanduser().resolve()
    if create:
        # จองชื่อก่อนเปิด SQLite ป้องกันสร้างใหม่ทับฐานข้อมูลเดิม
        try:
            with target.open("xb"):
                pass
        except FileExistsError:
            raise ValidationError("มีไฟล์ชื่อนี้แล้ว กรุณาเลือกชื่อใหม่ หรือใช้เปิดฐานข้อมูลเดิม") from None
    else:
        if not target.is_file():
            raise ValidationError("ไม่พบไฟล์ฐานข้อมูลเดิม กรุณาเลือกไฟล์ใหม่ จะไม่สร้างไฟล์ว่างแทน")
        with target.open("rb") as stream:
            if stream.read(16) != b"SQLite format 3\x00":
                raise ValidationError("ไฟล์ที่เลือกไม่ใช่ฐานข้อมูล SQLite ของ FarmRecord")
    if not create:
        # ตรวจว่าเป็น FarmRecord ก่อนให้ migrate ทำงาน ไม่เพิ่มตารางใน SQLite ของโปรแกรมอื่น
        import sqlite3
        conn = sqlite3.connect(target.as_uri() + "?mode=ro", uri=True)
        try:
            names = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            if not {"profiles", "plots", "materials"}.issubset(names):
                raise ValidationError("ไฟล์ SQLite นี้ไม่ใช่ฐานข้อมูล FarmRecord")
        finally:
            conn.close()
    return open_db(target), target
