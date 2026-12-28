"""เขียนไฟล์ส่งออกให้ครบก่อนแทนที่ไฟล์เดิม ไม่แตะข้อมูลธุรกิจ"""
import os
import tempfile
from pathlib import Path

from app.core.validate import ValidationError


def save_text(path, text):
    path = Path(path)
    if path.is_file():
        with path.open("rb") as stream:
            if stream.read(16) == b"SQLite format 3\x00":
                raise ValidationError("ปลายทางเป็นฐานข้อมูล กรุณาเลือกชื่อไฟล์ส่งออกใหม่")
    descriptor, temporary = tempfile.mkstemp(prefix=".farm-ai-", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8", newline="\n") as stream:
            stream.write(text)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        Path(temporary).unlink(missing_ok=True)
    return path
