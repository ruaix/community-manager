import io
import re
from typing import Any

from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side

from backend.database import now_str

# Synonym mapping for flexible header detection across "人员名册" and "业主名册（综合版）"
HEADER_SYNONYMS: dict[str, list[str]] = {
    "building": ["楼栋", "楼栋号", "幢", "栋", "楼号", "楼宇", "building"],
    "unit": ["单元/用途", "单元 / 用途", "单元", "用途", "单元用途", "单元号", "类型", "unit"],
    "room": ["房号", "室号", "房间号", "门牌号", "门牌", "室", "room"],
    "name": ["姓名", "业主姓名", "住户姓名", "人员姓名", "业主", "户主", "name"],
    "id_card": ["证件号码", "身份证号", "身份证号码", "证件号", "身份证", "id_card"],
    "phone": ["手机号码", "手机号", "联系电话", "电话", "联系方式", "手机", "phone"],
    "role_type": ["人员类型", "身份", "与业主关系", "关系", "住户类型", "类别"],
    "area": ["面积/㎡", "面积/m²", "面积/m2", "面积㎡", "建筑面积", "面积", "房屋面积", "产权面积", "平米"],
    "room_status": ["房态", "房屋状态", "居住状态", "入住状态"],
    "parking_code": ["车位号", "车位编号", "车位"],
    "plate_number": ["车牌号", "车牌", "车牌号码"],
    "notes": ["备注", "说明", "notes"],
}


def _norm_header(val: Any) -> str:
    if val is None:
        return ""
    s = str(val).strip().lower()
    s = re.sub(r"[\s_\-/／（）()：:]+", "", s)
    return s


def _build_col_map(header_row: tuple[Any, ...]) -> dict[str, int]:
    norm_synonyms = {
        field: [_norm_header(x) for x in aliases]
        for field, aliases in HEADER_SYNONYMS.items()
    }
    col_map: dict[str, int] = {}
    for idx, cell_val in enumerate(header_row):
        nh = _norm_header(cell_val)
        if not nh:
            continue
        for field, aliases in norm_synonyms.items():
            if field in col_map:
                continue
            if nh in aliases or any(alias in nh for alias in aliases if len(alias) >= 2):
                col_map[field] = idx
                break
    return col_map


def _clean_cell(val: Any) -> str:
    if val is None:
        return ""
    if isinstance(val, float) and val.is_integer():
        return str(int(val))
    return str(val).strip()


def infer_floor(room_no: str) -> int:
    """Extracts floor number from room strings like '201室' -> 2, '1204' -> 12, 'S01室' -> 1."""
    s = room_no.strip()
    m = re.search(r"(\d{3,4})", s)
    if m:
        digits = m.group(1)
        fl = int(digits[:-2])
        if 1 <= fl <= 99:
            return fl
    m2 = re.search(r"(\d+)", s)
    if m2:
        val = int(m2.group(1))
        if 1 <= val <= 50:
            return val
    return 1


def infer_usage(unit_name: str, room_no: str) -> str:
    joined = f"{unit_name} {room_no}"
    if any(k in joined for k in ["商铺", "商业", "底商", "店", "S0", "s0"]):
        return "商铺"
    if any(k in joined for k in ["车库", "车位", "地下"]):
        return "车库"
    if any(k in joined for k in ["办公", "写字楼", "物业"]):
        return "办公"
    return "住宅"


