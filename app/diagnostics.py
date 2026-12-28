"""สถานะและเหตุการณ์สำหรับวิเคราะห์ปัญหา เก็บภายในโฟลเดอร์ข้อมูล"""
import json
import os
import time
import uuid
from dataclasses import asdict, is_dataclass
from datetime import datetime, timezone
from pathlib import Path


def json_value(value):
    return json.loads(json.dumps(asdict(value) if is_dataclass(value) else value,
                                default=str, ensure_ascii=False))


def write_json(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(path.name + "." + uuid.uuid4().hex + ".tmp")
    try:
        temp.write_text(json.dumps(json_value(value), ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(str(temp), str(path))
    finally:
        if temp.exists():
            temp.unlink()


class DiagnosticStore:
    def __init__(self, folder):
        self.folder = Path(folder)
        self.session = uuid.uuid4().hex
        self.state_path = self.folder / ("state-" + self.session + ".json")
        self.events_path = self.folder / "events.jsonl"

    def state(self, snapshot, running=True):
        try:
            write_json(self.state_path, {"session": self.session, "pid": os.getpid(),
                "updated_at": datetime.now(timezone.utc).isoformat(), "timestamp": time.time(),
                "running": running, "state": snapshot})
        except OSError:
            pass  # การวิเคราะห์ปัญหาต้องไม่ทำให้การใช้งานหลักหยุด

    def event(self, level, action, message, state=None, traceback_text=None):
        try:
            self.folder.mkdir(parents=True, exist_ok=True)
            if self.events_path.exists() and self.events_path.stat().st_size > 1000000:
                os.replace(str(self.events_path), str(self.events_path.with_suffix(".previous.jsonl")))
            value = {"timestamp": time.time(), "time": datetime.now(timezone.utc).isoformat(),
                     "session": self.session, "level": level, "action": action,
                     "message": str(message)[:8000], "state": state,
                     "traceback": traceback_text[-20000:] if traceback_text else None}
            with self.events_path.open("a", encoding="utf-8") as stream:
                stream.write(json.dumps(json_value(value), ensure_ascii=False) + "\n")
        except OSError:
            pass


def read_states(folder):
    result = []
    for path in Path(folder).glob("state-*.json"):
        try:
            value = json.loads(path.read_text(encoding="utf-8"))
            value["age_seconds"] = max(0, int(time.time() - value["timestamp"]))
            value["fresh"] = value.get("running", False) and value["age_seconds"] <= 15
            result.append(value)
        except (OSError, ValueError, KeyError, TypeError):
            continue
    return sorted(result, key=lambda row: row["timestamp"], reverse=True)[:5]


def read_events(folder, limit=20):
    limit = max(1, min(int(limit), 100))
    path = Path(folder) / "events.jsonl"
    if not path.exists():
        return []
    result = []
    for line in path.read_text(encoding="utf-8").splitlines()[-limit:]:
        try:
            result.append(json.loads(line))
        except ValueError:
            continue
    return result


def form_state(form):
    result = {"form": type(form).__name__, "profile_id": form.profile_id,
              "editing_id": form.editing_id, "dirty": form.dirty,
              "plot_id": form.plot_id() if hasattr(form, "plot_id") else form._plot_id()}
    for name in ("date_var", "water_var", "rate_var", "count_var", "name_var", "labor_var", "other_var", "status_var", "total_var"):
        if hasattr(form, name):
            result[name] = getattr(form, name).get()
    if hasattr(form, "items"):
        result["items"] = [json_value(item) for item in form.items]
    if hasattr(form, "targets"):
        result["available_targets"] = [json_value(t) for t in form.targets]
    if hasattr(form, "unmatched"):
        result["unmatched_rows"] = sorted(form.unmatched)
    if hasattr(form, "target_list"):
        result["selected_target_rows"] = list(form.target_list.curselection())
    if hasattr(form, "target_combo"):
        result["selected_target_row"] = form.target_combo.current()
    return result
