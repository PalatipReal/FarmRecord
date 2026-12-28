"""ตรวจข้อเสนอ AI ก่อนเปลี่ยนข้อมูล ผ่าน FarmBridge เดิมเท่านั้น"""
import logging
import sqlite3
from datetime import datetime

from PySide6.QtCore import QSignalBlocker, Qt, QTimer, Signal
from PySide6.QtWidgets import QComboBox, QHBoxLayout, QHeaderView, QPushButton, QSplitter, QTextEdit, QVBoxLayout, QWidget

from app.core.ai_review import REQUEST_STATUSES, request_preview, request_time, request_title
from app.core.validate import ValidationError
from app.mcp_bridge import FarmBridge, fingerprint, review_hash
from app.ui_qt.diagnostics import record_feedback
from app.ui_qt.forms import confirm
from app.ui_qt.widgets import TableModel, label, table_view


class RequestModel(TableModel):
    def __init__(self, parent):
        super().__init__(["คำขอ", "โปรไฟล์ / ทะเบียน", "สถานะ", "สร้างเมื่อ พ.ศ. (ไทย)"], parent)
        self.requests = []

    def replace_requests(self, requests):
        rows = [(request_title(r), r["after"].get("profile_name", "ทะเบียนกลาง"),
                 REQUEST_STATUSES[r["status"]], request_time(r["created_at"])) for r in requests]
        self.beginResetModel()
        self.requests = list(requests)
        self.rows = rows
        self.endResetModel()

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if index.isValid() and role == Qt.ItemDataRole.UserRole and index.column() == 3:
            return datetime.fromisoformat(self.requests[index.row()]["created_at"]).timestamp()
        return super().data(index, role)


