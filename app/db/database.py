"""เชื่อมต่อฐานข้อมูล และอัปเกรดโครงข้อมูลทีละเวอร์ชันโดยไม่ลบข้อมูลเดิม"""
from __future__ import annotations

import datetime
import sqlite3
import sys
from pathlib import Path
from contextlib import contextmanager

DB_FILENAME = "farm.db"

# แต่ละรายการ = 1 เวอร์ชัน (รายการที่ 1 = v1)
# ห้ามแก้ของเดิมที่ใช้งานไปแล้ว ให้เพิ่มต่อท้ายเท่านั้น
MIGRATIONS = [
    # ---------- v1: โปรไฟล์ แปลง พืช การตั้งค่า ----------
    """
    CREATE TABLE settings (
        key    TEXT PRIMARY KEY,
        value  TEXT
    );

    CREATE TABLE profiles (
        id          INTEGER PRIMARY KEY AUTOINCREMENT,
        name        TEXT    NOT NULL UNIQUE,
        owner_name  TEXT    NOT NULL DEFAULT '',
        note        TEXT    NOT NULL DEFAULT '',
        active      INTEGER NOT NULL DEFAULT 1,
        created_at  TEXT    NOT NULL DEFAULT (datetime('now', 'localtime'))
    );

    CREATE TABLE crops (
        id      INTEGER PRIMARY KEY AUTOINCREMENT,
        name    TEXT    NOT NULL UNIQUE,
        active  INTEGER NOT NULL DEFAULT 1
    );
    INSERT INTO crops (name) VALUES ('ทุเรียน'), ('มังคุด');

    CREATE TABLE plots (
        id          INTEGER PRIMARY KEY AUTOINCREMENT,
        profile_id  INTEGER NOT NULL REFERENCES profiles(id),
        name        TEXT    NOT NULL,
        area_rai    INTEGER,
        area_ngan   INTEGER,
        area_wa     TEXT,
        gap_no      TEXT    NOT NULL DEFAULT '',
        gap_expiry  TEXT,
        note        TEXT    NOT NULL DEFAULT '',
        active      INTEGER NOT NULL DEFAULT 1,
        created_at  TEXT    NOT NULL DEFAULT (datetime('now', 'localtime')),
        UNIQUE (profile_id, name)
    );

    CREATE TABLE plot_crops (
        id          INTEGER PRIMARY KEY AUTOINCREMENT,
        plot_id     INTEGER NOT NULL REFERENCES plots(id),
        crop_id     INTEGER NOT NULL REFERENCES crops(id),
        tree_count  INTEGER NOT NULL CHECK (tree_count > 0),
        UNIQUE (plot_id, crop_id)
    );
    """,
    # ---------- v2: แยกกลุ่มพืชตามช่วงวัย/ความพร้อมเก็บเกี่ยว ----------
    """
    ALTER TABLE plot_crops RENAME TO plot_crops_v1;

    CREATE TABLE plot_crops (
        id          INTEGER PRIMARY KEY AUTOINCREMENT,
        plot_id     INTEGER NOT NULL REFERENCES plots(id),
        crop_id     INTEGER NOT NULL REFERENCES crops(id),
        maturity    TEXT    NOT NULL DEFAULT 'unspecified'
                    CHECK (maturity IN ('unspecified', 'young', 'bearing')),
        tree_count  INTEGER NOT NULL CHECK (tree_count > 0),
        UNIQUE (plot_id, crop_id, maturity)
    );

    INSERT INTO plot_crops (plot_id, crop_id, maturity, tree_count)
    SELECT plot_id, crop_id, 'unspecified', tree_count FROM plot_crops_v1;

    DROP TABLE plot_crops_v1;
    """,
    # ---------- v3: ทะเบียนวัสดุทางใบ ----------
    """
    CREATE TABLE materials (
        id              INTEGER PRIMARY KEY AUTOINCREMENT,
        name            TEXT    NOT NULL,
        material_type   TEXT    NOT NULL,
        ingredient_1    TEXT    NOT NULL DEFAULT '',
        group_1         TEXT    NOT NULL DEFAULT '',
        ingredient_2    TEXT    NOT NULL DEFAULT '',
        group_2         TEXT    NOT NULL DEFAULT '',
        package_size    TEXT    NOT NULL,
        package_unit    TEXT    NOT NULL CHECK (package_unit IN ('มล.', 'กรัม')),
        price           TEXT    NOT NULL,
        note            TEXT    NOT NULL DEFAULT '',
        active          INTEGER NOT NULL DEFAULT 1,
        created_at      TEXT    NOT NULL DEFAULT (datetime('now', 'localtime'))
    );
    CREATE INDEX idx_materials_active_name ON materials(active, name);
    """,
    # ---------- v4: อัตราการใช้วัสดุต่อปริมาณน้ำอ้างอิง ----------
    """
    ALTER TABLE materials ADD COLUMN use_rate TEXT NOT NULL DEFAULT '0';
    ALTER TABLE materials ADD COLUMN use_rate_liters TEXT NOT NULL DEFAULT '20';
    """,
    # ---------- v5: ทะเบียนปุ๋ยทางดิน ----------
    """
    CREATE TABLE fertilizers (
        id              INTEGER PRIMARY KEY AUTOINCREMENT,
        name            TEXT NOT NULL,
        fertilizer_type TEXT NOT NULL,
        formula         TEXT NOT NULL DEFAULT '',
        package_kg      TEXT NOT NULL,
        price           TEXT NOT NULL,
        rate_per_tree   TEXT,
        note            TEXT NOT NULL DEFAULT '',
        active          INTEGER NOT NULL DEFAULT 1,
        created_at      TEXT NOT NULL DEFAULT (datetime('now', 'localtime'))
    );
    CREATE INDEX idx_fertilizers_active_name ON fertilizers(active, name);
    """,
    # ---------- v6: กิจกรรมพ่นยาและข้อมูล ณ วันที่ใช้ ----------
    """
    CREATE TABLE spray_activities (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        profile_id INTEGER NOT NULL REFERENCES profiles(id),
        plot_id INTEGER NOT NULL REFERENCES plots(id),
        profile_name TEXT NOT NULL,
        plot_name TEXT NOT NULL,
        activity_date TEXT NOT NULL,
        water_liters TEXT NOT NULL,
        note TEXT NOT NULL DEFAULT '',
        raw_total TEXT NOT NULL,
        total_cost TEXT NOT NULL,
        created_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime')),
        updated_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime'))
    );
    CREATE INDEX idx_spray_profile_date ON spray_activities(profile_id, activity_date);
    CREATE TABLE spray_targets (
        activity_id INTEGER NOT NULL REFERENCES spray_activities(id) ON DELETE CASCADE,
        crop_name TEXT NOT NULL,
        maturity TEXT NOT NULL,
        tree_count INTEGER NOT NULL CHECK(tree_count > 0),
        UNIQUE(activity_id, crop_name, maturity)
    );
    CREATE TABLE spray_items (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        activity_id INTEGER NOT NULL REFERENCES spray_activities(id) ON DELETE CASCADE,
        material_id INTEGER NOT NULL REFERENCES materials(id),
        snapshot_json TEXT NOT NULL,
        quantity TEXT NOT NULL,
        unit_price TEXT NOT NULL,
        raw_cost TEXT NOT NULL,
        UNIQUE(activity_id, material_id)
    );
    CREATE INDEX idx_spray_items_material ON spray_items(material_id);
    """,
    # ---------- v7: ใส่ปุ๋ยและกิจกรรมทั่วไป ----------
    """
    CREATE TABLE fertilizer_activities (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        profile_id INTEGER NOT NULL REFERENCES profiles(id),
        plot_id INTEGER NOT NULL REFERENCES plots(id),
        profile_name TEXT NOT NULL,
        plot_name TEXT NOT NULL,
        activity_date TEXT NOT NULL,
        note TEXT NOT NULL DEFAULT '',
        raw_total TEXT NOT NULL,
        total_cost TEXT NOT NULL,
        created_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime')),
        updated_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime'))
    );
    CREATE INDEX idx_fertilizer_activity_date ON fertilizer_activities(profile_id, activity_date);
    CREATE TABLE fertilizer_items (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        activity_id INTEGER NOT NULL REFERENCES fertilizer_activities(id) ON DELETE CASCADE,
        fertilizer_id INTEGER NOT NULL REFERENCES fertilizers(id),
        snapshot_json TEXT NOT NULL,
        quantity_kg TEXT NOT NULL,
        unit_price TEXT NOT NULL,
        raw_cost TEXT NOT NULL
    );
    CREATE INDEX idx_fertilizer_items_product ON fertilizer_items(fertilizer_id);
    CREATE TABLE general_activities (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        profile_id INTEGER NOT NULL REFERENCES profiles(id),
        plot_id INTEGER NOT NULL REFERENCES plots(id),
        profile_name TEXT NOT NULL,
        plot_name TEXT NOT NULL,
        activity_date TEXT NOT NULL,
        activity_name TEXT NOT NULL,
        labor_cost TEXT NOT NULL,
        other_cost TEXT NOT NULL,
        note TEXT NOT NULL DEFAULT '',
        raw_total TEXT NOT NULL,
        total_cost TEXT NOT NULL,
        created_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime')),
        updated_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime'))
    );
    CREATE INDEX idx_general_activity_date ON general_activities(profile_id, activity_date);
    """,
    # ---------- v8: ป้องกันคำขอจาก AI ถูกบันทึกซ้ำ ----------
    """
    CREATE TABLE mcp_applied_requests (
        request_id TEXT PRIMARY KEY,
        result_json TEXT NOT NULL,
        applied_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime'))
    );
    """,
    # ---------- v9: รอบการผลิต ระยะ และ snapshot ในกิจกรรม ----------
    """
    CREATE TABLE production_phases (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        name TEXT NOT NULL UNIQUE,
        sort_order INTEGER NOT NULL DEFAULT 0,
        active INTEGER NOT NULL DEFAULT 1
    );
    INSERT INTO production_phases(name, sort_order) VALUES
        ('ฟื้นฟูต้นหลังเก็บเกี่ยว', 1), ('ทำใบชุดที่ 1', 2), ('ทำใบชุดที่ 2', 3),
        ('ทำใบชุดที่ 3', 4), ('สะสมอาหาร / เตรียมสร้างตาดอก', 5),
        ('ทำดอก / เปิดตาดอก', 6), ('เร่งลูก / ขยายผล / สะสมน้ำหนัก', 7), ('เก็บเกี่ยว', 8);
    CREATE TABLE production_cycles (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        profile_id INTEGER NOT NULL REFERENCES profiles(id) ON DELETE CASCADE,
        plot_id INTEGER NOT NULL REFERENCES plots(id) ON DELETE CASCADE,
        crop_name TEXT NOT NULL,
        name TEXT NOT NULL,
        start_date TEXT NOT NULL,
        end_date TEXT,
        closed INTEGER NOT NULL DEFAULT 0,
        note TEXT NOT NULL DEFAULT '',
        UNIQUE(plot_id, crop_name, name)
    );
    CREATE INDEX idx_production_cycle_scope ON production_cycles(profile_id, plot_id, crop_name);
    CREATE TABLE production_defaults (
        plot_id INTEGER NOT NULL REFERENCES plots(id) ON DELETE CASCADE,
        crop_name TEXT NOT NULL,
        cycle_id INTEGER NOT NULL REFERENCES production_cycles(id) ON DELETE CASCADE,
        phase_id INTEGER REFERENCES production_phases(id),
        PRIMARY KEY(plot_id, crop_name)
    );
    ALTER TABLE spray_activities ADD COLUMN production_json TEXT NOT NULL DEFAULT '[]';
    ALTER TABLE fertilizer_activities ADD COLUMN production_json TEXT NOT NULL DEFAULT '[]';
    ALTER TABLE general_activities ADD COLUMN production_json TEXT NOT NULL DEFAULT '[]';
    """,
    # ---------- v10: ปีบันทึก / ระยะ ต่อกิจกรรม โดยไม่ต้องสร้างรอบ ----------
    """
    ALTER TABLE spray_activities ADD COLUMN journal_json TEXT NOT NULL DEFAULT '{}';
    ALTER TABLE fertilizer_activities ADD COLUMN journal_json TEXT NOT NULL DEFAULT '{}';
    ALTER TABLE general_activities ADD COLUMN journal_json TEXT NOT NULL DEFAULT '{}';
    """,
    # ---------- v11: ค่าแรงพ่นยา / ใส่ปุ๋ย ----------
    """
    ALTER TABLE spray_activities ADD COLUMN labor_cost TEXT NOT NULL DEFAULT '0';
    ALTER TABLE fertilizer_activities ADD COLUMN labor_cost TEXT NOT NULL DEFAULT '0';
    """,
    """
    CREATE TABLE catalog_images (
        asset_id TEXT PRIMARY KEY,
        material_id INTEGER UNIQUE REFERENCES materials(id) ON DELETE CASCADE,
        fertilizer_id INTEGER UNIQUE REFERENCES fertilizers(id) ON DELETE CASCADE,
        folder TEXT NOT NULL UNIQUE,
        crop_json TEXT NOT NULL,
        CHECK ((material_id IS NOT NULL) != (fertilizer_id IS NOT NULL))
    );
    """,
]


