"""หน้าต่างหลัก Qt: โปรไฟล์ แปลง และจุดนำทางสำหรับหน้าที่ทยอยย้าย"""
from datetime import datetime, timedelta, timezone
import logging
from pathlib import Path
import sqlite3

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox, QDialog, QFrame, QHBoxLayout, QLineEdit, QMainWindow,
    QPushButton, QScrollArea, QStackedWidget, QTextEdit, QVBoxLayout, QWidget,
)

from app.core.plots import MATURITY_LABELS, format_area
from app.core.thaidate import format_be
from app.core.validate import ValidationError
from app.db import repo
from app.db.database import get_setting, set_setting
from app.ui_qt.profile_picker import ProfilePicker
from app.ui_qt.profile_manager import ProfileManager
from app.ui_qt.plot_editor import PlotEditor
from app.ui_qt.forms import confirm
from app.ui_qt.catalog_page import CatalogPage
from app.ui_qt.spray_page import SprayPage, today_be
from app.ui_qt.other_activity_page import OtherActivityPage
from app.ui_qt.journal_history import JournalHistory
from app.ui_qt.mcp_requests_page import McpRequestsPage
from app.ui_qt.diagnostics import QtDiagnostics
from app.ui_qt.widgets import TableModel, label, table_view
from app import APP_VERSION


