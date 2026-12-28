"""ZIP สำรอง SQLite snapshot พร้อมรูปที่อ้างอยู่ กู้คืนเป็น DB ใหม่เท่านั้น"""
import hashlib
import json
import os
import re
import shutil
import sqlite3
import tempfile
import zipfile
from pathlib import Path
from uuid import uuid4

from app.core.validate import ValidationError
from app.db.database import MIGRATIONS
from app.db.media_repo import FILES, asset_path, db_path


def photo_rows(conn):
    if not conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='catalog_images'").fetchone():
        return []
    return [dict(row) for row in conn.execute("SELECT * FROM catalog_images ORDER BY asset_id")]


def digest(path):
    result = hashlib.sha256()
    size = 0
    with Path(path).open("rb") as stream:
        while chunk := stream.read(1024 * 1024):
            result.update(chunk)
            size += len(chunk)
    return {"size": size, "sha256": result.hexdigest()}


def create_bundle(conn, target):
    if conn.in_transaction:
        raise ValidationError("กรุณาบันทึกข้อมูลที่ค้างก่อนสำรอง")
    target = Path(target)
    if target.suffix.lower() != ".zip":
        target = Path(str(target) + ".zip")
    database = db_path(conn)
    is_database = target.resolve() == database
    if target.is_file():
        with target.open("rb") as stream:
            is_database = is_database or stream.read(16) == b"SQLite format 3\x00"
    if is_database:
        raise ValidationError("ปลายทางเป็นไฟล์ข้อมูล กรุณาเลือกชื่อชุดสำรองใหม่")
    with tempfile.TemporaryDirectory(prefix=".farm-backup-", dir=target.parent) as folder:
        stage = Path(folder)
        snapshot = stage / "database.db"
        dest = sqlite3.connect(snapshot)
        try:
            conn.backup(dest)
            dest.row_factory = sqlite3.Row
            refs = photo_rows(dest)
            version = dest.execute("PRAGMA user_version").fetchone()[0]
        finally:
            dest.close()
        entries = {"database.db": snapshot}
        for info in refs:
            asset = info["asset_id"]
            if not re.fullmatch(r"[0-9a-f]{32}", asset):
                raise ValidationError("รหัสรูปในข้อมูลไม่ถูกต้อง")
            directory = asset_path(database, info["folder"])
            for name in FILES:
                source = directory / name
                if not source.is_file():
                    raise ValidationError("รูปบางไฟล์หาย กรุณาเพิ่มหรือจัดกรอบรูปในทะเบียนใหม่ก่อนสำรอง")
                if source.is_symlink() or source.resolve().parent != directory:
                    raise ValidationError("ตำแหน่งไฟล์รูปไม่ถูกต้อง")
                entries[f"media/{asset}/{name}"] = source
        manifest = {"format": "farmrecord-with-photos", "version": 1, "schema": version,
                    "assets": [info["asset_id"] for info in refs], "files": {name: digest(path) for name, path in entries.items()}}
        archive = stage / "backup.zip"
        with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as bundle:
            for name, source in entries.items():
                bundle.write(source, name)
            bundle.writestr("manifest.json", json.dumps(manifest, ensure_ascii=False))
        os.replace(archive, target)
    return target


def extract_checked(bundle, name, expected, target):
    info = bundle.getinfo(name)
    limit = 1024 * 1024 * 1024 if name == "database.db" else 32 * 1024 * 1024
    if info.file_size != expected.get("size") or not 0 < info.file_size <= limit:
        raise ValidationError("ขนาดไฟล์ในข้อมูลสำรองไม่ถูกต้องหรือใหญ่เกินขนาดที่รองรับ")
    value = hashlib.sha256()
    count = 0
    target.parent.mkdir(parents=True, exist_ok=True)
    with bundle.open(info) as source, target.open("xb") as dest:
        while chunk := source.read(1024 * 1024):
            count += len(chunk)
            if count > limit:
                raise ValidationError("ไฟล์สำรองใหญ่เกินขนาดที่รองรับ")
            value.update(chunk)
            dest.write(chunk)
    if count != info.file_size or value.hexdigest() != expected.get("sha256"):
        raise ValidationError("ไฟล์สำรองไม่สมบูรณ์หรือถูกเปลี่ยน กรุณาเลือกชุดสำรองอื่น")


