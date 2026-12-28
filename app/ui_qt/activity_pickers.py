"""เลือกแปลง/วัสดุจากตารางที่ค้นหาได้สำหรับหน้ากิจกรรม"""
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QComboBox, QDialog, QHBoxLayout, QHeaderView, QPushButton, QVBoxLayout

from app.core.materials import FOLIAR_TYPES
from app.core.fertilizers import FERTILIZER_TYPES, normalize_formula
from app.core.plots import format_area
from app.db import repo
from app.ui_qt.catalog_page import CatalogModel, CatalogProxy
from app.ui_qt.forms import text_field
from app.ui_qt.widgets import TableModel, label, table_view
from app.ui_qt.photo_widgets import ThumbnailOpener


class RecordPicker(QDialog):
    def __init__(self, title, records, model, parent=None, material=False, current_id=None, fertilizer=False):
        super().__init__(parent)
        self.records = list(records)
        self.selected_id = None
        self.material = material or fertilizer
        self.fertilizer = fertilizer
        self.setWindowTitle(title)
        self.resize(860, 540)
        self.setMinimumSize(680, 420)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 24, 24, 24)
        layout.setSpacing(12)
        layout.addWidget(label(title, "heading"))
        self.search = text_field("", "ค้นหา" + title)
        self.search.setPlaceholderText("ค้นหาชื่อหรือสูตรปุ๋ย เช่น 15-15-15" if fertilizer else
                                       "ค้นหาชื่อ สารสำคัญ หรือกลุ่มสาร" if material else "ค้นหาชื่อแปลงหรือพืช")
        self.search.setClearButtonEnabled(True)
        layout.addWidget(self.search)
        self.category = None
        if self.material:
            self.category = QComboBox()
            self.category.setAccessibleName("กรองประเภทปุ๋ย" if fertilizer else "กรองประเภทวัสดุ")
            self.category.addItem("ทุกประเภท", "")
            for name in (FERTILIZER_TYPES if fertilizer else FOLIAR_TYPES):
                self.category.addItem(name, name)
            layout.addWidget(self.category)
        self.model = model
        self.table, self.proxy = table_view(model, self)
        if self.material:
            old = self.proxy
            self.proxy = CatalogProxy(self)
            self.proxy.setSourceModel(model)
            self.table.setModel(self.proxy)
            old.deleteLater()
            self.photo_opener = ThumbnailOpener(self.table, model, self.proxy, self)
            self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
            self.table.horizontalHeader().setStretchLastSection(True)
            for column, width in enumerate((220, 150, 115, 110, 100, 100) if material else (220, 115, 90, 95, 110, 90, 90)):
                self.table.horizontalHeader().resizeSection(column, width)
        self.table.sortByColumn(0, Qt.SortOrder.AscendingOrder)
        layout.addWidget(self.table, 1)
        self.summary = label("", "muted")
        layout.addWidget(self.summary)
        buttons = QHBoxLayout()
        self.photo_button = None
        if self.material:
            self.photo_button = QPushButton("ดูรูปใหญ่")
            self.photo_button.clicked.connect(self.preview_photo)
            buttons.addWidget(self.photo_button)
        buttons.addStretch()
        cancel = QPushButton("ยกเลิก")
        cancel.clicked.connect(self.reject)
        self.choose_button = QPushButton("เลือกปุ๋ยนี้" if fertilizer else "เลือกวัสดุนี้" if material else "เลือกแปลงนี้")
        self.choose_button.setProperty("role", "primary")
        self.choose_button.setDefault(True)
        self.choose_button.clicked.connect(self.choose)
        buttons.addWidget(cancel)
        buttons.addWidget(self.choose_button)
        layout.addLayout(buttons)
        self.table.selectionModel().selectionChanged.connect(self.update_selection)
        self.table.activated.connect(self.choose)
        self.search.textChanged.connect(self.filter_records)
        if self.category:
            self.category.currentIndexChanged.connect(self.filter_records)
        for row, record in enumerate(self.records):
            if record.id == current_id:
                self.table.selectRow(self.proxy.mapFromSource(model.index(row, 0)).row())
        self.filter_records()
        self.search.setFocus()

    def filter_records(self, *_):
        if self.material:
            self.proxy.query = self.search.text().strip().casefold()
            if self.fertilizer:
                self.proxy.query = normalize_formula(self.proxy.query)
            self.proxy.category = self.category.currentData()
            self.proxy.invalidate()
        else:
            self.proxy.setFilterFixedString(self.search.text().strip())
        count = self.proxy.rowCount()
        self.summary.setText(f"พบ {count} รายการ" if count else "ไม่พบรายการที่เปิดใช้งาน ลองเปลี่ยนคำค้นหา หรือตรวจข้อมูลในทะเบียน/แปลง")
        self.update_selection()

    def update_selection(self, *_):
        selected = self.table.selectionModel().selectedRows()
        self.choose_button.setEnabled(bool(selected))
        if self.photo_button is not None:
            record = self.records[self.proxy.mapToSource(selected[0]).row()] if selected else None
            self.photo_button.setEnabled(bool(record and record.id in self.model.photos))

    def preview_photo(self):
        selected = self.table.selectionModel().selectedRows()
        if selected:
            record = self.records[self.proxy.mapToSource(selected[0]).row()]
            info = self.model.photos.get(record.id)
            if info:
                self.photo_opener.open((info, record.data.name))

    def choose(self, *_):
        selected = self.table.selectionModel().selectedRows()
        if selected:
            row = self.proxy.mapToSource(selected[0]).row()
            self.selected_id = self.records[row].id
            self.accept()


class PlotPicker(RecordPicker):
    def __init__(self, conn, profile_id, current_id=None, parent=None):
        records = repo.list_plots(conn, profile_id) if profile_id else []
        model = TableModel(["ชื่อแปลง", "พืช", "จำนวนต้น", "พื้นที่"])
        model.replace([(r.data.name, ", ".join(dict.fromkeys(c.crop_name for c in r.data.crops)),
                        sum(c.tree_count for c in r.data.crops), format_area(r.data.area) or "ไม่ระบุ") for r in records])
        super().__init__("เลือกแปลง", records, model, parent, current_id=current_id)
        model.setParent(self)


class MaterialPicker(RecordPicker):
    def __init__(self, conn, excluded_ids=(), parent=None):
        records = [r for r in repo.list_materials(conn) if r.id not in excluded_ids]
        model = CatalogModel(True, None, conn)
        model.replace_records(records)
        super().__init__("เลือกวัสดุลงส่วนผสม", records, model, parent, material=True)
        model.setParent(self)


class FertilizerPicker(RecordPicker):
    def __init__(self, conn, current_id=None, parent=None):
        records = repo.list_fertilizers(conn)
        model = CatalogModel(False, None, conn)
        model.replace_records(records)
        super().__init__("เลือกปุ๋ย", records, model, parent, current_id=current_id, fertilizer=True)
        model.setParent(self)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        self.table.horizontalHeader().setStretchLastSection(True)
        for column, width in enumerate((220, 115, 90, 95, 110, 90, 90)):
            self.table.horizontalHeader().resizeSection(column, width)
