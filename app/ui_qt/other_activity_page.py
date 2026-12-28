"""หน้าใส่ปุ๋ยและกิจกรรมทั่วไป ใช้ปี/ระยะและขั้นตอนเดียวกับพ่นยา"""
import logging
import sqlite3
from dataclasses import replace
from datetime import date
from decimal import Decimal

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QDialog, QFormLayout, QHBoxLayout, QHeaderView, QPlainTextEdit, QPushButton,
    QScrollArea, QStackedWidget, QVBoxLayout, QWidget,
)

from app.core.activities import FertilizerActivity, FertilizerUse, GeneralActivity
from app.core.calculations import total_cost, CostLine, include_labor
from app.core.journal import JournalContext, describe_journal, read_journal
from app.core.plots import MATURITY_LABELS
from app.core.thaidate import format_be, parse_be
from app.core.validate import ValidationError, parse_decimal, plain_decimal
from app.db import activity_repo, repo
from app.ui_qt.activity_navigation import ACTIVITY_LABELS, activity_kind_bar, hide_layout_widgets
from app.ui_qt.activity_pickers import PlotPicker
from app.ui_qt.fertilizer_use_editor import FertilizerUseEditor
from app.ui_qt.forms import confirm, text_field
from app.ui_qt.journal_fields import JournalFields
from app.ui_qt.activity_details import ActivityDetails
from app.ui_qt.diagnostics import record_feedback
from app.ui_qt.spray_page import today_be
from app.ui_qt.widgets import DecimalTableModel, label, table_view


