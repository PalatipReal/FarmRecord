"""นำเข้ารูป จัดกรอบ 1:1 และแสดงภาพ โดยยังไม่เขียนไฟล์จนกดบันทึก"""
import json
import math
import sqlite3
from pathlib import Path

from PySide6.QtCore import QByteArray, QBuffer, QEvent, QIODevice, QObject, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QImage, QImageReader, QPainter, QPen, QPixmap
from PySide6.QtWidgets import QDialog, QFileDialog, QHBoxLayout, QLabel, QMessageBox, QPushButton, QSizePolicy, QSlider, QVBoxLayout, QWidget

from app.core.validate import ValidationError
from app.db import media_repo
from app.ui_qt.widgets import label
from app.ui_qt.diagnostics import record_feedback


def load_image(path):
    path = Path(path)
    if path.stat().st_size > 32 * 1024 * 1024:
        raise ValidationError("รูปใหญ่เกิน 32 MB กรุณาเลือกรูปที่เล็กลง")
    reader = QImageReader(str(path))
    reader.setAutoTransform(True)
    size = reader.size()
    if not size.isValid() or size.width() * size.height() > 40_000_000:
        raise ValidationError("อ่านขนาดรูปไม่ได้ หรือรูปมีความละเอียดเกิน 40 ล้านพิกเซล")
    if max(size.width(), size.height()) > 2000:
        reader.setScaledSize(size.scaled(2000, 2000, Qt.AspectRatioMode.KeepAspectRatio))
    source = reader.read()
    if source.isNull():
        raise ValidationError("อ่านรูปไม่ได้ กรุณาเลือกไฟล์ JPG หรือ PNG ที่เปิดดูได้")
    source = source.scaled(2000, 2000, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation) if max(source.width(), source.height()) > 2000 else source
    image = QImage(source.size(), QImage.Format.Format_RGB32)
    image.fill(Qt.GlobalColor.white)
    painter = QPainter(image)
    painter.drawImage(0, 0, source)
    painter.end()
    return image


def jpeg(image, quality):
    data = QByteArray()
    stream = QBuffer(data)
    stream.open(QIODevice.OpenModeFlag.WriteOnly)
    if not image.save(stream, "JPEG", quality):
        raise ValidationError("เตรียมไฟล์รูปไม่ได้ กรุณาลองใหม่")
    stream.close()
    return bytes(data)


def render_crop(source, crop):
    scale, x, y = (float(crop[key]) for key in ("scale", "x", "y"))
    if not all(math.isfinite(value) for value in (scale, x, y)) or not 0 < scale <= 10000:
        raise ValidationError("ตำแหน่งจัดกรอบรูปไม่ถูกต้อง")
    target = QRectF(x, y, source.width() * scale, source.height() * scale)
    if not target.intersects(QRectF(0, 0, 800, 800)):
        raise ValidationError("กรุณาเลื่อนรูปกลับเข้ามาในกรอบ")
    image = QImage(800, 800, QImage.Format.Format_RGB32)
    image.fill(Qt.GlobalColor.white)
    painter = QPainter(image)
    painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
    painter.drawImage(target, source)
    painter.end()
    return image


def prepare_photo(source, crop):
    image = render_crop(source, crop)
    return {"source.jpg": jpeg(source, 92), "image.jpg": jpeg(image, 90),
            "thumb.jpg": jpeg(image.scaled(40, 40, Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation), 85)}


class CropCanvas(QWidget):
    zoom_requested = Signal(int)

    def __init__(self, source, parent=None):
        super().__init__(parent)
        self.source = source
        self.setMinimumSize(200, 200)
        self.setCursor(Qt.CursorShape.OpenHandCursor)
        self.fit_scale = min(800 / source.width(), 800 / source.height())
        self.drag = None
        self.fit(False)

    def fit(self, cover):
        self.scale = (max if cover else min)(800 / self.source.width(), 800 / self.source.height())
        self.x = (800 - self.source.width() * self.scale) / 2
        self.y = (800 - self.source.height() * self.scale) / 2
        self.update()

    def crop(self):
        return {"scale": self.scale, "x": self.x, "y": self.y}

    def zoom(self, percent):
        scale = self.fit_scale * percent / 100
        self.x = 400 - (400 - self.x) * scale / self.scale
        self.y = 400 - (400 - self.y) * scale / self.scale
        self.scale = scale
        self.update()

    def frame(self):
        side = max(1, min(self.width(), self.height()) - 24)
        return QRectF((self.width() - side) / 2, (self.height() - side) / 2, side, side)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.fillRect(self.rect(), QColor("#e2e7e1"))
        frame = self.frame()
        painter.fillRect(frame, Qt.GlobalColor.white)
        painter.save()
        painter.setClipRect(frame)
        painter.translate(frame.topLeft())
        painter.scale(frame.width() / 800, frame.height() / 800)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        painter.drawImage(QRectF(self.x, self.y, self.source.width() * self.scale, self.source.height() * self.scale), self.source)
        painter.restore()
        painter.setPen(QPen(QColor("#2d5942"), 2))
        painter.drawRect(frame)
        painter.end()

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton and self.frame().contains(event.position()):
            self.drag = event.position()
            self.setCursor(Qt.CursorShape.ClosedHandCursor)

    def mouseMoveEvent(self, event):
        if self.drag is not None:
            delta = (event.position() - self.drag) * (800 / self.frame().width())
            self.x += delta.x()
            self.y += delta.y()
            self.drag = event.position()
            self.update()

    def mouseReleaseEvent(self, event):
        self.drag = None
        self.setCursor(Qt.CursorShape.OpenHandCursor)

    def wheelEvent(self, event):
        self.zoom_requested.emit(10 if event.angleDelta().y() > 0 else -10)
        event.accept()