def app_dir() -> Path:
    """โฟลเดอร์ของโปรแกรม (รองรับตอนแพ็กเป็น .exe ด้วย)"""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parents[2]


def default_db_path() -> Path:
    return app_dir() / "data" / DB_FILENAME


def schema_version(conn: sqlite3.Connection) -> int:
    return conn.execute("PRAGMA user_version").fetchone()[0]


def open_db(path) -> sqlite3.Connection:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    existed = path.exists() and path.stat().st_size > 0
    conn = sqlite3.connect(str(path))
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    try:
        migrate(conn, path if existed else None)
    except Exception:
        conn.close()
        raise
    return conn


def migrate(conn: sqlite3.Connection, db_path=None) -> None:
    current = schema_version(conn)
    target = len(MIGRATIONS)
    if current > target:
        raise RuntimeError("ไฟล์ข้อมูลนี้มาจากโปรแกรมเวอร์ชันที่ใหม่กว่า กรุณาใช้โปรแกรมเวอร์ชันล่าสุด")
    if current == target:
        return
    if db_path is not None:
        backup_db(conn, Path(db_path), current)
    for version in range(current + 1, target + 1):
        script = MIGRATIONS[version - 1]
        try:
            conn.executescript(f"BEGIN;\n{script}\nPRAGMA user_version = {version};\nCOMMIT;")
        except Exception:
            if conn.in_transaction:
                conn.execute("ROLLBACK")
            raise


