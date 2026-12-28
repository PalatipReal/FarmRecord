"""บันทึกพ่นยา Qt; ใช้สูตรและ snapshot จาก core/repository เดิม"""
import logging
import sqlite3
from dataclasses import replace
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal

from PySide6.QtCore import QSignalBlocker, Qt, Signal
from PySide6.QtWidgets import (
    QDialog, QGridLayout, QHBoxLayout, QHeaderView, QListWidget, QListWidgetItem,
    QPlainTextEdit, QPushButton, QScrollArea, QStackedWidget, QVBoxLayout, QWidget,
)

from app.core.calculations import calculate_spray, include_labor, spray_labor_cost, split_activity_costs
from app.core.plots import MATURITY_LABELS
from app.core.journal import JournalContext, read_journal, describe_journal
from app.core.spraying import SprayActivity, SprayItem
from app.core.thaidate import format_be, parse_be
from app.core.validate import ValidationError, parse_decimal, plain_decimal
from app.db import repo, spray_repo, spray_labor_repo
from app.ui_qt.activity_pickers import MaterialPicker, PlotPicker
from app.ui_qt.activity_navigation import activity_kind_bar, hide_layout_widgets
from app.ui_qt.forms import confirm, text_field
from app.ui_qt.journal_fields import JournalFields
from app.ui_qt.diagnostics import record_feedback
from app.ui_qt.widgets import DecimalTableModel, label, table_view


def today_be():
    return format_be(datetime.now(timezone(timedelta(hours=7))).date())


