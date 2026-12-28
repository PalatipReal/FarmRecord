"""ดูย้อนหลังและสรุปรอบ/ระยะ รวมกิจกรรมร่วมหนึ่งครั้ง ไม่แบ่งต้นทุนโดยเดา"""
import logging
import sqlite3
from datetime import date
from decimal import Decimal, localcontext

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog, QGridLayout, QHBoxLayout, QHeaderView, QPushButton,
    QScrollArea, QStackedWidget, QTextEdit, QVBoxLayout, QWidget,
)

from app.core.calculations import PRECISION
from app.core.production import describe_tags, summarize_production
from app.core.thaidate import format_be, parse_be
from app.core.validate import ValidationError, plain_decimal
from app.db import activity_repo, history_repo, production_repo, repo, spray_repo
from app.ui_qt.forms import text_field
from app.ui_qt.production_widgets import ContextEditor, searchable_combo, combo_id
from app.ui_qt.widgets import DecimalTableModel, label, table_view


def detail_text(kind, record):
    data = record.data
    lines = [f"วันที่: {format_be(data.activity_date)}", f"โปรไฟล์: {record.profile_name}",
             f"แปลง: {record.plot_name}", "", describe_tags(data.production), ""]
    if kind == "spray":
        lines.append(f"น้ำรวม: {plain_decimal(data.water_liters)} ลิตร")
        for item in data.items:
            result = item.calculation.calculate(data.water_liters)
            lines.append(f"• {item.name}: {plain_decimal(result.quantity)} {item.unit} / {result.display_cost:,.2f} บาท")
    elif kind == "fertilizer":
        for item in data.items:
            result = item.calculate()
            lines.append(f"• {item.name} {item.formula}: {item.target.crop_name} {item.tree_count:,} ต้น / {plain_decimal(result.quantity)} กก. / {result.display_cost:,.2f} บาท")
    else:
        lines += ["กิจกรรม: " + data.activity_name, f"ค่าแรง: {data.labor_cost:,.2f} บาท", f"ค่าใช้จ่ายอื่น: {data.other_cost:,.2f} บาท"]
    lines += ["", f"ต้นทุนรวม: {record.total_cost:,.2f} บาท", "หมายเหตุ: " + (data.note or "—")]
    return "\n".join(lines)


