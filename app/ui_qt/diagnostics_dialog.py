"""อ่านสถานะของไฟล์ Qt ปัจจุบัน โดยไม่อ้างว่าเชื่อมต่อกับแชตแล้ว"""
import json

from PySide6.QtWidgets import QDialog, QHBoxLayout, QPushButton, QTextEdit, QVBoxLayout

from app.core.ai_review import request_time
from app.mcp_bridge import FarmBridge


class DiagnosticsDialog(QDialog):
    def __init__(self, app_window):
        super().__init__(app_window)
        self.app_window = app_window
        self.setWindowTitle("สถานะแอป / MCP")
        self.resize(820, 650)
        self.setMinimumSize(600, 420)
        layout = QVBoxLayout(self)
        self.text = QTextEdit()
        self.text.setReadOnly(True)
        self.text.setAccessibleName("สถานะแอปและตำแหน่งไฟล์ MCP")
        layout.addWidget(self.text)
        buttons = QHBoxLayout()
        refresh = QPushButton("รีเฟรชสถานะ")
        refresh.clicked.connect(self.refresh)
        buttons.addWidget(refresh)
        buttons.addStretch()
        close = QPushButton("ปิด")
        close.clicked.connect(self.accept)
        buttons.addWidget(close)
        layout.addLayout(buttons)
        self.refresh()

    def refresh(self):
        self.app_window.diagnostics.heartbeat()
        bridge = FarmBridge(self.app_window.db_path)
        info = bridge.server_info()
        states = bridge.app_state()["instances"]
        lines = ["สถานะไฟล์ข้อมูล: " + ("พร้อมสำหรับ MCP" if info["ready"] else "ต้องเปิดแอปรุ่นล่าสุดเพื่ออัปเกรด"),
                 f"Schema: {info['schema_version']} / {info['expected_schema']}", "ไฟล์ข้อมูล: " + info["db_path"],
                 "โฟลเดอร์สถานะ: " + info["diagnostics_folder"], "",
                 "สถานะนี้ตรวจไฟล์ของ Qt ไม่ได้ยืนยันว่าแชตเชื่อมต่อกับไฟล์นี้แล้ว",
                 "ตรวจ get_server_info ของ MCP ให้ db_path ตรงกับไฟล์ด้านบน", "",
                 "สถานะแอป (fresh = อัปเดตไม่เกิน 15 วินาทีและยังเปิดอยู่):"]
        for state in states:
            lines += [f"• {'สด' if state['fresh'] else 'เก่า / ปิดแล้ว'} • อายุ {state['age_seconds']} วินาที • {request_time(state['updated_at'])}"]
        lines += ["", "เหตุการณ์ล่าสุด:"]
        for event in bridge.recent_errors(10):
            lines += [f"• {request_time(event['time'])} [{event['level']}] {event['action']}: {event['message']}"]
        lines += ["", "สถานะฟอร์มของหน้าต่างนี้:", json.dumps(self.app_window.diagnostics.snapshot(), ensure_ascii=False, indent=2)]
        self.text.setPlainText("\n".join(lines))
