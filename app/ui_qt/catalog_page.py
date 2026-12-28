"""ทะเบียนกลางทางใบ/ทางดิน พร้อมค้นหา กรอง และจัดการผ่าน repositories เดิม"""
import logging
import sqlite3
from collections import OrderedDict
from decimal import Decimal

from PySide6.QtCore import QSignalBlocker, QSortFilterProxyModel, Qt
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QHBoxLayout, QHeaderView,
    QPushButton, QStackedWidget, QVBoxLayout, QWidget,
)

from app.core.fertilizers import FERTILIZER_TYPES, normalize_formula
from app.core.materials import FOLIAR_TYPES
from app.core.validate import ValidationError, plain_decimal
from app.db import repo, media_repo
from app.ui_qt.photo_widgets import PhotoManager, ThumbnailOpener
from app.ui_qt.catalog_editors import FertilizerEditor, MaterialEditor
from app.ui_qt.forms import confirm, text_field
from app.ui_qt.widgets import TableModel, label, table_view


class CatalogModel(TableModel):
    def __init__(self, material, parent, conn=None):
        self.conn = conn
        self.photos = {}
        self.icons = OrderedDict()
        self.material = material
        self.records = []
        self.types = []
        self.search_texts = []
        headers = ["รูป", "ชื่อการค้า", "ประเภท", "ชื่อสามัญ", "กลุ่มสาร", "ขนาดบรรจุ", "ราคา (บาท)", "บาท/หน่วย", "สถานะ"] if material else [
            "ชื่อปุ๋ย / ชื่อการค้า", "ประเภท", "สูตร", "ขนาด (กก.)", "ราคา (บาท)", "บาท/กก.", "สถานะ"]
        super().__init__(headers, parent)

    def replace_records(self, records):
        self.photos = media_repo.list_photos(self.conn, "material" if self.material else "fertilizer") if self.conn is not None else {}
        self.icons.clear()
        self.records = list(records)
        self.types = []
        self.search_texts = []
        rows = []
        for record in self.records:
            data = record.data
            status = "ใช้งาน" if record.active else "ปิดใช้งาน"
            if self.material:
                self.types.append(data.material_type)
                self.search_texts.append(" ".join((data.name, data.material_type, data.ingredient_1, data.group_1,
                                                  data.ingredient_2, data.group_2, data.note)).casefold())
                rows.append(("", data.name, data.material_type,
                             " + ".join(v for v in (data.ingredient_1, data.ingredient_2) if v) or "—",
                             " + ".join(v for v in (data.group_1, data.group_2) if v) or "—", f"{plain_decimal(data.package_size)} {data.package_unit}",
                             data.price, data.unit_price, status))
            else:
                self.types.append(data.fertilizer_type)
                self.search_texts.append(normalize_formula(" ".join((data.name, data.fertilizer_type, data.formula, data.note))).casefold())
                rows.append((data.name, data.fertilizer_type, data.formula or "—", data.package_kg,
                             data.price, data.unit_price, status))
        self.replace(rows)

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if index.isValid():
            if index.column() == 0 and role == Qt.ItemDataRole.DecorationRole:
                info = self.photos.get(self.records[index.row()].id)
                if info:
                    key = info["asset_id"]
                    if key not in self.icons:
                        try:
                            self.icons[key] = QIcon(str(media_repo.photo_file(self.conn, info, "thumb.jpg")))
                        except ValidationError:
                            self.icons[key] = QIcon()
                        if len(self.icons) > 256:
                            self.icons.popitem(last=False)
                    return self.icons[key]
            value = self.rows[index.row()][index.column()]
            if isinstance(value, Decimal):
                if role == Qt.ItemDataRole.DisplayRole:
                    return f"{value:,.2f}"
                if role == Qt.ItemDataRole.TextAlignmentRole:
                    return Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
                if role in (Qt.ItemDataRole.ToolTipRole, Qt.ItemDataRole.UserRole):
                    return str(value)
        return super().data(index, role)


