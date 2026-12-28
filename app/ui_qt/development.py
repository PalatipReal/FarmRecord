"""ฐานข้อมูลสำหรับพัฒนา Qt; ข้อมูลตัวอย่างสร้างเฉพาะไฟล์เริ่มต้นใหม่"""
from pathlib import Path

from app.core.plots import build_plot_data, build_profile_data
from app.db import repo
from app.db.database import app_dir, default_db_path, open_db, set_setting


def demo_db_path():
    return app_dir() / "data_qt" / "demo" / "farm.db"


def open_development_db(path=None):
    """--db ใช้ไฟล์ทดลอง/สำเนาโดยไม่เติมข้อมูลตัวอย่างลงไฟล์ที่ผู้ใช้ระบุ"""
    target = Path(path).expanduser().resolve() if path is not None else demo_db_path().resolve()
    if target == default_db_path().resolve():
        raise ValueError("กรุณาใช้สำเนาฐานข้อมูลในโฟลเดอร์ data_qt แยกจากไฟล์ของแอปเดิม")
    new_demo = path is None and not target.exists()
    conn = open_db(target)
    try:
        if new_demo:
            _seed_demo(conn)
    except Exception:
        conn.close()
        # ไฟล์อาจมีข้อมูลบางส่วนแล้ว ไม่เติมข้อมูลซ้ำอัตโนมัติเมื่อเปิดครั้งถัดไป
        raise
    return conn, target


def _seed_demo(conn):
    first = repo.save_profile(conn, build_profile_data(
        "สวนตัวอย่าง ร่มเย็น", "เจ้าของตัวอย่าง ก", "ข้อมูลจำลองสำหรับทดลองหน้าจอ"))
    second = repo.save_profile(conn, build_profile_data(
        "สวนตัวอย่าง สุขใจ", "เจ้าของตัวอย่าง ข", "ทดลองสลับโปรไฟล์และจำโปรไฟล์ล่าสุด"))
    repo.save_plot(conn, first, build_plot_data(
        "แปลงทุเรียน", [("ทุเรียน", "bearing", "80"), ("ทุเรียน", "young", "20")],
        rai="4", ngan="2", gap_no="DEMO-001", gap_expiry="31/12/2570"))
    repo.save_plot(conn, first, build_plot_data(
        "แปลงผสม", [("มังคุด", "bearing", "45"), ("ทุเรียน", "young", "15")], rai="3"))
    inactive = repo.save_plot(conn, first, build_plot_data(
        "แปลงพักใช้งาน", [("มังคุด", "unspecified", "10")], rai="1"))
    repo.set_plot_active(conn, inactive, False)
    repo.save_plot(conn, second, build_plot_data(
        "แปลงมังคุด", [("มังคุด", "bearing", "60")], rai="2", ngan="1"))
    set_setting(conn, "last_profile_id", str(first))
    set_setting(conn, "qt_demo_data", "1")
