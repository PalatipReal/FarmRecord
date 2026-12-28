"""Catalog details, grouped for reading without changing catalog data."""
from PySide6.QtCore import Qt
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import QSizePolicy
from app.core.validate import ValidationError, plain_decimal
from app.db import media_repo
from app.ui_qt.detail_widgets import DetailDialog, field, section, text
from app.ui_qt.photo_widgets import load_image


class CatalogDetails(DetailDialog):
    def __init__(self, conn, material, record, rate_text, parent=None):
        super().__init__("รายละเอียดวัสดุทางใบ" if material else "รายละเอียดปุ๋ยทางดิน", parent)
        self.resize(700, 760)
        data = record.data
        self.heading(data.name, (data.material_type if material else data.fertilizer_type) + " • " + ("ใช้งาน" if record.active else "ปิดใช้งาน"))
        unit = data.package_unit if material else "กก."
        self.totals([("ราคาต่อบรรจุภัณฑ์", f"{data.price:,.2f} บาท", False),
                     ("ราคาต่อหน่วย", f"{data.unit_price:,.2f} บาท/{unit}", False)])
        info = media_repo.get_photo(conn, "material" if material else "fertilizer", record.id)
        if info:
            photo = text("")
            photo.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
            photo.setFixedSize(104, 104)
            photo.setAccessibleName("รูป " + data.name)
            try:
                image = load_image(media_repo.photo_file(conn, info))
                photo.setPixmap(QPixmap.fromImage(image).scaled(104, 104, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation))
            except (OSError, ValidationError):
                photo.setText("อ่านรูปไม่ได้")
            self.header_layout.insertWidget(0, photo)
        body = section(self.body, "ข้อมูลบรรจุภัณฑ์")
        size = data.package_size if material else data.package_kg
        field(body, "ขนาดบรรจุ", f"{plain_decimal(size)} {unit}")
        if material:
            body = section(self.body, "สารสำคัญและกลุ่มสาร")
            for index in (1, 2):
                field(body, f"สารสำคัญชุดที่ {index}", getattr(data, f"ingredient_{index}") or "ไม่ระบุ")
                field(body, f"กลุ่มสารชุดที่ {index}", getattr(data, f"group_{index}") or "ไม่ระบุ")
        else:
            field(body, "สูตร", data.formula or "ไม่ระบุ")
        body = section(self.body, "อัตราใช้" if material else "อัตราอ้างอิง")
        body.addWidget(text(rate_text, "name"))
        section(self.body, "หมายเหตุ").addWidget(text(data.note or "ไม่ได้ระบุ"))
