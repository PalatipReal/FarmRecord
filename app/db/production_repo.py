"""ทะเบียนรอบ/ระยะและ snapshot กลางของกิจกรรมทั้งสามประเภท"""
from dataclasses import replace

from app.core.production import ProductionTag, encode_tags, validate_tags
from app.core.thaidate import to_db
from app.core.validate import ValidationError, required_text
from app.db.database import atomic


def list_phases(conn, include_inactive=False):
    where = "" if include_inactive else "WHERE active=1"
    return conn.execute(f"SELECT * FROM production_phases {where} ORDER BY sort_order,id").fetchall()


def save_phase(conn, name, phase_id=None, active=True):
    name = required_text(name, "ชื่อระยะ", max_len=100)
    with atomic(conn):
        if conn.execute("SELECT 1 FROM production_phases WHERE name=? AND id<>?", (name, phase_id or 0)).fetchone():
            raise ValidationError("มีชื่อระยะนี้แล้ว")
        if phase_id is None:
            order = conn.execute("SELECT COALESCE(MAX(sort_order),0)+1 FROM production_phases").fetchone()[0]
            return conn.execute("INSERT INTO production_phases(name,sort_order,active) VALUES(?,?,?)", (name, order, int(active))).lastrowid
        if conn.execute("UPDATE production_phases SET name=?,active=? WHERE id=?", (name, int(active), phase_id)).rowcount != 1:
            raise ValidationError("ไม่พบระยะนี้")
        return phase_id


def list_cycles(conn, profile_id, plot_id=None, crop_name=None, include_closed=True):
    sql = "SELECT c.*,p.name AS plot_name FROM production_cycles c JOIN plots p ON p.id=c.plot_id WHERE c.profile_id=?"
    args = [profile_id]
    for value, clause in ((plot_id, " AND c.plot_id=?"), (crop_name, " AND c.crop_name=?")):
        if value is not None:
            sql += clause
            args.append(value)
    if not include_closed:
        sql += " AND c.closed=0"
    return conn.execute(sql + " ORDER BY c.start_date DESC,c.id DESC", args).fetchall()


def get_cycle(conn, cycle_id):
    return conn.execute("SELECT * FROM production_cycles WHERE id=?", (cycle_id,)).fetchone()


def save_cycle(conn, profile_id, plot_id, data, cycle_id=None):
    with atomic(conn):
        plot = conn.execute("SELECT * FROM plots WHERE id=? AND profile_id=?", (plot_id, profile_id)).fetchone()
        if plot is None:
            raise ValidationError("ไม่พบแปลงในโปรไฟล์นี้")
        previous = get_cycle(conn, cycle_id) if cycle_id is not None else None
        if cycle_id is not None and (previous is None or previous["profile_id"] != profile_id or
                                     previous["plot_id"] != plot_id or previous["crop_name"] != data.crop_name):
            raise ValidationError("ไม่สามารถย้ายรอบเดิมไปแปลงหรือพืชอื่นได้")
        if cycle_id is None:
            found = conn.execute("SELECT 1 FROM plot_crops pc JOIN crops c ON c.id=pc.crop_id WHERE pc.plot_id=? AND c.name=?", (plot_id, data.crop_name)).fetchone()
            if not found:
                raise ValidationError("ชนิดพืชนี้ไม่อยู่ในแปลงที่เลือก")
        if data.end_date is not None and data.end_date < data.start_date:
            raise ValidationError("วันสิ้นสุดต้องไม่ก่อนวันเริ่มรอบ")
        if data.closed and data.end_date is None:
            raise ValidationError("กรุณาระบุวันสิ้นสุดก่อนปิดรอบ")
        if conn.execute("SELECT 1 FROM production_cycles WHERE plot_id=? AND crop_name=? AND name=? AND id<>?",
                        (plot_id, data.crop_name, data.name, cycle_id or 0)).fetchone():
            raise ValidationError("มีชื่อรอบนี้สำหรับพืชในแปลงนี้แล้ว")
        values = (required_text(data.name, "ชื่อรอบ", max_len=100), to_db(data.start_date), to_db(data.end_date), int(data.closed), data.note)
        if cycle_id is None:
            cycle_id = conn.execute("INSERT INTO production_cycles(profile_id,plot_id,crop_name,name,start_date,end_date,closed,note) VALUES(?,?,?,?,?,?,?,?)",
                                    (profile_id, plot_id, data.crop_name, *values)).lastrowid
        else:
            conn.execute("UPDATE production_cycles SET name=?,start_date=?,end_date=?,closed=?,note=? WHERE id=?", (*values, cycle_id))
        if data.closed:
            conn.execute("DELETE FROM production_defaults WHERE cycle_id=?", (cycle_id,))
        return cycle_id


def make_tag(conn, cycle_id, phase_id=None):
    cycle = get_cycle(conn, cycle_id)
    if cycle is None:
        raise ValidationError("ไม่พบรอบการผลิต")
    phase = conn.execute("SELECT * FROM production_phases WHERE id=?", (phase_id,)).fetchone() if phase_id else None
    if phase_id is not None and phase is None:
        raise ValidationError("ไม่พบระยะ")
    return ProductionTag(cycle["crop_name"], cycle["id"], cycle["name"], phase["id"] if phase else None, phase["name"] if phase else "")


