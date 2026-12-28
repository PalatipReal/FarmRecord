"""Read-only detail layouts shared by catalog and activity dialogs."""
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QDialog, QFrame, QHBoxLayout, QLabel, QPushButton, QScrollArea, QSizePolicy, QVBoxLayout, QWidget
from app.ui_qt.widgets import label

STYLE = """
QLabel[detail='title'] { font-size: 21pt; font-weight: bold; color: #193d31; }
QLabel[detail='section'] { font-size: 13pt; font-weight: bold; color: #244e37; background: #e5eedb; padding: 8px 12px; border-radius: 5px; }
QLabel[detail='caption'] { color: #607166; }
QLabel[detail='name'] { font-size: 13pt; font-weight: bold; color: #263b33; }
QLabel[detail='amount'] { font-size: 16pt; font-weight: bold; color: #24563d; }
QFrame[detail='card'] { background: white; border: 1px solid #dce3d9; border-radius: 7px; }
QFrame[detail='total'] { background: #28593f; border-radius: 7px; }
QFrame[detail='total'] QLabel { color: white; background: transparent; }
"""


def text(value, role=None):
    widget = label(str(value))
    if role:
        widget.setProperty("detail", role)
    widget.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse | Qt.TextInteractionFlag.TextSelectableByKeyboard)
    widget.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
    return widget


def card():
    frame = QFrame()
    frame.setProperty("detail", "card")
    layout = QVBoxLayout(frame)
    layout.setContentsMargins(14, 12, 14, 12)
    layout.setSpacing(8)
    return frame, layout


def field(layout, caption, value):
    row = QHBoxLayout()
    row.setSpacing(16)
    row.addWidget(text(caption, "caption"), 1)
    row.addWidget(text(value), 2)
    layout.addLayout(row)


def section(layout, title):
    layout.addWidget(text(title, "section"))
    frame, body = card()
    layout.addWidget(frame)
    return body


def summary(values):
    widget = QWidget()
    row = QHBoxLayout(widget)
    row.setContentsMargins(0, 0, 0, 0)
    row.setSpacing(10)
    for caption, value, prominent in values:
        frame, body = card()
        if prominent:
            frame.setProperty("detail", "total")
        body.addWidget(text(caption, "caption"))
        body.addWidget(text(value, "amount"))
        row.addWidget(frame, 1)
    return widget


class DetailDialog(QDialog):
    def __init__(self, title, parent=None):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setStyleSheet(STYLE)
        self.resize(820, 740)
        self.setMinimumSize(600, 480)
        self.outer = QVBoxLayout(self)
        self.outer.setContentsMargins(20, 18, 20, 16)
        self.outer.setSpacing(12)
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        content = QWidget()
        self.body = QVBoxLayout(content)
        self.body.setContentsMargins(0, 0, 8, 0)
        self.body.setSpacing(12)
        self.body.setAlignment(Qt.AlignmentFlag.AlignTop)
        self.scroll.setWidget(content)
        self.outer.addWidget(self.scroll, 1)
        footer = QHBoxLayout()
        footer.addStretch()
        close = QPushButton("ปิดรายละเอียด")
        close.clicked.connect(self.accept)
        close.setDefault(True)
        footer.addWidget(close)
        self.outer.addLayout(footer)

    def heading(self, title, subtitle):
        header = QWidget()
        self.header_layout = QHBoxLayout(header)
        self.header_layout.setContentsMargins(0, 0, 0, 0)
        self.header_layout.setSpacing(16)
        body = QVBoxLayout()
        self.header_layout.addLayout(body, 1)
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(5)
        body.addWidget(text(title, "title"))
        body.addWidget(text(subtitle, "caption"))
        self.outer.insertWidget(0, header)

    def totals(self, values):
        self.outer.insertWidget(self.outer.indexOf(self.scroll), summary(values))