class CropDialog(QDialog):
    def __init__(self, source, crop=None, parent=None):
        super().__init__(parent)
        self.setWindowTitle("จัดกรอบรูป 1:1")
        self.resize(760, 680)
        self.setMinimumSize(560, 500)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 24, 24, 16)
        layout.addWidget(label("ลากรูปและซูมให้ได้ตำแหน่งที่ต้องการ", "heading"))
        self.canvas = CropCanvas(source, self)
        if crop:
            try:
                render_crop(source, crop)
                self.canvas.scale, self.canvas.x, self.canvas.y = (float(crop[key]) for key in ("scale", "x", "y"))
            except (KeyError, TypeError, ValueError, ValidationError):
                pass
        layout.addWidget(self.canvas, 1)
        modes = QHBoxLayout()
        for caption, cover in (("แสดงเต็มรูป", False), ("เต็มกรอบ", True)):
            button = QPushButton(caption)
            button.clicked.connect(lambda _checked, value=cover: self.fit(value))
            modes.addWidget(button)
        self.zoom_label = label("")
        modes.addWidget(self.zoom_label)
        modes.addStretch()
        layout.addLayout(modes)
        self.zoom = QSlider(Qt.Orientation.Horizontal)
        self.zoom.setAccessibleName("ซูมรูป")
        cover_ratio = max(source.width(), source.height()) / min(source.width(), source.height())
        self.zoom.setRange(10, max(400, math.ceil(cover_ratio * 200)))
        self.zoom.setValue(max(10, round(self.canvas.scale / self.canvas.fit_scale * 100)))
        self.zoom.valueChanged.connect(self.set_zoom)
        self.canvas.zoom_requested.connect(lambda delta: self.zoom.setValue(self.zoom.value() + delta))
        layout.addWidget(self.zoom)
        self.error = label("", "error")
        self.error.hide()
        layout.addWidget(self.error)
        actions = QHBoxLayout()
        cancel = QPushButton("ยกเลิก")
        cancel.clicked.connect(self.reject)
        accept = QPushButton("ใช้รูปนี้")
        accept.setProperty("role", "primary")
        accept.clicked.connect(self.use_crop)
        actions.addWidget(cancel)
        actions.addStretch()
        actions.addWidget(accept)
        layout.addLayout(actions)
        self.zoom_label.setText(f"{self.zoom.value()}%")

    def set_zoom(self, value):
        self.canvas.zoom(value)
        self.zoom_label.setText(f"{value}%")

    def fit(self, cover):
        self.canvas.fit(cover)
        self.zoom.blockSignals(True)
        self.zoom.setValue(round(self.canvas.scale / self.canvas.fit_scale * 100))
        self.zoom.blockSignals(False)
        self.zoom_label.setText(f"{self.zoom.value()}%")

    def use_crop(self):
        try:
            render_crop(self.canvas.source, self.canvas.crop())
        except ValidationError as error:
            self.error.setText(str(error))
            self.error.show()
            return
        self.accept()


class PhotoView(QLabel):
    def __init__(self, image=None):
        super().__init__()
        self.image = image or QImage()
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setMinimumSize(160, 160)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Expanding)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.display()

    def display(self):
        if self.image.isNull():
            self.clear()
            self.setText("ยังไม่มีรูป")
        else:
            self.setPixmap(QPixmap.fromImage(self.image).scaled(self.size(), Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation))


def show_photo(conn, info, title, parent):
    image = load_image(media_repo.photo_file(conn, info))
    dialog = QDialog(parent)
    dialog.setWindowTitle(title)
    dialog.resize(620, 660)
    dialog.setMinimumSize(360, 360)
    layout = QVBoxLayout(dialog)
    layout.addWidget(label(title, "heading"))
    layout.addWidget(PhotoView(image), 1)
    close = QPushButton("ปิด")
    close.clicked.connect(dialog.accept)
    layout.addWidget(close)
    try:
        dialog.exec()
    finally:
        dialog.deleteLater()