class CatalogProxy(QSortFilterProxyModel):
    def __init__(self, parent):
        super().__init__(parent)
        self.query = ""
        self.category = ""

    def filterAcceptsRow(self, row, parent):
        model = self.sourceModel()
        return (not self.category or model.types[row] == self.category) and self.query in model.search_texts[row]

    def lessThan(self, left, right):
        rows = self.sourceModel().rows
        a, b = rows[left.row()][left.column()], rows[right.row()][right.column()]
        if isinstance(a, Decimal) and isinstance(b, Decimal):
            return a < b
        return str(a).casefold() < str(b).casefold()


class CatalogList(QWidget):
    def __init__(self, conn, material, parent=None):
        super().__init__(parent)
        self.conn = conn
        self.material = material
        self.noun = "วัสดุทางใบ" if material else "ปุ๋ยทางดิน"
        self.get_record = repo.get_material if material else repo.get_fertilizer
        self.list_records = repo.list_materials if material else repo.list_fertilizers
        self.set_active = repo.set_material_active if material else repo.set_fertilizer_active
        self.delete_record = repo.delete_material if material else repo.delete_fertilizer
        self.editor_class = MaterialEditor if material else FertilizerEditor
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(12)
        first = QHBoxLayout()
        self.search = text_field("", "ค้นหาทะเบียน" + self.noun)
        self.search.setPlaceholderText("ค้นหาชื่อ สารสำคัญ กลุ่มสาร หรือหมายเหตุ" if material else "ค้นหาชื่อ สูตรปุ๋ย หรือหมายเหตุ")
        self.search.setClearButtonEnabled(True)
        first.addWidget(self.search, 1)
        self.add_button = QPushButton("เพิ่มวัสดุ" if material else "เพิ่มปุ๋ย")
        self.add_button.setProperty("role", "primary")
        self.add_button.clicked.connect(self.add)
        first.addWidget(self.add_button)
        layout.addLayout(first)
        filters = QHBoxLayout()
        self.category = QComboBox()
        self.category.setAccessibleName("กรองประเภท" + self.noun)
        self.category.addItem("ทุกประเภท", "")
        for name in FOLIAR_TYPES if material else FERTILIZER_TYPES:
            self.category.addItem(name, name)
        filters.addWidget(self.category, 1)
        self.include_inactive = QCheckBox("รวมที่ปิดใช้งาน")
        filters.addWidget(self.include_inactive)
        clear = QPushButton("ล้างตัวกรอง")
        clear.clicked.connect(self.clear_filters)
        filters.addWidget(clear)
        refresh = QPushButton("รีเฟรช")
        refresh.clicked.connect(self.refresh)
        filters.addWidget(refresh)
        layout.addLayout(filters)
        self.model = CatalogModel(material, self, conn)
        self.table, unused_proxy = table_view(self.model, self)
        self.proxy = CatalogProxy(self)
        self.proxy.setSourceModel(self.model)
        self.table.setModel(self.proxy)
        unused_proxy.deleteLater()
        self.table.setAccessibleName("ทะเบียน" + self.noun)
        self.photo_opener = ThumbnailOpener(self.table, self.model, self.proxy, self)
        self.table.sortByColumn(1 if material else 0, Qt.SortOrder.AscendingOrder)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        for column, width in enumerate([56, 160, 180, 240, 100, 130, 100, 110, 90] if material else [200, 160, 110, 110, 100, 100, 90]):
            header.resizeSection(column, width)
        header.setStretchLastSection(True)
        layout.addWidget(self.table, 1)
        self.summary = label("", "muted")
        layout.addWidget(self.summary)
        self.selection_summary = label("", "muted")
        layout.addWidget(self.selection_summary)
        self.error_label = label("", "error")
        self.error_label.hide()
        layout.addWidget(self.error_label)
        actions = QHBoxLayout()
        self.details_button = QPushButton("ดูรายละเอียด")
        self.details_button.clicked.connect(self.show_details)
        self.edit_button = QPushButton("แก้ไข")
        self.edit_button.clicked.connect(self.edit)
        self.photo_button = QPushButton("รูปภาพ…")
        self.photo_button.clicked.connect(self.manage_photo)
        self.toggle_button = QPushButton("ปิดใช้งาน")
        self.toggle_button.clicked.connect(self.toggle)
        self.delete_button = QPushButton("ลบรายการ…")
        self.delete_button.setProperty("role", "danger")
        self.delete_button.clicked.connect(self.delete)
        actions.addWidget(self.details_button)
        actions.addWidget(self.edit_button)
        actions.addWidget(self.photo_button)
        actions.addWidget(self.toggle_button)
        actions.addStretch()
        actions.addWidget(self.delete_button)
        layout.addLayout(actions)
        self.search.textChanged.connect(self.apply_filters)
        self.category.currentIndexChanged.connect(self.apply_filters)
        self.include_inactive.toggled.connect(self.refresh)
        self.table.selectionModel().selectionChanged.connect(self.update_selection)
        self.table.activated.connect(self.show_details)
        self.refresh()

    def selected_record(self):
        selected = self.table.selectionModel().selectedRows()
        if selected:
            return self.model.records[self.proxy.mapToSource(selected[0]).row()]
        return None

    def select_record(self, record_id):
        for row, record in enumerate(self.model.records):
            if record.id == record_id:
                index = self.proxy.mapFromSource(self.model.index(row, 0))
                if index.isValid():
                    self.table.selectRow(index.row())
                    self.table.scrollTo(index)
                break

    def refresh(self, _checked=False, select_id=None):
        selected = self.selected_record()
        target = select_id if select_id is not None else selected.id if selected else None
        self.error_label.hide()
        self.model.replace_records(self.list_records(self.conn, include_inactive=self.include_inactive.isChecked()))
        self.apply_filters()
        self.select_record(target)

    def apply_filters(self, *_):
        text = self.search.text().strip()
        self.proxy.query = (text if self.material else normalize_formula(text)).casefold()
        self.proxy.category = self.category.currentData()
        self.proxy.invalidate()
        count = self.proxy.rowCount()
        self.summary.setText(f"แสดง {count} จาก {len(self.model.records)} รายการ" if count else
                             "ไม่พบรายการ ลองล้างตัวกรอง รวมรายการที่ปิดใช้งาน หรือเพิ่มรายการใหม่")
        self.update_selection()

    def clear_filters(self):
        self.search.clear()
        self.category.setCurrentIndex(0)
        self.include_inactive.setChecked(False)

    def rate_text(self, data):
        if self.material:
            return (f"{plain_decimal(data.use_rate)} {data.package_unit} / น้ำ {plain_decimal(data.use_rate_liters)} ลิตร"
                    if data.use_rate > 0 else "ยังไม่กำหนด")
        return f"{plain_decimal(data.rate_per_tree)} กก./ต้น" if data.rate_per_tree is not None else "ยังไม่กำหนด"

    def update_selection(self, *_):
        record = self.selected_record()
        for button in (self.details_button, self.edit_button, self.photo_button, self.toggle_button, self.delete_button):
            button.setEnabled(record is not None)
        self.toggle_button.setText("เปิดใช้งาน" if record and not record.active else "ปิดใช้งาน")
        if record:
            self.selection_summary.setText(("อัตราใช้: " if self.material else "อัตราอ้างอิง: ") + self.rate_text(record.data))
        else:
            self.selection_summary.setText("เลือกแถวเพื่อดูรายละเอียดหรือแก้ไข")

    def current_record(self):
        selected = self.selected_record()
        record = self.get_record(self.conn, selected.id) if selected else None
        if selected and record is None:
            self.refresh()
        return record

    def after_save(self, record_id):
        with QSignalBlocker(self.search), QSignalBlocker(self.category):
            self.search.clear()
            self.category.setCurrentIndex(0)
        self.refresh(select_id=record_id)

    def add(self):
        dialog = self.editor_class(self.conn, parent=self)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self.after_save(dialog.result_id)

    def edit(self):
        record = self.current_record()
        if record:
            dialog = self.editor_class(self.conn, record, self)
            if dialog.exec() == QDialog.DialogCode.Accepted:
                self.after_save(dialog.result_id)

    def manage_photo(self):
        record = self.current_record()
        if record:
            dialog = PhotoManager(self.conn, "material" if self.material else "fertilizer", record, self)
            try:
                if dialog.exec() == QDialog.DialogCode.Accepted:
                    self.refresh(select_id=record.id)
            finally:
                dialog.deleteLater()

    def describe(self, record):
        data = record.data
        package = f"{plain_decimal(data.package_size)} {data.package_unit}" if self.material else f"{plain_decimal(data.package_kg)} กก."
        kind = data.material_type if self.material else data.fertilizer_type
        return f"{data.name}\nประเภท: {kind}\nขนาดบรรจุ: {package}" + ("" if self.material else f"\nสูตร: {data.formula or 'ไม่ระบุ'}")

    def mutate(self, operation, record_id=None):
        self.error_label.hide()
        try:
            operation()
        except ValidationError as error:
            self.error_label.setText(str(error))
            self.error_label.show()
            return
        except sqlite3.Error:
            logging.exception("Cannot change Qt catalog")
            self.error_label.setText("ทำรายการไม่ได้ กรุณาตรวจว่าไฟล์ข้อมูลไม่ถูกล็อก แล้วลองใหม่")
            self.error_label.show()
            return
        self.refresh(select_id=record_id)

    def toggle(self):
        record = self.current_record()
        if record and (not record.active or confirm(self, "ปิดใช้งาน" + self.noun,
                      self.describe(record) + "\n\nปิดใช้งานรายการนี้หรือไม่? ข้อมูลและประวัติยังอยู่ครบ เปิดกลับได้ภายหลัง", "ปิดใช้งาน")):
            self.mutate(lambda: self.set_active(self.conn, record.id, not record.active), record.id)

    def delete(self):
        record = self.current_record()
        if record and confirm(self, "ลบ" + self.noun, self.describe(record) +
                              "\n\nลบรายการนี้อย่างถาวรหรือไม่? การลบย้อนกลับไม่ได้\nรายการที่มีประวัติใช้งานให้ปิดใช้งานแทน", "ลบรายการถาวร"):
            self.mutate(lambda: self.delete_record(self.conn, record.id))

    def show_details(self, *_):
        record = self.current_record()
        if record is None:
            return
        from app.ui_qt.catalog_details import CatalogDetails
        dialog = CatalogDetails(self.conn, self.material, record, self.rate_text(record.data), self)
        try:
            dialog.exec()
        finally:
            dialog.deleteLater()



