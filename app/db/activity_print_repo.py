"""อ่านข้อมูลพิมพ์ภายใต้โปรไฟล์เป็น snapshot เดียว ไม่เขียนข้อมูลธุรกิจ"""
from app.core.validate import ValidationError
from app.db import activity_repo, repo, spray_repo


def load_print_snapshot(conn, profile_id, rows, *, action="พิมพ์"):
    conn.execute("SAVEPOINT activity_print_read")
    try:
        profile = repo.get_profile(conn, profile_id)
        if profile is None:
            raise ValidationError("กรุณาเลือกโปรไฟล์ก่อน" + action)
        records, seen = [], set()
        for row in rows:
            key = row["kind"], row["id"]
            if key in seen:
                continue
            seen.add(key)
            if key[0] not in ("spray", "fertilizer", "general"):
                raise ValidationError("ประเภทกิจกรรมไม่ถูกต้อง")
            record = spray_repo.get_activity(conn, key[1]) if key[0] == "spray" else activity_repo.get_activity(conn, key[0], key[1])
            if record is None or record.data.profile_id != profile_id:
                raise ValidationError("กิจกรรมเปลี่ยนหรือถูกลบ กรุณาค้นหาประวัติใหม่ก่อน" + action)
            if (record.data.activity_date.isoformat() != row["activity_date"] or record.data.plot_id != row["plot_id"] or
                    record.total_cost != row["total_cost"] or record.data.journal != row["journal"]):
                raise ValidationError("ข้อมูลกิจกรรมเปลี่ยน กรุณาค้นหาใหม่ก่อน" + action)
            records.append((key[0], record))
        conn.execute("RELEASE activity_print_read")
        return dict(profile), tuple(records)
    except Exception:
        conn.execute("ROLLBACK TO activity_print_read")
        conn.execute("RELEASE activity_print_read")
        raise