def import_residents_xlsx(conn, file_bytes: bytes, default_role: str = "业主") -> dict:
    """
    Imports an .xlsx workbook into buildings, rooms, residents (and optional parking spots).
    Supports 旺角花园人员名册.xlsx directly as well as comprehensive owner rosters.
    """
    wb = load_workbook(io.BytesIO(file_bytes), read_only=True, data_only=True)
    ts = now_str()

    stats = {
        "sheets_processed": 0,
        "buildings_created": 0,
        "rooms_created": 0,
        "residents_created": 0,
        "residents_updated": 0,
        "parking_created": 0,
        "skipped_rows": 0,
        "detected_columns": [],
        "warnings": [],
    }

    building_cache: dict[str, int] = {
        row["name"]: row["id"] for row in conn.execute("SELECT id, name FROM buildings").fetchall()
    }
    room_cache: dict[tuple[int, str, str], int] = {
        (row["building_id"], row["unit_name"], row["room_no"]): row["id"]
        for row in conn.execute("SELECT id, building_id, unit_name, room_no FROM rooms").fetchall()
    }

    for sheet_name in wb.sheetnames:
        ws = wb[sheet_name]
        rows = list(ws.iter_rows(values_only=True))
        if not rows:
            continue

        # Find the real header row within the first 6 rows
        header_idx = -1
        col_map: dict[str, int] = {}
        for idx, row in enumerate(rows[:6]):
            candidate = _build_col_map(row)
            if "name" in candidate and ("room" in candidate or "building" in candidate):
                header_idx = idx
                col_map = candidate
                break

        if header_idx == -1:
            stats["warnings"].append(f"工作表「{sheet_name}」未识别到有效表头（需包含姓名及楼栋/房号列），已跳过")
            continue

        stats["sheets_processed"] += 1
        if not stats["detected_columns"]:
            stats["detected_columns"] = list(col_map.keys())

        last_building = ""
        last_unit = ""
        last_room = ""

        for r_idx, row in enumerate(rows[header_idx + 1 :], start=header_idx + 2):
            def get_val(field: str) -> str:
                ci = col_map.get(field)
                if ci is None or ci >= len(row):
                    return ""
                return _clean_cell(row[ci])

            name = get_val("name")
            building = get_val("building")
            unit = get_val("unit")
            room_no = get_val("room")

            # Skip completely blank lines or summary rows
            if not any([name, building, unit, room_no]):
                continue
            if name in ("合计", "总计", "小计", "统计") or building in ("合计", "总计"):
                stats["skipped_rows"] += 1
                continue

            # Support merged-cell carry-down (common in Chinese property Excel sheets)
            if building:
                last_building = building
            else:
                building = last_building

            if unit:
                last_unit = unit
            elif building == last_building:
                unit = last_unit

            if room_no:
                last_room = room_no
            elif building == last_building and unit == last_unit:
                room_no = last_room

            if not name or not building or not room_no:
                stats["skipped_rows"] += 1
                if len(stats["warnings"]) < 15:
                    stats["warnings"].append(f"工作表「{sheet_name}」第 {r_idx} 行缺少楼栋/房号/姓名，已跳过")
                continue

            if not unit:
                unit = "默认单元"

            # 1. Ensure building exists
            b_id = building_cache.get(building)
            if b_id is None:
                cur = conn.execute(
                    "INSERT INTO buildings(name, units_count, floors_count, property_fee_rate, created_at) VALUES (?,?,?,?,?)",
                    (building, 2, 6, 2.20, ts),
                )
                b_id = cur.lastrowid
                building_cache[building] = b_id
                stats["buildings_created"] += 1

            # 2. Ensure room exists
            r_key = (b_id, unit, room_no)
            r_id = room_cache.get(r_key)
            area_s = get_val("area")
            area_val = 95.0
            if area_s:
                try:
                    area_val = float(re.sub(r"[^\d.]", "", area_s))
                except ValueError:
                    area_val = 95.0

            room_status = get_val("room_status")
            if room_status not in ("自住", "出租", "空置", "装修"):
                room_status = "自住"

            if r_id is None:
                fl = infer_floor(room_no)
                usage = infer_usage(unit, room_no)
                cur = conn.execute(
                    """INSERT INTO rooms(building_id, unit_name, room_no, floor, usage_type, area, status, created_at)
                       VALUES (?,?,?,?,?,?,?,?)""",
                    (b_id, unit, room_no, fl, usage, area_val, room_status, ts),
                )
                r_id = cur.lastrowid
                room_cache[r_key] = r_id
                stats["rooms_created"] += 1
                # Update building max floors if discovered higher floor
                conn.execute(
                    "UPDATE buildings SET floors_count = MAX(floors_count, ?) WHERE id = ?",
                    (fl, b_id),
                )
            elif area_s and area_val > 0:
                conn.execute("UPDATE rooms SET area = ? WHERE id = ?", (area_val, r_id))

            # 3. Upsert resident (deduplicate by decrypted id_card if provided, otherwise by room_id + name)
            from backend.auth import decrypt_pii, encrypt_pii

            id_card = get_val("id_card")
            phone = get_val("phone")
            role_type = get_val("role_type") or default_role
            if role_type not in ("业主", "家属", "租户", "其他"):
                if "租" in role_type:
                    role_type = "租户"
                elif any(k in role_type for k in ["妻", "夫", "子", "女", "父", "母", "家属", "亲属"]):
                    role_type = "家属"
                elif "业主" in role_type or "产权" in role_type or "户主" in role_type:
                    role_type = "业主"
                else:
                    role_type = "其他"
            notes = get_val("notes")

            existing = None
            room_res_rows = conn.execute(
                "SELECT id, name, id_card FROM residents WHERE room_id = ?",
                (r_id,),
            ).fetchall()
            if id_card:
                for cand in room_res_rows:
                    if decrypt_pii(cand["id_card"]) == id_card:
                        existing = cand
                        break
            if not existing:
                for cand in room_res_rows:
                    if cand["name"] == name:
                        existing = cand
                        break

            enc_id = encrypt_pii(id_card) if id_card else ""
            enc_phone = encrypt_pii(phone) if phone else ""

            if existing:
                res_id = existing["id"]
                conn.execute(
                    """UPDATE residents
                       SET id_card = CASE WHEN ? != '' THEN ? ELSE id_card END,
                           phone = CASE WHEN ? != '' THEN ? ELSE phone END,
                           role_type = ?,
                           notes = CASE WHEN ? != '' THEN ? ELSE notes END
                       WHERE id = ?""",
                    (enc_id, enc_id, enc_phone, enc_phone, role_type, notes, notes, res_id),
                )
                stats["residents_updated"] += 1
            else:
                cur = conn.execute(
                    """INSERT INTO residents(room_id, name, id_card, phone, role_type, status, notes, created_at)
                       VALUES (?,?,?,?,?,?,?,?)""",
                    (r_id, name, enc_id, enc_phone, role_type, "在住", notes, ts),
                )
                res_id = cur.lastrowid
                stats["residents_created"] += 1

            # 4. Optional parking spot if present in comprehensive roster
            p_code = get_val("parking_code")
            plate = get_val("plate_number")
            if p_code:
                p_row = conn.execute("SELECT id FROM parking_spots WHERE code = ?", (p_code,)).fetchone()
                if not p_row:
                    conn.execute(
                        """INSERT INTO parking_spots(code, zone, spot_type, status, room_id, resident_id, plate_number, monthly_fee, created_at)
                           VALUES (?,?,?,?,?,?,?,?,?)""",
                        (p_code, "地下一层", "产权车位", "已绑定", r_id, res_id, plate, 80.0, ts),
                    )
                    stats["parking_created"] += 1
                else:
                    conn.execute(
                        """UPDATE parking_spots
                           SET room_id = COALESCE(room_id, ?),
                               resident_id = COALESCE(resident_id, ?),
                               plate_number = CASE WHEN ? != '' THEN ? ELSE plate_number END
                           WHERE id = ?""",
                        (r_id, res_id, plate, plate, p_row["id"]),
                    )

    wb.close()
    return stats


