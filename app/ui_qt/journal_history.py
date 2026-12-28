"""สมุดบันทึกย้อนหลัง: ปี → ระยะ → กิจกรรม"""
import logging
import sqlite3
from datetime import date
from decimal import Decimal, localcontext

from PySide6.QtCore import Qt
from PySide6.QtGui import QFont, QStandardItem, QStandardItemModel
from PySide6.QtWidgets import (
    QAbstractItemView, QComboBox, QDialog, QGridLayout, QHBoxLayout, QHeaderView,
    QPushButton, QScrollArea, QTreeView, QVBoxLayout, QWidget,
)

from app.core.calculations import PRECISION
from app.core.journal import describe_journal, group_journal, parse_year
from app.core.thaidate import format_be, parse_be
from app.core.validate import ValidationError
from app.db import activity_repo, history_repo, journal_repo, repo, spray_repo
from app.ui_qt.activity_details import ActivityDetails, detail_text
from app.ui_qt.forms import text_field
from app.ui_qt.journal_fields import JournalEditor, combo_value
from app.ui_qt.widgets import label
from app.ui_qt.diagnostics import record_feedback

HEADERS = ["ปี / ระยะ / กิจกรรม", "วันที่จริง พ.ศ.", "แปลง", "ค่าวัสดุ/อื่นๆ (บาท)",
           "ค่าแรง (บาท)", "รวม (บาท)", "วัสดุ / รายละเอียด"]


def filter_combo(name):
    combo = QComboBox()
    combo.setEditable(True)
    combo.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
    combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
    combo.setMinimumContentsLength(12)
    combo.setAccessibleName(name)
    combo.completer().setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
    combo.completer().setFilterMode(Qt.MatchFlag.MatchContains)
    return combo


