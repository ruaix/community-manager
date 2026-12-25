import urllib.parse
from datetime import datetime
from pathlib import Path
from typing import Optional

from fastapi import Depends, FastAPI, File, Form, HTTPException, Query, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from backend.auth import (
    ROLE_LABELS,
    create_access_token,
    decrypt_pii,
    encrypt_pii,
    get_current_user,
    hash_password,
    mask_id_card,
    mask_phone,
    require_roles,
    validate_password_strength,
    verify_password,
)
from backend.database import add_audit_log, get_conn, init_db, now_str
from backend.excel_io import (
    build_area_template_xlsx,
    build_bills_xlsx,
    build_parking_xlsx,
    build_residents_xlsx,
    build_template_xlsx,
    import_residents_xlsx,
    import_room_areas_xlsx,
)

FRONTEND_DIR = Path(__file__).resolve().parent.parent / "frontend"

app = FastAPI(title="小区综合管理系统", version="1.0.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


def paginate_items(items: list, page: int = 1, page_size: int = 20) -> dict:
    total = len(items)
    total_pages = max(1, (total + page_size - 1) // page_size)
    safe_page = min(max(1, page), total_pages)
    start = (safe_page - 1) * page_size
    end = start + page_size
    return {
        "items": items[start:end],
        "total": total,
        "page": safe_page,
        "page_size": page_size,
        "total_pages": total_pages,
    }


@app.on_event("startup")
def on_startup():
    init_db(seed_demo=True)


# -------------------- Pydantic Schemas --------------------


class LoginRequest(BaseModel):
    username: str
    password: str


class RevealRequest(BaseModel):
    field: str = Field(pattern="^(phone|id_card)$")


class ChangePasswordRequest(BaseModel):
    old_password: str
    new_password: str = Field(min_length=1)


class UserCreate(BaseModel):
    username: str = Field(min_length=2, max_length=32)
    display_name: str = Field(min_length=1, max_length=40)
    password: str = Field(min_length=1)
    role: str = Field(pattern="^(admin|manager|finance|viewer)$")


class UserUpdate(BaseModel):
    display_name: Optional[str] = None
    role: Optional[str] = Field(default=None, pattern="^(admin|manager|finance|viewer)$")
    active: Optional[bool] = None
    password: Optional[str] = None


class BuildingIn(BaseModel):
    name: str = Field(min_length=1, max_length=40)
    units_count: int = Field(default=2, ge=1, le=20)
    floors_count: int = Field(default=6, ge=1, le=80)
    property_fee_rate: float = Field(default=2.20, ge=0)
    address: str = ""
    notes: str = ""


class RoomIn(BaseModel):
    building_id: int
    unit_name: str = Field(default="甲单元", min_length=1, max_length=30)
    room_no: str = Field(min_length=1, max_length=30)
    floor: int = Field(default=1, ge=-5, le=99)
    usage_type: str = "住宅"
    area: float = Field(default=95.0, ge=0)
    status: str = "自住"
    property_fee_rate: Optional[float] = None
    notes: str = ""


class BatchRoomsIn(BaseModel):
    building_id: int
    unit_name: str = "甲单元"
    floor_start: int = Field(default=1, ge=1, le=80)
    floor_end: int = Field(default=6, ge=1, le=80)
    rooms_per_floor: int = Field(default=2, ge=1, le=20)
    default_area: float = Field(default=95.0, ge=1)
    usage_type: str = "住宅"


class ResidentIn(BaseModel):
    room_id: int
    name: str = Field(min_length=1, max_length=40)
    id_card: str = ""
    phone: str = ""
    role_type: str = "业主"
    status: str = "在住"
    move_in_date: str = ""
    notes: str = ""


class ParkingIn(BaseModel):
    code: str = Field(min_length=1, max_length=30)
    zone: str = "地下一层"
    spot_type: str = "月租车位"
    status: str = "空闲"
    room_id: Optional[int] = None
    resident_id: Optional[int] = None
    plate_number: str = ""
    monthly_fee: float = Field(default=300.0, ge=0)
    expire_date: str = ""
    notes: str = ""


class BillCreate(BaseModel):
    bill_type: str = Field(pattern="^(物业费|车位费|其他)$")
    period: str = Field(pattern=r"^\d{4}-\d{2}$")
    room_id: Optional[int] = None
    parking_id: Optional[int] = None
    payer_name: str = ""
    title: str = Field(min_length=1, max_length=120)
    amount_due: float = Field(gt=0)
    due_date: str = ""
    notes: str = ""


class BillGenerateIn(BaseModel):
    period: str = Field(pattern=r"^\d{4}-\d{2}$")
    include_property: bool = True
    include_parking: bool = True
    due_date: str = ""


class BillPayIn(BaseModel):
    amount: float = Field(gt=0)
    payment_method: str = "微信"
    notes: str = ""


# -------------------- Auth & User Routes --------------------


@app.post("/api/auth/login")
def login(req: LoginRequest):
    with get_conn() as conn:
        row = conn.execute(
            "SELECT id, username, display_name, password_hash, role, active FROM users WHERE username = ?",
            (req.username.strip(),),
        ).fetchone()
        if not row or not verify_password(req.password, row["password_hash"]):
            raise HTTPException(status_code=401, detail="用户名或密码错误")
        if not row["active"]:
            raise HTTPException(status_code=403, detail="该账号已被停用，请联系管理员")

        conn.execute("UPDATE users SET last_login_at = ? WHERE id = ?", (now_str(), row["id"]))
        user = {
            "id": row["id"],
            "username": row["username"],
            "display_name": row["display_name"],
            "role": row["role"],
            "role_label": ROLE_LABELS.get(row["role"], row["role"]),
        }
        add_audit_log(conn, user, "登录系统", row["username"], "账号登录成功")
        token = create_access_token(row["id"], row["username"], row["role"], row["display_name"])
        return {"token": token, "user": user}


@app.get("/api/auth/me")
def get_me(user: dict = Depends(get_current_user)):
    return {
        **user,
        "role_label": ROLE_LABELS.get(user["role"], user["role"]),
    }


@app.post("/api/auth/change-password")
def change_password(req: ChangePasswordRequest, user: dict = Depends(get_current_user)):
    validate_password_strength(req.new_password)
    with get_conn() as conn:
        row = conn.execute("SELECT password_hash FROM users WHERE id = ?", (user["id"],)).fetchone()
        if not row or not verify_password(req.old_password, row["password_hash"]):
            raise HTTPException(status_code=400, detail="原密码不正确")
        conn.execute("UPDATE users SET password_hash = ? WHERE id = ?", (hash_password(req.new_password), user["id"]))
        add_audit_log(conn, user, "修改密码", user["username"], "用户自助更新登录密码")
    return {"ok": True}


@app.get("/api/users")
def list_users(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=200),
    user: dict = Depends(require_roles("admin")),
):
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT id, username, display_name, role, active, created_at, last_login_at FROM users ORDER BY id ASC"
        ).fetchall()
    items = [
        {**dict(r), "active": bool(r["active"]), "role_label": ROLE_LABELS.get(r["role"], r["role"])}
        for r in rows
    ]
    return paginate_items(items, page, page_size)