def _norm_key(s: str) -> str:
    return re.sub(r"\s+", "", s or "").strip()


def _norm_room_no(s: str) -> str:
    v = _norm_key(s)
    return v[:-1] if v.endswith("室") and len(v) > 1 else v


def import_room_areas_xlsx(conn, file_bytes: bytes, create_missing: bool = False) -> dict:
    """
    Updates ONLY rooms.area from an .xlsx workbook with headers like:
    楼栋 | 单元 / 用途 | 房号 | (optional ignored columns e.g. 姓名) | 面积 / ㎡
    Never creates or modifies residents, room status, or other fields on existing rooms.
    """
    wb = load_workbook(io.BytesIO(file_bytes), read_only=True, data_only=True)
    ts = now_str()

    stats = {
        "sheets_processed": 0,
        "rooms_updated": 0,
        "rooms_unchanged": 0,
        "rooms_created": 0,
        "not_found_rows": 0,
        "skipped_rows": 0,
        "not_found_list": [],
        "warnings": [],
    }

    # Preload building & room lookup tables
    building_by_name: dict[str, int] = {}
    building_by_norm: dict[str, int] = {}
    for row in conn.execute("SELECT id, name FROM buildings").fetchall():
        building_by_name[row["name"]] = row["id"]
        building_by_norm[_norm_key(row["name"]).replace("栋", "幢")] = row["id"]

    exact_room: dict[tuple[int, str, str], tuple[int, float]] = {}
    norm_room: dict[tuple[int, str, str], tuple[int, float]] = {}
    by_bld_room: dict[tuple[int, str], list[tuple[int, float]]] = {}
    for row in conn.execute("SELECT id, building_id, unit_name, room_no, area FROM rooms").fetchall():
        bid = row["building_id"]
        info = (row["id"], float(row["area"] or 0.0))
        exact_room[(bid, row["unit_name"], row["room_no"])] = info
        norm_room[(bid, _norm_key(row["unit_name"]), _norm_room_no(row["room_no"]))] = info
        by_bld_room.setdefault((bid, _norm_room_no(row["room_no"])), []).append(info)

    for sheet_name in wb.sheetnames:
        ws = wb[sheet_name]
        rows = list(ws.iter_rows(values_only=True))
        if not rows:
            continue

        header_idx = -1
        col_map: dict[str, int] = {}
        for idx, row in enumerate(rows[:6]):
            candidate = _build_col_map(row)
            if "building" in candidate and "room" in candidate and "area" in candidate:
                header_idx = idx
                col_map = candidate
                break

        if header_idx == -1:
            stats["warnings"].append(f"工作表「{sheet_name}」未识别到必需表头（楼栋、房号、面积 / ㎡），已跳过")
            continue

        stats["sheets_processed"] += 1
        last_building = ""
        last_unit = ""

        for r_idx, row in enumerate(rows[header_idx + 1 :], start=header_idx + 2):
            def get_val(field: str) -> str:
                ci = col_map.get(field)
                if ci is None or ci >= len(row):
                    return ""
                return _clean_cell(row[ci])

            building = get_val("building")
            unit = get_val("unit")
            room_no = get_val("room")
            area_raw = get_val("area")

            if not any([building, unit, room_no, area_raw]):
                continue
            if building in ("合计", "总计", "小计") or room_no in ("合计", "总计", "小计"):
                stats["skipped_rows"] += 1
                continue

            if building:
                last_building = building
            else:
                building = last_building

            if unit:
                last_unit = unit
            elif building == last_building:
                unit = last_unit

            if not building or not room_no or not area_raw:
                stats["skipped_rows"] += 1
                continue

            m_num = re.search(r"\d+(?:\.\d+)?", area_raw.replace(",", ""))
            if not m_num:
                stats["skipped_rows"] += 1
                if len(stats["warnings"]) < 15:
                    stats["warnings"].append(f"工作表「{sheet_name}」第 {r_idx} 行面积「{area_raw}」无法识别为数值，已跳过")
                continue
            area_val = round(float(m_num.group(0)), 2)
            if area_val <= 0:
                stats["skipped_rows"] += 1
                continue

            bid = building_by_name.get(building) or building_by_norm.get(_norm_key(building).replace("栋", "幢"))
            matched: tuple[int, float] | None = None
            if bid is not None:
                matched = exact_room.get((bid, unit, room_no))
                if matched is None:
                    matched = norm_room.get((bid, _norm_key(unit), _norm_room_no(room_no)))
                if matched is None and not unit:
                    cands = by_bld_room.get((bid, _norm_room_no(room_no)), [])
                    if len(cands) == 1:
                        matched = cands[0]

            if matched is not None:
                rid, old_area = matched
                if abs(old_area - area_val) < 0.005:
                    stats["rooms_unchanged"] += 1
                else:
                    conn.execute("UPDATE rooms SET area = ? WHERE id = ?", (area_val, rid))
                    # Update cached value in case same room appears multiple times in sheet
                    exact_room[(bid, unit, room_no)] = (rid, area_val)
                    norm_room[(bid, _norm_key(unit), _norm_room_no(room_no))] = (rid, area_val)
                    stats["rooms_updated"] += 1
                continue

            if not create_missing:
                stats["not_found_rows"] += 1
                if len(stats["not_found_list"]) < 20:
                    stats["not_found_list"].append(f"{building} {unit} {room_no}".strip())
                continue

            # Optional create_missing mode: create missing building/room with area only (no residents)
            if bid is None:
                cur = conn.execute(
                    "INSERT INTO buildings(name, units_count, floors_count, property_fee_rate, created_at) VALUES (?,?,?,?,?)",
                    (building, 2, 6, 2.20, ts),
                )
                bid = cur.lastrowid
                building_by_name[building] = bid
                building_by_norm[_norm_key(building).replace("栋", "幢")] = bid

            use_unit = unit or "默认单元"
            fl = infer_floor(room_no)
            usage = infer_usage(use_unit, room_no)
            cur = conn.execute(
                """INSERT INTO rooms(building_id, unit_name, room_no, floor, usage_type, area, status, created_at)
                   VALUES (?,?,?,?,?,?,?,?)""",
                (bid, use_unit, room_no, fl, usage, area_val, "空置", ts),
            )
            rid = cur.lastrowid
            exact_room[(bid, use_unit, room_no)] = (rid, area_val)
            norm_room[(bid, _norm_key(use_unit), _norm_room_no(room_no))] = (rid, area_val)
            conn.execute("UPDATE buildings SET floors_count = MAX(floors_count, ?) WHERE id = ?", (fl, bid))
            stats["rooms_created"] += 1

    wb.close()
    return stats