def restore_bundle(archive, target):
    target = Path(target).resolve()
    if target.exists():
        raise ValidationError("ไฟล์ปลายทางมีอยู่แล้ว กรุณาตั้งชื่อใหม่เพื่อรักษาข้อมูลเดิม")
    if target.suffix.lower() != ".db":
        raise ValidationError("กรุณาเลือกปลายทางเป็นไฟล์ .db ใหม่")
    created, database_created = [], False
    try:
        with tempfile.TemporaryDirectory(prefix=".farm-restore-", dir=target.parent) as folder:
            stage = Path(folder)
            with zipfile.ZipFile(archive) as bundle:
                names = bundle.namelist()
                if len(names) != len(set(names)) or "manifest.json" not in names or bundle.getinfo("manifest.json").file_size > 16 * 1024 * 1024:
                    raise ValidationError("โครงสร้างไฟล์สำรองไม่ถูกต้อง")
                manifest = json.loads(bundle.read("manifest.json"))
                if manifest.get("format") != "farmrecord-with-photos" or manifest.get("version") != 1:
                    raise ValidationError("ไฟล์นี้ไม่ใช่ชุดสำรอง FarmRecord ที่รองรับ")
                entries = manifest["files"]
                if set(names) != set(entries) | {"manifest.json"} or "database.db" not in entries:
                    raise ValidationError("รายการไฟล์ในชุดสำรองไม่ครบหรือมีไฟล์เกิน")
                for name, expected in entries.items():
                    if name != "database.db" and not re.fullmatch(r"media/[0-9a-f]{32}/(source|image|thumb)\.jpg", name):
                        raise ValidationError("ตำแหน่งไฟล์ในชุดสำรองไม่ถูกต้อง")
                    extract_checked(bundle, name, expected, stage / name)
            snapshot = stage / "database.db"
            conn = sqlite3.connect(snapshot)
            conn.row_factory = sqlite3.Row
            try:
                conn.execute("PRAGMA foreign_keys=ON")
                if conn.execute("PRAGMA quick_check").fetchone()[0] != "ok" or conn.execute("PRAGMA foreign_key_check").fetchone():
                    raise ValidationError("ฐานข้อมูลในชุดสำรองไม่สมบูรณ์")
                version = conn.execute("PRAGMA user_version").fetchone()[0]
                if version > len(MIGRATIONS) or version != manifest["schema"]:
                    raise ValidationError("รุ่นฐานข้อมูลไม่ตรงหรือใหม่กว่าโปรแกรม กรุณาตรวจชุดสำรอง")
                refs = photo_rows(conn)
                assets = [row["asset_id"] for row in refs]
                expected_names = {"database.db"} | {f"media/{asset}/{name}" for asset in assets for name in FILES}
                if sorted(assets) != sorted(manifest["assets"]) or set(entries) != expected_names:
                    raise ValidationError("รูปในชุดสำรองไม่ตรงกับฐานข้อมูล")
                for info in refs:
                    asset_path(target, info["folder"])  # ตรวจพาธเดิมก่อนแทนด้วยพาธใหม่
                    new_id = uuid4().hex
                    relative = f"farm_media/{new_id}"
                    directory = asset_path(target, relative)
                    directory.mkdir(parents=True, exist_ok=False)
                    created.append(directory)
                    for name in FILES:
                        with (directory / name).open("xb") as dest, (stage / "media" / info["asset_id"] / name).open("rb") as source:
                            shutil.copyfileobj(source, dest)
                    conn.execute("UPDATE catalog_images SET asset_id=?,folder=? WHERE asset_id=?", (new_id, relative, info["asset_id"]))
                if conn.execute("PRAGMA foreign_key_check").fetchone():
                    raise ValidationError("ความสัมพันธ์ข้อมูลในชุดสำรองไม่สมบูรณ์")
                conn.commit()
            finally:
                conn.close()
            with target.open("xb") as dest:
                database_created = True
                with snapshot.open("rb") as source:
                    shutil.copyfileobj(source, dest)
    except Exception as error:
        if database_created:
            target.unlink(missing_ok=True)
        for directory in created:
            for name in FILES:
                (directory / name).unlink(missing_ok=True)
            directory.rmdir()
        if isinstance(error, (zipfile.BadZipFile, sqlite3.DatabaseError, KeyError, ValueError, TypeError, AttributeError)):
            raise ValidationError("ไฟล์สำรองไม่สมบูรณ์หรือโครงสร้างไม่ถูกต้อง") from error
        raise
    return target