@app.post("/api/users")
def create_user(req: UserCreate, user: dict = Depends(require_roles("admin"))):
    validate_password_strength(req.password)
    with get_conn() as conn:
        exists = conn.execute("SELECT id FROM users WHERE username = ?", (req.username.strip(),)).fetchone()
        if exists:
            raise HTTPException(status_code=400, detail="用户名已存在")
        cur = conn.execute(
            "INSERT INTO users(username, display_name, password_hash, role, active, created_at) VALUES (?,?,?,?,1,?)",
            (req.username.strip(), req.display_name.strip(), hash_password(req.password), req.role, now_str()),
        )
        add_audit_log(conn, user, "创建账号", req.username.strip(), f"角色：{ROLE_LABELS.get(req.role, req.role)}")
        return {"id": cur.lastrowid}


@app.put("/api/users/{uid}")
def update_user(uid: int, req: UserUpdate, user: dict = Depends(require_roles("admin"))):
    if req.password:
        validate_password_strength(req.password)
    with get_conn() as conn:
        target = conn.execute("SELECT * FROM users WHERE id = ?", (uid,)).fetchone()
        if not target:
            raise HTTPException(status_code=404, detail="账号不存在")
        if target["id"] == user["id"] and req.active is False:
            raise HTTPException(status_code=400, detail="不能停用当前正在登录的管理员账号")
        if target["id"] == user["id"] and req.role and req.role != "admin":
            raise HTTPException(status_code=400, detail="不能降级当前正在登录的管理员权限")

        display_name = req.display_name.strip() if req.display_name is not None else target["display_name"]
        role = req.role if req.role is not None else target["role"]
        active = int(req.active) if req.active is not None else target["active"]
        pw_hash = hash_password(req.password) if req.password else target["password_hash"]

        conn.execute(
            "UPDATE users SET display_name=?, role=?, active=?, password_hash=? WHERE id=?",
            (display_name, role, active, pw_hash, uid),
        )
        add_audit_log(conn, user, "更新账号", target["username"], f"角色={role}, 启用={bool(active)}")
    return {"ok": True}