def build_area_template_xlsx() -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.title = "建筑面积导入模板"
    headers = ["楼栋", "单元 / 用途", "房号", "面积 / ㎡"]
    sample = [
        ["1幢", "甲单元", "101室", 98.5],
        ["1幢", "甲单元", "201室", 102.35],
    ]
    _style_worksheet(ws, headers, sample, [12, 16, 14, 14])
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def _style_worksheet(ws, headers: list[str], rows: list[list[Any]], col_widths: list[int]):
    header_fill = PatternFill(start_color="146C53", end_color="146C53", fill_type="solid")
    header_font = Font(name="Microsoft YaHei", size=11, bold=True, color="FFFFFF")
    body_font = Font(name="Microsoft YaHei", size=10, color="1F2937")
    zebra_fill = PatternFill(start_color="F6F8F7", end_color="F6F8F7", fill_type="solid")
    thin_border = Border(
        left=Side(style="thin", color="DCE1DF"),
        right=Side(style="thin", color="DCE1DF"),
        top=Side(style="thin", color="DCE1DF"),
        bottom=Side(style="thin", color="DCE1DF"),
    )

    ws.append(headers)
    ws.row_dimensions[1].height = 26
    for col_idx in range(1, len(headers) + 1):
        cell = ws.cell(row=1, column=col_idx)
        cell.fill = header_fill
        cell.font = header_font
        cell.alignment = Alignment(horizontal="center", vertical="center")
        cell.border = thin_border

    for r_i, row_vals in enumerate(rows, start=2):
        ws.append(row_vals)
        ws.row_dimensions[r_i].height = 22
        for c_i in range(1, len(headers) + 1):
            cell = ws.cell(row=r_i, column=c_i)
            cell.font = body_font
            cell.border = thin_border
            cell.alignment = Alignment(horizontal="center" if c_i <= 4 else "left", vertical="center")
            if r_i % 2 == 1:
                cell.fill = zebra_fill

    for idx, width in enumerate(col_widths, start=1):
        col_letter = ws.cell(row=1, column=idx).column_letter
        ws.column_dimensions[col_letter].width = width
    ws.freeze_panes = "A2"