class PhotoManager(QDialog):
    def __init__(self, conn, kind, record, parent=None):
        super().__init__(parent)
        self.conn, self.kind, self.record = conn, kind, record
        self.info = media_repo.get_photo(conn, kind, record.id)
        self.expected = self.info["asset_id"] if self.info else None
        self.source, self.crop, self.files = None, None, None
        self.removed = False
        self.setWindowTitle("รูปภาพ " + record.data.name)
        self.resize(620, 540)
        self.setMinimumSize(480, 460)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 24, 24, 16)
        layout.addWidget(label(record.data.name, "heading"))
        self.preview = PhotoView()
        layout.addWidget(self.preview, 1)
        layout.addWidget(label("รูปเป็นตัวเลือก ใช้ร่วมกับทะเบียนและหน้าเลือกส่วนผสม", "muted"))
        actions = QHBoxLayout()
        for caption, method in (("เลือกรูป…", self.choose), ("จัดกรอบใหม่", self.recrop), ("เอารูปออก", self.remove)):
            button = QPushButton(caption)
            button.clicked.connect(method)
            actions.addWidget(button)
        layout.addLayout(actions)
        self.error = label("", "error")
        self.error.hide()
        layout.addWidget(self.error)
        footer = QHBoxLayout()
        cancel = QPushButton("ยกเลิก")
        cancel.clicked.connect(self.reject)
        self.save_button = QPushButton("บันทึกรูป")
        self.save_button.setProperty("role", "primary")
        self.save_button.setEnabled(False)
        self.save_button.clicked.connect(self.save)
        footer.addWidget(cancel)
        footer.addStretch()
        footer.addWidget(self.save_button)
        layout.addLayout(footer)
        if self.info:
            try:
                self.preview.image = load_image(media_repo.photo_file(conn, self.info))
            except (OSError, ValidationError) as error:
                self.fail(error)
        self.preview.display()

    def fail(self, error):
        self.error.setText(str(error) if isinstance(error, ValidationError) else "อ่านหรือบันทึกรูปไม่ได้ กรุณาตรวจไฟล์และสิทธิ์เขียนแล้วลองใหม่")
        self.error.show()
        record_feedback(self, "รูปทะเบียน", self.error.text())

    def choose(self):
        path, _ = QFileDialog.getOpenFileName(self, "เลือกรูปวัสดุ", "", "รูปภาพ (*.jpg *.jpeg *.png *.webp *.bmp)")
        if path:
            try:
                self.edit_crop(load_image(path))
            except (OSError, ValidationError) as error:
                self.fail(error)

    def recrop(self):
        try:
            if self.source is not None:
                self.edit_crop(self.source, self.crop)
            elif self.info and not self.removed:
                try:
                    crop = json.loads(self.info["crop_json"])
                except (ValueError, TypeError):
                    crop = None
                self.edit_crop(load_image(media_repo.photo_file(self.conn, self.info, "source.jpg")), crop)
        except (OSError, ValidationError) as error:
            self.fail(error)

    def edit_crop(self, source, crop=None):
        dialog = CropDialog(source, crop, self)
        try:
            if dialog.exec() == QDialog.DialogCode.Accepted:
                files = prepare_photo(source, dialog.canvas.crop())
                self.source, self.crop, self.files = source, dialog.canvas.crop(), files
                self.preview.image = QImage.fromData(files["image.jpg"])
                self.preview.display()
                self.removed = False
                self.error.hide()
                self.save_button.setEnabled(True)
        finally:
            dialog.deleteLater()

    def remove(self):
        self.source, self.crop, self.files = None, None, None
        self.removed = True
        self.preview.image = QImage()
        self.preview.display()
        self.save_button.setEnabled(self.info is not None)

    def save(self):
        try:
            if self.removed:
                media_repo.remove_photo(self.conn, self.kind, self.record.id, expected=self.expected)
            elif self.files:
                media_repo.save_photo(self.conn, self.kind, self.record.id, self.files, self.crop, expected=self.expected)
            else:
                return
        except (ValidationError, OSError, sqlite3.Error) as error:
            self.fail(error)
            return
        self.accept()


class ThumbnailOpener(QObject):
    requested = Signal(object)

    def __init__(self, table, model, proxy, parent):
        super().__init__(table)
        self.table, self.model, self.proxy, self.owner = table, model, proxy, parent
        table.setIconSize(QSize(40, 40))
        table.viewport().installEventFilter(self)
        self.requested.connect(self.open, Qt.ConnectionType.QueuedConnection)

    def eventFilter(self, watched, event):
        if event.type() == QEvent.Type.MouseButtonRelease and event.button() == Qt.MouseButton.LeftButton:
            index = self.table.indexAt(event.position().toPoint())
            if index.isValid() and index.column() == 0 and event.position().x() < self.table.visualRect(index).left() + 48:
                row = self.proxy.mapToSource(index).row()
                record = self.model.records[row]
                info = self.model.photos.get(record.id)
                if info:
                    self.requested.emit((info, record.data.name))
        return False

    def open(self, payload):
        try:
            show_photo(self.model.conn, payload[0], payload[1], self.owner)
        except (OSError, ValidationError) as error:
            QMessageBox.information(self.owner, "เปิดรูปไม่ได้", str(error))