class McpRequestsPage(QWidget):
    pending_changed = Signal(int)

    def __init__(self, conn, app_window):
        super().__init__(app_window)
        self.conn, self.app_window = conn, app_window
        self.bridge = FarmBridge(app_window.db_path)
        self.records, self.all_records = [], []
        self.reviewed = None
        self._stamp = None
        self._busy = False
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 24, 24, 16)
        layout.setSpacing(8)
        heading = QHBoxLayout()
        heading.addWidget(label("คำขอจาก AI", "title"), 1)
        diagnostics = QPushButton("สถานะแอป / MCP…")
        diagnostics.clicked.connect(app_window.show_diagnostics)
        heading.addWidget(diagnostics)
        layout.addLayout(heading)
        layout.addWidget(label("AI เสนอรายการไว้ที่นี่ ข้อมูลจะเปลี่ยนเมื่อคุณตรวจและกดยืนยันเท่านั้น", "banner"))
        controls = QHBoxLayout()
        controls.addWidget(label("สถานะ"))
        self.status = QComboBox()
        self.status.setAccessibleName("กรองสถานะคำขอ AI")
        for key, text in REQUEST_STATUSES.items():
            self.status.addItem(text, key)
        self.status.addItem("ทุกสถานะ", None)
        controls.addWidget(self.status)
        controls.addStretch()
        refresh = QPushButton("รีเฟรชคำขอ")
        refresh.clicked.connect(lambda: self.refresh(force=True))
        controls.addWidget(refresh)
        layout.addLayout(controls)
        split = QSplitter(Qt.Orientation.Vertical)
        self.model = RequestModel(self)
        self.table, self.proxy = table_view(self.model, self)
        self.table.setAccessibleName("รายการคำขอจาก AI")
        self.table.setMinimumHeight(100)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        for col, width in enumerate((300, 180, 100, 185)):
            self.table.horizontalHeader().resizeSection(col, width)
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.sortByColumn(-1, Qt.SortOrder.AscendingOrder)
        split.addWidget(self.table)
        self.details = QTextEdit()
        self.details.setAccessibleName("ข้อมูลก่อนและหลังของคำขอ AI")
        self.details.setReadOnly(True)
        self.details.setMinimumHeight(120)
        split.addWidget(self.details)
        split.setSizes([200, 280])
        layout.addWidget(split, 1)
        self.summary = label("", "muted")
        layout.addWidget(self.summary)
        self.message = label("", "banner")
        self.message.hide()
        layout.addWidget(self.message)
        self.error = label("", "error")
        self.error.hide()
        layout.addWidget(self.error)
        actions = QHBoxLayout()
        self.review_button = QPushButton("ดูรายละเอียดคำขอ")
        self.review_button.clicked.connect(self.show_selected)
        self.approve_button = QPushButton("ยืนยันและบันทึก…")
        self.approve_button.setProperty("role", "primary")
        self.approve_button.clicked.connect(self.approve)
        self.reject_button = QPushButton("ปฏิเสธคำขอ…")
        self.reject_button.clicked.connect(self.reject)
        actions.addWidget(self.review_button)
        actions.addStretch()
        actions.addWidget(self.reject_button)
        actions.addWidget(self.approve_button)
        layout.addLayout(actions)
        path = label("ไฟล์ข้อมูล: " + str(self.bridge.db_path), "muted")
        path.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        layout.addWidget(path)
        self.status.currentIndexChanged.connect(lambda: self.refresh(force=True))
        self.table.selectionModel().selectionChanged.connect(self.show_selected)
        self.table.activated.connect(self.show_selected)
        self.timer = QTimer(self)
        self.timer.setInterval(3000)
        self.timer.timeout.connect(lambda: self.refresh(force=False))
        self.refresh()
        self.timer.start()

    def selected_id(self):
        indexes = self.table.selectionModel().selectedRows()
        return self.records[self.proxy.mapToSource(indexes[0]).row()]["id"] if indexes else None

    def stamp(self):
        paths = list(self.bridge.requests_folder.glob("*.json")) + [self.bridge.db_path, self.bridge.db_path.with_name(self.bridge.db_path.name + "-wal")]
        return tuple(sorted((str(path), path.stat().st_mtime_ns, path.stat().st_size) for path in paths if path.exists()))

    def clear_review(self, message="เลือกคำขอเพื่ออ่านข้อมูลก่อนและหลัง แล้วจึงยืนยันหรือปฏิเสธ"):
        self.reviewed = None
        self.details.setPlainText(message)
        self.review_button.setEnabled(self.selected_id() is not None)
        self.approve_button.setEnabled(False)
        self.reject_button.setEnabled(False)

    def fail(self, error):
        self.clear_review("เปิดรายละเอียดคำขอใหม่หลังแก้ปัญหาหรือรีเฟรช")
        message = str(error) if isinstance(error, ValidationError) else "ทำรายการคำขอไม่ได้ กรุณาตรวจไฟล์ข้อมูลแล้วรีเฟรชเพื่อลองใหม่"
        if not isinstance(error, ValidationError):
            logging.exception("Qt AI request failed")
        self.error.setText(message)
        self.error.show()
        record_feedback(self, "คำขอจาก AI", message)

    def refresh(self, force=True):
        if self._busy:
            return
        try:
            stamp = self.stamp()
            if not force and stamp == self._stamp:
                return
            records = self.bridge.list_requests(limit=None)
            # ตรวจ preview ก่อนแสดง/เปิดปุ่มที่เปลี่ยนข้อมูล
            valid = []
            for request in records:
                try:
                    request_preview(request)
                except (KeyError, ValueError, TypeError, ArithmeticError):
                    continue
                valid.append(request)
            selected = self.selected_id()
            wanted_status = self.status.currentData()
            visible = [r for r in valid if wanted_status is None or r["status"] == wanted_status]
            previous = self.reviewed
            with QSignalBlocker(self.table.selectionModel()):
                self.records, self.all_records = visible, valid
                self.model.replace_requests(visible)
                for row, request in enumerate(visible):
                    if request["id"] == selected:
                        self.table.selectRow(self.proxy.mapFromSource(self.model.index(row, 0)).row())
            current = next((r for r in visible if r["id"] == selected), None)
            if not previous or not current or fingerprint(previous) != fingerprint(current):
                self.clear_review("คำขอหรือสถานะเปลี่ยนแล้ว กดดูรายละเอียดคำขอเพื่อตรวจอีกครั้ง" if previous and current else
                                  "เลือกคำขอเพื่ออ่านข้อมูลก่อนและหลัง แล้วจึงยืนยันหรือปฏิเสธ")
            count = sum(r["status"] == "pending" for r in valid)
            self.summary.setText(f"แสดง {len(visible)} คำขอ • รอตรวจทั้งหมด {count}" + (f" • อ่านรายละเอียดไม่ได้ {len(records) - len(valid)} คำขอ" if len(records) != len(valid) else ""))
            self.pending_changed.emit(count)
            self._stamp = stamp
            if force:
                self.error.hide()
        except (ValidationError, OSError, sqlite3.Error, ValueError, TypeError) as error:
            self._stamp = None
            self.fail(error)

    def show_selected(self, *_):
        self.message.hide()
        rid = self.selected_id()
        if not rid:
            self.clear_review()
            return
        try:
            request = self.bridge.get_request(rid)
            text = request_preview(request)
        except (ValidationError, OSError, sqlite3.Error, ValueError, TypeError, KeyError, ArithmeticError) as error:
            self.fail(error)
            return
        self.reviewed = request
        self.details.setPlainText(text)
        self.error.hide()
        self.review_button.setEnabled(True)
        pending = request["status"] == "pending"
        self.approve_button.setEnabled(pending)
        self.reject_button.setEnabled(pending)

    def process(self, approve):
        if self._busy or self.reviewed is None or self.reviewed["status"] != "pending":
            return
        request = self.reviewed
        rid, expected = request["id"], review_hash(request)
        self._busy = True
        failed = False
        self.approve_button.setEnabled(False)
        self.reject_button.setEnabled(False)
        try:
            current = self.bridge.get_request(rid)
            if review_hash(current) != expected or current["status"] != "pending":
                raise ValidationError("คำขอเปลี่ยนหลังเปิดตรวจ กรุณาเปิดรายละเอียดใหม่")
            if approve and request["kind"] == "save_general":
                form = self.app_window.general_page
                if request["after"]["activity_id"] is not None and form.profile_id == request["after"]["data"]["profile_id"] and form.editing_id == request["after"]["activity_id"] and form.dirty:
                    raise ValidationError("กิจกรรมนี้มีแบบร่างที่ยังไม่ได้บันทึก กรุณาบันทึกหรือยกเลิกแบบร่างก่อนยืนยันคำขอ")
            title = "ยืนยันและบันทึกคำขอ" if approve else "ปฏิเสธคำขอ"
            if not confirm(self, title, request_preview(request), "ยืนยันและบันทึก" if approve else "ปฏิเสธคำขอ"):
                return
            if approve:
                result = self.bridge.approve(self.conn, rid, expected_hash=expected)
                message = "บันทึกคำขอแล้ว" + (f" • กิจกรรม #{result['activity_id']}" if "activity_id" in result else f" • ทะเบียน #{result['record_id']}")
                try:
                    self.app_window.after_ai_applied(result)
                except sqlite3.Error:
                    logging.exception("AI request saved; cannot refresh views")
                    message += " • รีเฟรชหน้าข้อมูลอีกครั้งเพื่อดูค่าล่าสุด"
            else:
                self.bridge.reject(rid, expected_hash=expected)
                message = "ปฏิเสธคำขอแล้ว ข้อมูลกิจกรรมและทะเบียนคงเดิม"
            record_feedback(self, "ยืนยันคำขอ" if approve else "ปฏิเสธคำขอ", rid, level="info")
            self.message.setText(message)
            self.message.show()
            self.reviewed = None
        except (ValidationError, OSError, sqlite3.Error, ValueError, TypeError) as error:
            failed = True
            self.fail(error)
        finally:
            self._busy = False
            if not failed:
                self.refresh(force=True)
                if self.reviewed:
                    self.show_selected()

    def approve(self):
        self.process(True)

    def reject(self):
        self.process(False)