class CatalogPage(QWidget):
    def __init__(self, conn, db_path, parent=None):
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 24, 24, 16)
        layout.setSpacing(16)
        layout.addWidget(label("ทะเบียนวัสดุ", "title"))
        layout.addWidget(label("ทะเบียนกลาง • ใช้ร่วมกันทุกโปรไฟล์", "banner"))
        buttons = QHBoxLayout()
        self.buttons = {}
        for key, caption in (("material", "วัสดุทางใบ"), ("fertilizer", "ปุ๋ยทางดิน")):
            button = QPushButton(caption)
            button.setCheckable(True)
            button.clicked.connect(lambda _checked, name=key: self.show_kind(name))
            self.buttons[key] = button
            buttons.addWidget(button)
        buttons.addStretch()
        layout.addLayout(buttons)
        self.stack = QStackedWidget()
        self.materials = CatalogList(conn, True, self)
        self.fertilizers = CatalogList(conn, False, self)
        self.stack.addWidget(self.materials)
        self.stack.addWidget(self.fertilizers)
        layout.addWidget(self.stack, 1)
        footer = label("ไฟล์ข้อมูล: " + str(db_path), "muted")
        footer.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        layout.addWidget(footer)
        self.show_kind("material")

    def show_kind(self, kind):
        page = self.materials if kind == "material" else self.fertilizers
        self.stack.setCurrentWidget(page)
        for key, button in self.buttons.items():
            selected = key == kind
            button.setChecked(selected)
            button.setText(("• " if selected else "") + ("วัสดุทางใบ" if key == "material" else "ปุ๋ยทางดิน"))
        page.refresh()

    def refresh(self):
        self.materials.refresh()
        self.fertilizers.refresh()
