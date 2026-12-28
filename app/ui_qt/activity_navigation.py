"""แถบเลือกกิจกรรมร่วมกัน แต่ละหน้าคงแบบร่างของตนเองเมื่อสลับประเภท"""
from PySide6.QtWidgets import QHBoxLayout, QPushButton
from app.ui_qt.widgets import label

ACTIVITY_LABELS = {"spray": "พ่นยา", "fertilizer": "ใส่ปุ๋ย", "general": "กิจกรรมทั่วไป"}


def hide_layout_widgets(layout):
    for index in range(layout.count()):
        widget = layout.itemAt(index).widget()
        if widget:
            widget.hide()


def activity_kind_bar(app_window, current):
    bar = QHBoxLayout()
    for key, caption in ACTIVITY_LABELS.items():
        if key == current:
            bar.addWidget(label("• " + caption, "heading"))
        else:
            button = QPushButton(caption)
            button.clicked.connect(lambda _checked, kind=key: app_window.show_activity(kind))
            bar.addWidget(button)
    bar.addStretch()
    return bar