def backup_db(conn: sqlite3.Connection, db_path: Path, version: int) -> Path:
    """สำรองไฟล์ข้อมูลก่อนอัปเกรด ไว้ที่ data\\backup"""
    folder = db_path.parent / "backup"
    folder.mkdir(parents=True, exist_ok=True)
    stamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S_%f")
    target = folder / f"farm_v{version}_{stamp}.db"
    dest = sqlite3.connect(str(target))
    try:
        conn.backup(dest)
    finally:
        dest.close()
    if conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='catalog_images'").fetchone() and conn.execute("SELECT 1 FROM catalog_images LIMIT 1").fetchone():
        from app.db.media_backup import create_bundle
        create_bundle(conn, target.with_suffix(".zip"))
    return target


def get_setting(conn, key: str, default=None):
    row = conn.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
    return row["value"] if row else default


@contextmanager
def atomic(conn):
    """รองรับ transaction ชั้นนอก เพื่อบันทึกข้อมูลกับ receipt ของคำขอ AI พร้อมกัน"""
    nested = conn.in_transaction
    if nested:
        conn.execute("SAVEPOINT farmrecord_atomic")
    else:
        conn.execute("BEGIN IMMEDIATE")
    try:
        yield
    except Exception:
        if nested:
            conn.execute("ROLLBACK TO farmrecord_atomic")
            conn.execute("RELEASE farmrecord_atomic")
        else:
            conn.rollback()
        raise
    else:
        if nested:
            conn.execute("RELEASE farmrecord_atomic")
        else:
            conn.commit()


def set_setting(conn, key: str, value: str) -> None:
    with conn:
        conn.execute(
            "INSERT INTO settings (key, value) VALUES (?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            (key, value),
        )