class ProductionHistory(QWidget):
    def __init__(self, conn, app_window):
        super().__init__(app_window)
        self.conn, self.app_window = conn, app_window
        self.profile_id = None
        self.rows = []
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 24, 24, 16)
        layout.setSpacing(8)
        heading = QHBoxLayout()
        heading.addWidget(label("ดูย้อนหลังตามรอบและระยะ", "title"), 1)
        choose = QPushButton("เลือกโปรไฟล์…")
        choose.clicked.connect(app_window.choose_profile)
        heading.addWidget(choose)
        layout.addLayout(heading)
        self.profile_label = label("", "banner")
        layout.addWidget(self.profile_label)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setMinimumHeight(90)
        scroll.setMaximumHeight(210)
        box = QWidget()
        grid = QGridLayout(box)
        grid.setContentsMargins(0, 0, 6, 0)
        grid.setHorizontalSpacing(12)
        grid.setVerticalSpacing(8)
        self.start = text_field("", "วันเริ่มค้นหา พ.ศ.")
        self.end = text_field("", "วันสิ้นสุดค้นหา พ.ศ.")
        self.start.setPlaceholderText("เว้นว่าง = ทุกวันที่")
        self.end.setPlaceholderText("เว้นว่าง = ทุกวันที่")
        self.plot = searchable_combo("กรองแปลง")
        self.crop = searchable_combo("กรองชนิดพืช")
        self.cycle = searchable_combo("กรองรอบการผลิต")
        self.phase = searchable_combo("กรองระยะ")
        self.kind = searchable_combo("กรองประเภทกิจกรรม")
        self.material = text_field("", "ค้นหาวัสดุหรือปุ๋ยในประวัติ")
        self.material.setPlaceholderText("ชื่อวัสดุ / ปุ๋ยบางส่วน")
        for row, pairs in enumerate(((("เริ่ม พ.ศ.", self.start), ("ถึง พ.ศ.", self.end)),
                                     (("แปลง", self.plot), ("พืช", self.crop)),
                                     (("รอบ", self.cycle), ("ระยะ", self.phase)),
                                     (("กิจกรรม", self.kind), ("วัสดุ / ปุ๋ย", self.material)))):
            for column, (caption, widget) in enumerate(pairs):
                caption_label = label(caption)
                caption_label.setBuddy(widget)
                grid.addWidget(caption_label, row, column * 2)
                grid.addWidget(widget, row, column * 2 + 1)
        buttons = QHBoxLayout()
        search = QPushButton("ค้นหา")
        search.setProperty("role", "primary")
        search.clicked.connect(self.search)
        clear = QPushButton("ล้างตัวกรอง")
        clear.clicked.connect(self.reset_filters)
        buttons.addWidget(search)
        buttons.addWidget(clear)
        buttons.addStretch()
        grid.setColumnStretch(1, 1)
        grid.setColumnStretch(3, 1)
        scroll.setWidget(box)
        layout.addWidget(scroll)
        layout.addLayout(buttons)
        self.views = QStackedWidget()
        self.model = DecimalTableModel(["วันที่ พ.ศ.", "แปลง", "กิจกรรม", "รอบ / ระยะ", "ต้นทุน (บาท)"], self)
        self.table, self.proxy = table_view(self.model, self)
        self.table.setMinimumHeight(120)
        self.table.setSortingEnabled(False)
        self.proxy.sort(-1)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        for column, width in enumerate((120, 150, 130, 320, 140)):
            self.table.horizontalHeader().resizeSection(column, width)
        self.table.horizontalHeader().setStretchLastSection(True)
        self.views.addWidget(self.table)
        self.group_model = DecimalTableModel(["รอบ / ระยะ หรือกิจกรรมร่วม", "จำนวนกิจกรรม", "ต้นทุน (บาท)"], self)
        self.group_table, self.group_proxy = table_view(self.group_model, self)
        self.group_table.setMinimumHeight(120)
        self.group_table.setSortingEnabled(False)
        self.group_proxy.sort(-1)
        self.group_table.setWordWrap(True)
        self.group_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.group_table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        self.group_table.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        self.views.addWidget(self.group_table)
        layout.addWidget(self.views, 1)
        self.total_label = label("", "heading")
        layout.addWidget(self.total_label)
        notice = label("กิจกรรมร่วมนับต้นทุนครั้งเดียว • ยังไม่แบ่งต้นทุนให้แต่ละพืช", "muted")
        notice.setToolTip("การกรองรอบแสดงกิจกรรมที่เกี่ยวข้อง รวมต้นทุนกิจกรรมร่วมเต็มจำนวนครั้งเดียว รายงานสรุปจะแยกกิจกรรมร่วมออกจากกิจกรรมของรอบเดียว")
        layout.addWidget(notice)
        self.error = label("", "error")
        self.error.hide()
        layout.addWidget(self.error)
        actions = QHBoxLayout()
        self.list_button = QPushButton("รายการ")
        self.list_button.setCheckable(True)
        self.list_button.clicked.connect(lambda: self.show_summary(False))
        self.group_button = QPushButton("สรุปตามรอบ / ระยะ")
        self.group_button.setCheckable(True)
        self.group_button.clicked.connect(lambda: self.show_summary(True))
        actions.addWidget(self.list_button)
        actions.addWidget(self.group_button)
        actions.addStretch()
        self.details_button = QPushButton("ดูรายละเอียด")
        self.details_button.clicked.connect(self.show_details)
        self.assign_button = QPushButton("จัดรอบ / ระยะย้อนหลัง…")
        self.assign_button.clicked.connect(self.assign)
        actions.addWidget(self.details_button)
        actions.addWidget(self.assign_button)
        layout.addLayout(actions)
        self.table.selectionModel().selectionChanged.connect(self.update_selection)
        self.table.activated.connect(self.show_details)
        self.material.returnPressed.connect(self.search)
        self.reset_filters()
        self.show_summary(False)

    def fill_combo(self, combo, first, options, unknown=None):
        current = combo.currentData()
        combo.clear()
        combo.addItem(first, None)
        if unknown:
            combo.addItem(unknown, 0)
        for value, text in options:
            combo.addItem(text, value)
        combo.setCurrentIndex(max(0, combo.findData(current)))

    def refresh_options(self):
        options = history_repo.list_filter_options(self.conn, self.profile_id) if self.profile_id else {"plots": [], "activities": []}
        cycles = production_repo.list_cycles(self.conn, self.profile_id) if self.profile_id else []
        self.fill_combo(self.plot, "ทุกแปลง", options["plots"])
        self.fill_combo(self.kind, "ทุกประเภท", [(key, text) for key, text in options["activities"] if key != "all"])
        self.fill_combo(self.cycle, "ทุกรอบ", [(r["id"], f'{r["name"]} • {r["plot_name"]} / {r["crop_name"]}') for r in cycles], "ยังไม่ระบุรอบ")
        self.fill_combo(self.phase, "ทุกระยะ", [(r["id"], r["name"]) for r in production_repo.list_phases(self.conn, True)], "ยังไม่ระบุระยะ")
        crops = {r["crop_name"] for r in cycles}
        self.fill_combo(self.crop, "ทุกพืช", [(name, name) for name in sorted(crops)])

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
        self.refresh_options()
        for combo in (self.plot, self.crop, self.cycle, self.phase, self.kind):
            combo.setCurrentIndex(0)
        self.search()

    def refresh(self):
        self.refresh_options()
        self.search()

    def search(self):
        try:
            start = parse_be(self.start.text(), "วันเริ่มค้นหา", allow_blank=True) or date(1857, 1, 1)
            end = parse_be(self.end.text(), "วันสิ้นสุดค้นหา", allow_blank=True) or date(2157, 12, 31)
            plot, cycle, phase, crop, kind = (combo_id(c) for c in (self.plot, self.cycle, self.phase, self.crop, self.kind))
            rows = history_repo.search_history(self.conn, self.profile_id, start, end, plot, kind or "all",
                                                self.material.text(), cycle, phase, crop or "") if self.profile_id else []
        except (ValidationError, ValueError) as error:
            self.error.setText(str(error))
            self.error.show()
            return
        self.rows = rows
        self.model.replace([(format_be(date.fromisoformat(r["activity_date"])), r["plot_name"], r["activity_label"],
                             describe_tags(r["production"]).replace("\n", " | "), r["total_cost"]) for r in rows])
        groups = summarize_production(rows)
        self.group_model.replace([(g["label"], g["count"], g["total_cost"]) for g in groups])
        self.group_table.resizeRowsToContents()
        with localcontext() as context:
            context.prec = PRECISION
            total = sum((r["total_cost"] for r in rows), Decimal("0"))
        self.total_label.setText(f"{len(rows)} กิจกรรม • รวม {total:,.2f} บาท")
        self.error.hide()
        self.update_selection()

    def show_summary(self, summary):
        self.views.setCurrentIndex(1 if summary else 0)
        if summary:
            self.group_table.resizeRowsToContents()
        self.list_button.setChecked(not summary)
        self.group_button.setChecked(summary)
        self.update_selection()

    def selected(self):
        selected = self.table.selectionModel().selectedRows()
        return self.rows[self.proxy.mapToSource(selected[0]).row()] if selected else None

    def update_selection(self, *_):
        enabled = self.selected() is not None and self.views.currentIndex() == 0
        self.details_button.setEnabled(enabled)
        self.assign_button.setEnabled(enabled)

    def get_selected_record(self):
        row = self.selected()
        record = (spray_repo.get_activity(self.conn, row["id"]) if row["kind"] == "spray" else
                  activity_repo.get_activity(self.conn, row["kind"], row["id"])) if row else None
        return row, record

    def show_details(self, *_):
        row, record = self.get_selected_record()
        if record is None:
            return
        dialog = QDialog(self)
        dialog.setWindowTitle("รายละเอียดกิจกรรม")
        dialog.resize(720, 600)
        layout = QVBoxLayout(dialog)
        text = QTextEdit()
        text.setReadOnly(True)
        text.setPlainText(detail_text(row["kind"], record))
        layout.addWidget(text)
        close = QPushButton("ปิด")
        close.clicked.connect(dialog.accept)
        layout.addWidget(close)
        dialog.exec()

    def assign(self):
        row, record = self.get_selected_record()
        if record is None:
            return
        data = record.data
        if row["kind"] == "spray":
            crops = {t.crop_name for t in data.targets}
        elif row["kind"] == "fertilizer":
            crops = {i.target.crop_name for i in data.items}
        else:
            plot = repo.get_plot(self.conn, data.plot_id)
            crops = {c.crop_name for c in plot.data.crops} if plot else set()
        editor = ContextEditor(self.conn, self.profile_id, data.plot_id, crops, data.production or (), self,
                               include_unassigned=row["kind"] != "general", activity_data=data)
        if editor.exec() == QDialog.DialogCode.Accepted:
            try:
                production_repo.assign_activity(self.conn, row["kind"], self.profile_id, row["id"], editor.tags_result)
            except (ValidationError, sqlite3.Error) as error:
                if isinstance(error, sqlite3.Error):
                    logging.exception("Cannot assign production context")
                self.error.setText(str(error) if isinstance(error, ValidationError) else "จัดรอบไม่ได้ กรุณาตรวจไฟล์ข้อมูลแล้วลองใหม่")
                self.error.show()
                return
            self.refresh()
