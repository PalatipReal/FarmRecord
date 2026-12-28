"""ค้นกิจกรรมทุกประเภทและอ่านชื่อวัสดุจาก snapshot ณ วันที่บันทึก"""
import json
from datetime import date
from decimal import Decimal
from app.core.production import ProductionTag, decode_tags, matches_tags
from app.core.journal import read_journal
from app.core.calculations import split_activity_costs

ACTIVITY_TABLES = {
    "spray": "spray_activities",
    "fertilizer": "fertilizer_activities",
    "general": "general_activities",
}


def _item_names_by_activity(conn, kind, profile_id, start_date=None, end_date=None):
    if kind == "spray":
        header, items = ACTIVITY_TABLES[kind], "spray_items"
    elif kind == "fertilizer":
        header, items = ACTIVITY_TABLES[kind], "fertilizer_items"
    else:
        return {}
    sql = (f"SELECT a.id, i.snapshot_json FROM {header} a "
           f"JOIN {items} i ON i.activity_id=a.id WHERE a.profile_id=?")
    args = [profile_id]
    if start_date is not None:
        sql += " AND a.activity_date>=?"
        args.append(start_date)
    if end_date is not None:
        sql += " AND a.activity_date<=?"
        args.append(end_date)
    result = {}
    for row in conn.execute(sql, args):
        snapshot = json.loads(row["snapshot_json"])
        result.setdefault(row["id"], []).append(snapshot)
    return result


def list_filter_options(conn, profile_id):
    """ตัวเลือกแปลง วัสดุ และกิจกรรมจากประวัติของโปรไฟล์"""
    plots = {}
    for table in ACTIVITY_TABLES.values():
        rows = conn.execute(
            f"SELECT plot_id, plot_name FROM {table} WHERE profile_id=? "
            "ORDER BY activity_date DESC, id DESC", (profile_id,))
        for row in rows:
            plots.setdefault(row["plot_id"], row["plot_name"])

    materials = set()
    for kind in ("spray", "fertilizer"):
        for items in _item_names_by_activity(conn, kind, profile_id).values():
            materials.update(item.get("name", "") for item in items if item.get("name"))

    activity_names = [row["activity_name"] for row in conn.execute(
        "SELECT DISTINCT activity_name FROM general_activities WHERE profile_id=? ORDER BY activity_name",
        (profile_id,))]
    activities = [("all", "ทุกประเภทกิจกรรม"), ("spray", "พ่นยา"),
                   ("fertilizer", "ใส่ปุ๋ย"), ("general", "กิจกรรมทั่วไปทั้งหมด")]
    activities.extend((f"general:{name}", f"ทั่วไป — {name}") for name in activity_names)
    return {
        "plots": [(plot_id, name) for plot_id, name in sorted(plots.items(), key=lambda pair: pair[1].casefold())],
        "materials": sorted(materials, key=str.casefold),
        "activities": activities,
    }


def search_history(conn, profile_id, start_date, end_date, plot_id=None,
                   activity_filter="all", material_filter="", cycle_id=None, phase_id=None, crop_name="", record_year=None, stage_id=None):
    """คืนกิจกรรมที่ตรงตัวกรอง เรียงวันที่ใหม่ก่อน พร้อมต้นทุน Decimal"""
    start = date.fromisoformat(start_date) if isinstance(start_date, str) else start_date
    end = date.fromisoformat(end_date) if isinstance(end_date, str) else end_date
    if start > end:
        raise ValueError("วันเริ่มต้องไม่เกินวันสิ้นสุด")
    kind_filter = activity_filter
    general_name = None
    if activity_filter.startswith("general:"):
        kind_filter, general_name = "general", activity_filter[len("general:"):]
    kinds = list(ACTIVITY_TABLES) if kind_filter == "all" else [kind_filter]
    records = []
    for kind in kinds:
        if kind not in ACTIVITY_TABLES:
            raise ValueError("ตัวกรองประเภทกิจกรรมไม่ถูกต้อง")
        table = ACTIVITY_TABLES[kind]
        fields = "id, profile_id, plot_id, plot_name, activity_date, total_cost, labor_cost, production_json, journal_json"
        if kind == "general":
            fields += ", activity_name"
        sql = (f"SELECT {fields} FROM {table} "
               "WHERE profile_id=? AND activity_date BETWEEN ? AND ?")
        args = [profile_id, start.isoformat(), end.isoformat()]
        if plot_id is not None:
            sql += " AND plot_id=?"
            args.append(plot_id)
        if general_name is not None:
            sql += " AND activity_name=?"
            args.append(general_name)
        rows = conn.execute(sql, args).fetchall()
        item_map = _item_names_by_activity(conn, kind, profile_id, start.isoformat(), end.isoformat())
        for row in rows:
            journal = read_journal(row)
            if record_year is not None and (journal.year or 0) != record_year:
                continue
            if stage_id is not None and (journal.stage_id or 0) != stage_id:
                continue
            production = decode_tags(row["production_json"])
            items = item_map.get(row["id"], [])
            filter_tags = production
            if crop_name and not production:
                if kind == "spray":
                    names = {r["crop_name"] for r in conn.execute("SELECT crop_name FROM spray_targets WHERE activity_id=?", (row["id"],))}
                elif kind == "fertilizer":
                    names = {i.get("target", {}).get("crop_name", "") for i in items}
                else:
                    names = set()
                filter_tags = tuple(ProductionTag(name) for name in sorted(names))
            if not matches_tags(filter_tags, cycle_id, phase_id, crop_name):
                continue
            if kind == "general":
                activity_label = row["activity_name"]
                material_names = ()
            else:
                activity_label = "พ่นยา" if kind == "spray" else "ใส่ปุ๋ย"
                material_names = tuple(dict.fromkeys(
                    item.get("name", "") for item in items if item.get("name")))
            query = material_filter.strip().casefold()
            if query and not any(query in name.casefold() for name in material_names):
                continue
            if kind == "fertilizer":
                detail = tuple(dict.fromkeys(
                    (f"{item['name']} ({item['formula']})" if item.get("formula") else item["name"])
                    for item in items if item.get("name")))
            else:
                detail = material_names
            non_labor, labor = split_activity_costs(Decimal(row["total_cost"]), Decimal(row["labor_cost"]))
            records.append({
                "kind": kind,
                "id": row["id"],
                "plot_id": row["plot_id"],
                "plot_name": row["plot_name"],
                "activity_date": row["activity_date"],
                "activity_label": activity_label,
                "details": detail,
                "material_names": material_names,
                "total_cost": Decimal(row["total_cost"]),
                "non_labor_cost": non_labor,
                "labor_cost": labor,
                "production": production,
                "journal": journal,
            })
    return sorted(records, key=lambda row: (row["activity_date"], row["kind"], row["id"]), reverse=True)
