"""งานของ MCP ที่ทดสอบได้โดยไม่ต้องติดตั้ง SDK

อ่านผ่าน SQLite mode=ro; การเปลี่ยนข้อมูลเป็นคำขอรอผู้ใช้ยืนยันในแอปเท่านั้น
"""
import hashlib
from dataclasses import replace
import json
import re
import sqlite3
import uuid
from contextlib import contextmanager
from datetime import date, datetime, timezone
from decimal import Decimal, localcontext
from pathlib import Path

from app.core.activities import GeneralActivity
from app.core.calculations import PRECISION
from app.core.thaidate import parse_be, format_be
from app.core.validate import ValidationError, parse_decimal
from app.db import repo, spray_repo, activity_repo
from app.db.database import MIGRATIONS, atomic
from app.diagnostics import json_value, write_json, read_states, read_events

KINDS = {"spray": "spray_activities", "fertilizer": "fertilizer_activities", "general": "general_activities"}


def fingerprint(value):
    return hashlib.sha256(json.dumps(json_value(value), sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()


def review_hash(request):
    return fingerprint({key: request.get(key) for key in ("id", "db_path", "kind", "payload", "before_hash", "before", "after", "created_at")})


def require_id(value, label):
    if type(value) is not int or value <= 0:
        raise ValidationError(label + " ต้องเป็นเลข ID ที่มีอยู่จริง")
    return value


def iso_date(value):
    try:
        parsed = date.fromisoformat(value)
        if parsed.isoformat() != value:
            raise ValueError()
        return value
    except (TypeError, ValueError):
        raise ValidationError("วันที่ต้องเป็น ค.ศ. YYYY-MM-DD") from None


class FarmBridge:
    def __init__(self, db_path):
        self.db_path = Path(db_path).resolve()
        self.requests_folder = self.db_path.parent / "mcp_requests"
        self.diagnostics_folder = self.db_path.parent / "diagnostics"

    @contextmanager
    def read_db(self):
        if not self.db_path.is_file():
            raise ValidationError("ยังไม่มีฐานข้อมูล กรุณาเปิด FarmRecord ก่อน")
        conn = sqlite3.connect(self.db_path.as_uri() + "?mode=ro", uri=True, timeout=3)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA query_only=ON")
        try:
            if conn.execute("PRAGMA user_version").fetchone()[0] != len(MIGRATIONS):
                raise ValidationError("ฐานข้อมูลยังไม่ตรงกับโปรแกรม กรุณาเปิด FarmRecord รุ่นล่าสุดเพื่ออัปเกรดก่อน")
            yield conn
        finally:
            conn.close()

    def server_info(self):
        version = None
        if self.db_path.is_file():
            conn = sqlite3.connect(self.db_path.as_uri() + "?mode=ro", uri=True)
            try:
                version = conn.execute("PRAGMA user_version").fetchone()[0]
            finally:
                conn.close()
        return {"server": "farmrecord", "version": "0.1.0", "schema_version": version,
                "db_path": str(self.db_path), "diagnostics_folder": str(self.diagnostics_folder),
                "expected_schema": len(MIGRATIONS), "ready": version == len(MIGRATIONS),
                "writes": "proposals_only_user_approves_in_app", "transport": "stdio"}

    def list_profiles(self):
        with self.read_db() as conn:
            return [{"id": r["id"], "name": r["name"], "active": bool(r["active"])}
                    for r in repo.list_profiles(conn, True)]

    def list_plots(self, profile_id):
        require_id(profile_id, "profile_id")
        with self.read_db() as conn:
            return json_value([{"id": p.id, "profile_id": p.profile_id, "active": p.active,
                                "name": p.data.name, "crops": [json_value(c) for c in p.data.crops]}
                               for p in repo.list_plots(conn, profile_id, True)])

    def list_catalog(self, catalog, include_inactive=False):
        if catalog not in ("foliar", "fertilizer"):
            raise ValidationError("catalog ต้องเป็น foliar หรือ fertilizer")
        with self.read_db() as conn:
            records = repo.list_materials(conn, include_inactive) if catalog == "foliar" else repo.list_fertilizers(conn, include_inactive)
            return json_value([{"id": r.id, "active": r.active, "data": json_value(r.data)} for r in records])

    def _activity_rows(self, conn, profile_id, start_date, end_date, plot_id=None, kind=None):
        require_id(profile_id, "profile_id")
        iso_date(start_date)
        iso_date(end_date)
        if start_date > end_date:
            raise ValidationError("วันเริ่มต้องไม่เกินวันสิ้นสุด")
        if plot_id is not None:
            require_id(plot_id, "plot_id")
        if kind is not None and kind not in KINDS:
            raise ValidationError("kind ต้องเป็น spray, fertilizer หรือ general")
        result = []
        for selected in ([kind] if kind else KINDS):
            sql = f"SELECT * FROM {KINDS[selected]} WHERE profile_id=? AND activity_date BETWEEN ? AND ?"
            args = [profile_id, start_date, end_date]
            if plot_id is not None:
                sql += " AND plot_id=?"
                args.append(plot_id)
            for row in conn.execute(sql, args):
                result.append({"kind": selected, "id": row["id"], "profile_id": row["profile_id"],
                    "plot_id": row["plot_id"], "plot_name": row["plot_name"], "date_iso": row["activity_date"],
                    "date_be": format_be(date.fromisoformat(row["activity_date"])), "total_cost": row["total_cost"],
                    "activity_name": row["activity_name"] if selected == "general" else {"spray": "พ่นยา", "fertilizer": "ใส่ปุ๋ย"}[selected]})
        return sorted(result, key=lambda r: (r["date_iso"], r["kind"], r["id"]), reverse=True)

    def list_activities(self, profile_id, start_date, end_date, plot_id=None, kind=None, limit=100, offset=0):
        if type(limit) is not int or not 1 <= limit <= 200 or type(offset) is not int or offset < 0:
            raise ValidationError("limit ต้องเป็น 1–200 และ offset ไม่น้อยกว่า 0")
        with self.read_db() as conn:
            rows = self._activity_rows(conn, profile_id, start_date, end_date, plot_id, kind)
        return {"total_count": len(rows), "rows": rows[offset:offset+limit], "next_offset": offset+limit if offset+limit < len(rows) else None}

    def get_activity(self, kind, activity_id):
        if kind not in KINDS:
            raise ValidationError("kind ไม่ถูกต้อง")
        require_id(activity_id, "activity_id")
        with self.read_db() as conn:
            record = spray_repo.get_activity(conn, activity_id) if kind == "spray" else activity_repo.get_activity(conn, kind, activity_id)
            if record is None:
                raise ValidationError("ไม่พบกิจกรรม")
            return json_value(record)

    def summarize_costs(self, profile_id, start_date, end_date):
        with self.read_db() as conn:
            rows = self._activity_rows(conn, profile_id, start_date, end_date)
        groups = {}
        with localcontext() as ctx:
            ctx.prec = PRECISION
            total = Decimal("0")
            for row in rows:
                key = (row["plot_id"], row["kind"])
                group = groups.setdefault(key, {"plot_id": key[0], "plot_name": row["plot_name"], "kind": key[1], "count": 0, "total": Decimal("0")})
                group["count"] += 1
                group["total"] += Decimal(row["total_cost"])
                total += Decimal(row["total_cost"])
        return json_value({"profile_id": profile_id, "start_date": start_date, "end_date": end_date,
            "count": len(rows), "total_cost": total, "groups": list(groups.values()), "basis": "sum_of_saved_activity_totals"})

    def app_state(self):
        return {"instances": read_states(self.diagnostics_folder), "note": "fresh=true คือสถานะอัปเดตไม่เกิน 15 วินาที; running=false คือปิดโปรแกรมแล้ว"}

    def recent_errors(self, limit=20):
        return read_events(self.diagnostics_folder, limit)

    def _general(self, conn, payload):
        allowed = {"profile_id", "plot_id", "date_be", "activity_name", "labor_cost", "other_cost", "note", "activity_id"}
        if set(payload) - allowed:
            raise ValidationError("มีช่องข้อมูลที่ไม่รองรับ")
        for field in ("date_be", "activity_name", "note"):
            if not isinstance(payload.get(field, ""), str):
                raise ValidationError(field + " ต้องเป็นข้อความ")
        pid, plot = require_id(payload.get("profile_id"), "profile_id"), require_id(payload.get("plot_id"), "plot_id")
        aid = payload.get("activity_id")
        if aid is not None:
            require_id(aid, "activity_id")
        for field in ("labor_cost", "other_cost"):
            if not isinstance(payload.get(field, "0"), str):
                raise ValidationError("ค่าใช้จ่ายต้องเป็นข้อความตัวเลขฐานสิบ ไม่ใช้ float")
        data = GeneralActivity(pid, plot, parse_be(payload.get("date_be")), payload.get("activity_name", ""),
            parse_decimal(payload.get("labor_cost", "0"), "ค่าแรง"), parse_decimal(payload.get("other_cost", "0"), "ค่าใช้จ่ายอื่น"), payload.get("note", ""))
        result = data.validate()
        _, _, previous = activity_repo._context(conn, "general", data, aid)
        if previous is not None:
            data = replace(data, production=previous.data.production, journal=previous.data.journal)
        return data, aid, previous, result

    def _catalog_before(self, conn, payload):
        catalog = payload.get("catalog")
        if catalog not in ("foliar", "fertilizer") or payload.get("action") not in ("set_active", "delete"):
            raise ValidationError("catalog/action ไม่ถูกต้อง")
        if set(payload) - {"catalog", "record_id", "action", "active"}:
            raise ValidationError("มีช่องข้อมูลที่ไม่รองรับ")
        rid = require_id(payload.get("record_id"), "record_id")
        record = repo.get_material(conn, rid) if catalog == "foliar" else repo.get_fertilizer(conn, rid)
        if record is None:
            raise ValidationError("ไม่พบรายการทะเบียน")
        if payload["action"] == "set_active" and type(payload.get("active")) is not bool:
            raise ValidationError("active ต้องเป็น true หรือ false")
        if payload["action"] == "delete":
            table, column = ("spray_items", "material_id") if catalog == "foliar" else ("fertilizer_items", "fertilizer_id")
            if conn.execute(f"SELECT 1 FROM {table} WHERE {column}=? LIMIT 1", (rid,)).fetchone():
                raise ValidationError("รายการนี้มีประวัติใช้แล้ว ให้ปิดใช้งานแทนการลบ")
        return record

    def _preview(self, conn, kind, payload):
        if kind == "save_general":
            data, aid, before, result = self._general(conn, payload)
            return json_value(before), {"activity_id": aid, "data": json_value(data), "total_cost": str(result.total),
                "profile_name": before.profile_name if before else repo.get_profile(conn, data.profile_id)["name"],
                "plot_name": before.plot_name if before else repo.get_plot(conn, data.plot_id).data.name}
        if kind == "catalog_action":
            before = self._catalog_before(conn, payload)
            return json_value(before), {"catalog": payload["catalog"], "record_id": before.id, "action": payload["action"], "active": payload.get("active")}
        raise ValidationError("ชนิดคำขอไม่ถูกต้อง")

    def propose(self, kind, payload):
        with self.read_db() as conn:
            before, after = self._preview(conn, kind, payload)
        request = {"id": uuid.uuid4().hex, "status": "pending", "created_at": datetime.now(timezone.utc).isoformat(),
                   "db_path": str(self.db_path), "kind": kind, "payload": payload, "before_hash": fingerprint(before), "before": before, "after": after}
        write_json(self._request_path(request["id"]), request)
        return {"request_id": request["id"], "status": "pending_user_approval", "preview": {"before": before, "after": after},
                "instruction": "ยังไม่ได้บันทึกข้อมูล ให้ผู้ใช้เปิด FarmRecord > คำขอจาก AI ตรวจแล้วกดยืนยัน"}

    def _request_path(self, request_id):
        if not isinstance(request_id, str) or not re.fullmatch(r"[0-9a-f]{32}", request_id):
            raise ValidationError("request_id ไม่ถูกต้อง")
        return self.requests_folder / (request_id + ".json")

    def get_request(self, request_id):
        try:
            request = json.loads(self._request_path(request_id).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            raise ValidationError("ไม่พบคำขอหรืออ่านคำขอไม่ได้") from None
        if not isinstance(request, dict) or request.get("id") != request_id:
            raise ValidationError("ข้อมูลคำขอไม่ถูกต้อง")
        if request.get("db_path") is not None and request["db_path"] != str(self.db_path):
            raise ValidationError("คำขอนี้เป็นของไฟล์ข้อมูลอื่น")
        if (request.get("kind") not in ("save_general", "catalog_action") or
                request.get("status") not in ("pending", "applied", "rejected") or
                not all(key in request for key in ("payload", "before_hash", "before", "after", "created_at"))):
            raise ValidationError("โครงสร้างคำขอไม่ถูกต้อง")
        try:
            if not isinstance(request["payload"], dict) or not isinstance(request["after"], dict):
                raise ValueError()
            if request["before"] is not None and not isinstance(request["before"], dict):
                raise ValueError()
            if not isinstance(request["before_hash"], str) or not re.fullmatch(r"[0-9a-f]{64}", request["before_hash"]):
                raise ValueError()
            if datetime.fromisoformat(request["created_at"]).tzinfo is None:
                raise ValueError()
        except (ValueError, TypeError):
            raise ValidationError("โครงสร้างคำขอไม่ถูกต้อง") from None
        # ผลในฐานข้อมูลเป็นหลัก แม้เขียนไฟล์สถานะหลัง commit ไม่สำเร็จ
        with self.read_db() as conn:
            receipt = conn.execute("SELECT result_json FROM mcp_applied_requests WHERE request_id=?", (request_id,)).fetchone()
            if receipt:
                request.update(status="applied", result=json.loads(receipt[0]))
        return request

    def list_requests(self, limit=100):
        result = []
        for path in self.requests_folder.glob("*.json"):
            try:
                result.append(self.get_request(path.stem))
            except ValidationError:
                continue
        ordered = sorted(result, key=lambda r: r.get("created_at", ""), reverse=True)
        return ordered if limit is None else ordered[:limit]

    def reject(self, request_id, expected_hash=None):
        request = self.get_request(request_id)
        if expected_hash is not None and review_hash(request) != expected_hash:
            raise ValidationError("คำขอเปลี่ยนหลังเปิดตรวจ กรุณาเปิดรายละเอียดใหม่")
        if request["status"] != "pending":
            raise ValidationError("คำขอนี้ถูกจัดการไปแล้ว")
        request["status"] = "rejected"
        write_json(self._request_path(request_id), request)

    def approve(self, conn, request_id, expected_hash=None):
        """เรียกจากหน้าจอผู้ใช้เท่านั้น ไม่มีเครื่องมือนี้ใน MCP"""
        main_database = next((row[2] for row in conn.execute("PRAGMA database_list") if row[1] == "main"), "")
        if not main_database or Path(main_database).resolve() != self.db_path:
            raise ValidationError("ไฟล์ข้อมูลของหน้าจอกับคำขอไม่ตรงกัน")
        request = self.get_request(request_id)
        with atomic(conn):
            receipt = conn.execute("SELECT result_json FROM mcp_applied_requests WHERE request_id=?", (request_id,)).fetchone()
            if receipt:
                result = json.loads(receipt[0])
            else:
                if expected_hash is not None and review_hash(request) != expected_hash:
                    raise ValidationError("คำขอเปลี่ยนหลังเปิดตรวจ กรุณาเปิดรายละเอียดใหม่")
                if request["status"] != "pending":
                    raise ValidationError("คำขอนี้ไม่ได้รอการยืนยัน")
                kind, payload = request["kind"], request["payload"]
                before, after = self._preview(conn, kind, payload)
                if fingerprint(before) != request["before_hash"]:
                    raise ValidationError("ข้อมูลถูกแก้หลังสร้างคำขอแล้ว กรุณาปฏิเสธและให้ AI สร้างคำขอใหม่")
                if fingerprint(after) != fingerprint(request["after"]):
                    raise ValidationError("ผลของคำขอไม่ตรงกับข้อมูลที่เปิดตรวจ กรุณาปฏิเสธและให้ AI สร้างคำขอใหม่")
                if kind == "save_general":
                    data, aid, _, _ = self._general(conn, payload)
                    result = {"kind": "general", "activity_id": activity_repo.save_general_activity(conn, data, aid)}
                else:
                    catalog, rid, action = payload["catalog"], payload["record_id"], payload["action"]
                    if action == "delete":
                        (repo.delete_material if catalog == "foliar" else repo.delete_fertilizer)(conn, rid)
                    else:
                        (repo.set_material_active if catalog == "foliar" else repo.set_fertilizer_active)(conn, rid, payload["active"])
                    result = {"catalog": catalog, "record_id": rid, "action": action}
                conn.execute("INSERT INTO mcp_applied_requests (request_id, result_json) VALUES (?, ?)", (request_id, json.dumps(result)))
        request.update(status="applied", result=result)
        try:
            write_json(self._request_path(request_id), request)
        except OSError:
            pass  # receipt ในฐานข้อมูลป้องกันการทำซ้ำ แม้ไฟล์สถานะเขียนไม่ได้
        return result