def set_default(conn, cycle_id, phase_id=None):
    with atomic(conn):
        cycle = get_cycle(conn, cycle_id)
        if cycle is None or cycle["closed"]:
            raise ValidationError("เลือกรอบที่ยังไม่ปิดเป็นรอบปัจจุบัน")
        if phase_id is not None and not conn.execute("SELECT 1 FROM production_phases WHERE id=? AND active=1", (phase_id,)).fetchone():
            raise ValidationError("ระยะนี้ปิดใช้งานหรือถูกลบแล้ว")
        conn.execute("INSERT INTO production_defaults(plot_id,crop_name,cycle_id,phase_id) VALUES(?,?,?,?) ON CONFLICT(plot_id,crop_name) DO UPDATE SET cycle_id=excluded.cycle_id,phase_id=excluded.phase_id",
                     (cycle["plot_id"], cycle["crop_name"], cycle_id, phase_id))


def get_default(conn, plot_id, crop_name):
    return conn.execute("SELECT d.*,c.name AS cycle_name,p.name AS phase_name FROM production_defaults d JOIN production_cycles c ON c.id=d.cycle_id LEFT JOIN production_phases p ON p.id=d.phase_id WHERE d.plot_id=? AND d.crop_name=?", (plot_id, crop_name)).fetchone()


def default_tags(conn, plot_id, crops):
    tags = []
    for crop in sorted(set(crops)):
        row = conn.execute("SELECT d.* FROM production_defaults d JOIN production_cycles c ON c.id=d.cycle_id WHERE d.plot_id=? AND d.crop_name=? AND c.closed=0", (plot_id, crop)).fetchone()
        if row:
            phase_id = row["phase_id"]
            if phase_id is not None and not conn.execute("SELECT 1 FROM production_phases WHERE id=? AND active=1", (phase_id,)).fetchone():
                phase_id = None
            tags.append(make_tag(conn, row["cycle_id"], phase_id))
        else:
            tags.append(ProductionTag(crop))
    return tuple(tags) if any(tag.cycle_id for tag in tags) else ()


def resolve_tags(conn, data, previous=None):
    """None จาก client เดิมหมายถึงคงข้อมูลเดิม ส่วน () คือผู้ใช้ล้างการจัดกลุ่ม"""
    tags = data.production
    if tags is None:
        return previous.production or () if previous is not None else ()
    validate_tags(tags)
    crops = {c.crop_name for c in data.targets} if hasattr(data, "targets") else (
        {i.target.crop_name for i in data.items} if hasattr(data, "items") else set())
    old_tags = previous.production or () if previous else ()
    resolved = []
    for tag in tags:
        if crops and tag.crop_name not in crops:
            raise ValidationError("พืชของรอบไม่ตรงกับกลุ่มพืชที่ทำกิจกรรม")
        historical = tag in old_tags
        if historical and data.activity_date == previous.activity_date:
            resolved.append(tag)
            continue
        if tag.cycle_id is None:
            resolved.append(ProductionTag(tag.crop_name))
            continue
        cycle = get_cycle(conn, tag.cycle_id)
        if cycle is None or cycle["profile_id"] != data.profile_id or cycle["plot_id"] != data.plot_id or cycle["crop_name"] != tag.crop_name:
            raise ValidationError("รอบการผลิตไม่ตรงกับโปรไฟล์ แปลง หรือพืชของกิจกรรม")
        when = data.activity_date.isoformat()
        if when < cycle["start_date"] or (cycle["end_date"] and when > cycle["end_date"]):
            raise ValidationError("วันที่กิจกรรมอยู่นอกช่วงรอบการผลิตที่เลือก")
        if tag.phase_id is not None and not historical and not conn.execute("SELECT 1 FROM production_phases WHERE id=? AND active=1", (tag.phase_id,)).fetchone():
            raise ValidationError("ระยะนี้ปิดใช้งานแล้ว กรุณาเลือกระยะใหม่")
        resolved.append(tag if historical else make_tag(conn, tag.cycle_id, tag.phase_id))
    if resolved:
        used = {tag.crop_name for tag in resolved}
        resolved.extend(ProductionTag(crop) for crop in sorted(crops - used))
    return tuple(resolved) if any(tag.cycle_id for tag in resolved) else ()


def assign_activity(conn, kind, profile_id, activity_id, tags):
    from app.db import activity_repo, spray_repo
    tables = {"spray": "spray_activities", "fertilizer": "fertilizer_activities", "general": "general_activities"}
    if kind not in tables:
        raise ValidationError("ประเภทกิจกรรมไม่ถูกต้อง")
    with atomic(conn):
        record = spray_repo.get_activity(conn, activity_id) if kind == "spray" else activity_repo.get_activity(conn, kind, activity_id)
        if record is None or record.data.profile_id != profile_id:
            raise ValidationError("ไม่พบกิจกรรมในโปรไฟล์นี้")
        resolved = resolve_tags(conn, replace(record.data, production=tags), record.data)
        conn.execute(f"UPDATE {tables[kind]} SET production_json=?,updated_at=datetime('now','localtime') WHERE id=? AND profile_id=?",
                     (encode_tags(resolved), activity_id, profile_id))
