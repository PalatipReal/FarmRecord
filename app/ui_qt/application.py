"""เริ่ม QApplication และจัดการอายุ connection แยกจากหน้าต่าง"""
import argparse
import logging
import sys
import traceback

from PySide6.QtGui import QFont
from PySide6.QtWidgets import QApplication, QMessageBox

from app.db.database import app_dir
from app.ui_qt.development import open_development_db
from app.ui_qt.main_window import MainWindow
from app.ui_qt.theme import STYLE
from app.diagnostics import DiagnosticStore
from app.ui_qt.development import demo_db_path
from pathlib import Path


def run(argv=None, *, packaged=False):
    parser = argparse.ArgumentParser(description="FarmRecord บันทึกกิจกรรมสวน")
    database_args = parser.add_mutually_exclusive_group()
    database_args.add_argument("--db", help="เปิดไฟล์ฐานข้อมูลที่มีอยู่แล้ว" if packaged else "ไฟล์ฐานข้อมูลทดลองหรือสำเนาที่แยกจากแอปเดิม")
    if packaged:
        database_args.add_argument("--choose-db", action="store_true", help="เลือกฐานข้อมูลใหม่แทนไฟล์ที่จำไว้")
        database_args.add_argument("--new-db", help="สร้างฐานข้อมูลว่างโดยไม่แทนที่ไฟล์เดิม")
    args = parser.parse_args(argv)
    app = QApplication([sys.argv[0]])
    app.setApplicationName("FarmRecord Qt")
    app.setFont(QFont("Tahoma", 11))
    app.setStyle("Fusion")
    app.setStyleSheet(STYLE)
    from app.db.release_settings import user_folder
    folder = user_folder() / "logs" if packaged else app_dir() / "data_qt" / "logs"
    try:
        folder.mkdir(parents=True, exist_ok=True)
        logging.basicConfig(filename=folder / "qt_errors.log", encoding="utf-8", level=logging.ERROR)
    except OSError as error:
        QMessageBox.critical(None, "เปิดโปรแกรมไม่ได้", f"สร้างโฟลเดอร์บันทึกข้อผิดพลาดไม่ได้: {error}")
        return 1

    def report_exception(kind, error, tb):
        logging.error("Qt callback failed", exc_info=(kind, error, tb))
        if window is not None:
            window.record_diagnostic("error", "callback_exception", str(error), source=app.activeWindow(),
                                     traceback_text="".join(traceback.format_exception(kind, error, tb)))
        QMessageBox.critical(app.activeWindow(), "ทำรายการไม่ได้",
                             f"ทำรายการไม่สำเร็จ: {error}\n\nลองรีเฟรชหรือเปิดโปรแกรมใหม่\nรายละเอียดอยู่ที่ {folder}")

    previous_hook = sys.excepthook
    sys.excepthook = report_exception
    conn = None
    window = None
    path = None
    try:
        if packaged:
            from app.db.release_settings import remembered_database, remember_database, open_release_database
            from app.ui_qt.startup_dialog import choose_database
            selection = (args.db, False) if args.db else ((args.new_db, True) if args.new_db else None)
            if selection is None and not args.choose_db:
                remembered = remembered_database()
                selection = (remembered, False) if remembered else None
            selection = selection or choose_database()
            if selection is None:
                return 0
            conn, path = open_release_database(selection[0], create=selection[1])
        else:
            conn, path = open_development_db(args.db)
        window = MainWindow(conn, path, release=packaged)
        if packaged:
            try:
                remember_database(path)
            except OSError:
                logging.exception("Cannot remember database location")
                QMessageBox.warning(window, "จำตำแหน่งไฟล์ไม่ได้", "เปิดข้อมูลได้ แต่บันทึกตำแหน่งสำหรับครั้งถัดไปไม่ได้ กรุณาเลือกไฟล์เดิมเมื่อเปิดโปรแกรมใหม่")
        window.show()
        return app.exec()
    except Exception as error:
        logging.exception("Cannot open FarmRecord Qt")
        target = (path or folder) if packaged else (Path(args.db).resolve() if args.db else demo_db_path())
        try:
            DiagnosticStore(target.parent / "diagnostics").event("error", "open_database", str(error), traceback_text=traceback.format_exc())
        except OSError:
            logging.exception("Cannot write startup diagnostics")
        QMessageBox.critical(None, "เปิดโปรแกรมไม่ได้", f"{error}\n\nตรวจตำแหน่งและสิทธิ์เข้าถึงไฟล์ข้อมูลแล้วลองใหม่")
        return 1
    finally:
        sys.excepthook = previous_hook
        if window is not None:
            window.requests_page.timer.stop()
            window.diagnostics.stop()
        if conn is not None:
            conn.close()