@app.get("/api/audit-logs")
def get_audit_logs(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=200),
    user: dict = Depends(require_roles("admin")),
):
    with get_conn() as conn:
        total = conn.execute("SELECT COUNT(*) FROM audit_logs").fetchone()[0]
        total_pages = max(1, (total + page_size - 1) // page_size)
        safe_page = min(max(1, page), total_pages)
        offset = (safe_page - 1) * page_size
        rows = conn.execute(
            "SELECT * FROM audit_logs ORDER BY id DESC LIMIT ? OFFSET ?",
            (page_size, offset),
        ).fetchall()
    return {
        "items": [dict(r) for r in rows],
        "total": total,
        "page": safe_page,
        "page_size": page_size,
        "total_pages": total_pages,
    }


# -------------------- Overview Dashboard --------------------


@app.get("/api/overview")
def get_overview(user: dict = Depends(get_current_user)):
    with get_conn() as conn:
        b_cnt = conn.execute("SELECT COUNT(*) FROM buildings").fetchone()[0]
        r_total = conn.execute("SELECT COUNT(*) FROM rooms").fetchone()[0]
        r_occ = conn.execute("SELECT COUNT(*) FROM rooms WHERE status IN ('自住','出租')").fetchone()[0]
        res_total = conn.execute("SELECT COUNT(*) FROM residents WHERE status = '在住'").fetchone()[0]
        res_owners = conn.execute("SELECT COUNT(*) FROM residents WHERE status = '在住' AND role_type = '业主'").fetchone()[0]
        res_tenants = conn.execute("SELECT COUNT(*) FROM residents WHERE status = '在住' AND role_type = '租户'").fetchone()[0]

        p_total = conn.execute("SELECT COUNT(*) FROM parking_spots").fetchone()[0]
        p_used = conn.execute("SELECT COUNT(*) FROM parking_spots WHERE status IN ('已绑定','已出租')").fetchone()[0]

        # Latest period present in bills (or current YYYY-MM)
        latest_row = conn.execute("SELECT MAX(period) AS p FROM bills").fetchone()
        active_period = latest_row["p"] if latest_row and latest_row["p"] else datetime.now().strftime("%Y-%m")

        bill_agg = conn.execute(
            """SELECT
                 COALESCE(SUM(CASE WHEN status != '作废' THEN amount_due ELSE 0 END), 0) AS total_due,
                 COALESCE(SUM(CASE WHEN status != '作废' THEN amount_paid ELSE 0 END), 0) AS total_paid,
                 COALESCE(SUM(CASE WHEN status IN ('未缴','部分缴费','逾期') THEN (amount_due - amount_paid) ELSE 0 END), 0) AS total_unpaid,
                 COUNT(CASE WHEN status IN ('未缴','部分缴费','逾期') THEN 1 END) AS unpaid_count
               FROM bills"""
        ).fetchone()

        period_agg = conn.execute(
            """SELECT
                 COALESCE(SUM(CASE WHEN status != '作废' THEN amount_due ELSE 0 END), 0) AS due,
                 COALESCE(SUM(CASE WHEN status != '作废' THEN amount_paid ELSE 0 END), 0) AS paid
               FROM bills WHERE period = ?""",
            (active_period,),
        ).fetchone()

        building_stats = conn.execute(
            """SELECT b.id, b.name,
                      COUNT(r.id) AS room_count,
                      SUM(CASE WHEN r.status IN ('自住','出租') THEN 1 ELSE 0 END) AS occupied_count,
                      (SELECT COUNT(*) FROM residents res JOIN rooms r2 ON res.room_id = r2.id
                       WHERE r2.building_id = b.id AND res.status = '在住') AS resident_count
               FROM buildings b
               LEFT JOIN rooms r ON r.building_id = b.id
               GROUP BY b.id
               ORDER BY b.id ASC"""
        ).fetchall()

        recent_bills = conn.execute(
            """SELECT b.id, b.bill_no, b.bill_type, b.period, b.payer_name, b.amount_due, b.amount_paid, b.status, b.paid_at,
                      COALESCE(bd.name || ' ' || rm.unit_name || ' ' || rm.room_no, ps.code, '-') AS target_label
               FROM bills b
               LEFT JOIN rooms rm ON b.room_id = rm.id
               LEFT JOIN buildings bd ON rm.building_id = bd.id
               LEFT JOIN parking_spots ps ON b.parking_id = ps.id
               ORDER BY b.id DESC LIMIT 6"""
        ).fetchall()

        recent_logs = conn.execute("SELECT * FROM audit_logs ORDER BY id DESC LIMIT 6").fetchall()

    return {
        "counts": {
            "buildings": b_cnt,
            "rooms_total": r_total,
            "rooms_occupied": r_occ,
            "occupancy_rate": round((r_occ / r_total * 100.0), 1) if r_total else 0.0,
            "residents_total": res_total,
            "residents_owners": res_owners,
            "residents_tenants": res_tenants,
            "parking_total": p_total,
            "parking_used": p_used,
            "parking_rate": round((p_used / p_total * 100.0), 1) if p_total else 0.0,
        },
        "finance": {
            "active_period": active_period,
            "period_due": round(period_agg["due"], 2),
            "period_paid": round(period_agg["paid"], 2),
            "period_rate": round((period_agg["paid"] / period_agg["due"] * 100.0), 1) if period_agg["due"] > 0 else 0.0,
            "total_due": round(bill_agg["total_due"], 2),
            "total_paid": round(bill_agg["total_paid"], 2),
            "total_unpaid": round(bill_agg["total_unpaid"], 2),
            "unpaid_count": bill_agg["unpaid_count"],
        },
        "buildings": [dict(x) for x in building_stats],
        "recent_bills": [dict(x) for x in recent_bills],
        "recent_logs": [dict(x) for x in recent_logs],
    }


# -------------------- Buildings & Rooms --------------------


@app.get("/api/buildings")
def list_buildings(user: dict = Depends(get_current_user)):
    with get_conn() as conn:
        rows = conn.execute(
            """SELECT b.*,
                      COUNT(r.id) AS room_count,
                      SUM(CASE WHEN r.status IN ('自住','出租') THEN 1 ELSE 0 END) AS occupied_count,
                      (SELECT COUNT(*) FROM residents res JOIN rooms r2 ON res.room_id = r2.id
                       WHERE r2.building_id = b.id AND res.status = '在住') AS resident_count
               FROM buildings b
               LEFT JOIN rooms r ON r.building_id = b.id
               GROUP BY b.id
               ORDER BY b.id ASC"""
        ).fetchall()
    return [dict(r) for r in rows]


@app.post("/api/buildings")
def create_building(req: BuildingIn, user: dict = Depends(require_roles("admin", "manager"))):
    with get_conn() as conn:
        if conn.execute("SELECT id FROM buildings WHERE name = ?", (req.name.strip(),)).fetchone():
            raise HTTPException(status_code=400, detail="楼栋名称已存在")
        cur = conn.execute(
            "INSERT INTO buildings(name, units_count, floors_count, property_fee_rate, address, notes, created_at) VALUES (?,?,?,?,?,?,?)",
            (req.name.strip(), req.units_count, req.floors_count, req.property_fee_rate, req.address, req.notes, now_str()),
        )
        add_audit_log(conn, user, "新增楼栋", req.name.strip(), f"单价 {req.property_fee_rate} 元/㎡/月")
        return {"id": cur.lastrowid}


@app.put("/api/buildings/{bid}")
def update_building(bid: int, req: BuildingIn, user: dict = Depends(require_roles("admin", "manager"))):
    with get_conn() as conn:
        if not conn.execute("SELECT id FROM buildings WHERE id = ?", (bid,)).fetchone():
            raise HTTPException(status_code=404, detail="楼栋不存在")
        conn.execute(
            "UPDATE buildings SET name=?, units_count=?, floors_count=?, property_fee_rate=?, address=?, notes=? WHERE id=?",
            (req.name.strip(), req.units_count, req.floors_count, req.property_fee_rate, req.address, req.notes, bid),
        )
        add_audit_log(conn, user, "编辑楼栋", req.name.strip())
    return {"ok": True}


@app.delete("/api/buildings/{bid}")
def delete_building(bid: int, user: dict = Depends(require_roles("admin"))):
    with get_conn() as conn:
        row = conn.execute("SELECT name FROM buildings WHERE id = ?", (bid,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="楼栋不存在")
        conn.execute("DELETE FROM buildings WHERE id = ?", (bid,))
        add_audit_log(conn, user, "删除楼栋", row["name"], "级联清理关联房间与住户")
    return {"ok": True}


@app.get("/api/rooms")
def list_rooms(
    building_id: Optional[int] = None,
    unit_name: Optional[str] = None,
    status: Optional[str] = None,
    q: Optional[str] = None,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=500),
    user: dict = Depends(get_current_user),
):
    sql = """
        SELECT r.*, b.name AS building_name,
               COALESCE(r.property_fee_rate, b.property_fee_rate) AS effective_rate,
               (SELECT COUNT(*) FROM residents res WHERE res.room_id = r.id AND res.status = '在住') AS resident_count,
               (SELECT GROUP_CONCAT(res.name, '、') FROM residents res WHERE res.room_id = r.id AND res.status = '在住') AS resident_names,
               (SELECT COUNT(*) FROM bills bl WHERE bl.room_id = r.id AND bl.status IN ('未缴','部分缴费','逾期')) AS unpaid_bills
        FROM rooms r
        JOIN buildings b ON r.building_id = b.id
        WHERE 1=1
    """
    params: list = []
    if building_id:
        sql += " AND r.building_id = ?"
        params.append(building_id)
    if unit_name:
        sql += " AND r.unit_name = ?"
        params.append(unit_name)
    if status:
        sql += " AND r.status = ?"
        params.append(status)
    if q:
        like = f"%{q.strip()}%"
        sql += " AND (b.name LIKE ? OR r.unit_name LIKE ? OR r.room_no LIKE ? OR EXISTS(SELECT 1 FROM residents res WHERE res.room_id = r.id AND res.name LIKE ?))"
        params.extend([like, like, like, like])
    sql += " ORDER BY r.building_id ASC, r.unit_name ASC, r.floor ASC, r.room_no ASC"

    with get_conn() as conn:
        rows = [dict(r) for r in conn.execute(sql, params).fetchall()]
    return paginate_items(rows, page, page_size)


@app.get("/api/rooms/{rid}/detail")
def room_detail(rid: int, user: dict = Depends(get_current_user)):
    with get_conn() as conn:
        room = conn.execute(
            """SELECT r.*, b.name AS building_name, COALESCE(r.property_fee_rate, b.property_fee_rate) AS effective_rate
               FROM rooms r JOIN buildings b ON r.building_id = b.id WHERE r.id = ?""",
            (rid,),
        ).fetchone()
        if not room:
            raise HTTPException(status_code=404, detail="房间不存在")
        residents = conn.execute("SELECT * FROM residents WHERE room_id = ? ORDER BY id ASC", (rid,)).fetchall()
        parkings = conn.execute("SELECT * FROM parking_spots WHERE room_id = ? ORDER BY id ASC", (rid,)).fetchall()
        bills = conn.execute("SELECT * FROM bills WHERE room_id = ? ORDER BY period DESC, id DESC LIMIT 12", (rid,)).fetchall()

    res_out = []
    for r in residents:
        d = dict(r)
        plain_phone = decrypt_pii(d["phone"])
        plain_id = decrypt_pii(d["id_card"])
        d["has_phone"] = bool(plain_phone)
        d["has_id_card"] = bool(plain_id)
        d["phone"] = mask_phone(plain_phone)
        d["id_card"] = mask_id_card(plain_id)
        res_out.append(d)

    return {
        "room": dict(room),
        "residents": res_out,
        "parkings": [dict(p) for p in parkings],
        "bills": [dict(b) for b in bills],
    }


@app.post("/api/rooms")
def create_room(req: RoomIn, user: dict = Depends(require_roles("admin", "manager"))):
    with get_conn() as conn:
        exists = conn.execute(
            "SELECT id FROM rooms WHERE building_id=? AND unit_name=? AND room_no=?",
            (req.building_id, req.unit_name.strip(), req.room_no.strip()),
        ).fetchone()
        if exists:
            raise HTTPException(status_code=400, detail="该楼栋单元下的房号已存在")
        cur = conn.execute(
            """INSERT INTO rooms(building_id, unit_name, room_no, floor, usage_type, area, status, property_fee_rate, notes, created_at)
               VALUES (?,?,?,?,?,?,?,?,?,?)""",
            (
                req.building_id,
                req.unit_name.strip(),
                req.room_no.strip(),
                req.floor,
                req.usage_type,
                req.area,
                req.status,
                req.property_fee_rate,
                req.notes,
                now_str(),
            ),
        )
        add_audit_log(conn, user, "新增房间", f"{req.unit_name.strip()} {req.room_no.strip()}")
        return {"id": cur.lastrowid}


@app.post("/api/rooms/batch")
def batch_create_rooms(req: BatchRoomsIn, user: dict = Depends(require_roles("admin", "manager"))):
    if req.floor_end < req.floor_start:
        raise HTTPException(status_code=400, detail="结束楼层不能小于起始楼层")
    created = 0
    ts = now_str()
    with get_conn() as conn:
        for fl in range(req.floor_start, req.floor_end + 1):
            for idx in range(1, req.rooms_per_floor + 1):
                rno = f"{fl}{idx:02d}室"
                exists = conn.execute(
                    "SELECT id FROM rooms WHERE building_id=? AND unit_name=? AND room_no=?",
                    (req.building_id, req.unit_name.strip(), rno),
                ).fetchone()
                if exists:
                    continue
                conn.execute(
                    """INSERT INTO rooms(building_id, unit_name, room_no, floor, usage_type, area, status, created_at)
                       VALUES (?,?,?,?,?,?,?,?)""",
                    (req.building_id, req.unit_name.strip(), rno, fl, req.usage_type, req.default_area, "空置", ts),
                )
                created += 1
        conn.execute(
            "UPDATE buildings SET floors_count = MAX(floors_count, ?) WHERE id = ?",
            (req.floor_end, req.building_id),
        )
        add_audit_log(conn, user, "批量生成房间", req.unit_name.strip(), f"新增 {created} 间房")
    return {"created": created}


@app.put("/api/rooms/{rid}")
def update_room(rid: int, req: RoomIn, user: dict = Depends(require_roles("admin", "manager"))):
    with get_conn() as conn:
        if not conn.execute("SELECT id FROM rooms WHERE id = ?", (rid,)).fetchone():
            raise HTTPException(status_code=404, detail="房间不存在")
        conn.execute(
            """UPDATE rooms SET building_id=?, unit_name=?, room_no=?, floor=?, usage_type=?, area=?, status=?, property_fee_rate=?, notes=?
               WHERE id=?""",
            (
                req.building_id,
                req.unit_name.strip(),
                req.room_no.strip(),
                req.floor,
                req.usage_type,
                req.area,
                req.status,
                req.property_fee_rate,
                req.notes,
                rid,
            ),
        )
        add_audit_log(conn, user, "编辑房间", f"{req.unit_name.strip()} {req.room_no.strip()}")
    return {"ok": True}


@app.delete("/api/rooms/{rid}")
def delete_room(rid: int, user: dict = Depends(require_roles("admin", "manager"))):
    with get_conn() as conn:
        row = conn.execute("SELECT unit_name, room_no FROM rooms WHERE id = ?", (rid,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="房间不存在")
        conn.execute("DELETE FROM rooms WHERE id = ?", (rid,))
        add_audit_log(conn, user, "删除房间", f"{row['unit_name']} {row['room_no']}")
    return {"ok": True}


@app.post("/api/rooms/import-area")
async def import_room_areas(
    file: UploadFile = File(...),
    create_missing: bool = Form(default=False),
    user: dict = Depends(require_roles("admin", "manager")),
):
    if not file.filename or not file.filename.lower().endswith(".xlsx"):
        raise HTTPException(status_code=400, detail="请上传 .xlsx 格式的 Excel 表格文件")
    content = await file.read()
    if len(content) > 20 * 1024 * 1024:
        raise HTTPException(status_code=400, detail="文件过大，限制 20MB 以内")
    with get_conn() as conn:
        try:
            stats = import_room_areas_xlsx(conn, content, create_missing=create_missing)
        except Exception as exc:
            raise HTTPException(status_code=400, detail=f"Excel 解析失败：{exc}") from exc
        add_audit_log(
            conn,
            user,
            "导入建筑面积",
            file.filename,
            f"更新 {stats['rooms_updated']} 间、无变化 {stats['rooms_unchanged']} 间、新建 {stats['rooms_created']} 间、未匹配 {stats['not_found_rows']} 行",
        )
    return stats


@app.get("/api/rooms/area-template")
def download_area_template(user: dict = Depends(get_current_user)):
    return _xlsx_response(build_area_template_xlsx(), "建筑面积导入模板.xlsx")


# -------------------- Residents & Excel Import/Export --------------------


def _query_residents(conn, building_id, role_type, status, q):
    sql = """
        SELECT res.*, rm.unit_name, rm.room_no, rm.building_id, b.name AS building_name
        FROM residents res
        JOIN rooms rm ON res.room_id = rm.id
        JOIN buildings b ON rm.building_id = b.id
        WHERE 1=1
    """
    params: list = []
    if building_id:
        sql += " AND rm.building_id = ?"
        params.append(building_id)
    if role_type:
        sql += " AND res.role_type = ?"
        params.append(role_type)
    if status:
        sql += " AND res.status = ?"
        params.append(status)
    sql += " ORDER BY b.id ASC, rm.unit_name ASC, rm.floor ASC, rm.room_no ASC, res.id ASC"
    rows = [dict(r) for r in conn.execute(sql, params).fetchall()]
    if q:
        kw = q.strip().lower()
        filtered = []
        for r in rows:
            plain_phone = decrypt_pii(r.get("phone"))
            plain_id = decrypt_pii(r.get("id_card"))
            hay = " ".join(
                [
                    str(r.get("name") or ""),
                    str(r.get("room_no") or ""),
                    str(r.get("unit_name") or ""),
                    str(r.get("building_name") or ""),
                    plain_phone,
                    plain_id,
                ]
            ).lower()
            if kw in hay:
                filtered.append(r)
        return filtered
    return rows


@app.get("/api/residents")
def list_residents(
    building_id: Optional[int] = None,
    role_type: Optional[str] = None,
    status: Optional[str] = None,
    q: Optional[str] = None,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=500),
    user: dict = Depends(get_current_user),
):
    """Returns paginated residents with sensitive fields (phone/id_card) strictly masked by default."""
    with get_conn() as conn:
        rows = _query_residents(conn, building_id, role_type, status, q)
    paged = paginate_items(rows, page, page_size)
    masked_items = []
    for r in paged["items"]:
        plain_phone = decrypt_pii(r.get("phone"))
        plain_id = decrypt_pii(r.get("id_card"))
        r["has_phone"] = bool(plain_phone)
        r["has_id_card"] = bool(plain_id)
        r["phone"] = mask_phone(plain_phone)
        r["id_card"] = mask_id_card(plain_id)
        masked_items.append(r)
    paged["items"] = masked_items
    return paged


@app.post("/api/residents/{res_id}/reveal")
def reveal_resident_sensitive(
    res_id: int,
    req: RevealRequest,
    user: dict = Depends(require_roles("admin", "manager", "finance")),
):
    """On-demand single-record decryption of one sensitive field with audit logging."""
    with get_conn() as conn:
        row = conn.execute("SELECT id, name, phone, id_card FROM residents WHERE id = ?", (res_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="住户记录不存在")
        plain = decrypt_pii(row[req.field])
        label = "手机号码" if req.field == "phone" else "证件号码"
        add_audit_log(conn, user, "查看敏感信息", row["name"], f"单条明文查看：{label}")
    return JSONResponse(
        content={"id": res_id, "field": req.field, "value": plain},
        headers={"Cache-Control": "no-store"},
    )


@app.post("/api/residents")
def create_resident(req: ResidentIn, user: dict = Depends(require_roles("admin", "manager"))):
    with get_conn() as conn:
        if not conn.execute("SELECT id FROM rooms WHERE id = ?", (req.room_id,)).fetchone():
            raise HTTPException(status_code=400, detail="关联房间不存在")
        cur = conn.execute(
            """INSERT INTO residents(room_id, name, id_card, phone, role_type, status, move_in_date, notes, created_at)
               VALUES (?,?,?,?,?,?,?,?,?)""",
            (
                req.room_id,
                req.name.strip(),
                encrypt_pii(req.id_card.strip()),
                encrypt_pii(req.phone.strip()),
                req.role_type,
                req.status,
                req.move_in_date,
                req.notes,
                now_str(),
            ),
        )
        add_audit_log(conn, user, "新增住户", req.name.strip(), f"身份：{req.role_type}")
        return {"id": cur.lastrowid}


@app.put("/api/residents/{res_id}")
def update_resident(res_id: int, req: ResidentIn, user: dict = Depends(require_roles("admin", "manager"))):
    with get_conn() as conn:
        existing = conn.execute("SELECT * FROM residents WHERE id = ?", (res_id,)).fetchone()
        if not existing:
            raise HTTPException(status_code=404, detail="住户记录不存在")
        # Preserve original encrypted sensitive fields if client sent masked asterisks back
        id_card = existing["id_card"] if "*" in req.id_card else encrypt_pii(req.id_card.strip())
        phone = existing["phone"] if "*" in req.phone else encrypt_pii(req.phone.strip())
        conn.execute(
            """UPDATE residents SET room_id=?, name=?, id_card=?, phone=?, role_type=?, status=?, move_in_date=?, notes=?
               WHERE id=?""",
            (req.room_id, req.name.strip(), id_card, phone, req.role_type, req.status, req.move_in_date, req.notes, res_id),
        )
        add_audit_log(conn, user, "编辑住户", req.name.strip())
    return {"ok": True}


@app.delete("/api/residents/{res_id}")
def delete_resident(res_id: int, user: dict = Depends(require_roles("admin", "manager"))):
    with get_conn() as conn:
        row = conn.execute("SELECT name FROM residents WHERE id = ?", (res_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="住户记录不存在")
        conn.execute("DELETE FROM residents WHERE id = ?", (res_id,))
        add_audit_log(conn, user, "删除住户", row["name"])
    return {"ok": True}


@app.post("/api/residents/import")
async def import_residents(
    file: UploadFile = File(...),
    default_role: str = Form(default="业主"),
    user: dict = Depends(require_roles("admin", "manager")),
):
    if not file.filename or not file.filename.lower().endswith(".xlsx"):
        raise HTTPException(status_code=400, detail="请上传 .xlsx 格式的 Excel 表格文件")
    content = await file.read()
    if len(content) > 20 * 1024 * 1024:
        raise HTTPException(status_code=400, detail="文件过大，限制 20MB 以内")
    with get_conn() as conn:
        try:
            stats = import_residents_xlsx(conn, content, default_role=default_role)
        except Exception as exc:
            raise HTTPException(status_code=400, detail=f"Excel 解析失败：{exc}") from exc
        add_audit_log(
            conn,
            user,
            "导入人员名册",
            file.filename,
            f"新增楼栋{stats['buildings_created']}、房间{stats['rooms_created']}、住户{stats['residents_created']}、更新{stats['residents_updated']}",
        )
    return stats


def _xlsx_response(data: bytes, filename: str) -> Response:
    encoded = urllib.parse.quote(filename)
    return Response(
        content=data,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{encoded}"},
    )


@app.get("/api/residents/export")
def export_residents(
    building_id: Optional[int] = None,
    role_type: Optional[str] = None,
    status: Optional[str] = None,
    q: Optional[str] = None,
    user: dict = Depends(get_current_user),
):
    """Exports filtered residents; sensitive phone/id_card are always masked by default."""
    with get_conn() as conn:
        rows = _query_residents(conn, building_id, role_type, status, q)
        add_audit_log(conn, user, "导出人员名册", f"共 {len(rows)} 条", "已脱敏导出")
    for r in rows:
        r["phone"] = mask_phone(r.get("phone"))
        r["id_card"] = mask_id_card(r.get("id_card"))
    return _xlsx_response(build_residents_xlsx(rows), f"小区人员名册_{datetime.now().strftime('%Y%m%d')}.xlsx")


@app.get("/api/residents/template")
def download_template(user: dict = Depends(get_current_user)):
    return _xlsx_response(build_template_xlsx(), "小区人员名册导入模板.xlsx")


# -------------------- Parking Management --------------------


def _query_parking(conn, zone, status, q):
    sql = """
        SELECT p.*,
               COALESCE(b.name || ' ' || rm.unit_name || ' ' || rm.room_no, '') AS room_label,
               COALESCE(res.name, '') AS resident_name
        FROM parking_spots p
        LEFT JOIN rooms rm ON p.room_id = rm.id
        LEFT JOIN buildings b ON rm.building_id = b.id
        LEFT JOIN residents res ON p.resident_id = res.id
        WHERE 1=1
    """
    params: list = []
    if zone:
        sql += " AND p.zone = ?"
        params.append(zone)
    if status:
        sql += " AND p.status = ?"
        params.append(status)
    if q:
        like = f"%{q.strip()}%"
        sql += " AND (p.code LIKE ? OR p.plate_number LIKE ? OR res.name LIKE ? OR rm.room_no LIKE ?)"
        params.extend([like, like, like, like])
    sql += " ORDER BY p.zone ASC, p.code ASC"
    return [dict(r) for r in conn.execute(sql, params).fetchall()]


@app.get("/api/parking")
def list_parking(
    zone: Optional[str] = None,
    status: Optional[str] = None,
    q: Optional[str] = None,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=500),
    user: dict = Depends(get_current_user),
):
    with get_conn() as conn:
        rows = _query_parking(conn, zone, status, q)
        zones = [r["zone"] for r in conn.execute("SELECT DISTINCT zone FROM parking_spots ORDER BY zone ASC").fetchall()]
    used_cnt = sum(1 for r in rows if r["status"] in ("已绑定", "已出租"))
    free_cnt = sum(1 for r in rows if r["status"] == "空闲")
    monthly_rev = sum(float(r["monthly_fee"] or 0) for r in rows if r["status"] in ("已绑定", "已出租"))
    paged = paginate_items(rows, page, page_size)
    paged["zones"] = zones
    paged["summary"] = {
        "total": len(rows),
        "used": used_cnt,
        "free": free_cnt,
        "monthly_rev": round(monthly_rev, 2),
    }
    return paged


@app.post("/api/parking")
def create_parking(req: ParkingIn, user: dict = Depends(require_roles("admin", "manager"))):
    with get_conn() as conn:
        if conn.execute("SELECT id FROM parking_spots WHERE code = ?", (req.code.strip(),)).fetchone():
            raise HTTPException(status_code=400, detail="车位编号已存在")
        cur = conn.execute(
            """INSERT INTO parking_spots(code, zone, spot_type, status, room_id, resident_id, plate_number, monthly_fee, expire_date, notes, created_at)
               VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
            (
                req.code.strip(),
                req.zone.strip(),
                req.spot_type,
                req.status,
                req.room_id,
                req.resident_id,
                req.plate_number.strip(),
                req.monthly_fee,
                req.expire_date,
                req.notes,
                now_str(),
            ),
        )
        add_audit_log(conn, user, "新增车位", req.code.strip(), f"状态：{req.status}")
        return {"id": cur.lastrowid}


@app.put("/api/parking/{pid}")
def update_parking(pid: int, req: ParkingIn, user: dict = Depends(require_roles("admin", "manager"))):
    with get_conn() as conn:
        if not conn.execute("SELECT id FROM parking_spots WHERE id = ?", (pid,)).fetchone():
            raise HTTPException(status_code=404, detail="车位不存在")
        conn.execute(
            """UPDATE parking_spots
               SET code=?, zone=?, spot_type=?, status=?, room_id=?, resident_id=?, plate_number=?, monthly_fee=?, expire_date=?, notes=?
               WHERE id=?""",
            (
                req.code.strip(),
                req.zone.strip(),
                req.spot_type,
                req.status,
                req.room_id,
                req.resident_id,
                req.plate_number.strip(),
                req.monthly_fee,
                req.expire_date,
                req.notes,
                pid,
            ),
        )
        add_audit_log(conn, user, "编辑车位", req.code.strip(), f"状态：{req.status} 车牌：{req.plate_number.strip()}")
    return {"ok": True}


@app.delete("/api/parking/{pid}")
def delete_parking(pid: int, user: dict = Depends(require_roles("admin", "manager"))):
    with get_conn() as conn:
        row = conn.execute("SELECT code FROM parking_spots WHERE id = ?", (pid,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="车位不存在")
        conn.execute("DELETE FROM parking_spots WHERE id = ?", (pid,))
        add_audit_log(conn, user, "删除车位", row["code"])
    return {"ok": True}


@app.get("/api/parking/export")
def export_parking(
    zone: Optional[str] = None,
    status: Optional[str] = None,
    q: Optional[str] = None,
    user: dict = Depends(get_current_user),
):
    with get_conn() as conn:
        rows = _query_parking(conn, zone, status, q)
        add_audit_log(conn, user, "导出车位台账", f"共 {len(rows)} 条")
    return _xlsx_response(build_parking_xlsx(rows), f"车位管理台账_{datetime.now().strftime('%Y%m%d')}.xlsx")


# -------------------- Billing Ledger (Property & Parking Fees) --------------------


def _query_bills(conn, period, bill_type, status, q):
    sql = """
        SELECT bl.*,
               COALESCE(b.name || ' ' || rm.unit_name || ' ' || rm.room_no, '') AS room_label,
               COALESCE(ps.code, '') AS parking_code,
               COALESCE(ps.plate_number, '') AS plate_number
        FROM bills bl
        LEFT JOIN rooms rm ON bl.room_id = rm.id
        LEFT JOIN buildings b ON rm.building_id = b.id
        LEFT JOIN parking_spots ps ON bl.parking_id = ps.id
        WHERE 1=1
    """
    params: list = []
    if period:
        sql += " AND bl.period = ?"
        params.append(period)
    if bill_type:
        sql += " AND bl.bill_type = ?"
        params.append(bill_type)
    if status:
        sql += " AND bl.status = ?"
        params.append(status)
    if q:
        like = f"%{q.strip()}%"
        sql += " AND (bl.bill_no LIKE ? OR bl.payer_name LIKE ? OR bl.title LIKE ? OR rm.room_no LIKE ? OR ps.code LIKE ?)"
        params.extend([like, like, like, like, like])
    sql += " ORDER BY bl.period DESC, bl.id DESC"
    return [dict(r) for r in conn.execute(sql, params).fetchall()]


@app.get("/api/bills")
def list_bills(
    period: Optional[str] = None,
    bill_type: Optional[str] = None,
    status: Optional[str] = None,
    q: Optional[str] = None,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=500),
    user: dict = Depends(get_current_user),
):
    with get_conn() as conn:
        rows = _query_bills(conn, period, bill_type, status, q)
        periods = [r["period"] for r in conn.execute("SELECT DISTINCT period FROM bills ORDER BY period DESC").fetchall()]

    tot_due = sum(r["amount_due"] for r in rows if r["status"] != "作废")
    tot_paid = sum(r["amount_paid"] for r in rows if r["status"] != "作废")
    tot_unpaid = max(0.0, tot_due - tot_paid)
    paged = paginate_items(rows, page, page_size)
    paged["periods"] = periods
    paged["summary"] = {
        "count": len(rows),
        "total_due": round(tot_due, 2),
        "total_paid": round(tot_paid, 2),
        "total_unpaid": round(tot_unpaid, 2),
        "rate": round((tot_paid / tot_due * 100.0), 1) if tot_due > 0 else 0.0,
    }
    return paged


def _next_bill_no(conn, prefix: str, period: str) -> str:
    ym = period.replace("-", "")
    base = f"{prefix}{ym}"
    row = conn.execute("SELECT COUNT(*) FROM bills WHERE bill_no LIKE ?", (f"{base}%",)).fetchone()
    seq = (row[0] if row else 0) + 1
    while True:
        cand = f"{base}{seq:04d}"
        if not conn.execute("SELECT 1 FROM bills WHERE bill_no = ?", (cand,)).fetchone():
            return cand
        seq += 1


@app.post("/api/bills")
def create_bill(req: BillCreate, user: dict = Depends(require_roles("admin", "finance"))):
    prefix = "WY" if req.bill_type == "物业费" else ("CW" if req.bill_type == "车位费" else "QT")
    with get_conn() as conn:
        bill_no = _next_bill_no(conn, prefix, req.period)
        due_date = req.due_date or f"{req.period}-25"
        cur = conn.execute(
            """INSERT INTO bills(bill_no, bill_type, period, room_id, parking_id, payer_name, title, amount_due, amount_paid, status, due_date, notes, created_at)
               VALUES (?,?,?,?,?,?,?,?,0,'未缴',?,?,?)""",
            (
                bill_no,
                req.bill_type,
                req.period,
                req.room_id,
                req.parking_id,
                req.payer_name.strip(),
                req.title.strip(),
                round(req.amount_due, 2),
                due_date,
                req.notes,
                now_str(),
            ),
        )
        add_audit_log(conn, user, "新增账单", bill_no, f"{req.title} ¥{req.amount_due:.2f}")
        return {"id": cur.lastrowid, "bill_no": bill_no}


@app.post("/api/bills/generate")
def generate_monthly_bills(req: BillGenerateIn, user: dict = Depends(require_roles("admin", "finance"))):
    due_date = req.due_date or f"{req.period}-25"
    ts = now_str()
    wy_created = 0
    cw_created = 0
    skipped = 0

    with get_conn() as conn:
        if req.include_property:
            rooms = conn.execute(
                """SELECT r.id, r.unit_name, r.room_no, r.area, b.name AS building_name,
                          COALESCE(r.property_fee_rate, b.property_fee_rate) AS rate,
                          (SELECT res.name FROM residents res WHERE res.room_id = r.id AND res.status = '在住'
                           ORDER BY CASE res.role_type WHEN '业主' THEN 0 ELSE 1 END, res.id ASC LIMIT 1) AS payer
                   FROM rooms r JOIN buildings b ON r.building_id = b.id
                   WHERE r.area > 0"""
            ).fetchall()
            for rm in rooms:
                exists = conn.execute(
                    "SELECT 1 FROM bills WHERE bill_type='物业费' AND period=? AND room_id=? AND status != '作废'",
                    (req.period, rm["id"]),
                ).fetchone()
                if exists:
                    skipped += 1
                    continue
                amount = round(float(rm["area"]) * float(rm["rate"]), 2)
                if amount <= 0:
                    continue
                bill_no = _next_bill_no(conn, "WY", req.period)
                title = f"{req.period} 物业费（{rm['building_name']} {rm['unit_name']} {rm['room_no']}）"
                conn.execute(
                    """INSERT INTO bills(bill_no, bill_type, period, room_id, payer_name, title, amount_due, amount_paid, status, due_date, created_at)
                       VALUES (?,?,?,?,?,?,?,0,'未缴',?,?)""",
                    (bill_no, "物业费", req.period, rm["id"], rm["payer"] or "待核实业主", title, amount, due_date, ts),
                )
                wy_created += 1

        if req.include_parking:
            spots = conn.execute(
                """SELECT p.id, p.code, p.spot_type, p.room_id, p.monthly_fee,
                          COALESCE(res.name, (SELECT r2.name FROM residents r2 WHERE r2.room_id = p.room_id AND r2.status='在住' LIMIT 1), '待核实车主') AS payer
                   FROM parking_spots p
                   LEFT JOIN residents res ON p.resident_id = res.id
                   WHERE p.status IN ('已绑定','已出租') AND p.monthly_fee > 0"""
            ).fetchall()
            for sp in spots:
                exists = conn.execute(
                    "SELECT 1 FROM bills WHERE bill_type='车位费' AND period=? AND parking_id=? AND status != '作废'",
                    (req.period, sp["id"]),
                ).fetchone()
                if exists:
                    skipped += 1
                    continue
                bill_no = _next_bill_no(conn, "CW", req.period)
                fee_name = "车位管理费" if sp["spot_type"] == "产权车位" else "车位月租费"
                title = f"{req.period} {fee_name}（{sp['code']}）"
                conn.execute(
                    """INSERT INTO bills(bill_no, bill_type, period, room_id, parking_id, payer_name, title, amount_due, amount_paid, status, due_date, created_at)
                       VALUES (?,?,?,?,?,?,?,?,0,'未缴',?,?)""",
                    (bill_no, "车位费", req.period, sp["room_id"], sp["id"], sp["payer"], title, round(float(sp["monthly_fee"]), 2), due_date, ts),
                )
                cw_created += 1

        add_audit_log(
            conn,
            user,
            "批量生成月度账单",
            req.period,
            f"新增物业费 {wy_created} 笔、车位费 {cw_created} 笔，跳过已存在 {skipped} 笔",
        )
    return {"property_created": wy_created, "parking_created": cw_created, "skipped": skipped}


@app.post("/api/bills/{bid}/pay")
def pay_bill(bid: int, req: BillPayIn, user: dict = Depends(require_roles("admin", "finance"))):
    with get_conn() as conn:
        bill = conn.execute("SELECT * FROM bills WHERE id = ?", (bid,)).fetchone()
        if not bill:
            raise HTTPException(status_code=404, detail="账单不存在")
        if bill["status"] in ("已缴", "作废"):
            raise HTTPException(status_code=400, detail="该账单已结清或已作废")

        new_paid = round(float(bill["amount_paid"]) + float(req.amount), 2)
        due = round(float(bill["amount_due"]), 2)
        if new_paid > due + 0.01:
            raise HTTPException(status_code=400, detail=f"实收金额超出剩余欠费（剩余 ¥{due - bill['amount_paid']:.2f}）")

        new_status = "已缴" if new_paid >= due - 0.01 else "部分缴费"
        receipt_no = bill["receipt_no"] or f"RC{datetime.now().strftime('%Y%m%d%H%M%S')}{bid % 100:02d}"
        notes = f"{bill['notes']} {req.notes}".strip() if req.notes else bill["notes"]
        conn.execute(
            """UPDATE bills SET amount_paid=?, status=?, paid_at=?, payment_method=?, collector=?, receipt_no=?, notes=?
               WHERE id=?""",
            (new_paid, new_status, now_str(), req.payment_method, user["display_name"], receipt_no, notes, bid),
        )
        add_audit_log(
            conn,
            user,
            "登记缴费",
            bill["bill_no"],
            f"收款 ¥{req.amount:.2f}（{req.payment_method}），状态：{new_status}，收据号：{receipt_no}",
        )
        return {"ok": True, "status": new_status, "receipt_no": receipt_no, "amount_paid": new_paid}


@app.post("/api/bills/{bid}/void")
def void_bill(bid: int, user: dict = Depends(require_roles("admin", "finance"))):
    with get_conn() as conn:
        bill = conn.execute("SELECT bill_no, status FROM bills WHERE id = ?", (bid,)).fetchone()
        if not bill:
            raise HTTPException(status_code=404, detail="账单不存在")
        conn.execute("UPDATE bills SET status='作废' WHERE id=?", (bid,))
        add_audit_log(conn, user, "作废账单", bill["bill_no"])
    return {"ok": True}


@app.get("/api/bills/export")
def export_bills(
    period: Optional[str] = None,
    bill_type: Optional[str] = None,
    status: Optional[str] = None,
    q: Optional[str] = None,
    user: dict = Depends(get_current_user),
):
    with get_conn() as conn:
        rows = _query_bills(conn, period, bill_type, status, q)
        add_audit_log(conn, user, "导出财务台账", f"共 {len(rows)} 条")
    return _xlsx_response(build_bills_xlsx(rows), f"物业车位费台账_{datetime.now().strftime('%Y%m%d')}.xlsx")


# -------------------- Static Frontend Serving --------------------

if (FRONTEND_DIR / "css").exists():
    app.mount("/css", StaticFiles(directory=str(FRONTEND_DIR / "css")), name="css")
if (FRONTEND_DIR / "js").exists():
    app.mount("/js", StaticFiles(directory=str(FRONTEND_DIR / "js")), name="js")


@app.get("/")
def serve_index():
    return FileResponse(str(FRONTEND_DIR / "index.html"))