class MainWindow(QMainWindow):
    def __init__(self, conn, db_path, *, release=False):
        super().__init__()
        self.conn = conn
        self.db_path = Path(db_path)
        self.current_profile_id = None
        self.profiles = []
        self.current_page = "profiles"
        self.plots = []
        self.release = release
        self.setWindowTitle(f"FarmRecord {APP_VERSION}" if release else "FarmRecord Qt — ทดลองหน้าจอ")
        self.resize(1220, 800)
        self.setMinimumSize(940, 640)
        self._build()
        self.reload_profiles(restore_last=True)
        self.diagnostics = QtDiagnostics(self)
        self.update_pending_count(sum(r["status"] == "pending" for r in self.requests_page.all_records))

    def backup_data(self):
        from app.ui_qt.backup_dialog import BackupDialog
        dialog = BackupDialog(self.db_path, self)
        try:
            dialog.exec()
        finally:
            dialog.deleteLater()

    def _build(self):
        root = QWidget()
        self.setCentralWidget(root)
        shell = QHBoxLayout(root)
        shell.setContentsMargins(0, 0, 0, 0)
        shell.setSpacing(0)
        sidebar = QWidget()
        sidebar.setObjectName("sidebar")
        sidebar.setFixedWidth(212)
        nav = QVBoxLayout(sidebar)
        nav.setContentsMargins(16, 28, 16, 24)
        nav.setSpacing(12)
        nav.addWidget(label("FarmRecord", "brand"))
        nav.addWidget(label("บันทึกกิจกรรมสวน"))
        nav.addSpacing(28)
        self.nav_buttons = {}
        for key, caption in (("profiles", "แปลงและเจ้าของ"), ("catalog", "ทะเบียนวัสดุ"), ("spray", "บันทึกกิจกรรม"),
                             ("history", "ดูย้อนหลัง"), ("requests", "คำขอจาก AI")):
            button = QPushButton(caption)
            button.setCheckable(True)
            button.clicked.connect(lambda _checked, name=key: self.show_page(name))
            self.nav_buttons[key] = button
            nav.addWidget(button)
        nav.addStretch()
        backup = QPushButton("สำรอง / กู้คืน…")
        backup.clicked.connect(self.backup_data)
        nav.addWidget(backup)
        nav.addWidget(label(f"รุ่น {APP_VERSION}\nบันทึกกิจกรรมสวน" if self.release else "รุ่นทดลองหน้าจอ\nบันทึกกิจกรรมสวน"))
        shell.addWidget(sidebar)

        self.pages = QStackedWidget()
        self.profiles_page = QWidget()
        self.pages.addWidget(self.profiles_page)
        shell.addWidget(self.pages, 1)
        body = QVBoxLayout(self.profiles_page)
        body.setContentsMargins(24, 24, 24, 16)
        body.setSpacing(16)
        header = QHBoxLayout()
        header.addWidget(label("แปลงและเจ้าของ", "title"), 1)
        today = datetime.now(timezone(timedelta(hours=7))).date()
        header.addWidget(label("วันนี้ " + format_be(today), "muted"))
        body.addLayout(header)
        self.banner = label("", "banner")
        body.addWidget(self.banner)

        profile_bar = QHBoxLayout()
        self.profile_label = label("", "heading")
        profile_bar.addWidget(self.profile_label, 1)
        self.change_profile = QPushButton("เลือกโปรไฟล์…")
        self.change_profile.setProperty("role", "primary")
        self.change_profile.clicked.connect(self.choose_profile)
        profile_bar.addWidget(self.change_profile)
        self.manage_profiles_button = QPushButton("จัดการโปรไฟล์")
        self.manage_profiles_button.clicked.connect(self.manage_profiles)
        profile_bar.addWidget(self.manage_profiles_button)
        self.refresh_button = QPushButton("รีเฟรช")
        self.refresh_button.clicked.connect(self.reload_profiles)
        profile_bar.addWidget(self.refresh_button)
        body.addLayout(profile_bar)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        page = QWidget()
        content = QVBoxLayout(page)
        content.setContentsMargins(0, 0, 6, 0)
        content.setSpacing(16)
        scroll.setWidget(page)
        body.addWidget(scroll, 1)

        stats = QHBoxLayout()
        stats.setSpacing(12)
        self.owner_value = self._stat(stats, "เจ้าของสวน", "—", heading=True)
        self.plot_value = self._stat(stats, "แปลงที่ใช้งาน", "0")
        self.tree_value = self._stat(stats, "ต้นในแปลงที่ใช้งาน", "0")
        content.addLayout(stats)
        self.note = label("", "muted")
        content.addWidget(self.note)
        toolbar = QHBoxLayout()
        toolbar.addWidget(label("แปลงในโปรไฟล์", "heading"))
        toolbar.addStretch()
        self.add_plot_button = QPushButton("เพิ่มแปลง")
        self.add_plot_button.setProperty("role", "primary")
        self.add_plot_button.clicked.connect(self.add_plot)
        toolbar.addWidget(self.add_plot_button)
        self.include_inactive = QCheckBox("รวมแปลงที่ปิดใช้งาน")
        self.include_inactive.toggled.connect(self.load_plots)
        toolbar.addWidget(self.include_inactive)
        content.addLayout(toolbar)
        self.search = QLineEdit()
        self.search.setAccessibleName("ค้นหาแปลงหรือพืช")
        self.search.setPlaceholderText("ค้นหาชื่อแปลงหรือชนิดพืช")
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self.filter_plots)
        content.addWidget(self.search)
        self.plot_model = TableModel(["ชื่อแปลง", "พืช", "ต้นใหญ่", "ต้นเล็ก", "พื้นที่", "สถานะ"], self)
        self.table, self.plot_proxy = table_view(self.plot_model, self)
        self.table.setAccessibleName("รายการแปลงในโปรไฟล์")
        self.table.sortByColumn(0, Qt.SortOrder.AscendingOrder)
        self.table.selectionModel().selectionChanged.connect(self.update_selection)
        self.table.activated.connect(self.show_plot_details)
        content.addWidget(self.table, 1)
        self.empty_label = label("", "muted")
        body.addWidget(self.empty_label)
        self.plot_error_label = label("", "error")
        self.plot_error_label.hide()
        body.addWidget(self.plot_error_label)
        actions = QHBoxLayout()
        self.result_label = label("", "muted")
        actions.addWidget(self.result_label, 1)
        self.details_button = QPushButton("ดูรายละเอียดแปลง")
        self.details_button.clicked.connect(self.show_plot_details)
        actions.addWidget(self.details_button)
        self.edit_plot_button = QPushButton("แก้ไขแปลง")
        self.edit_plot_button.clicked.connect(self.edit_plot)
        actions.addWidget(self.edit_plot_button)
        self.toggle_plot_button = QPushButton("ปิดใช้งานแปลง")
        self.toggle_plot_button.clicked.connect(self.toggle_plot)
        actions.addWidget(self.toggle_plot_button)
        actions.addSpacing(8)
        self.delete_plot_button = QPushButton("ลบแปลง…")
        self.delete_plot_button.setProperty("role", "danger")
        self.delete_plot_button.clicked.connect(self.delete_plot)
        actions.addWidget(self.delete_plot_button)
        body.addLayout(actions)
        footer = label("ไฟล์ข้อมูล: " + str(self.db_path), "muted")
        footer.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        body.addWidget(footer)
        self.catalog_page = CatalogPage(self.conn, self.db_path, self)
        self.pages.addWidget(self.catalog_page)
        self.spray_page = SprayPage(self.conn, self)
        self.pages.addWidget(self.spray_page)
        self.fertilizer_page = OtherActivityPage(self.conn, self, "fertilizer")
        self.general_page = OtherActivityPage(self.conn, self, "general")
        self.activity_pages = {"spray": self.spray_page, "fertilizer": self.fertilizer_page, "general": self.general_page}
        self.activity_kind = "spray"
        self.pages.addWidget(self.fertilizer_page)
        self.pages.addWidget(self.general_page)
        self.history_page = JournalHistory(self.conn, self)
        self.pages.addWidget(self.history_page)
        self.requests_page = McpRequestsPage(self.conn, self)
        self.pages.addWidget(self.requests_page)
        self.requests_page.pending_changed.connect(self.update_pending_count)
        self.show_page("profiles")

    def show_page(self, name):
        self.current_page = name
        self.pages.setCurrentWidget({"profiles": self.profiles_page, "catalog": self.catalog_page, "spray": self.activity_pages[self.activity_kind],
                                    "history": self.history_page, "requests": self.requests_page}[name])
        captions = {"profiles": "แปลงและเจ้าของ", "catalog": "ทะเบียนวัสดุ", "spray": "บันทึกกิจกรรม",
                    "history": "ดูย้อนหลัง", "requests": "คำขอจาก AI"}
        for key, button in self.nav_buttons.items():
            selected = key == name
            button.setChecked(selected)
            button.setText(("• " if selected else "") + captions[key])
        if name == "catalog":
            self.catalog_page.refresh()
        elif name == "spray":
            page = self.activity_pages[self.activity_kind]
            if page.editing_id is None and not page.dirty:
                page.journal.load_default(page.profile_id, int(today_be()[-4:]))
                page._baseline = page.snapshot()
            page.refresh_choices()
        elif name == "history":
            self.history_page.refresh()
        elif name == "requests":
            self.requests_page.refresh()
        self.update_pending_count(sum(r["status"] == "pending" for r in self.requests_page.all_records))
        if hasattr(self, "diagnostics"):
            self.diagnostics.heartbeat()

    def update_pending_count(self, count):
        self.nav_buttons["requests"].setText(("• " if self.current_page == "requests" else "") + "คำขอจาก AI" + (f" ({count})" if count else ""))

    def record_diagnostic(self, level, action, message, source=None, traceback_text=None):
        if hasattr(self, "diagnostics"):
            self.diagnostics.record(level, action, message, source, traceback_text)

    def show_diagnostics(self):
        from app.ui_qt.diagnostics_dialog import DiagnosticsDialog
        DiagnosticsDialog(self).exec()

    def after_ai_applied(self, result):
        for page in self.activity_pages.values():
            page.refresh_saved()
        if result.get("kind") == "general" and self.general_page.editing_id == result["activity_id"] and not self.general_page.dirty:
            self.general_page.load_activity(result["activity_id"])
        self.catalog_page.refresh()
        self.history_page.refresh()

    def show_activity(self, kind):
        self.activity_kind = kind
        self.show_page("spray")

    def confirm_activity_drafts(self, title):
        return all(page.confirm_discard(title) for page in self.activity_pages.values())

    def _stat(self, layout, caption, value, heading=False):
        card = QFrame()
        card.setProperty("role", "card")
        inner = QVBoxLayout(card)
        inner.setContentsMargins(16, 16, 16, 16)
        inner.addWidget(label(caption, "muted"))
        result = label(value, "heading" if heading else "value")
        inner.addWidget(result)
        inner.addStretch()
        layout.addWidget(card, 1)
        return result

    def reload_profiles(self, _checked=False, restore_last=False):
        profiles = list(repo.list_profiles(self.conn))
        wanted = self.current_profile_id
        if restore_last:
            saved = get_setting(self.conn, "last_profile_id", "")
            wanted = int(saved) if saved.isdigit() else None
        self.profiles = profiles
        ids = [p["id"] for p in profiles]
        if wanted not in ids:
            wanted = ids[0] if ids else None
        self.change_profile.setEnabled(bool(profiles))
        demo = get_setting(self.conn, "qt_demo_data") == "1"
        self.banner.setText("ข้อมูลสวน • จัดการโปรไฟล์และแปลง" if self.release else
                            ("ข้อมูลตัวอย่าง • สำหรับทดลองหน้าจอ" if demo else "ไฟล์ทดลองแยก • จัดการโปรไฟล์และแปลง"))
        self.set_current_profile(wanted)

    def set_current_profile(self, profile_id):
        profile = next((p for p in self.profiles if p["id"] == profile_id), None)
        if profile is None:
            profile_id = None
        if profile_id != self.current_profile_id and not self.confirm_activity_drafts("เปลี่ยนโปรไฟล์"):
            for page in self.activity_pages.values():
                page.refresh_choices()
            return False
        if profile_id is not None:
            set_setting(self.conn, "last_profile_id", str(profile_id))
        self.current_profile_id = profile_id
        self.profile_label.setText(profile["name"] if profile else "ยังไม่มีโปรไฟล์ที่เปิดใช้งาน")
        self.owner_value.setText((profile["owner_name"] or "ไม่ระบุ") if profile else "—")
        self.note.setText("หมายเหตุ: " + (profile["note"] or "—") if profile else "กดจัดการโปรไฟล์เพื่อเพิ่มโปรไฟล์ใหม่ หรือเปิดโปรไฟล์ที่ปิดใช้งานกลับมา")
        self.add_plot_button.setEnabled(profile is not None)
        self.search.clear()
        self.load_plots()
        for page in self.activity_pages.values():
            page.profile_changed(profile_id)
        self.history_page.profile_changed(profile_id)
        return True

    def closeEvent(self, event):
        if self.confirm_activity_drafts("ปิดโปรแกรม"):
            self.requests_page.timer.stop()
            self.diagnostics.stop()
            event.accept()
        else:
            event.ignore()

    def choose_profile(self):
        picker = ProfilePicker(self.profiles, self.current_profile_id, self)
        if picker.exec() == QDialog.DialogCode.Accepted:
            self.set_current_profile(picker.selected_profile_id)

    def load_plots(self, *_):
        self.plot_error_label.hide()
        all_plots = repo.list_plots(self.conn, self.current_profile_id, include_inactive=True) if self.current_profile_id else []
        active = [p for p in all_plots if p.active]
        self.plot_value.setText(f"{len(active):,}")
        self.tree_value.setText(f"{sum(c.tree_count for p in active for c in p.data.crops):,}")
        self.plots = all_plots if self.include_inactive.isChecked() else active
        unspecified = any(c.maturity == "unspecified" for p in self.plots for c in p.data.crops)
        self.plot_model.headers = ["ชื่อแปลง", "พืช", "ต้นใหญ่", "ต้นเล็ก"] + (["ไม่ระบุช่วงวัย"] if unspecified else []) + ["พื้นที่", "สถานะ"]
        self.plot_model.replace([
            (p.data.name, ", ".join(dict.fromkeys(c.crop_name for c in p.data.crops)),
             sum(c.tree_count for c in p.data.crops if c.maturity == "bearing"),
             sum(c.tree_count for c in p.data.crops if c.maturity == "young"),
             *([sum(c.tree_count for c in p.data.crops if c.maturity == "unspecified")] if unspecified else []),
             format_area(p.data.area) or "ไม่ระบุ",
             "ใช้งาน" if p.active else "ปิดใช้งาน") for p in self.plots
        ])
        self.filter_plots(self.search.text())

    def filter_plots(self, text):
        self.plot_proxy.setFilterFixedString(text.strip())
        count = self.plot_proxy.rowCount()
        self.result_label.setText(f"แสดง {count} จาก {len(self.plots)} แปลง")
        if not self.current_profile_id:
            empty = "ยังไม่มีโปรไฟล์สำหรับแสดงข้อมูลแปลง"
        elif not self.plots:
            empty = "ยังไม่มีแปลงที่ตรงกับสถานะที่เลือก ลองรวมแปลงที่ปิดใช้งาน"
        else:
            empty = "ไม่พบแปลงที่ตรงกับคำค้นหา ลองเปลี่ยนหรือล้างคำค้นหา"
        self.empty_label.setText(empty)
        self.empty_label.setVisible(count == 0)
        self.update_selection()

    def update_selection(self, *_):
        plot = self.selected_plot()
        for button in (self.details_button, self.edit_plot_button, self.toggle_plot_button, self.delete_plot_button):
            button.setEnabled(plot is not None)
        self.toggle_plot_button.setText("เปิดใช้งานแปลง" if plot is not None and not plot.active else "ปิดใช้งานแปลง")

    def selected_plot(self):
        selected = self.table.selectionModel().selectedRows()
        if selected:
            row = self.plot_proxy.mapToSource(selected[0]).row()
            return self.plots[row]
        return None

    def manage_profiles(self):
        manager = ProfileManager(self.conn, self.current_profile_id, self)
        manager.profiles_changed.connect(self.reload_profiles)
        if manager.exec() == QDialog.DialogCode.Accepted:
            self.reload_profiles()
            self.set_current_profile(manager.selected_profile_id)

    def add_plot(self):
        if self.current_profile_id is None:
            return
        dialog = PlotEditor(self.conn, self.current_profile_id, parent=self)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self.refresh_saved_plot(dialog.result_id)

    def edit_plot(self):
        plot = self.selected_plot()
        record = repo.get_plot(self.conn, plot.id) if plot else None
        if record is None or record.profile_id != self.current_profile_id:
            self.load_plots()
            return
        dialog = PlotEditor(self.conn, self.current_profile_id, record, self)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self.refresh_saved_plot(dialog.result_id)

    def refresh_saved_plot(self, plot_id):
        self.search.clear()
        self.load_plots()
        for row, plot in enumerate(self.plots):
            if plot.id == plot_id:
                index = self.plot_proxy.mapFromSource(self.plot_model.index(row, 0))
                self.table.selectRow(index.row())
                break

    def toggle_plot(self):
        plot = self.selected_plot()
        record = repo.get_plot(self.conn, plot.id) if plot else None
        if record is None or record.profile_id != self.current_profile_id:
            self.load_plots()
            return
        if record.active and not confirm(self, "ปิดใช้งานแปลง", f'ปิดใช้งานแปลง "{record.data.name}" หรือไม่?\n\nข้อมูลพืชและประวัติยังอยู่ครบ เปิดกลับได้โดยเลือก “รวมแปลงที่ปิดใช้งาน”', "ปิดใช้งานแปลง"):
            return
        repo.set_plot_active(self.conn, record.id, not record.active)
        self.refresh_saved_plot(record.id)

    def delete_plot(self):
        plot = self.selected_plot()
        record = repo.get_plot(self.conn, plot.id) if plot else None
        if record is None or record.profile_id != self.current_profile_id:
            self.load_plots()
            return
        profile_id = self.current_profile_id
        profile = repo.get_profile(self.conn, profile_id)
        if profile is None:
            self.reload_profiles()
            return
        if not confirm(self, "ลบแปลงถาวร",
                       f'โปรไฟล์: {profile["name"]}\nแปลง: {record.data.name}\n\n'
                       "ต้องการลบแปลงนี้อย่างถาวรหรือไม่?\n"
                       "กลุ่มพืชและจำนวนต้นทั้งหมดในแปลงนี้จะถูกลบด้วย การลบย้อนกลับไม่ได้\n"
                       "แปลงที่มีประวัติกิจกรรมจะลบไม่ได้ ให้ปิดใช้งานแทน", "ลบแปลงถาวร"):
            return
        self.plot_error_label.hide()
        try:
            # ตรวจประวัติอีกครั้งภายใน transaction หลังผู้ใช้ยืนยัน
            repo.delete_plot(self.conn, profile_id, record.id)
        except ValidationError as error:
            self.plot_error_label.setText(str(error))
            self.plot_error_label.show()
            return
        except sqlite3.Error:
            logging.exception("Cannot delete Qt plot")
            self.plot_error_label.setText("ลบแปลงไม่ได้ กรุณาตรวจว่าไฟล์ข้อมูลไม่ถูกล็อก แล้วลองใหม่")
            self.plot_error_label.show()
            return
        self.load_plots()

    def show_plot_details(self, *_):
        selected = self.table.selectionModel().selectedRows()
        if not selected:
            return
        row = self.plot_proxy.mapToSource(selected[0]).row()
        plot = self.plots[row]
        data = plot.data
        dialog = QDialog(self)
        dialog.setWindowTitle("รายละเอียดแปลง")
        dialog.resize(640, 520)
        layout = QVBoxLayout(dialog)
        layout.setContentsMargins(24, 24, 24, 24)
        layout.setSpacing(16)
        layout.addWidget(label(data.name, "heading"))
        text = QTextEdit()
        text.setReadOnly(True)
        lines = ["โปรไฟล์: " + self.profile_label.text(),
                 "สถานะ: " + ("ใช้งาน" if plot.active else "ปิดใช้งาน"),
                 "พื้นที่: " + (format_area(data.area) or "ไม่ระบุ"), "", "พืชและช่วงวัย"]
        lines += [f"• {c.crop_name} / {MATURITY_LABELS[c.maturity]}: {c.tree_count:,} ต้น" for c in data.crops]
        lines += ["", "เลขทะเบียน GAP: " + (data.gap_no or "ไม่ระบุ"),
                  "วันหมดอายุ GAP: " + (format_be(data.gap_expiry) if data.gap_expiry else "ไม่ระบุ"),
                  "", "หมายเหตุ: " + (data.note or "—")]
        text.setPlainText("\n".join(lines))
        layout.addWidget(text)
        close = QPushButton("ปิดรายละเอียด")
        close.clicked.connect(dialog.accept)
        layout.addWidget(close, alignment=Qt.AlignmentFlag.AlignRight)
        dialog.exec()
