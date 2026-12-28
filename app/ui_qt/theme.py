"""รูปแบบร่วมสำหรับหน้าจอ Qt"""
STYLE = """
QWidget { color: #263b33; font-family: 'Tahoma'; font-size: 11pt; }
QMainWindow, QDialog { background: #f4f6f2; }
QWidget#sidebar { background: #193d31; }
QWidget#sidebar QLabel { color: #d9e6db; }
QWidget#sidebar QLabel[role='brand'] { color: white; font-size: 22pt; font-weight: bold; }
QWidget#sidebar QPushButton { text-align: left; padding: 10px 14px; border: 0; color: #d9e6db; background: transparent; }
QWidget#sidebar QPushButton:checked { background: #2c5844; color: white; border-left: 4px solid #c5d89a; font-weight: bold; }
QWidget#sidebar QPushButton:disabled { color: #97b0a2; }
QWidget#sidebar QPushButton:focus { border: 2px solid #d7e4ac; }
QFrame[role='card'] { background: white; border: 1px solid #dce3d9; border-radius: 10px; }
QLabel[role='title'] { font-size: 21pt; font-weight: bold; }
QLabel[role='heading'] { font-size: 14pt; font-weight: bold; }
QLabel[role='muted'] { color: #607166; }
QLabel[role='error'] { color: #9c3029; background: #fff0eb; padding: 10px; border-radius: 6px; }
QLabel[role='value'] { font-size: 23pt; font-weight: bold; color: #24563d; }
QLabel[role='banner'] { background: #e7efda; color: #36522d; padding: 10px 14px; border-radius: 6px; }
QPushButton { min-height: 36px; padding: 2px 14px; background: white; border: 1px solid #bdcabd; border-radius: 6px; }
QPushButton:hover { background: #edf3e7; }
QPushButton:pressed { background: #dce8d2; }
QPushButton:checked { background: #e0ead6; border: 2px solid #487949; font-weight: bold; }
QPushButton:focus, QLineEdit:focus, QTableView:focus, QTreeView:focus { border: 2px solid #487949; }
QPushButton[role='primary'] { background: #28593f; color: white; border: 1px solid #28593f; font-weight: bold; }
QPushButton[role='primary']:hover { background: #346d4d; }
QPushButton[role='primary']:focus { border: 2px solid #a9c479; }
QPushButton:disabled { background: #edf0eb; color: #78877c; border-color: #dce3d9; }
QPushButton[role='danger'] { color: #9c3029; border-color: #d9aaa1; }
QPushButton[role='danger']:disabled { color: #78877c; border-color: #dce3d9; }
QComboBox { min-height: 36px; padding: 2px 8px; background: white; border: 1px solid #bdcabd; border-radius: 6px; }
QComboBox:focus { border: 2px solid #487949; }
QPlainTextEdit { background: white; border: 1px solid #bdcabd; border-radius: 6px; padding: 8px; }
QLineEdit { min-height: 36px; padding: 2px 10px; border: 1px solid #bdcabd; border-radius: 6px; background: white; }
QCheckBox { spacing: 8px; padding: 6px 0; }
QListWidget { background: white; border: 1px solid #dce3d9; border-radius: 4px; }
QListWidget::item { padding: 4px 6px; }
QTableView { background: white; alternate-background-color: #f6f8f3; border: 1px solid #dce3d9; border-radius: 4px; gridline-color: #e6ebe2; selection-background-color: #dbe9cd; selection-color: #193d31; }
QTableView::item { padding: 0 8px; }
QTreeView { background: white; alternate-background-color: #f6f8f3; border: 1px solid #dce3d9; selection-background-color: #dbe9cd; selection-color: #193d31; }
QTreeView::item { padding: 6px 8px; }
QHeaderView::section { padding: 10px 8px; background: #edf2e8; color: #435b48; border: 0; border-bottom: 1px solid #dce3d9; font-weight: bold; }
QScrollArea { border: 0; background: transparent; }
QScrollArea > QWidget > QWidget { background: #f4f6f2; }
QTextEdit { background: white; border: 1px solid #dce3d9; border-radius: 6px; padding: 10px; }
QToolTip { background: #193d31; color: white; border: 0; padding: 6px; }
"""
