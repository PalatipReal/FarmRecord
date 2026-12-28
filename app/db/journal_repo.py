"""เก็บปี/ระยะใน header กิจกรรม คงข้อมูลรอบรุ่นก่อน และจำค่าเริ่มต้นจากกิจกรรมใหม่"""
import json
from dataclasses import replace

from app.core.journal import JournalContext, encode_journal, read_journal, validate_journal
from app.core.validate import ValidationError
from app.db.database import atomic, get_setting

TABLES = {"spray": "spray_activities", "fertilizer": "fertilizer_activities", "general": "general_activities"}


def resolve_journal(conn, data, previous=None):
    value = data.journal
    if value is None:
        return previous.journal or JournalContext() if previous else JournalContext()
    validate_journal(value)
    if value.stage_id is None:
        return value
    old = previous.journal if previous else None
    if old and (old.stage_id, old.stage_name) == (value.stage_id, value.stage_name):
        return value
    stage = conn.execute("SELECT * FROM production_phases WHERE id=? AND active=1", (value.stage_id,)).fetchone()
    if stage is None:
        raise ValidationError("ระยะนี้ปิดใช้งานหรือถูกลบแล้ว กรุณาเลือกระยะใหม่")
    return replace(value, stage_name=stage["name"])


def remember_journal(conn, profile_id, value):
    if value.year is not None:
        conn.execute("INSERT INTO settings(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                     (f"journal_default:{profile_id}", encode_journal(value)))


def default_journal(conn, profile_id, current_year):
    raw = get_setting(conn, f"journal_default:{profile_id}") if profile_id else None
    if not raw:
        return JournalContext(current_year)
    value = JournalContext(**json.loads(raw))
    stage = conn.execute("SELECT * FROM production_phases WHERE id=? AND active=1", (value.stage_id,)).fetchone() if value.stage_id else None
    return JournalContext(value.year or current_year, stage["id"] if stage else None, stage["name"] if stage else "")


def list_years(conn, profile_id):
    years = set()
    for table in TABLES.values():
        for row in conn.execute(f"SELECT journal_json,production_json FROM {table} WHERE profile_id=?", (profile_id,)):
            value = read_journal(row)
            if value.year is not None:
                years.add(value.year)
    return sorted(years, reverse=True)


def history_stages(conn, profile_id):
    stages = {row["id"]: row["name"] for row in conn.execute("SELECT id,name FROM production_phases ORDER BY sort_order,id")}
    if profile_id:
        for table in TABLES.values():
            for row in conn.execute(f"SELECT journal_json,production_json FROM {table} WHERE profile_id=?", (profile_id,)):
                value = read_journal(row)
                if value.stage_id is not None:
                    stages.setdefault(value.stage_id, value.stage_name)
    return list(stages.items())


def assign_activity(conn, kind, profile_id, activity_id, value, expected=None):
    from app.db import activity_repo, spray_repo
    if kind not in TABLES:
        raise ValidationError("ประเภทกิจกรรมไม่ถูกต้อง")
    with atomic(conn):
        record = spray_repo.get_activity(conn, activity_id) if kind == "spray" else activity_repo.get_activity(conn, kind, activity_id)
        if record is None or record.data.profile_id != profile_id:
            raise ValidationError("ไม่พบกิจกรรมในโปรไฟล์นี้")
        if expected is not None and record.data.journal != expected:
            raise ValidationError("ปีหรือระยะถูกแก้ระหว่างเปิดหน้าต่าง กรุณาเปิดรายการใหม่")
        resolved = resolve_journal(conn, replace(record.data, journal=value), record.data)
        conn.execute(f"UPDATE {TABLES[kind]} SET journal_json=?,updated_at=datetime('now','localtime') WHERE id=? AND profile_id=?",
                     (encode_journal(resolved), activity_id, profile_id))