class SprayPage(QWidget):
    activity_saved = Signal(int)
    cancel_edit = Signal()

    def __init__(self, conn, app_window, editor=False):
        super().__init__(app_window)
        self.editor = editor
        self.conn = conn
        self.app_window = app_window
        self.profile_id = None
        self.plot_id = None
        self.editing_id = None
        self.editing_plot_id = None
        self.items = []
        self.saved_rows = []
        self.result = None
        self._baseline = None
        self._quantity_mid = None
        self._quantity_baseline = ""
        self._price_mid = None
        self._price_baseline = ""
        self._price_updates = set()
        self._reuse_keys = set()
        self._target_review_required = False
        self._loaded_journal = JournalContext()
        self._baseline_rate = ""
        self._build()
        self.reset_form()

    def _build(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 24, 24, 16)
        layout.setSpacing(12)
        title = QHBoxLayout()
        title.addWidget(label("บันทึกกิจกรรม", "title"), 1)
        self.profile_button = QPushButton("เลือกโปรไฟล์…")
        self.profile_button.clicked.connect(self.app_window.choose_profile)
        title.addWidget(self.profile_button)
        layout.addLayout(title)
        self.profile_label = label("", "banner")
        layout.addWidget(self.profile_label)
        kinds = activity_kind_bar(self.app_window, "spray")
        layout.addLayout(kinds)
        views = QHBoxLayout()
        self.view_buttons = {}
        for key, caption in (("form", "กรอกกิจกรรม"), ("saved", "รายการที่บันทึก")):
            button = QPushButton(caption)
            button.setCheckable(True)
            button.clicked.connect(lambda _checked, name=key: self.show_view(name))
            self.view_buttons[key] = button
            views.addWidget(button)
        views.addStretch()
        self.new_button = QPushButton("เริ่มรายการใหม่")
        self.new_button.clicked.connect(self.new)
        views.addWidget(self.new_button)
        layout.addLayout(views)
        self.status_label = label("กิจกรรมใหม่", "muted")
        layout.addWidget(self.status_label)
        self.views = QStackedWidget()
        self.form_page = QWidget()
        form_outer = QVBoxLayout(self.form_page)
        form_outer.setContentsMargins(0, 0, 0, 0)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        content = QWidget()
        body = QVBoxLayout(content)
        body.setContentsMargins(0, 0, 6, 0)
        body.setSpacing(12)
        scroll.setWidget(content)
        form_outer.addWidget(scroll, 1)
        form = QGridLayout()
        form.setVerticalSpacing(12)
        form.setHorizontalSpacing(12)
        form.setColumnStretch(1, 1)
        form.setColumnStretch(3, 1)
        self.date = text_field(today_be(), "วันที่พ่นยา พ.ศ.")
        self.date.setPlaceholderText("วว/ดด/ปปปป พ.ศ.")
        date_label = label("วันที่ พ.ศ. *")
        date_label.setBuddy(self.date)
        form.addWidget(date_label, 0, 0)
        form.addWidget(self.date, 0, 1)
        plot_bar = QWidget()
        plot_layout = QHBoxLayout(plot_bar)
        plot_layout.setContentsMargins(0, 0, 0, 0)
        self.plot_label = label("ยังไม่เลือกแปลง")
        plot_layout.addWidget(self.plot_label, 1)
        self.choose_plot_button = QPushButton("เลือกแปลง…")
        self.choose_plot_button.clicked.connect(self.choose_plot)
        plot_layout.addWidget(self.choose_plot_button)
        form.addWidget(label("แปลง *"), 1, 0)
        form.addWidget(plot_bar, 1, 1)
        self.water = text_field("", "น้ำรวม ลิตร")
        self.water.setPlaceholderText("ปริมาตรน้ำทั้งหมด เช่น 200")
        water_label = label("น้ำรวม (ลิตร) *")
        water_label.setBuddy(self.water)
        form.addWidget(water_label, 0, 2)
        form.addWidget(self.water, 0, 3)
        self.journal = JournalFields(self.conn, self)
        form.addWidget(label("ปีบันทึก / ระยะ"), 2, 0)
        form.addWidget(self.journal, 2, 1, 1, 3)
        self.labor = text_field("0", "ค่าแรงพ่นยา บาท")
        self.labor.setMinimumWidth(110)
        self.labor.setAlignment(Qt.AlignmentFlag.AlignRight)
        self.labor_rate = text_field("", "ค่าแรงพ่นยาต่อลิตร บาท")
        self.labor_rate.setPlaceholderText("ไม่ระบุ")
        self.labor_rate.setMinimumWidth(60)
        self.labor_rate.setMaximumWidth(100)
        self.labor_rate.setToolTip("กรอกบาทต่อลิตรเพื่อคำนวณจากน้ำรวม เว้นว่างเพื่อกรอกค่าแรงรวมเอง จำอัตราแยกโปรไฟล์หลังบันทึกสำเร็จ")
        labor_bar = QWidget()
        labor_layout = QHBoxLayout(labor_bar)
        labor_layout.setContentsMargins(0, 0, 0, 0)
        labor_layout.setSpacing(6)
        labor_layout.addWidget(self.labor_rate)
        rate_unit = label("บาท/ลิตร")
        rate_unit.setWordWrap(False)
        labor_layout.addWidget(rate_unit)
        labor_layout.addWidget(self.labor, 1)
        labor_layout.addWidget(label("บาท"))
        self.labor.setPlaceholderText("รอน้ำรวม")
        self.labor.setToolTip("ค่าแรงรวม: คำนวณจากน้ำ × บาทต่อลิตร ถ้าต้องการกรอกเองให้ล้างช่องบาทต่อลิตร")
        labor_label = label("ค่าแรง")
        labor_label.setBuddy(self.labor_rate)
        form.addWidget(labor_label, 1, 2)
        form.addWidget(labor_bar, 1, 3)
        QWidget.setTabOrder(self.date, self.choose_plot_button)
        QWidget.setTabOrder(self.choose_plot_button, self.water)
        QWidget.setTabOrder(self.water, self.labor_rate)
        QWidget.setTabOrder(self.labor_rate, self.labor)
        QWidget.setTabOrder(self.labor, self.journal.year)
        body.addLayout(form)
        targets_bar = QHBoxLayout()
        targets_bar.addWidget(label("กลุ่มพืชและช่วงวัยที่พ่น *", "heading"), 1)
        select_all = QPushButton("เลือกทั้งหมด")
        select_all.clicked.connect(lambda: self.check_targets(True))
        targets_bar.addWidget(select_all)
        body.addLayout(targets_bar)
        self.targets = QListWidget()
        self.targets.setAccessibleName("กลุ่มพืชและช่วงวัยที่พ่น")
        self.targets.setMinimumHeight(90)
        self.targets.setMaximumHeight(145)
        self.targets.itemChanged.connect(self.target_changed)
        body.addWidget(self.targets)
        material_bar = QHBoxLayout()
        self.material_heading = label("วัสดุในส่วนผสม *", "heading")
        material_bar.addWidget(self.material_heading, 1)
        self.add_button = QPushButton("เพิ่มวัสดุ…")
        self.add_button.setProperty("role", "primary")
        self.add_button.clicked.connect(self.choose_material)
        material_bar.addWidget(self.add_button)
        refresh = QPushButton("รีเฟรชข้อมูล")
        refresh.clicked.connect(self.refresh_choices)
        material_bar.addWidget(refresh)
        body.addLayout(material_bar)
        self.item_model = DecimalTableModel(["วัสดุ", "ประเภท", "อัตราใช้", "ปริมาณ", "หน่วย", "โหมด", "บาท/หน่วย", "ต้นทุน"], self)
        self.item_table, self.item_proxy = self._table(self.item_model, [170, 160, 130, 100, 60, 100, 100, 110])
        self.item_table.setAccessibleName("ส่วนผสมพ่นยา")
        self.item_table.selectionModel().selectionChanged.connect(self.item_selection_changed)
        body.addWidget(self.item_table)
        self.selected_material_label = label("เลือกวัสดุในตารางเพื่อแก้ปริมาณหรือราคา", "muted")
        body.addWidget(self.selected_material_label)
        quantity_row = QHBoxLayout()
        quantity_row.addWidget(label("ปริมาณจริง"))
        self.quantity = text_field("", "ปริมาณวัสดุที่แก้เอง")
        self.quantity.setMaximumWidth(150)
        self.quantity.returnPressed.connect(self.apply_quantity)
        quantity_row.addWidget(self.quantity)
        self.quantity_unit = label("")
        quantity_row.addWidget(self.quantity_unit)
        self.apply_button = QPushButton("ใช้ค่าที่แก้เอง")
        self.apply_button.clicked.connect(self.apply_quantity)
        quantity_row.addWidget(self.apply_button)
        self.auto_button = QPushButton("คืนอัตโนมัติ")
        self.auto_button.clicked.connect(self.reset_quantity)
        quantity_row.addWidget(self.auto_button)
        self.remove_button = QPushButton("เอาวัสดุออก")
        self.remove_button.clicked.connect(self.remove_item)
        quantity_row.addWidget(self.remove_button)
        body.addLayout(quantity_row)
        price_row = QHBoxLayout()
        price_label = label("ราคาต่อบรรจุภัณฑ์")
        self.price = text_field("", "ราคาวัสดุต่อบรรจุภัณฑ์ บาท")
        self.price.setMaximumWidth(150)
        price_label.setBuddy(self.price)
        price_row.addWidget(price_label)
        price_row.addWidget(self.price)
        price_row.addWidget(label("บาท"))
        self.price.textEdited.connect(self.price_edited)
        price_row.addStretch()
        body.addLayout(price_row)
        body.addWidget(label("อัปเดตราคาทะเบียนเมื่อบันทึกพ่นยา • กิจกรรมอื่นที่บันทึกแล้วคงราคาเดิม", "muted"))
        body.addWidget(label("หมายเหตุ"))
        self.note = QPlainTextEdit()
        self.note.setAccessibleName("หมายเหตุกิจกรรมพ่นยา")
        self.note.setFixedHeight(80)
        body.addWidget(self.note)
        self.cost_summary = label("", "muted")
        form_outer.addWidget(self.cost_summary)
        footer = QHBoxLayout()
        self.total_label = label("รวม — บาท", "heading")
        footer.addWidget(self.total_label, 1)
        self.reuse_button = QPushButton("ใช้ชุดนี้กับแปลงอื่น")
        self.reuse_button.clicked.connect(self.reuse_recipe)
        footer.addWidget(self.reuse_button)
        if self.editor:
            cancel = QPushButton("ยกเลิก")
            cancel.clicked.connect(self.cancel_edit.emit)
            footer.addWidget(cancel)
        self.save_button = QPushButton("บันทึกพ่นยา")
        self.save_button.setProperty("role", "primary")
        self.save_button.clicked.connect(self.save)
        footer.addWidget(self.save_button)
        form_outer.addLayout(footer)
        self.views.addWidget(self.form_page)
        self._build_saved()
        layout.addWidget(self.views, 1)
        self.error_label = label("", "error")
        self.error_label.hide()
        layout.addWidget(self.error_label)
        path = label("ไฟล์ข้อมูล: " + str(self.app_window.db_path), "muted")
        path.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        layout.addWidget(path)
        self.water.textChanged.connect(self.recalculate)
        self.labor_rate.textChanged.connect(self.recalculate)
        self.labor.textChanged.connect(self.recalculate)
        if self.editor:
            for row in (title, kinds, views):
                hide_layout_widgets(row)
            for widget in (path, self.reuse_button, self.choose_plot_button):
                widget.hide()
        self.show_view("form")

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if hasattr(self, "item_table"):
            self.update_mixture_height()

    def update_mixture_height(self):
        # จอใหญ่เห็นส่วนผสมได้ 8 แถว จอปกติ 6 แถว และหน้าต่างเล็ก 4 แถว
        # คงความสูงแถว/ตัวอักษรเดิม และปล่อยฟอร์มเลื่อนได้เมื่อพื้นที่ไม่พอ
        capacity = 8 if self.height() >= 900 else 6 if self.height() >= 720 else 4
        rows = min(capacity, max(4, len(self.items)))
        height = (self.item_table.horizontalHeader().sizeHint().height()
                  + rows * self.item_table.verticalHeader().defaultSectionSize()
                  + self.item_table.horizontalScrollBar().sizeHint().height()
                  + 2 * self.item_table.frameWidth())
        if self.item_table.minimumHeight() != height or self.item_table.maximumHeight() != height:
            self.item_table.setFixedHeight(height)

    def _table(self, model, widths):
        table, proxy = table_view(model, self)
        table.setSortingEnabled(False)
        proxy.sort(-1)
        table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        for column, width in enumerate(widths):
            table.horizontalHeader().resizeSection(column, width)
        table.horizontalHeader().setStretchLastSection(True)
        return table, proxy

    def _build_saved(self):
        self.saved_page = QWidget()
        layout = QVBoxLayout(self.saved_page)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(label("100 กิจกรรมล่าสุดของโปรไฟล์นี้ เลือกแถวเพื่อเปิดแก้ไข", "muted"))
        self.saved_model = DecimalTableModel(["เลขกิจกรรม", "วันที่ พ.ศ.", "แปลง", "น้ำ (ลิตร)", "ต้นทุน (บาท)", "ปีบันทึก", "ระยะ"], self)
        self.saved_table, self.saved_proxy = self._table(self.saved_model, [80, 110, 150, 90, 115, 85, 200])
        self.saved_table.setAccessibleName("กิจกรรมพ่นยาที่บันทึก")
        self.saved_table.activated.connect(self.open_selected)
        self.saved_table.selectionModel().selectionChanged.connect(self.saved_selection_changed)
        layout.addWidget(self.saved_table, 1)
        self.saved_summary = label("", "muted")
        layout.addWidget(self.saved_summary)
        self.saved_context_label = label("", "muted")
        layout.addWidget(self.saved_context_label)
        row = QHBoxLayout()
        self.open_button = QPushButton("เปิดแก้ไขกิจกรรม")
        self.open_button.clicked.connect(self.open_selected)
        row.addWidget(self.open_button)
        refresh = QPushButton("รีเฟรชรายการ")
        refresh.clicked.connect(self.refresh_saved)
        row.addWidget(refresh)
        row.addStretch()
        self.delete_button = QPushButton("ลบกิจกรรม…")
        self.delete_button.setProperty("role", "danger")
        self.delete_button.clicked.connect(self.delete_selected)
        row.addWidget(self.delete_button)
        layout.addLayout(row)
        self.views.addWidget(self.saved_page)

    def show_view(self, name):
        self.views.setCurrentWidget(self.form_page if name == "form" else self.saved_page)
        for key, button in self.view_buttons.items():
            button.setChecked(key == name)
        if name == "saved":
            self.refresh_saved()

    def selected_targets(self):
        return tuple(self.targets.item(i).data(Qt.ItemDataRole.UserRole) for i in range(self.targets.count())
                     if self.targets.item(i).checkState() == Qt.CheckState.Checked)

    def target_keys(self):
        return {(t.crop_name, t.maturity) for t in self.selected_targets()}

    def set_targets(self, targets, keys=(), all_selected=False):
        with QSignalBlocker(self.targets):
            self.targets.clear()
            for target in targets:
                item = QListWidgetItem(f"{target.crop_name} • {MATURITY_LABELS[target.maturity]} • {target.tree_count:,} ต้น")
                item.setData(Qt.ItemDataRole.UserRole, target)
                item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                item.setCheckState(Qt.CheckState.Checked if all_selected or (target.crop_name, target.maturity) in keys else Qt.CheckState.Unchecked)
                self.targets.addItem(item)
            self.targets.setFixedHeight(min(150, max(72, self.targets.count() * 32 + 4)))

    def check_targets(self, selected):
        self._target_review_required = False
        for i in range(self.targets.count()):
            self.targets.item(i).setCheckState(Qt.CheckState.Checked if selected else Qt.CheckState.Unchecked)

    def target_changed(self, *_):
        self._target_review_required = False

    def snapshot(self):
        return (self.profile_id, self.plot_id, self.editing_id, self.date.text(), self.water.text(),
                self.note.toPlainText(), self.labor.text(), tuple(self.items), tuple((t.crop_name, t.maturity, t.tree_count) for t in self.selected_targets()),
                self.journal.snapshot(),
                (self._quantity_mid, self.quantity.text()) if self.quantity_pending() else None,
                self.labor_rate.text(), tuple(sorted(self._price_updates)),
                (self._price_mid, self.price.text()) if self.price_pending() else None)

    @property
    def dirty(self):
        return self._baseline is not None and self.snapshot() != self._baseline

    def show_error(self, error):
        self.error_label.setText(str(error))
        self.error_label.show()
        record_feedback(self, "บันทึกพ่นยา", error)

    def confirm_discard(self, title="ละทิ้งแบบร่างพ่นยา"):
        return not self.dirty or confirm(self, title, "มีแบบร่างพ่นยาที่ยังไม่บันทึก ต้องการละทิ้งข้อมูลที่แก้ไขหรือไม่?", "ละทิ้งแบบร่าง")

    def reset_form(self):
        self.editing_id = self.editing_plot_id = None
        self.items = []
        self.clear_price_edits()
        self._reuse_keys = set()
        self._loaded_journal = JournalContext()
        self._target_review_required = False
        self._quantity_mid = None
        self._quantity_baseline = ""
        self.quantity.clear()
        self.date.setText(today_be())
        self.water.clear()
        self.labor.setText("0")
        self.load_default_labor_rate()
        self.note.clear()
        plots = repo.list_plots(self.conn, self.profile_id) if self.profile_id else []
        self.plot_id = plots[0].id if plots else None
        self.journal.load_default(self.profile_id, int(today_be()[-4:]))
        self.set_targets(plots[0].data.crops if plots else [])
        self.status_label.setText("กิจกรรมใหม่")
        self.refresh_choices()
        self.recalculate()
        self.error_label.hide()
        self._baseline = self.snapshot()
        self._baseline_rate = self.labor_rate.text().strip()
        self.refresh_saved()

    def new(self):
        if self.confirm_discard("เริ่มรายการพ่นยาใหม่"):
            self.reset_form()
            self.show_view("form")

    def profile_changed(self, profile_id):
        if self.profile_id != profile_id:
            self.profile_id = profile_id
            self.reset_form()
            self.refresh_saved()
        else:
            self.refresh_choices()

    def refresh_choices(self):
        profile = repo.get_profile(self.conn, self.profile_id) if self.profile_id else None
        self.profile_label.setText("โปรไฟล์: " + (profile["name"] + (" (ปิดใช้งาน)" if not profile["active"] else "") if profile else "ยังไม่มีโปรไฟล์ กรุณาเลือกหรือเพิ่มโปรไฟล์"))
        self.choose_plot_button.setEnabled(profile is not None)
        self.add_button.setEnabled(profile is not None)
        self.save_button.setEnabled(bool(profile and profile["active"]))
        record = repo.get_plot(self.conn, self.plot_id) if self.plot_id else None
        self.plot_label.setText(record.data.name + (" (ปิดใช้งาน)" if not record.active else "") if record else "ยังไม่เลือกแปลง")
        self.refresh_new_targets(record)

    def refresh_new_targets(self, record=None):
        if self.editing_id is not None or self.plot_id is None:
            return
        record = record or repo.get_plot(self.conn, self.plot_id)
        if record is None or record.profile_id != self.profile_id:
            return
        old = [self.targets.item(i).data(Qt.ItemDataRole.UserRole) for i in range(self.targets.count())]
        if old != record.data.crops:
            keys = self.target_keys()
            current = {(c.crop_name, c.maturity) for c in record.data.crops}
            if not keys <= current:
                self._target_review_required = True
            self.set_targets(record.data.crops, keys)

    def choose_plot(self):
        picker = PlotPicker(self.conn, self.profile_id, self.plot_id, self)
        if picker.exec() == QDialog.DialogCode.Accepted:
            self.change_plot(picker.selected_id)

    def change_plot(self, plot_id):
        record = repo.get_plot(self.conn, plot_id)
        if not record or not record.active or record.profile_id != self.profile_id:
            self.show_error("แปลงนี้ถูกลบหรือปิดใช้งาน กรุณาเลือกแปลงใหม่")
            return False
        keys = self._reuse_keys or self.target_keys()
        reusing_saved = self.editing_id is not None and plot_id != self.editing_plot_id
        if reusing_saved:
            try:
                items = self.repriced_items()
            except ValidationError as error:
                self.show_error(error)
                return False
            self.clear_price_edits()
            self.items = items
            self.editing_id = self.editing_plot_id = None
            self.status_label.setText("กิจกรรมใหม่จากชุดเดิม • ใช้ราคาทะเบียนปัจจุบัน")
        self.plot_id = plot_id
        self._reuse_keys = set()
        self._target_review_required = False
        self.set_targets(record.data.crops, keys)
        if reusing_saved:
            self.journal.load_default(self.profile_id, int(today_be()[-4:]))
            if not self.labor_rate.text().strip():
                self.load_default_labor_rate()
        self.refresh_choices()
        self.recalculate()
        self.error_label.hide()
        return True

    def repriced_items(self):
        return [item.reuse_with_material(repo.get_material(self.conn, item.material_id)) for item in self.items]

    def reuse_recipe(self):
        if not self.items:
            self.show_error("เพิ่มวัสดุหรือเปิดกิจกรรมเดิมก่อนใช้ชุดนี้")
            return False
        try:
            items = self.repriced_items()
        except ValidationError as error:
            self.show_error(error)
            return False
        self.clear_price_edits()
        self.items = items
        self._reuse_keys = self.target_keys()
        self.editing_id = self.editing_plot_id = self.plot_id = None
        self.journal.load_default(self.profile_id, int(today_be()[-4:]))
        if not self.labor_rate.text().strip():
            self.load_default_labor_rate()
        self.set_targets([])
        self.status_label.setText("กิจกรรมใหม่จากชุดเดิม • เลือกแปลงและตรวจวันที่ก่อนบันทึก")
        self.refresh_choices()
        self.recalculate()
        self.show_view("form")
        return True

    def choose_material(self):
        picker = MaterialPicker(self.conn, {i.material_id for i in self.items}, self)
        if picker.exec() == QDialog.DialogCode.Accepted:
            self.add_material(picker.selected_id)

    def add_material(self, material_id):
        record = repo.get_material(self.conn, material_id)
        try:
            if not record or not record.active:
                raise ValidationError("วัสดุถูกลบหรือปิดใช้งาน กรุณาตรวจทะเบียน")
            if any(item.material_id == material_id for item in self.items):
                raise ValidationError("วัสดุนี้อยู่ในส่วนผสมแล้ว เลือกแถวนั้นเพื่อแก้ปริมาณ")
            item = SprayItem.from_material(record)
        except ValidationError as error:
            self.show_error(error)
            return False
        if self.quantity_pending() and not self.apply_quantity():
            return False
        if self.price_pending() and not self.apply_price():
            return False
        self.items.append(item)
        self.recalculate(select_id=material_id)
        self.error_label.hide()
        return True

    def selected_item(self):
        selected = self.item_table.selectionModel().selectedRows()
        return self.item_proxy.mapToSource(selected[0]).row() if selected else None

    def quantity_pending(self):
        return self._quantity_mid is not None and self.quantity.text() != self._quantity_baseline

    def recalculate(self, *_args, select_id=None):
        selected = self.selected_item()
        wanted = select_id if select_id is not None else self.items[selected].material_id if selected is not None and selected < len(self.items) else None
        self.sync_labor()
        try:
            if self.price_pending():
                parse_decimal(self.price.text(), "ราคาต่อบรรจุภัณฑ์", min_value=Decimal("0"))
            water = parse_decimal(self.water.text(), "น้ำรวม (ลิตร)")
            materials = calculate_spray(water, [item.calculation for item in self.items])
            labor = self.labor_value()
            self.result = include_labor(materials, labor)
            self.total_label.setText(f"รวม {self.result.total:,.2f} บาท")
            material_display, labor_display = split_activity_costs(self.result.total, labor)
            self.cost_summary.setText(f"ค่าวัสดุ {material_display:,.2f} • ค่าแรง {labor_display:,.2f} บาท")
        except ValidationError:
            self.result = None
            self.total_label.setText("รวม — บาท")
            self.cost_summary.setText("ตรวจน้ำมากกว่า 0 และราคา/ค่าแรง/อัตราค่าแรงไม่น้อยกว่า 0")
        rows = []
        for index, item in enumerate(self.items):
            line = self.result.lines[index] if self.result else None
            calc = item.calculation
            rows.append((item.name, item.material_type, f"{plain_decimal(calc.use_rate)} / น้ำ {plain_decimal(calc.reference_liters)} ลิตร",
                         line.quantity if line else "—", item.unit, "แก้เอง" if calc.manual_quantity is not None else "อัตโนมัติ",
                         calc.price.unit_price, line.display_cost if line else "—"))
        with QSignalBlocker(self.item_table.selectionModel()):
            self.item_model.replace(rows)
            for row, item in enumerate(self.items):
                if item.material_id == wanted:
                    self.item_table.selectRow(row)
                    break
        self.material_heading.setText(f"วัสดุในส่วนผสม ({len(self.items)} รายการ) *")
        self.update_mixture_height()
        self.sync_quantity()
        self.sync_price()
        self.reuse_button.setEnabled(bool(self.items))

    def sync_quantity(self):
        index = self.selected_item()
        for widget in (self.quantity, self.apply_button, self.auto_button, self.remove_button):
            widget.setEnabled(index is not None)
        if index is None:
            self._quantity_mid = None
            self.quantity.clear()
            self._quantity_baseline = ""
            self.quantity_unit.setText("")
            self.selected_material_label.setText("เลือกวัสดุในตารางเพื่อแก้ปริมาณหรือราคา")
            return
        item = self.items[index]
        self.selected_material_label.setText(f"วัสดุที่เลือก: {item.name} • ขนาด {plain_decimal(item.calculation.price.package_size)} {item.unit}")
        self.quantity_unit.setText(item.unit)
        if item.material_id == self._quantity_mid and self.quantity_pending():
            return
        value = self.result.lines[index].quantity if self.result else item.calculation.manual_quantity
        self._quantity_mid = item.material_id
        self.quantity.setText(plain_decimal(value) if value is not None else "")
        self._quantity_baseline = self.quantity.text()

    def clear_price_edits(self):
        self._price_mid = None
        self._price_baseline = ""
        self._price_updates.clear()
        self.price.clear()

    def price_pending(self):
        return self._price_mid is not None and self.price.text() != self._price_baseline

    def sync_price(self):
        index = self.selected_item()
        self.price.setEnabled(index is not None)
        if index is None:
            self._price_mid = None
            self.price.clear()
            self._price_baseline = ""
            return
        item = self.items[index]
        if item.material_id == self._price_mid and self.price_pending():
            return
        self._price_mid = item.material_id
        self.price.setText(plain_decimal(item.calculation.price.package_price))
        self._price_baseline = self.price.text()

    def price_edited(self, text):
        cursor = self.price.cursorPosition()
        if self.apply_price(silent=True):
            # Preserve decimal separator and cursor while the user is typing.
            self.price.setText(text)
            self.price.setCursorPosition(cursor)
            self._price_baseline = text
        else:
            self.recalculate()

    def apply_price(self, _checked=False, *, recalculate=True, silent=False):
        index = next((i for i, item in enumerate(self.items) if item.material_id == self._price_mid), None)
        if index is None:
            return False
        try:
            value = parse_decimal(self.price.text(), "ราคาต่อบรรจุภัณฑ์", min_value=Decimal("0"))
            item = self.items[index]
            price = replace(item.calculation.price, package_price=value)
            if price != item.calculation.price:
                self.items[index] = replace(item, calculation=replace(item.calculation, price=price))
                self._price_updates.add(item.material_id)
        except ValidationError as error:
            if not silent:
                self.show_error(error)
            return False
        self._price_baseline = self.price.text()
        if recalculate:
            self.recalculate()
        self.error_label.hide()
        return True

    def item_selection_changed(self, *_):
        if self.price_pending() and not self.apply_price(recalculate=False):
            with QSignalBlocker(self.item_table.selectionModel()):
                for row, item in enumerate(self.items):
                    if item.material_id == self._price_mid:
                        self.item_table.selectRow(row)
            return
        index = self.selected_item()
        new_id = self.items[index].material_id if index is not None else None
        if self.quantity_pending() and new_id != self._quantity_mid:
            if not confirm(self, "เปลี่ยนวัสดุที่เลือก", "มีปริมาณจริงที่ยังไม่ได้ใช้ ต้องการละทิ้งแล้วเลือกวัสดุอื่นหรือไม่?", "ละทิ้งปริมาณที่กรอก"):
                with QSignalBlocker(self.item_table.selectionModel()):
                    self.item_table.clearSelection()
                    for row, item in enumerate(self.items):
                        if item.material_id == self._quantity_mid:
                            self.item_table.selectRow(row)
                self.recalculate()
                return
        self._quantity_mid = None
        self.recalculate()

    def apply_quantity(self):
        index = self.selected_item()
        if index is None:
            return False
        try:
            quantity = parse_decimal(self.quantity.text(), "ปริมาณจริง", min_value=Decimal("0"))
            item = self.items[index]
            self.items[index] = replace(item, calculation=item.calculation.with_manual_quantity(quantity))
        except ValidationError as error:
            self.show_error(error)
            return False
        self._quantity_baseline = self.quantity.text()
        self.recalculate()
        self.error_label.hide()
        return True

    def reset_quantity(self):
        index = self.selected_item()
        if index is not None:
            item = self.items[index]
            self.items[index] = replace(item, calculation=item.calculation.reset_quantity())
            self._quantity_mid = None
            self.recalculate()

    def remove_item(self):
        index = self.selected_item()
        if index is not None:
            self._price_updates.discard(self.items[index].material_id)
            self._price_mid = None
            del self.items[index]
            self._quantity_mid = None
            self.recalculate()

    def save(self):
        if not self.save_button.isEnabled():
            return None
        self.save_button.setEnabled(False)
        try:
            if self.price_pending() and not self.apply_price():
                return None
            if self.quantity_pending() and not self.apply_quantity():
                return None
            self.refresh_new_targets()
            if self._target_review_required:
                raise ValidationError("กลุ่มพืชเปลี่ยนแล้ว กรุณาตรวจและเลือกกลุ่มพืชใหม่ก่อนบันทึก")
            journal = self.journal.context(require_year=self.editing_id is None)
            if self.editing_id is not None:
                latest = spray_repo.get_activity(self.conn, self.editing_id)
                if latest and latest.data.journal != self._loaded_journal:
                    if journal != self._loaded_journal:
                        raise ValidationError("ปีหรือระยะของกิจกรรมถูกแก้จากหน้าประวัติแล้ว กรุณาเปิดกิจกรรมใหม่ก่อนเปลี่ยนซ้ำ")
                    journal = latest.data.journal
                    self.journal.set_context(self.profile_id, journal)
            data = SprayActivity(self.profile_id, self.plot_id, parse_be(self.date.text()),
                                 parse_decimal(self.water.text(), "น้ำรวม (ลิตร)"),
                                 self.selected_targets(), tuple(self.items), self.note.toPlainText(), journal=journal, labor_cost=self.labor_value())
            rate = self.labor_rate.text().strip()
            activity_id = spray_labor_repo.save_activity(self.conn, data, self.editing_id, rate=rate or None,
                remember=self.editing_id is None or rate != self._baseline_rate,
                price_material_ids=self._price_updates)
        except ValidationError as error:
            self.show_error(error)
            return None
        except sqlite3.Error:
            logging.exception("Cannot save Qt spray")
            self.show_error("บันทึกไม่ได้ กรุณาตรวจไฟล์ข้อมูลแล้วลองใหม่ แบบร่างยังอยู่")
            return None
        finally:
            profile = repo.get_profile(self.conn, self.profile_id) if self.profile_id else None
            self.save_button.setEnabled(bool(profile and profile["active"]))
        self._price_updates.clear()
        self.editing_id = activity_id
        self.editing_plot_id = self.plot_id
        saved = spray_repo.get_activity(self.conn, activity_id)
        self._loaded_journal = saved.data.journal
        self.journal.set_context(self.profile_id, saved.data.journal)
        self.status_label.setText(f"บันทึกแล้ว • กำลังแก้ไขกิจกรรม #{activity_id} • ใช้ราคาที่บันทึกไว้")
        self.error_label.hide()
        self._baseline = self.snapshot()
        self._baseline_rate = self.labor_rate.text().strip()
        self.refresh_saved(select_id=activity_id)
        self.activity_saved.emit(activity_id)
        return activity_id

    def labor_value(self):
        if self.labor_rate.text().strip():
            rate = parse_decimal(self.labor_rate.text(), "ค่าแรงต่อลิตร", min_value=Decimal("0"))
            return spray_labor_cost(parse_decimal(self.water.text(), "น้ำรวม (ลิตร)"), rate)
        return parse_decimal(self.labor.text(), "ค่าแรง", min_value=Decimal("0"), allow_blank=True) or Decimal("0")

    def load_default_labor_rate(self):
        rate = spray_labor_repo.default_rate(self.conn, self.profile_id)
        with QSignalBlocker(self.labor_rate):
            self.labor_rate.setText(plain_decimal(rate) if rate is not None else "")

    def sync_labor(self):
        automatic = bool(self.labor_rate.text().strip())
        self.labor.setReadOnly(automatic)
        self.labor.setPlaceholderText("รอน้ำรวม" if automatic else "ค่าแรงรวม")
        if automatic:
            try:
                value = f"{self.labor_value():.2f}"
            except ValidationError:
                value = ""
            with QSignalBlocker(self.labor):
                self.labor.setText(value)

    def refresh_saved(self, _checked=False, select_id=None):
        self.saved_rows = list(spray_repo.list_activities(self.conn, self.profile_id)) if self.profile_id else []
        self.saved_model.replace([(r["id"], format_be(date.fromisoformat(r["activity_date"])), r["plot_name"],
                                   Decimal(r["water_liters"]), Decimal(r["total_cost"]),
                                   str(read_journal(r).year) if read_journal(r).year else "ยังไม่ระบุปี",
                                   read_journal(r).stage_name or "ยังไม่ระบุระยะ") for r in self.saved_rows])
        self.saved_summary.setText(f"แสดง {len(self.saved_rows)} กิจกรรมล่าสุด" if self.saved_rows else "ยังไม่มีกิจกรรมพ่นยาของโปรไฟล์นี้")
        for row, record in enumerate(self.saved_rows):
            if record["id"] == select_id:
                self.saved_table.selectRow(row)
        self.saved_selection_changed()

    def saved_selection_changed(self, *_):
        selected = bool(self.saved_table.selectionModel().selectedRows())
        self.open_button.setEnabled(selected)
        self.delete_button.setEnabled(selected)
        rows = self.saved_table.selectionModel().selectedRows()
        record = self.saved_rows[self.saved_proxy.mapToSource(rows[0]).row()] if rows else None
        self.saved_context_label.setText(describe_journal(read_journal(record)) if record else "เลือกแถวเพื่อดูปีบันทึกและระยะของกิจกรรม")

    def selected_activity_id(self):
        selected = self.saved_table.selectionModel().selectedRows()
        return self.saved_rows[self.saved_proxy.mapToSource(selected[0]).row()]["id"] if selected else None

    def open_selected(self, *_):
        activity_id = self.selected_activity_id()
        if activity_id is not None:
            self.load_activity(activity_id)

    def load_activity(self, activity_id, discard_checked=False):
        record = spray_repo.get_activity(self.conn, activity_id)
        if not record or record.data.profile_id != self.profile_id:
            self.show_error("ไม่พบกิจกรรมในโปรไฟล์นี้ กรุณารีเฟรชรายการ")
            return False
        if not discard_checked and not self.confirm_discard("เปิดแก้ไขกิจกรรมพ่นยา"):
            return False
        data = record.data
        self.editing_id = record.id
        self.plot_id = self.editing_plot_id = data.plot_id
        self.clear_price_edits()
        self.items = list(data.items)
        self._quantity_mid = None
        self._reuse_keys = set()
        self._target_review_required = False
        self.set_targets(data.targets, all_selected=True)
        self.journal.set_context(self.profile_id, data.journal)
        self._loaded_journal = data.journal
        # ประวัติเก่าเก็บค่าแรงรวมเท่านั้น ไม่ใช้อัตราเริ่มต้นมาคำนวณทับ
        with QSignalBlocker(self.labor_rate):
            self.labor_rate.clear()
        self._baseline_rate = ""
        self.date.setText(format_be(data.activity_date))
        self.water.setText(plain_decimal(data.water_liters))
        self.labor.setText(plain_decimal(data.labor_cost))
        self.note.setPlainText(data.note)
        self.refresh_choices()
        self.recalculate()
        self.status_label.setText(f"กำลังแก้ไขกิจกรรม #{record.id} • ใช้ราคาและกลุ่มพืชที่บันทึกไว้")
        self.error_label.hide()
        self._baseline = self.snapshot()
        self.show_view("form")
        return True

    def delete_selected(self):
        activity_id = self.selected_activity_id()
        record = spray_repo.get_activity(self.conn, activity_id) if activity_id is not None else None
        if not record or record.data.profile_id != self.profile_id:
            return
        message = f"ลบกิจกรรมพ่นยา #{record.id}\nแปลง: {record.plot_name}\nวันที่: {format_be(record.data.activity_date)}\n\nการลบนี้ถาวรและย้อนกลับไม่ได้"
        if self.editing_id == activity_id and self.dirty:
            message += "\nแบบร่างที่กำลังแก้กิจกรรมนี้จะถูกละทิ้งด้วย"
        if not confirm(self, "ลบกิจกรรมพ่นยา", message, "ลบกิจกรรมถาวร"):
            return
        try:
            spray_repo.delete_activity(self.conn, self.profile_id, activity_id)
        except (ValidationError, sqlite3.Error) as error:
            if isinstance(error, sqlite3.Error):
                logging.exception("Cannot delete Qt spray")
            self.show_error(str(error) if isinstance(error, ValidationError) else "ลบกิจกรรมไม่ได้ กรุณาตรวจไฟล์ข้อมูลแล้วลองใหม่")
            return
        if self.editing_id == activity_id:
            self.reset_form()
        self.refresh_saved()
