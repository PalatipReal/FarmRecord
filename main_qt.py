"""จุดเปิด FarmRecord Qt สำหรับตรวจรับการย้ายหน้าจอทีละช่วง"""
import sys


if __name__ == "__main__":
    try:
        from app.ui_qt.application import run
    except ModuleNotFoundError as exc:
        if exc.name != "PySide6":
            raise
        print("ยังไม่ได้ติดตั้ง PySide6 กรุณาเปิด setup_qt.bat ก่อน")
        sys.exit(1)
    sys.exit(run())
