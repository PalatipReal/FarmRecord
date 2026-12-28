"""เลือกโปรไฟล์จากรายการที่ค้นหาได้ โดยคืนค่า ID เท่านั้น"""
from PySide6.QtWidgets import QDialog, QHBoxLayout, QLineEdit, QPushButton, QVBoxLayout

from app.ui_qt.widgets import TableModel, label, table_view


class ProfilePicker(QDialog):
    def __init__(self, profiles, current_id, parent=None):
        super().__init__(parent)
        self.setWindowTitle("เลือกโปรไฟล์ที่ใช้งาน")
        self.resize(760, 480)
        self.setMinimumSize(560, 380)
        self.selected_profile_id = None
        self.profiles = list(profiles)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 24, 24, 24)
        layout.setSpacing(12)
        layout.addWidget(label("เลือกโปรไฟล์ที่ใช้งาน", "heading"))
        self.search = QLineEdit()
        self.search.setPlaceholderText("ค้นหาชื่อโปรไฟล์หรือชื่อเจ้าของ")
        self.search.setAccessibleName("ค้นหาโปรไฟล์")
        layout.addWidget(self.search)
        self.model = TableModel(["ชื่อโปรไฟล์", "ชื่อเจ้าของ"], self)
        self.table, self.proxy = table_view(self.model, self)
        self.model.replace([(p["name"], p["owner_name"]) for p in self.profiles])
        self.table.sortByColumn(0, self.table.horizontalHeader().sortIndicatorOrder())
        layout.addWidget(self.table, 1)
        self.result_label = label("", "muted")
        layout.addWidget(self.result_label)
        buttons = QHBoxLayout()
        buttons.addStretch()
        cancel = QPushButton("ยกเลิก")
        cancel.clicked.connect(self.reject)
        self.choose = QPushButton("ใช้โปรไฟล์นี้")
        self.choose.setProperty("role", "primary")
        self.choose.setDefault(True)
        self.choose.clicked.connect(self.accept_selection)
        buttons.addWidget(cancel)
        buttons.addWidget(self.choose)
        layout.addLayout(buttons)
        self.search.textChanged.connect(self.filter_profiles)
        self.table.selectionModel().selectionChanged.connect(self.update_selection)
        self.table.activated.connect(self.accept_selection)
        self.proxy.rowsInserted.connect(self.update_selection)
        self.proxy.rowsRemoved.connect(self.update_selection)
        for row, profile in enumerate(self.profiles):
            if profile["id"] == current_id:
                index = self.proxy.mapFromSource(self.model.index(row, 0))
                self.table.selectRow(index.row())
                break
        self.update_selection()
        self.search.setFocus()

    def filter_profiles(self, text):
        self.proxy.setFilterFixedString(text.strip())
        self.update_selection()

    def update_selection(self, *_):
        self.choose.setEnabled(bool(self.table.selectionModel().selectedRows()))
        count = self.proxy.rowCount()
        self.result_label.setText(f"พบ {count} โปรไฟล์" if count else "ไม่พบโปรไฟล์ ลองเปลี่ยนคำค้นหา")

    def accept_selection(self, *_):
        selected = self.table.selectionModel().selectedRows()
        if selected:
            row = self.proxy.mapToSource(selected[0]).row()
            self.selected_profile_id = self.profiles[row]["id"]
            self.accept()