class OtherActivityPage(QWidget):
    activity_saved = Signal(int)
    cancel_edit = Signal()

    def __init__(self, conn, app_window, kind, editor=False):
        super().__init__(app_window)
        self.editor = editor
        self.conn, self.app_window, self.kind = conn, app_window, kind
        self.caption = ACTIVITY_LABELS[kind]
        self.profile_id = self.plot_id = self.editing_id = self.editing_plot_id = None
        self.items, self.saved_rows = [], []
        self._baseline = None
        self._loaded_journal = JournalContext()
        self._build()
        self.reset_form()

    def _build(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 24, 24, 16)
        layout.setSpacing(12)
        heading = QHBoxLayout()
        heading.addWidget(label("บันทึกกิจกรรม", "title"), 1)
        choose = QPushButton("เลือกโปรไฟล์…")
        choose.clicked.connect(self.app_window.choose_profile)
        heading.addWidget(choose)
        layout.addLayout(heading)
        self.profile_label = label("", "banner")
        layout.addWidget(self.profile_label)
        kinds = activity_kind_bar(self.app_window, self.kind)
        layout.addLayout(kinds)
        views = QHBoxLayout()
        self.view_buttons = {}
        for key, caption in (("form", "กรอกกิจกรรม"), ("saved", "รายการที่บันทึก")):
            button = QPushButton(caption)
            button.setCheckable(True)
            button.clicked.connect(lambda _checked, name=key: self.show_view(name))
            views.addWidget(button)
            self.view_buttons[key] = button
        views.addStretch()
        new = QPushButton("เริ่มรายการใหม่")
        new.clicked.connect(self.new)
        views.addWidget(new)
        layout.addLayout(views)
        self.status_label = label("กิจกรรมใหม่", "muted")
        layout.addWidget(self.status_label)
        self.views = QStackedWidget()
        self.form_page = QWidget()
        outer = QVBoxLayout(self.form_page)
        outer.setContentsMargins(0, 0, 0, 0)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        content = QWidget()
        body = QVBoxLayout(content)
        body.setContentsMargins(0, 0, 6, 0)
        body.setSpacing(12)
        scroll.setWidget(content)
        outer.addWidget(scroll, 1)
        form = QFormLayout()
        form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
        form.setVerticalSpacing(12)
        self.date = text_field(today_be(), "วันที่" + self.caption + " พ.ศ.")
        self.date.setPlaceholderText("วว/ดด/ปปปป พ.ศ.")
        form.addRow("วันที่ พ.ศ. *", self.date)
        plot_row = QWidget()
        plot_layout = QHBoxLayout(plot_row)
        plot_layout.setContentsMargins(0, 0, 0, 0)
        self.plot_label = label("ยังไม่เลือกแปลง")
        plot_layout.addWidget(self.plot_label, 1)
        choose_plot = QPushButton("เลือกแปลง…")
        choose_plot.clicked.connect(self.choose_plot)
        self.choose_plot_button = choose_plot
        plot_layout.addWidget(choose_plot)
        form.addRow("แปลง *", plot_row)
        self.journal = JournalFields(self.conn, self)
        form.addRow("ปีบันทึก / ระยะ", self.journal)
        body.addLayout(form)
        if self.kind == "general":
            self.activity_name = text_field("", "ชื่อกิจกรรมทั่วไป")
            self.activity_name.setPlaceholderText("เช่น ตัดหญ้า ตัดแต่งกิ่ง เก็บเกี่ยว")
            form.addRow("ชื่อกิจกรรม *", self.activity_name)
            self.labor = text_field("0", "ค่าแรง บาท")
            self.other = text_field("0", "ค่าใช้จ่ายอื่น บาท")
            form.addRow("ค่าแรง (บาท)", self.labor)
            form.addRow("ค่าใช้จ่ายอื่น (บาท)", self.other)
        else:
            self.labor = text_field("0", "ค่าแรงใส่ปุ๋ย บาท")
            form.addRow("ค่าแรง (บาท)", self.labor)
            row = QHBoxLayout()
            row.addWidget(label("ปุ๋ยและกลุ่มพืชที่ใส่ *", "heading"), 1)
            add = QPushButton("เพิ่มปุ๋ย / กลุ่มพืช…")
            add.setProperty("role", "primary")
            add.clicked.connect(self.add_item)
            row.addWidget(add)
            body.addLayout(row)
            self.item_model = DecimalTableModel(["ปุ๋ย / สูตร", "ประเภท", "กลุ่มพืช / ช่วงวัย", "กก./ต้น", "ต้นที่ใส่", "รวม (กก.)", "บาท/กก.", "ต้นทุน (บาท)"], self)
            self.item_table, self.item_proxy = self.make_table(self.item_model, [170, 100, 160, 85, 85, 90, 90, 120])
            self.item_table.setMaximumHeight(260)
            self.item_table.setAccessibleName("รายการปุ๋ยแยกตามกลุ่มพืช")
            self.item_table.selectionModel().selectionChanged.connect(self.update_item_selection)
            self.item_table.activated.connect(self.edit_item)
            body.addWidget(self.item_table)
            self.item_summary = label("", "muted")
            body.addWidget(self.item_summary)
            row = QHBoxLayout()
            self.edit_item_button = QPushButton("แก้อัตรา / จำนวนต้น…")
            self.edit_item_button.clicked.connect(self.edit_item)
            self.remove_item_button = QPushButton("เอารายการออก")
            self.remove_item_button.clicked.connect(self.remove_item)
            row.addWidget(self.edit_item_button)
            row.addWidget(self.remove_item_button)
            row.addStretch()
            body.addLayout(row)
        body.addWidget(label("หมายเหตุ"))
        self.note = QPlainTextEdit()
        self.note.setAccessibleName("หมายเหตุ" + self.caption)
        self.note.setFixedHeight(80)
        body.addWidget(self.note)
        body.addStretch()
        self.cost_summary = label("", "muted")
        self.cost_summary.setVisible(self.kind == "fertilizer")
        outer.addWidget(self.cost_summary)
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
        self.save_button = QPushButton("บันทึก" + self.caption)
        self.save_button.setProperty("role", "primary")
        self.save_button.clicked.connect(self.save)
        footer.addWidget(self.save_button)
        outer.addLayout(footer)
        self.views.addWidget(self.form_page)
        self._build_saved()
        layout.addWidget(self.views, 1)
        self.error_label = label("", "error")
        self.error_label.hide()
        layout.addWidget(self.error_label)
        path = label("ไฟล์ข้อมูล: " + str(self.app_window.db_path), "muted")
        path.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        layout.addWidget(path)
        self.labor.textChanged.connect(self.recalculate)
        if self.kind == "general":
            self.other.textChanged.connect(self.recalculate)
        if self.editor:
            for row in (heading, kinds, views):
                hide_layout_widgets(row)
            for widget in (path, self.reuse_button, self.choose_plot_button):
                widget.hide()
        self.show_view("form")

    def make_table(self, model, widths):
        table, proxy = table_view(model, self)
        table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        table.horizontalHeader().setStretchLastSection(True)
        for column, width in enumerate(widths):
            table.horizontalHeader().resizeSection(column, width)
        return table, proxy

    def _build_saved(self):
        self.saved_page = QWidget()
        layout = QVBoxLayout(self.saved_page)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(label("100 กิจกรรมล่าสุดของโปรไฟล์นี้ เลือกแถวเพื่อเปิดแก้ไข", "muted"))
        self.saved_model = DecimalTableModel(["เลขที่", "วันที่ พ.ศ.", "แปลง", "กิจกรรม", "ต้นทุน (บาท)", "ปีบันทึก", "ระยะ"], self)
        self.saved_table, self.saved_proxy = self.make_table(self.saved_model, [90, 115, 140, 150, 120, 90, 200])
        self.saved_table.setAccessibleName("รายการ" + self.caption + "ที่บันทึก")
        self.saved_table.activated.connect(self.open_selected)
        self.saved_table.selectionModel().selectionChanged.connect(self.saved_selection_changed)
        layout.addWidget(self.saved_table, 1)
        self.saved_summary = label("", "muted")
        self.saved_context_label = label("", "muted")
        layout.addWidget(self.saved_summary)
        layout.addWidget(self.saved_context_label)
        actions = QHBoxLayout()
        self.open_button = QPushButton("เปิดแก้ไขกิจกรรม")
        self.open_button.clicked.connect(self.open_selected)
        details = QPushButton("ดูรายละเอียด")
        details.clicked.connect(self.show_details)
        self.details_button = details
        refresh = QPushButton("รีเฟรชรายการ")
        refresh.clicked.connect(self.refresh_saved)
        actions.addWidget(self.open_button)
        actions.addWidget(details)
        actions.addWidget(refresh)
        actions.addStretch()
        self.delete_button = QPushButton("ลบกิจกรรม…")
        self.delete_button.setProperty("role", "danger")
        self.delete_button.clicked.connect(self.delete_selected)
        actions.addWidget(self.delete_button)
        layout.addLayout(actions)
        self.views.addWidget(self.saved_page)

    def show_view(self, name):
        self.views.setCurrentWidget(self.form_page if name == "form" else self.saved_page)
        for key, button in self.view_buttons.items():
            button.setChecked(key == name)
        if name == "saved":
            self.refresh_saved()

    def snapshot(self):
        payload = tuple(self.items) if self.kind == "fertilizer" else (self.activity_name.text(), self.labor.text(), self.other.text())
        return self.profile_id, self.plot_id, self.editing_id, self.date.text(), self.journal.snapshot(), self.note.toPlainText(), self.labor.text(), payload

    @property
    def dirty(self):
        return self._baseline is not None and self.snapshot() != self._baseline

    def confirm_discard(self, title):
        return not self.dirty or confirm(self, title, f"มีแบบร่าง{self.caption}ที่ยังไม่บันทึก ต้องการละทิ้งข้อมูลที่แก้ไขหรือไม่?", "ละทิ้งแบบร่าง")

    def show_error(self, error):
        self.error_label.setText(str(error))
        self.error_label.show()
        record_feedback(self, "บันทึก" + self.caption, error)

    def reset_form(self):
        self.editing_id = self.editing_plot_id = None
        self._loaded_journal = JournalContext()
        self.items = []
        plots = repo.list_plots(self.conn, self.profile_id) if self.profile_id else []
        self.plot_id = plots[0].id if plots else None
        self.date.setText(today_be())
        self.journal.load_default(self.profile_id, int(today_be()[-4:]))
        self.note.clear()
        self.labor.setText("0")
        if self.kind == "general":
            self.activity_name.clear()
            self.labor.setText("0")
            self.other.setText("0")
        self.refresh_items()
        self.refresh_choices()
        self.status_label.setText("กิจกรรมใหม่")
        self.error_label.hide()
        self._baseline = self.snapshot()
        self.refresh_saved()

    def new(self):
        if self.confirm_discard("เริ่มรายการใหม่"):
            self.reset_form()
            self.show_view("form")

    def profile_changed(self, profile_id):
        if profile_id != self.profile_id:
            self.profile_id = profile_id
            self.reset_form()
        else:
            self.refresh_choices()

    def refresh_choices(self):
        profile = repo.get_profile(self.conn, self.profile_id) if self.profile_id else None
        self.profile_label.setText("โปรไฟล์: " + (profile["name"] if profile else "ยังไม่เลือกโปรไฟล์"))
        self.save_button.setEnabled(bool(profile and profile["active"]))
        plot = repo.get_plot(self.conn, self.plot_id) if self.plot_id else None
        old = activity_repo.get_activity(self.conn, self.kind, self.editing_id) if self.editing_id else None
        name = old.plot_name if old else plot.data.name if plot else "ยังไม่เลือกแปลง"
        self.plot_label.setText(name + (" • ปิดใช้งาน" if plot and not plot.active else ""))

    def choose_plot(self):
        picker = PlotPicker(self.conn, self.profile_id, self.plot_id, self)
        if picker.exec() == QDialog.DialogCode.Accepted:
            self.change_plot(picker.selected_id)

    def remap_items(self, plot, reprice):
        targets = {(c.crop_name, c.maturity): c for c in plot.data.crops}
        result = []
        for item in self.items:
            target = targets.get((item.target.crop_name, item.target.maturity))
            if target is None:
                raise ValidationError(f"แปลงปลายทางไม่มีกลุ่ม {item.target.crop_name} / {MATURITY_LABELS[item.target.maturity]} กรุณาเอารายการนี้ออกหรือเลือกแปลงที่มีกลุ่มตรงกัน")
            count = target.tree_count if item.tree_count == item.target.tree_count else item.tree_count
            if reprice:
                product = repo.get_fertilizer(self.conn, item.fertilizer_id)
                if not product or not product.active:
                    raise ValidationError("ปุ๋ยในชุดเดิมปิดใช้งานหรือถูกลบแล้ว กรุณาตรวจทะเบียนก่อนใช้ซ้ำ")
                result.append(FertilizerUse.from_catalog(product, target, item.kg_per_tree, count))
            else:
                result.append(replace(item, target=target, tree_count=count))
        return result

    def change_plot(self, plot_id):
        plot = repo.get_plot(self.conn, plot_id)
        if not plot or not plot.active or plot.profile_id != self.profile_id:
            self.show_error("แปลงนี้ถูกลบหรือปิดใช้งาน กรุณาเลือกแปลงใหม่")
            return False
        cloning = self.editing_id is not None and plot_id != self.editing_plot_id
        if plot_id != self.plot_id:
            try:
                items = self.remap_items(plot, cloning) if self.kind == "fertilizer" else []
            except ValidationError as error:
                self.show_error(error)
                return False
            self.items = items
        self.plot_id = plot_id
        if cloning:
            self.editing_id = self.editing_plot_id = None
            self.journal.load_default(self.profile_id, int(today_be()[-4:]))
            self.status_label.setText("กิจกรรมใหม่จากชุดเดิม • ตรวจวันที่และจำนวนก่อนบันทึก")
        self.refresh_items()
        self.refresh_choices()
        self.error_label.hide()
        return True

    def reuse_recipe(self):
        try:
            if self.kind == "fertilizer":
                if not self.items:
                    raise ValidationError("เพิ่มปุ๋ยหรือเปิดกิจกรรมเดิมก่อนใช้ชุดนี้")
                plot = repo.get_plot(self.conn, self.plot_id)
                if plot is None:
                    raise ValidationError("กรุณาเลือกแปลงก่อนใช้ชุดนี้")
                # ราคาใช้ทะเบียนปัจจุบัน แต่รอเลือกแปลงใหม่ก่อนจับคู่กลุ่มพืช
                items = []
                for item in self.items:
                    product = repo.get_fertilizer(self.conn, item.fertilizer_id)
                    if not product or not product.active:
                        raise ValidationError("ปุ๋ยในชุดเดิมปิดใช้งานหรือถูกลบแล้ว กรุณาตรวจทะเบียนก่อนใช้ซ้ำ")
                    items.append(FertilizerUse.from_catalog(product, item.target, item.kg_per_tree, item.tree_count))
                self.items = items
            else:
                self.build_data().validate()
        except ValidationError as error:
            self.show_error(error)
            return False
        self.editing_id = self.editing_plot_id = self.plot_id = None
        self._loaded_journal = JournalContext()
        self.journal.load_default(self.profile_id, int(today_be()[-4:]))
        self.refresh_choices()
        self.refresh_items()
        self.status_label.setText("กิจกรรมใหม่จากชุดเดิม • เลือกแปลงและตรวจวันที่ก่อนบันทึก")
        self.show_view("form")
        return True

    def selected_item_index(self):
        rows = self.item_table.selectionModel().selectedRows()
        return self.item_proxy.mapToSource(rows[0]).row() if rows else None

    def update_item_selection(self, *_):
        index = self.selected_item_index()
        for button in (self.edit_item_button, self.remove_item_button):
            button.setEnabled(index is not None)
        if index is None:
            self.item_summary.setText("เลือกแถวเพื่อแก้อัตรา จำนวนต้น หรือเอารายการออก")
        else:
            item = self.items[index]
            self.item_summary.setText(f"{item.name} • {item.formula or 'ไม่ระบุสูตร'} • {item.target.crop_name} / {MATURITY_LABELS[item.target.maturity]} • {item.tree_count:,} ต้น")

    def put_item(self, item, index=None):
        items = list(self.items)
        if index is None:
            items.append(item)
        else:
            items[index] = item
        keys = [(i.fertilizer_id, i.target.crop_name, i.target.maturity) for i in items]
        if len(set(keys)) != len(keys):
            raise ValidationError("ปุ๋ยเดียวกันในกลุ่มพืชเดียวกันซ้ำ กรุณาแก้รายการเดิม")
        item.calculate()
        self.items = items
        self.refresh_items()

    def item_editor(self, index=None):
        plot = repo.get_plot(self.conn, self.plot_id) if self.plot_id else None
        if plot is None or plot.profile_id != self.profile_id:
            self.show_error("กรุณาเลือกแปลงก่อนเพิ่มปุ๋ย")
            return
        item = self.items[index] if index is not None else None
        keys = [(i.fertilizer_id, i.target.crop_name, i.target.maturity) for row, i in enumerate(self.items) if row != index]
        editor = FertilizerUseEditor(self.conn, plot.data.crops, item, self, existing_keys=keys)
        if editor.exec() == QDialog.DialogCode.Accepted:
            try:
                self.put_item(editor.item_result, index)
            except ValidationError as error:
                self.show_error(error)

    def add_item(self):
        self.item_editor()

    def edit_item(self, *_):
        index = self.selected_item_index()
        if index is not None:
            self.item_editor(index)

    def remove_item(self):
        index = self.selected_item_index()
        if index is not None:
            del self.items[index]
            self.refresh_items()

    def refresh_items(self):
        if self.kind == "fertilizer":
            self.item_model.replace([(i.name + (" / " + i.formula if i.formula else ""), i.fertilizer_type,
                f"{i.target.crop_name} / {MATURITY_LABELS[i.target.maturity]}", i.kg_per_tree, i.tree_count,
                i.calculate().quantity, i.calculate().unit_price, i.calculate().display_cost) for i in self.items])
            self.update_item_selection()
        self.recalculate()

    def build_data(self, journal=None):
        header = (self.profile_id, self.plot_id, parse_be(self.date.text()))
        kwargs = {"note": self.note.toPlainText(), "journal": journal}
        if self.kind == "fertilizer":
            return FertilizerActivity(*header, tuple(self.items), labor_cost=self.cost_value(self.labor, "ค่าแรง"), **kwargs)
        return GeneralActivity(*header, self.activity_name.text(), self.cost_value(self.labor, "ค่าแรง"),
                               self.cost_value(self.other, "ค่าใช้จ่ายอื่น"), **kwargs)

    def cost_value(self, field, caption):
        return parse_decimal(field.text(), caption, min_value=Decimal("0"), allow_blank=True) or Decimal("0")

    def recalculate(self, *_):
        try:
            if self.kind == "fertilizer":
                # รายการว่างยังไม่พร้อมบันทึก
                materials = total_cost(i.calculate() for i in self.items)
                labor = self.cost_value(self.labor, "ค่าแรง")
                result = include_labor(materials, labor) if self.items else None
                self.cost_summary.setText(f"ค่าปุ๋ย {materials.total:,.2f} • ค่าแรง {labor:,.2f} บาท")
            else:
                values = (self.cost_value(self.labor, "ค่าแรง"), self.cost_value(self.other, "ค่าใช้จ่ายอื่น"))
                result = total_cost(CostLine(Decimal("1"), value, value) for value in values)
        except ValidationError:
            result = None
            self.cost_summary.setText("ตรวจค่าแรงไม่น้อยกว่า 0")
        self.total_label.setText(f"รวม {result.total:,.2f} บาท" if result else "รวม — บาท")

    def save(self):
        if not self.save_button.isEnabled():
            return None
        self.save_button.setEnabled(False)
        try:
            journal = self.journal.context(require_year=self.editing_id is None)
            if self.editing_id is not None:
                latest = activity_repo.get_activity(self.conn, self.kind, self.editing_id)
                if latest and latest.data.journal != self._loaded_journal:
                    if journal != self._loaded_journal:
                        raise ValidationError("ปีหรือระยะถูกแก้จากหน้าประวัติแล้ว กรุณาเปิดกิจกรรมใหม่ก่อนเปลี่ยนซ้ำ")
                    journal = latest.data.journal
            data = self.build_data(journal)
            save = activity_repo.save_fertilizer_activity if self.kind == "fertilizer" else activity_repo.save_general_activity
            aid = save(self.conn, data, self.editing_id)
        except (ValidationError, sqlite3.Error) as error:
            if isinstance(error, sqlite3.Error):
                logging.exception("Cannot save Qt activity")
            self.show_error(str(error) if isinstance(error, ValidationError) else "บันทึกไม่ได้ กรุณาตรวจไฟล์ข้อมูลแล้วลองใหม่ แบบร่างยังอยู่")
            return None
        finally:
            self.refresh_choices()
        self.editing_id, self.editing_plot_id = aid, self.plot_id
        self._loaded_journal = activity_repo.get_activity(self.conn, self.kind, aid).data.journal
        self.journal.set_context(self.profile_id, self._loaded_journal)
        self.status_label.setText(f"บันทึกแล้ว • กำลังแก้ไขกิจกรรม #{aid}")
        self.error_label.hide()
        self._baseline = self.snapshot()
        self.refresh_saved(select_id=aid)
        self.activity_saved.emit(aid)
        return aid

    def refresh_saved(self, _checked=False, select_id=None):
        self.saved_rows = list(activity_repo.list_activities(self.conn, self.kind, self.profile_id)) if self.profile_id else []
        self.saved_model.replace([(r["id"], format_be(date.fromisoformat(r["activity_date"])), r["plot_name"],
            r["activity_name"] if self.kind == "general" else self.caption, Decimal(r["total_cost"]),
            str(read_journal(r).year) if read_journal(r).year else "ยังไม่ระบุปี", read_journal(r).stage_name or "ยังไม่ระบุระยะ") for r in self.saved_rows])
        self.saved_summary.setText(f"แสดง {len(self.saved_rows)} กิจกรรมล่าสุด" if self.saved_rows else "ยังไม่มีกิจกรรมของโปรไฟล์นี้")
        for row, record in enumerate(self.saved_rows):
            if record["id"] == select_id:
                mapped = self.saved_proxy.mapFromSource(self.saved_model.index(row, 0))
                self.saved_table.selectRow(mapped.row())
        self.saved_selection_changed()

    def selected_activity_id(self):
        rows = self.saved_table.selectionModel().selectedRows()
        return self.saved_rows[self.saved_proxy.mapToSource(rows[0]).row()]["id"] if rows else None

    def saved_selection_changed(self, *_):
        aid = self.selected_activity_id()
        for button in (self.open_button, self.delete_button, self.details_button):
            button.setEnabled(aid is not None)
        record = activity_repo.get_activity(self.conn, self.kind, aid) if aid is not None else None
        self.saved_context_label.setText(describe_journal(record.data.journal) if record else "เลือกแถวเพื่อเปิดดูหรือแก้ไขกิจกรรม")

    def open_selected(self, *_):
        aid = self.selected_activity_id()
        if aid is not None:
            self.load_activity(aid)

    def load_activity(self, aid, discard_checked=False):
        record = activity_repo.get_activity(self.conn, self.kind, aid)
        if not record or record.data.profile_id != self.profile_id:
            self.show_error("ไม่พบกิจกรรมในโปรไฟล์นี้ กรุณารีเฟรชรายการ")
            return False
        if not discard_checked and not self.confirm_discard("เปิดแก้ไข" + self.caption):
            return False
        data = record.data
        self.editing_id = aid
        self.plot_id = self.editing_plot_id = data.plot_id
        self.date.setText(format_be(data.activity_date))
        self.note.setPlainText(data.note)
        self.journal.set_context(self.profile_id, data.journal)
        self._loaded_journal = data.journal
        self.labor.setText(plain_decimal(data.labor_cost))
        if self.kind == "general":
            self.activity_name.setText(data.activity_name)
            self.labor.setText(plain_decimal(data.labor_cost))
            self.other.setText(plain_decimal(data.other_cost))
        else:
            self.items = list(data.items)
        self.refresh_items()
        self.refresh_choices()
        self.status_label.setText(f"กำลังแก้ไขกิจกรรม #{aid} • ใช้ข้อมูลที่บันทึกไว้")
        self.error_label.hide()
        self._baseline = self.snapshot()
        self.show_view("form")
        return True

    def show_details(self):
        aid = self.selected_activity_id()
        record = activity_repo.get_activity(self.conn, self.kind, aid) if aid is not None else None
        if not record or record.data.profile_id != self.profile_id:
            return
        ActivityDetails(self.kind, record, self).exec()

    def delete_selected(self):
        aid = self.selected_activity_id()
        record = activity_repo.get_activity(self.conn, self.kind, aid) if aid is not None else None
        if not record or record.data.profile_id != self.profile_id:
            return
        message = f"ลบ{self.caption} #{aid}\nแปลง: {record.plot_name}\nวันที่: {format_be(record.data.activity_date)}\n\nการลบนี้ถาวรและย้อนกลับไม่ได้"
        if aid == self.editing_id and self.dirty:
            message += "\nแบบร่างที่กำลังแก้กิจกรรมนี้จะถูกละทิ้งด้วย"
        if not confirm(self, "ลบ" + self.caption, message, "ลบกิจกรรมถาวร"):
            return
        try:
            activity_repo.delete_activity(self.conn, self.kind, self.profile_id, aid)
        except (ValidationError, sqlite3.Error) as error:
            if isinstance(error, sqlite3.Error):
                logging.exception("Cannot delete Qt activity")
            self.show_error(str(error) if isinstance(error, ValidationError) else "ลบไม่ได้ กรุณาตรวจไฟล์ข้อมูลแล้วลองใหม่")
            return
        if aid == self.editing_id:
            self.reset_form()
        self.refresh_saved()