class JournalHistory(QWidget):
    def __init__(self, conn, app_window):
        super().__init__(app_window)
        self.conn, self.app_window = conn, app_window
        self.profile_id = None
        self.rows = []
        self.lookup = {}
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 24, 24, 16)
        layout.setSpacing(8)
        heading = QHBoxLayout()
        heading.addWidget(label("สมุดบันทึกย้อนหลัง", "title"), 1)
        choose = QPushButton("เลือกโปรไฟล์…")
        choose.clicked.connect(app_window.choose_profile)
        heading.addWidget(choose)
        layout.addLayout(heading)
        self.profile_label = label("", "banner")
        layout.addWidget(self.profile_label)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFixedHeight(100)
        filters = QWidget()
        grid = QGridLayout(filters)
        grid.setContentsMargins(0, 0, 6, 0)
        grid.setHorizontalSpacing(12)
        grid.setVerticalSpacing(8)
        self.year = filter_combo("กรองปีบันทึก พ.ศ.")
        self.stage = filter_combo("กรองระยะ")
        self.plot = filter_combo("กรองแปลง")
        self.kind = filter_combo("กรองประเภทกิจกรรม")
        self.start = text_field("", "วันเริ่มค้นหา พ.ศ.")
        self.end = text_field("", "วันสิ้นสุดค้นหา พ.ศ.")
        self.start.setPlaceholderText("เว้นว่าง = ทุกวันที่")
        self.end.setPlaceholderText("เว้นว่าง = ทุกวันที่")
        self.material = text_field("", "ค้นหาวัสดุหรือปุ๋ย")
        self.material.setPlaceholderText("ค้นชื่อวัสดุ / ปุ๋ยในประวัติ")
        pairs = ((("ปีบันทึก", self.year), ("ระยะ", self.stage)),
                 (("แปลง", self.plot), ("กิจกรรม", self.kind)))
        for row, controls in enumerate(pairs):
            for column, (caption, widget) in enumerate(controls):
                caption_label = label(caption)
                caption_label.setBuddy(widget)
                grid.addWidget(caption_label, row, column * 2)
                grid.addWidget(widget, row, column * 2 + 1)
        self.advanced = QWidget()
        advanced_grid = QGridLayout(self.advanced)
        advanced_grid.setContentsMargins(0, 0, 0, 0)
        advanced_grid.setHorizontalSpacing(12)
        advanced_grid.setVerticalSpacing(8)
        for column, (caption, widget) in enumerate((("เริ่ม พ.ศ.", self.start), ("ถึง พ.ศ.", self.end))):
            caption_label = label(caption)
            caption_label.setBuddy(widget)
            advanced_grid.addWidget(caption_label, 0, column * 2)
            advanced_grid.addWidget(widget, 0, column * 2 + 1)
        advanced_grid.addWidget(label("วัสดุ / ปุ๋ย"), 1, 0)
        advanced_grid.addWidget(self.material, 1, 1, 1, 3)
        advanced_grid.setColumnStretch(1, 1)
        advanced_grid.setColumnStretch(3, 1)
        self.advanced.hide()
        grid.addWidget(self.advanced, 2, 0, 1, 4)
        grid.setColumnStretch(1, 1)
        grid.setColumnStretch(3, 1)
        scroll.setWidget(filters)
        layout.addWidget(scroll)
        commands = QHBoxLayout()
        search = QPushButton("ค้นหา")
        search.setProperty("role", "primary")
        search.clicked.connect(self.search)
        clear = QPushButton("ล้างตัวกรอง")
        clear.clicked.connect(self.reset_filters)
        expand = QPushButton("ขยายทั้งหมด")
        collapse = QPushButton("ย่อทั้งหมด")
        commands.addWidget(search)
        commands.addWidget(clear)
        self.more_filters = QPushButton("ตัวกรองเพิ่มเติม")
        self.more_filters.setMinimumWidth(160)
        self.more_filters.setCheckable(True)
        def toggle_filters(visible):
            self.advanced.setVisible(visible)
            scroll.setFixedHeight(190 if visible else 100)
        self.more_filters.toggled.connect(toggle_filters)
        commands.addWidget(self.more_filters)
        commands.addStretch()
        commands.addWidget(expand)
        commands.addWidget(collapse)
        layout.addLayout(commands)
        self.filter_note = label("", "muted")
        self.filter_note.hide()
        layout.addWidget(self.filter_note)
        self.tree = QTreeView()
        self.tree.setAccessibleName("ปีบันทึก ระยะ และรายการกิจกรรม")
        self.model = QStandardItemModel(self)
        self.tree.setModel(self.model)
        self.tree.setMinimumHeight(140)
        self.tree.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.tree.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.tree.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.tree.setAlternatingRowColors(True)
        self.tree.setUniformRowHeights(True)
        self.tree.header().setMinimumSectionSize(70)
        self.tree.header().setStretchLastSection(True)
        expand.clicked.connect(self.tree.expandAll)
        collapse.clicked.connect(self.tree.collapseAll)
        self.tree.selectionModel().selectionChanged.connect(self.update_selection)
        self.tree.activated.connect(self.show_details)
        layout.addWidget(self.tree, 1)
        self.summary = label("", "heading")
        layout.addWidget(self.summary)
        self.empty = label("", "muted")
        layout.addWidget(self.empty)
        self.error = label("", "error")
        self.error.hide()
        layout.addWidget(self.error)
        actions = QHBoxLayout()
        self.details_button = QPushButton("ดูรายละเอียดกิจกรรม")
        self.details_button.clicked.connect(self.show_details)
        self.assign_button = QPushButton("แก้ปี / ระยะ…")
        self.assign_button.clicked.connect(self.assign)
        actions.addWidget(self.details_button)
        self.edit_button = QPushButton("แก้ไขข้อมูล…")
        self.edit_button.setProperty("role", "primary")
        self.edit_button.clicked.connect(self.edit_activity)
        actions.addWidget(self.edit_button)
        actions.addWidget(self.assign_button)
        self.print_button = QPushButton("พิมพ์ / PDF…")
        self.print_button.clicked.connect(self.print_activities)
        actions.addWidget(self.print_button)
        self.ai_export_button = QPushButton("ส่งข้อมูลให้ AI…")
        self.ai_export_button.clicked.connect(self.export_for_ai)
        actions.addWidget(self.ai_export_button)
        actions.addStretch()
        layout.addLayout(actions)
        self.material.returnPressed.connect(self.search)
        self.start.returnPressed.connect(self.search)
        self.end.returnPressed.connect(self.search)
        self.reset_filters()

    def fill_combo(self, combo, caption, options, unknown=None, year_filter=False):
        current = combo.currentData()
        current_text = combo.currentText()
        typed = combo.currentIndex() < 0 or current_text != combo.itemText(combo.currentIndex())
        if year_filter and typed:
            try:
                current = parse_year(current_text)
                typed = False
            except ValidationError:
                pass
        combo.clear()
        combo.addItem(caption, None)
        if unknown:
            combo.addItem(unknown, 0)
        for value, name in options:
            combo.addItem(name, value)
        if current is not None and combo.findData(current) < 0:
            combo.addItem(str(current) if year_filter and current else current_text, current)
        combo.setCurrentIndex(max(0, combo.findData(current)))
        if typed and current_text:
            combo.setEditText(current_text)

    def refresh_options(self):
        options = history_repo.list_filter_options(self.conn, self.profile_id) if self.profile_id else {"plots": [], "activities": []}
        years = journal_repo.list_years(self.conn, self.profile_id) if self.profile_id else []
        self.fill_combo(self.year, "ทุกปี", [(year, str(year)) for year in years], "ยังไม่ระบุปี", year_filter=True)
        self.fill_combo(self.stage, "ทุกระยะ", journal_repo.history_stages(self.conn, self.profile_id), "ยังไม่ระบุระยะ")
        self.fill_combo(self.plot, "ทุกแปลง", options["plots"])
        self.fill_combo(self.kind, "ทุกประเภท", [(key, name) for key, name in options["activities"] if key != "all"])

    def profile_changed(self, profile_id):
        changed = profile_id != self.profile_id
        self.profile_id = profile_id
        profile = repo.get_profile(self.conn, profile_id) if profile_id else None
        self.profile_label.setText("โปรไฟล์: " + (profile["name"] if profile else "ยังไม่เลือกโปรไฟล์"))
        if changed:
            self.reset_filters()
        else:
            self.refresh()

    def reset_filters(self):
        self.start.clear()
        self.end.clear()
        self.material.clear()
        self.more_filters.setChecked(False)
        for combo in (self.year, self.stage, self.plot, self.kind):
            combo.setCurrentIndex(0)
        try:
            self.refresh_options()
        except sqlite3.Error as error:
            self.search_failed(error)
            return
        for combo in (self.year, self.stage, self.plot, self.kind):
            combo.setCurrentIndex(0)
        self.search()

    def refresh(self):
        try:
            self.refresh_options()
        except sqlite3.Error as error:
            self.search_failed(error)
            return
        self.search()

    def search_failed(self, error):
        self.rows, self.lookup = [], {}
        self.model.clear()
        self.model.setHorizontalHeaderLabels(HEADERS)
        self.configure_columns()
        self.summary.setText("ค้นหาไม่สำเร็จ")
        self.empty.hide()
        self.filter_note.hide()
        self.more_filters.setText("ตัวกรองเพิ่มเติม")
        if isinstance(error, sqlite3.Error):
            logging.exception("Cannot read Qt history")
            message = "อ่านประวัติไม่ได้ กรุณาตรวจไฟล์ข้อมูลแล้วกดค้นหาหรือล้างตัวกรองเพื่อลองใหม่"
        else:
            message = str(error)
        self.error.setText(message)
        self.error.show()
        record_feedback(self, "ค้นหาประวัติ", message)
        self.update_selection()

    def year_filter(self):
        text = self.year.currentText().strip()
        if text == "ทุกปี":
            return None
        if text == "ยังไม่ระบุปี":
            return 0
        return parse_year(text)

    def search(self):
        try:
            start = parse_be(self.start.text(), "วันเริ่มค้นหา", allow_blank=True) or date(1857, 1, 1)
            end = parse_be(self.end.text(), "วันสิ้นสุดค้นหา", allow_blank=True) or date(2157, 12, 31)
            if start > end:
                raise ValidationError("วันเริ่มต้องไม่เกินวันสิ้นสุด")
            year = self.year_filter()
            stage, plot, kind = (combo_value(combo) for combo in (self.stage, self.plot, self.kind))
            rows = history_repo.search_history(self.conn, self.profile_id, start, end, plot, kind or "all", self.material.text(),
                                               record_year=year, stage_id=stage) if self.profile_id else []
        except (ValueError, ValidationError, sqlite3.Error) as error:
            self.search_failed(error)
            return
        self.rows = rows
        self.lookup = {(row["kind"], row["id"]): row for row in rows}
        self.model.clear()
        self.model.setHorizontalHeaderLabels(HEADERS)
        for year_group in group_journal(rows):
            name = f"ปี {year_group['year']}" if year_group["year"] else "ยังไม่ระบุปี"
            year_items = self.node(f"{name} • {year_group['count']} กิจกรรม", year_group["total"], heading=True,
                                   non_labor=year_group["non_labor_cost"], labor=year_group["labor_cost"])
            self.model.appendRow(year_items)
            for stage in year_group["stages"]:
                stage_items = self.node(f"{stage['name']} • {stage['count']} กิจกรรม", stage["total"], heading=True,
                                        non_labor=stage["non_labor_cost"], labor=stage["labor_cost"])
                year_items[0].appendRow(stage_items)
                for row in stage["rows"]:
                    items = self.node(f"ครั้งที่ {row['sequence']} — {row['activity_label']}", row["total_cost"],
                                      format_be(date.fromisoformat(row["activity_date"])), row["plot_name"],
                                      details=" / ".join(row["details"]) if row["details"] else row["activity_label"],
                                      non_labor=row["non_labor_cost"], labor=row["labor_cost"])
                    for item in items:
                        item.setData((row["kind"], row["id"]), Qt.ItemDataRole.UserRole)
                    stage_items[0].appendRow(items)
        self.configure_columns()
        self.tree.expandToDepth(1)
        with localcontext() as context:
            context.prec = PRECISION
            total = sum((row["total_cost"] for row in rows), Decimal("0"))
            non_labor = sum((row["non_labor_cost"] for row in rows), Decimal("0"))
            labor = sum((row["labor_cost"] for row in rows), Decimal("0"))
        self.summary.setText(f"{len(rows)} กิจกรรม • รวม {total:,.2f} บาท\nค่าวัสดุ/อื่นๆ {non_labor:,.2f} • ค่าแรง {labor:,.2f} บาท")
        self.empty.setText("เลือกโปรไฟล์เพื่อดูประวัติกิจกรรม" if not self.profile_id else
                           "ยังไม่มีรายการที่ตรงกับตัวกรอง กดล้างตัวกรองเพื่อดูข้อมูลทั้งหมด รวมรายการที่ยังไม่ระบุปี")
        self.empty.setVisible(not rows)
        terms = []
        if self.start.text().strip():
            terms.append("เริ่ม " + self.start.text().strip())
        if self.end.text().strip():
            terms.append("ถึง " + self.end.text().strip())
        if self.material.text().strip():
            terms.append("วัสดุ / ปุ๋ย: " + self.material.text().strip())
        self.filter_note.setText("ผลค้นหาใช้ตัวกรองเพิ่มเติม: " + " • ".join(terms))
        self.filter_note.setVisible(bool(terms))
        self.more_filters.setText("ตัวกรองเพิ่มเติม" + (f" • {len(terms)}" if terms else ""))
        self.error.hide()
        self.update_selection()

    def configure_columns(self):
        for column, width in ((0, 280), (1, 120), (2, 130), (3, 155), (4, 120), (5, 130), (6, 230)):
            self.tree.header().setSectionResizeMode(column, QHeaderView.ResizeMode.Interactive)
            self.tree.header().resizeSection(column, width)

    def node(self, title, total, when="", plot="", heading=False, details="", non_labor=Decimal("0"), labor=Decimal("0")):
        items = [QStandardItem(text) for text in (title, when, plot, f"{non_labor:,.2f}", f"{labor:,.2f}", f"{total:,.2f}", details)]
        items[3].setToolTip("พ่นยา: ค่ายา/วัสดุ • ใส่ปุ๋ย: ค่าปุ๋ย • กิจกรรมทั่วไป: ค่าใช้จ่ายอื่น\nผลต่างปัดเศษอยู่ฝั่งนี้เพื่อให้รวมกับค่าแรงได้เท่ายอดที่บันทึก")
        for column in (3, 4, 5):
            items[column].setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        for item in items:
            item.setEditable(False)
            if not item.toolTip():
                item.setToolTip(item.text())
            if heading:
                font = QFont(item.font())
                font.setBold(True)
                item.setFont(font)
        return items

    def selected(self):
        indexes = self.tree.selectionModel().selectedRows()
        key = indexes[0].data(Qt.ItemDataRole.UserRole) if indexes else None
        return self.lookup.get(tuple(key)) if key else None

    def update_selection(self, *_):
        enabled = self.selected() is not None
        self.details_button.setEnabled(enabled)
        self.edit_button.setEnabled(enabled)
        self.assign_button.setEnabled(enabled)
        self.print_button.setEnabled(bool(self.rows))
        self.ai_export_button.setEnabled(bool(self.rows))

    def export_scope(self):
        scope = " • ".join(combo.currentText() for combo in (self.year, self.stage, self.plot, self.kind))
        for caption, field in (("เริ่ม", self.start), ("ถึง", self.end), ("วัสดุ / ปุ๋ย", self.material)):
            if field.text().strip():
                scope += " • " + caption + " " + field.text().strip()
        return scope

    def export_for_ai(self):
        from app.db.activity_print_repo import load_print_snapshot
        from app.ui_qt.ai_export_dialog import AIExportDialog
        self.search()
        if not self.rows:
            return
        try:
            profile, entries = load_print_snapshot(self.conn, self.profile_id, self.rows, action="ส่งออก")
            dialog = AIExportDialog(profile, entries, self.export_scope(), self)
            try:
                dialog.exec()
            finally:
                dialog.deleteLater()
        except (ValidationError, sqlite3.Error) as error:
            if isinstance(error, sqlite3.Error):
                logging.exception("Cannot read AI export data")
            self.error.setText(str(error) if isinstance(error, ValidationError) else "อ่านข้อมูลส่งออกไม่ได้ กรุณาค้นหาใหม่แล้วลองอีกครั้ง")
            self.error.show()

    def print_activities(self):
        from app.db.activity_print_repo import load_print_snapshot
        from app.ui_qt.activity_print_dialog import ActivityPrintDialog
        self.search()
        if not self.rows:
            return
        try:
            profile, entries = load_print_snapshot(self.conn, self.profile_id, self.rows)
            dialog = ActivityPrintDialog(profile, entries, self.export_scope(), self)
            try:
                dialog.exec()
            finally:
                dialog.deleteLater()
        except (ValidationError, sqlite3.Error) as error:
            if isinstance(error, sqlite3.Error):
                logging.exception("Cannot read activity print data")
            self.error.setText(str(error) if isinstance(error, ValidationError) else "อ่านข้อมูลพิมพ์ไม่ได้ กรุณาค้นหาประวัติใหม่แล้วลองอีกครั้ง")
            self.error.show()

    def selected_record(self):
        row = self.selected()
        if not row:
            return None, None
        try:
            record = spray_repo.get_activity(self.conn, row["id"]) if row["kind"] == "spray" else activity_repo.get_activity(self.conn, row["kind"], row["id"])
        except sqlite3.Error:
            logging.exception("Cannot read selected history record")
            self.error.setText("เปิดกิจกรรมไม่ได้ กรุณาตรวจไฟล์ข้อมูลแล้วค้นหาใหม่")
            self.error.show()
            return row, None
        if record is None or record.data.profile_id != self.profile_id:
            self.error.setText("ไม่พบกิจกรรมในโปรไฟล์นี้ กรุณาค้นหาใหม่")
            self.error.show()
            self.tree.clearSelection()
            return row, None
        return row, record

    def show_details(self, *_):
        row, record = self.selected_record()
        if record is None:
            return
        ActivityDetails(row["kind"], record, self).exec()

    def edit_activity(self):
        from app.ui_qt.activity_editor import ActivityEditor
        row, record = self.selected_record()
        if record is None or record.data.profile_id != self.profile_id:
            self.error.setText("ไม่พบกิจกรรมในโปรไฟล์นี้ กรุณารีเฟรชรายการ")
            self.error.show()
            return
        page = self.app_window.activity_pages[row["kind"]]
        same_record = page.editing_id == record.id
        if same_record and not page.confirm_discard("แก้ไขกิจกรรมจากประวัติ"):
            return
        try:
            editor = ActivityEditor(self.conn, self.app_window, row["kind"], self.profile_id, record.id, self)
            if editor.exec() == QDialog.DialogCode.Accepted:
                if same_record:
                    page.load_activity(record.id, discard_checked=True)
                self.refresh()
                self.select_activity(row["kind"], record.id)
        except (ValidationError, sqlite3.Error) as error:
            if isinstance(error, sqlite3.Error):
                logging.exception("Cannot edit activity from history")
            self.error.setText(str(error) if isinstance(error, ValidationError) else "เปิดกิจกรรมไม่ได้ กรุณาตรวจไฟล์ข้อมูลแล้วลองใหม่")
            self.error.show()

    def select_activity(self, kind, activity_id):
        for year in range(self.model.rowCount()):
            year_item = self.model.item(year)
            for stage in range(year_item.rowCount()):
                stage_item = year_item.child(stage)
                for row in range(stage_item.rowCount()):
                    item = stage_item.child(row)
                    key = item.data(Qt.ItemDataRole.UserRole)
                    if key and tuple(key) == (kind, activity_id):
                        self.tree.setCurrentIndex(item.index())
                        self.tree.scrollTo(item.index())
                        return

    def assign(self):
        row, record = self.selected_record()
        if record is None:
            return
        editor = JournalEditor(self.conn, self.profile_id, record.data, self)
        if editor.exec() == QDialog.DialogCode.Accepted:
            try:
                journal_repo.assign_activity(self.conn, row["kind"], self.profile_id, row["id"], editor.context_result,
                                              expected=record.data.journal)
            except (ValidationError, sqlite3.Error) as error:
                if isinstance(error, sqlite3.Error):
                    logging.exception("Cannot update journal context")
                self.error.setText(str(error) if isinstance(error, ValidationError) else "บันทึกปีหรือระยะไม่ได้ กรุณาตรวจไฟล์ข้อมูลแล้วลองใหม่")
                self.error.show()
                return
            self.refresh()