def build_residents_xlsx(rows: list[dict]) -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.title = "小区人员名册"
    headers = ["序号", "楼栋", "单元 / 用途", "房号", "姓名", "人员类型", "证件号码", "手机号码", "状态", "备注"]
    data = [
        [
            idx,
            r.get("building_name", ""),
            r.get("unit_name", ""),
            r.get("room_no", ""),
            r.get("name", ""),
            r.get("role_type", ""),
            r.get("id_card", ""),
            r.get("phone", ""),
            r.get("status", ""),
            r.get("notes", ""),
        ]
        for idx, r in enumerate(rows, start=1)
    ]
    _style_worksheet(ws, headers, data, [8, 12, 14, 12, 14, 12, 24, 16, 10, 22])
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def build_template_xlsx() -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.title = "人员名册模板"
    headers = ["序号", "楼栋", "单元 / 用途", "房号", "姓名", "证件号码", "手机号码", "人员类型", "建筑面积", "备注"]
    sample = [
        [1, "1幢", "甲单元", "201室", "张三（示例）", "330106199001010011", "13800000001", "业主", 98.5, "可删除示例行后填写"],
        [2, "1幢", "甲单元", "201室", "李四（示例）", "330106199202020022", "13800000002", "家属", 98.5, "同房间多位成员可直接另起一行"],
    ]
    _style_worksheet(ws, headers, sample, [8, 12, 14, 12, 16, 24, 16, 12, 12, 26])
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def build_parking_xlsx(rows: list[dict]) -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.title = "车位管理台账"
    headers = ["序号", "车位编号", "区域", "车位类型", "状态", "绑定房间", "使用人", "车牌号", "月费(元)", "到期日", "备注"]
    data = [
        [
            idx,
            r.get("code", ""),
            r.get("zone", ""),
            r.get("spot_type", ""),
            r.get("status", ""),
            r.get("room_label", ""),
            r.get("resident_name", ""),
            r.get("plate_number", ""),
            r.get("monthly_fee", 0),
            r.get("expire_date", ""),
            r.get("notes", ""),
        ]
        for idx, r in enumerate(rows, start=1)
    ]
    _style_worksheet(ws, headers, data, [8, 14, 14, 14, 12, 20, 14, 16, 12, 14, 24])
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def build_bills_xlsx(rows: list[dict]) -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.title = "物业车位费台账"
    headers = [
        "序号",
        "账单编号",
        "费用类型",
        "账期",
        "房号/车位",
        "缴费人",
        "应收金额(元)",
        "实收金额(元)",
        "欠费(元)",
        "状态",
        "支付方式",
        "缴费时间",
        "收据号",
        "备注",
    ]
    data = []
    tot_due = 0.0
    tot_paid = 0.0
    for idx, r in enumerate(rows, start=1):
        due = float(r.get("amount_due", 0) or 0)
        paid = float(r.get("amount_paid", 0) or 0)
        unpaid = max(0.0, round(due - paid, 2)) if r.get("status") != "作废" else 0.0
        if r.get("status") != "作废":
            tot_due += due
            tot_paid += paid
        target = r.get("room_label") or r.get("parking_code") or "-"
        if r.get("parking_code") and r.get("room_label"):
            target = f"{r['room_label']} / {r['parking_code']}"
        data.append(
            [
                idx,
                r.get("bill_no", ""),
                r.get("bill_type", ""),
                r.get("period", ""),
                target,
                r.get("payer_name", ""),
                round(due, 2),
                round(paid, 2),
                unpaid,
                r.get("status", ""),
                r.get("payment_method", ""),
                r.get("paid_at", ""),
                r.get("receipt_no", ""),
                r.get("notes", ""),
            ]
        )
    data.append(
        [
            "合计",
            "",
            "",
            "",
            f"共 {len(rows)} 笔",
            "",
            round(tot_due, 2),
            round(tot_paid, 2),
            round(max(0.0, tot_due - tot_paid), 2),
            "",
            "",
            "",
            "",
            "",
        ]
    )
    _style_worksheet(ws, headers, data, [8, 18, 12, 12, 24, 14, 14, 14, 12, 12, 12, 20, 18, 22])
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()
