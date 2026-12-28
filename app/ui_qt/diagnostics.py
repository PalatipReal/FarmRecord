"""สถานะสด/ข้อผิดพลาด Qt ใช้ DiagnosticStore และ freshness เดียวกับ MCP เดิม"""
import logging
import traceback

from PySide6.QtCore import QObject, QTimer
from PySide6.QtWidgets import QApplication, QComboBox, QLineEdit, QPlainTextEdit

from app.diagnostics import DiagnosticStore, json_value


def input_state(widget):
    values = {}
    for field in widget.findChildren(QLineEdit):
        name = field.accessibleName()
        if name:
            values[name] = field.text()
    for field in widget.findChildren(QPlainTextEdit):
        name = field.accessibleName()
        if name:
            values[name] = field.toPlainText()
    for field in widget.findChildren(QComboBox):
        name = field.accessibleName()
        if name:
            values[name] = {"text": field.currentText(), "id": json_value(field.currentData())}
    return values


def qt_form_state(form):
    result = {"form": type(form).__name__, "kind": getattr(form, "kind", "spray"),
              "profile_id": form.profile_id, "plot_id": form.plot_id, "editing_id": form.editing_id,
              "dirty": form.dirty, "inputs": input_state(form), "items": [json_value(item) for item in form.items],
              "status": form.status_label.text(), "total": form.total_label.text()}
    if hasattr(form, "selected_targets"):
        result["selected_targets"] = [json_value(target) for target in form.selected_targets()]
        result["quantity_pending"] = form.quantity_pending()
    return result


def record_feedback(widget, action, message, level="warning"):
    source = widget
    while widget is not None:
        if hasattr(widget, "record_diagnostic"):
            widget.record_diagnostic(level, action, message, source=source)
            return
        widget = widget.parentWidget()


class DiagnosticLogHandler(logging.Handler):
    def __init__(self, controller):
        super().__init__(logging.ERROR)
        self.controller = controller

    def emit(self, record):
        detail = "".join(traceback.format_exception(*record.exc_info)) if record.exc_info else None
        self.controller.record("error", record.name, record.getMessage(), traceback_text=detail)


class QtDiagnostics(QObject):
    def __init__(self, window):
        super().__init__(window)
        self.window = window
        self.store = DiagnosticStore(window.db_path.parent / "diagnostics")
        self.stopped = False
        self.timer = QTimer(self)
        self.timer.setInterval(2000)
        self.timer.timeout.connect(self.heartbeat)
        self.handler = DiagnosticLogHandler(self)
        logging.getLogger().addHandler(self.handler)
        self.heartbeat()
        self.timer.start()

    def snapshot(self):
        from app import APP_VERSION
        state = {"app_version": APP_VERSION, "framework": "PySide6", "db_path": str(self.window.db_path.resolve()),
                 "profile_id": self.window.current_profile_id, "page": self.window.current_page,
                 "activity_kind": self.window.activity_kind,
                 "forms": [qt_form_state(form) for form in self.window.activity_pages.values()]}
        modal = QApplication.activeModalWidget()
        if modal and modal.window() != self.window:
            state["dialog"] = {"type": type(modal).__name__, "title": modal.windowTitle(), "inputs": input_state(modal)}
            if hasattr(modal, "page"):
                state["dialog"]["form"] = qt_form_state(modal.page)
        return state

    def heartbeat(self):
        if not self.stopped:
            self.store.state(self.snapshot())

    def record(self, level, action, message, source=None, traceback_text=None):
        if self.stopped:
            return
        state = self.snapshot()
        if source is not None:
            state["source_context"] = {"source": type(source).__name__, "inputs": input_state(source)}
        self.store.state(state)
        self.store.event(level, action, message, state, traceback_text)

    def stop(self):
        if not self.stopped:
            self.timer.stop()
            self.stopped = True
            logging.getLogger().removeHandler(self.handler)
            self.store.state(self.snapshot(), running=False)
