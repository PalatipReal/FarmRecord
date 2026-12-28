"""สำรอง/กู้คืนพร้อมรูปบน worker ไม่แทนที่ชุดข้อมูลที่เปิดอยู่"""
import sqlite3
import sys
from pathlib import Path

from PySide6.QtCore import QObject, QProcess, QThread, Qt, Signal, Slot
from PySide6.QtWidgets import QDialog, QFileDialog, QProgressBar, QPushButton, QVBoxLayout

from app.core.validate import ValidationError
from app.db.database import app_dir
from app.db.media_backup import create_bundle, restore_bundle
from app.ui_qt.widgets import label
from app.ui_qt.diagnostics import record_feedback


class BackupJob(QObject):
    completed = Signal(object, str)

    def __init__(self, source, target, restore):
        super().__init__()
        self.source, self.target, self.restore = source, target, restore

    @Slot()
    def run(self):
        try:
            if self.restore:
                result = restore_bundle(self.source, self.target)
            else:
                conn = sqlite3.connect(Path(self.source).resolve().as_uri() + "?mode=ro", uri=True)
                conn.row_factory = sqlite3.Row
                try:
                    result = create_bundle(conn, self.target)
                finally:
                    conn.close()
            self.completed.emit(result, "")
        except Exception as error:
            message = str(error) if isinstance(error, ValidationError) else "ทำรายการไม่ได้ กรุณาตรวจไฟล์ พื้นที่ว่าง และสิทธิ์เขียน แล้วลองใหม่"
            self.completed.emit(None, message)


class BackupDialog(QDialog):
    def __init__(self, database, parent=None):
        super().__init__(parent)
        self.database, self.thread, self.restored = Path(database), None, None
        self.setWindowTitle("สำรองและกู้คืนข้อมูล")
        self.resize(660, 470)
        self.setMinimumSize(500, 400)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 24, 24, 16)
        layout.addWidget(label("สำรองและกู้คืนข้อมูล", "heading"))
        layout.addWidget(label("ชุดข้อมูลที่ใช้อยู่: " + str(self.database), "muted"))
        layout.addWidget(label("สำรองข้อมูลที่บันทึกแล้ว พร้อมรูปวัสดุและปุ๋ยในไฟล์เดียว\nกู้คืนเป็นชุดข้อมูลใหม่ โดยเก็บชุดที่กำลังใช้อยู่ไว้ครบ"))
        self.backup_button = QPushButton("สำรองข้อมูลพร้อมรูป…")
        self.backup_button.setProperty("role", "primary")
        self.backup_button.clicked.connect(self.backup)
        layout.addWidget(self.backup_button)
        self.restore_button = QPushButton("กู้คืนเป็นชุดข้อมูลใหม่…")
        self.restore_button.clicked.connect(self.restore)
        layout.addWidget(self.restore_button)
        self.progress = QProgressBar()
        self.progress.setRange(0, 0)
        self.progress.hide()
        layout.addWidget(self.progress)
        self.status = label("", "muted")
        self.status.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        layout.addWidget(self.status)
        self.open_button = QPushButton("เปิดชุดข้อมูลที่กู้คืน")
        self.open_button.clicked.connect(self.open_restored)
        self.open_button.hide()
        layout.addWidget(self.open_button)
        layout.addStretch()
        self.close_button = QPushButton("ปิด")
        self.close_button.clicked.connect(self.reject)
        layout.addWidget(self.close_button)

    def backup(self):
        path, _ = QFileDialog.getSaveFileName(self, "สำรองข้อมูลพร้อมรูป", "FarmRecord_backup.zip", "ชุดสำรอง (*.zip)")
        if path:
            target = Path(path) if Path(path).suffix.lower() == ".zip" else Path(path + ".zip")
            if target.exists() and str(target) != path:
                from app.ui_qt.forms import confirm
                if not confirm(self, "แทนที่ชุดสำรอง", str(target), "แทนที่ไฟล์"):
                    return
            self.start(self.database, target, False)

    def restore(self):
        archive, _ = QFileDialog.getOpenFileName(self, "เลือกชุดสำรอง", "", "ชุดสำรอง (*.zip)")
        if not archive:
            return
        path, _ = QFileDialog.getSaveFileName(self, "กู้คืนเป็นไฟล์ข้อมูลใหม่", "FarmRecord_restored.db", "ข้อมูลสวน (*.db)")
        if path:
            target = Path(path) if Path(path).suffix.lower() == ".db" else Path(path + ".db")
            if target.exists():
                self.status.setText("ไฟล์ปลายทางมีอยู่แล้ว กรุณาตั้งชื่อใหม่ ข้อมูลเดิมยังอยู่ครบ")
                return
            self.start(archive, target, True)

    def start(self, source, target, restore):
        if self.thread is not None:
            return
        self._is_restore, self._result = restore, (None, "")
        self.thread = QThread(self)
        self.worker = BackupJob(source, target, restore)
        self.worker.moveToThread(self.thread)
        self.thread.started.connect(self.worker.run)
        self.worker.completed.connect(self.collect)
        self.worker.completed.connect(self.thread.quit)
        self.worker.completed.connect(self.worker.deleteLater)
        self.thread.finished.connect(self.job_finished)
        for button in (self.backup_button, self.restore_button, self.close_button, self.open_button):
            button.setEnabled(False)
        self.progress.show()
        self.status.setText("กำลังกู้คืนข้อมูลพร้อมรูป…" if restore else "กำลังสำรองข้อมูลพร้อมรูป…")
        self.thread.start()

    @Slot(object, str)
    def collect(self, path, error):
        self._result = (path, error)

    @Slot()
    def job_finished(self):
        thread = self.thread
        thread.wait()
        self.thread, self.worker = None, None
        thread.deleteLater()
        self.progress.hide()
        for button in (self.backup_button, self.restore_button, self.close_button, self.open_button):
            button.setEnabled(True)
        path, error = self._result
        if error:
            self.status.setText(error)
            record_feedback(self, "สำรอง/กู้คืน", error)
        elif self._is_restore:
            self.restored = path
            self.status.setText("กู้คืนข้อมูลพร้อมรูปแล้ว: " + str(path))
            self.open_button.show()
        else:
            self.status.setText("สำรองข้อมูลพร้อมรูปแล้ว: " + str(path))

    def open_restored(self):
        if self.restored:
            args = [] if getattr(sys, "frozen", False) else [str(app_dir() / "main_qt.py")]
            program = Path(sys.executable)
            if not getattr(sys, "frozen", False) and program.with_name("pythonw.exe").exists():
                program = program.with_name("pythonw.exe")
            result = QProcess.startDetached(str(program), args + ["--db", str(self.restored)])
            if not (result[0] if isinstance(result, tuple) else result):
                self.status.setText("เปิดชุดข้อมูลไม่ได้ ไฟล์ที่กู้คืนยังอยู่ครบ กรุณาลองใหม่")

    def reject(self):
        if self.thread is None:
            super().reject()

    def closeEvent(self, event):
        if self.thread is not None:
            event.ignore()
        else:
            super().closeEvent(event)
