import os
import sqlite3
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path

from backend.auth import DATA_DIR, hash_password

DB_PATH = Path(os.environ.get("COMMUNITY_DB_PATH", DATA_DIR / "community.db"))


def now_str() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


@contextmanager
def get_conn():
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(DB_PATH), check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    conn.execute("PRAGMA journal_mode = WAL;")
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_db(seed_demo: bool = True):
    with get_conn() as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                username TEXT UNIQUE NOT NULL,
                display_name TEXT NOT NULL,
                password_hash TEXT NOT NULL,
                role TEXT NOT NULL CHECK(role IN ('admin','manager','finance','viewer')),
                active INTEGER NOT NULL DEFAULT 1,
                created_at TEXT NOT NULL,
                last_login_at TEXT
            );

            CREATE TABLE IF NOT EXISTS buildings (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT UNIQUE NOT NULL,
                units_count INTEGER NOT NULL DEFAULT 2,
                floors_count INTEGER NOT NULL DEFAULT 6,
                property_fee_rate REAL NOT NULL DEFAULT 2.20,
                address TEXT DEFAULT '',
                notes TEXT DEFAULT '',
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS rooms (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                building_id INTEGER NOT NULL,
                unit_name TEXT NOT NULL DEFAULT '甲单元',
                room_no TEXT NOT NULL,
                floor INTEGER NOT NULL DEFAULT 1,
                usage_type TEXT NOT NULL DEFAULT '住宅',
                area REAL NOT NULL DEFAULT 95.0,
                status TEXT NOT NULL DEFAULT '自住',
                property_fee_rate REAL,
                notes TEXT DEFAULT '',
                created_at TEXT NOT NULL,
                UNIQUE(building_id, unit_name, room_no),
                FOREIGN KEY(building_id) REFERENCES buildings(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS residents (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                room_id INTEGER NOT NULL,
                name TEXT NOT NULL,
                id_card TEXT DEFAULT '',
                phone TEXT DEFAULT '',
                role_type TEXT NOT NULL DEFAULT '业主',
                status TEXT NOT NULL DEFAULT '在住',
                move_in_date TEXT DEFAULT '',
                notes TEXT DEFAULT '',
                created_at TEXT NOT NULL,
                FOREIGN KEY(room_id) REFERENCES rooms(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS parking_spots (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                code TEXT UNIQUE NOT NULL,
                zone TEXT NOT NULL DEFAULT '地下一层',
                spot_type TEXT NOT NULL DEFAULT '月租车位',
                status TEXT NOT NULL DEFAULT '空闲',
                room_id INTEGER,
                resident_id INTEGER,
                plate_number TEXT DEFAULT '',
                monthly_fee REAL NOT NULL DEFAULT 300.0,
                expire_date TEXT DEFAULT '',
                notes TEXT DEFAULT '',
                created_at TEXT NOT NULL,
                FOREIGN KEY(room_id) REFERENCES rooms(id) ON DELETE SET NULL,
                FOREIGN KEY(resident_id) REFERENCES residents(id) ON DELETE SET NULL
            );

            CREATE TABLE IF NOT EXISTS bills (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                bill_no TEXT UNIQUE NOT NULL,
                bill_type TEXT NOT NULL CHECK(bill_type IN ('物业费','车位费','其他')),
                period TEXT NOT NULL,
                room_id INTEGER,
                parking_id INTEGER,
                payer_name TEXT DEFAULT '',
                title TEXT NOT NULL,
                amount_due REAL NOT NULL,
                amount_paid REAL NOT NULL DEFAULT 0,
                status TEXT NOT NULL DEFAULT '未缴',
                due_date TEXT DEFAULT '',
                paid_at TEXT DEFAULT '',
                payment_method TEXT DEFAULT '',
                collector TEXT DEFAULT '',
                receipt_no TEXT DEFAULT '',
                notes TEXT DEFAULT '',
                created_at TEXT NOT NULL,
                FOREIGN KEY(room_id) REFERENCES rooms(id) ON DELETE SET NULL,
                FOREIGN KEY(parking_id) REFERENCES parking_spots(id) ON DELETE SET NULL
            );

            CREATE TABLE IF NOT EXISTS audit_logs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                username TEXT NOT NULL,
                role TEXT NOT NULL,
                action TEXT NOT NULL,
                target TEXT NOT NULL,
                detail TEXT DEFAULT '',
                created_at TEXT NOT NULL
            );

            CREATE INDEX IF NOT EXISTS idx_rooms_building ON rooms(building_id);
            CREATE INDEX IF NOT EXISTS idx_residents_room ON residents(room_id);
            CREATE INDEX IF NOT EXISTS idx_residents_name ON residents(name);
            CREATE INDEX IF NOT EXISTS idx_parking_room ON parking_spots(room_id);
            CREATE INDEX IF NOT EXISTS idx_bills_period ON bills(period);
            CREATE INDEX IF NOT EXISTS idx_bills_room ON bills(room_id);
            CREATE INDEX IF NOT EXISTS idx_bills_status ON bills(status);
            """
        )

        # Always ensure default accounts exist when users table is empty.
        user_cnt = conn.execute("SELECT COUNT(*) FROM users").fetchone()[0]
        if user_cnt == 0:
            ts = now_str()
            default_users = [
                ("admin", "系统管理员", hash_password("Admin@123"), "admin", 1, ts),
                ("manager", "物业管家·林悦", hash_password("Demo@1234"), "manager", 1, ts),
                ("finance", "财务专员·周明", hash_password("Demo@1234"), "finance", 1, ts),
                ("viewer", "访客演示账号", hash_password("Demo@1234"), "viewer", 1, ts),
            ]
            conn.executemany(
                "INSERT INTO users(username, display_name, password_hash, role, active, created_at) VALUES (?,?,?,?,?,?)",
                default_users,
            )

        if seed_demo:
            b_cnt = conn.execute("SELECT COUNT(*) FROM buildings").fetchone()[0]
            if b_cnt == 0:
                _seed_fictional_demo_data(conn)

        _migrate_encrypt_existing_pii(conn)


def _migrate_encrypt_existing_pii(conn: sqlite3.Connection):
    """Transparently upgrades any legacy plaintext phone/id_card values to enc:v1 at rest."""
    from backend.auth import ENC_PREFIX, encrypt_pii

    rows = conn.execute("SELECT id, id_card, phone FROM residents").fetchall()
    for r in rows:
        idc = r["id_card"] or ""
        ph = r["phone"] or ""
        new_idc = encrypt_pii(idc) if idc and not idc.startswith(ENC_PREFIX) else idc
        new_ph = encrypt_pii(ph) if ph and not ph.startswith(ENC_PREFIX) else ph
        if new_idc != idc or new_ph != ph:
            conn.execute("UPDATE residents SET id_card=?, phone=? WHERE id=?", (new_idc, new_ph, r["id"]))


def add_audit_log(conn: sqlite3.Connection, user: dict, action: str, target: str, detail: str = ""):
    conn.execute(
        "INSERT INTO audit_logs(username, role, action, target, detail, created_at) VALUES (?,?,?,?,?,?)",
        (user["username"], user["role"], action, target, detail, now_str()),
    )


def _seed_fictional_demo_data(conn: sqlite3.Connection):
    """Seeds 100% fictional demonstration records (never real personal data)."""
    ts = now_str()
    buildings = [
        ("1幢", 2, 6, 2.20, "示范花园东区 1 号楼", "多层住宅，含甲/乙两单元"),
        ("2幢", 2, 6, 2.20, "示范花园东区 2 号楼", "多层住宅，南北通透"),
        ("3幢", 1, 11, 2.60, "示范花园西区 3 号楼", "小高层电梯房，一层临街商铺"),
    ]
    b_ids = {}
    for b in buildings:
        cur = conn.execute(
            "INSERT INTO buildings(name, units_count, floors_count, property_fee_rate, address, notes, created_at) VALUES (?,?,?,?,?,?,?)",
            (*b, ts),
        )
        b_ids[b[0]] = cur.lastrowid

    rooms_spec = [
        # 1幢
        ("1幢", "甲单元", "101室", 1, "住宅", 98.5, "自住"),
        ("1幢", "甲单元", "102室", 1, "住宅", 89.0, "出租"),
        ("1幢", "甲单元", "201室", 2, "住宅", 98.5, "自住"),
        ("1幢", "甲单元", "202室", 2, "住宅", 89.0, "空置"),
        ("1幢", "甲单元", "301室", 3, "住宅", 98.5, "自住"),
        ("1幢", "甲单元", "302室", 3, "住宅", 89.0, "自住"),
        ("1幢", "乙单元", "101室", 1, "住宅", 112.0, "自住"),
        ("1幢", "乙单元", "201室", 2, "住宅", 112.0, "出租"),
        ("1幢", "乙单元", "301室", 3, "住宅", 112.0, "空置"),
        # 2幢
        ("2幢", "甲单元", "101室", 1, "住宅", 105.0, "自住"),
        ("2幢", "甲单元", "201室", 2, "住宅", 105.0, "自住"),
        ("2幢", "甲单元", "301室", 3, "住宅", 105.0, "出租"),
        ("2幢", "乙单元", "101室", 1, "住宅", 92.0, "自住"),
        ("2幢", "乙单元", "201室", 2, "住宅", 92.0, "装修"),
        # 3幢
        ("3幢", "商铺", "S01室", 1, "商铺", 68.0, "出租"),
        ("3幢", "商铺", "S02室", 1, "商铺", 75.0, "自住"),
        ("3幢", "一单元", "201室", 2, "住宅", 126.0, "自住"),
        ("3幢", "一单元", "301室", 3, "住宅", 126.0, "自住"),
        ("3幢", "一单元", "401室", 4, "住宅", 126.0, "空置"),
    ]
    r_ids = {}
    for bname, unit, rno, fl, usage, area, st in rooms_spec:
        cur = conn.execute(
            "INSERT INTO rooms(building_id, unit_name, room_no, floor, usage_type, area, status, created_at) VALUES (?,?,?,?,?,?,?,?)",
            (b_ids[bname], unit, rno, fl, usage, area, st, ts),
        )
        r_ids[(bname, unit, rno)] = cur.lastrowid

    # Fictional demo residents
    residents_spec = [
        (("1幢", "甲单元", "101室"), "张明远", "330106198504120019", "13800001001", "业主", "在住", "2021-05-12"),
        (("1幢", "甲单元", "101室"), "李婉清", "330106198709230024", "13800001002", "家属", "在住", "2021-05-12"),
        (("1幢", "甲单元", "102室"), "赵启明", "330106199203150031", "13800001003", "租户", "在住", "2025-03-01"),
        (("1幢", "甲单元", "201室"), "王建国", "330106197811080057", "13800001004", "业主", "在住", "2020-08-20"),
        (("1幢", "甲单元", "201室"), "王思涵", "330106200306190042", "13800001005", "家属", "在住", "2020-08-20"),
        (("1幢", "甲单元", "301室"), "陈志豪", "330106198907040073", "13800001006", "业主", "在住", "2022-01-15"),
        (("1幢", "甲单元", "302室"), "林佳宁", "330106199402280088", "13800001007", "业主", "在住", "2023-09-10"),
        (("1幢", "乙单元", "101室"), "刘德华(示例)", "330106198112110095", "13800001008", "业主", "在住", "2020-10-01"),
        (("1幢", "乙单元", "201室"), "孙晓峰", "330106199605170112", "13800001009", "租户", "在住", "2025-07-01"),
        (("2幢", "甲单元", "101室"), "周文博", "330106198308290134", "13800001010", "业主", "在住", "2021-11-05"),
        (("2幢", "甲单元", "201室"), "吴雨欣", "330106199110140148", "13800001011", "业主", "在住", "2022-06-18"),
        (("2幢", "甲单元", "301室"), "郑子轩", "330106199501090156", "13800001012", "租户", "在住", "2026-01-10"),
        (("2幢", "乙单元", "101室"), "徐海燕", "330106197904030162", "13800001013", "业主", "在住", "2020-04-22"),
        (("3幢", "商铺", "S01室"), "马俊杰", "330106198811210179", "13800001014", "租户", "在住", "2024-05-01"),
        (("3幢", "商铺", "S02室"), "黄雅琴", "330106198407160183", "13800001015", "业主", "在住", "2021-02-14"),
        (("3幢", "一单元", "201室"), "高峰", "330106198603270191", "13800001016", "业主", "在住", "2023-03-08"),
        (("3幢", "一单元", "301室"), "杨雪梅", "330106199009050204", "13800001017", "业主", "在住", "2023-11-19"),
    ]
    res_ids = {}
    for rkey, name, idc, phone, rtype, st, dt in residents_spec:
        cur = conn.execute(
            "INSERT INTO residents(room_id, name, id_card, phone, role_type, status, move_in_date, created_at) VALUES (?,?,?,?,?,?,?,?)",
            (r_ids[rkey], name, idc, phone, rtype, st, dt, ts),
        )
        res_ids[name] = cur.lastrowid

    parking_spec = [
        ("B1-A01", "地下一层", "产权车位", "已绑定", r_ids[("1幢", "甲单元", "101室")], res_ids["张明远"], "浙A·D12880", 80.0, "2027-12-31", "产权车位月度管理费"),
        ("B1-A02", "地下一层", "月租车位", "已出租", r_ids[("1幢", "甲单元", "201室")], res_ids["王建国"], "浙A·88M21", 320.0, "2027-03-31", "季付客户"),
        ("B1-A03", "地下一层", "月租车位", "已出租", r_ids[("1幢", "甲单元", "301室")], res_ids["陈志豪"], "浙A·AD6619", 320.0, "2027-01-15", "新能源充电桩车位"),
        ("B1-A04", "地下一层", "月租车位", "空闲", None, None, "", 320.0, "", "靠近1幢电梯口"),
        ("B1-B01", "地下一层", "产权车位", "已绑定", r_ids[("2幢", "甲单元", "101室")], res_ids["周文博"], "浙A·51K09", 80.0, "2027-12-31", ""),
        ("B1-B02", "地下一层", "子母车位", "已出租", r_ids[("3幢", "一单元", "201室")], res_ids["高峰"], "浙A·F90218", 480.0, "2027-06-30", "可停两辆小型车"),
        ("B1-B03", "地下一层", "月租车位", "空闲", None, None, "", 300.0, "", ""),
        ("G1-001", "地面东区", "临停车位", "已出租", r_ids[("3幢", "商铺", "S01室")], res_ids["马俊杰"], "浙A·77C32", 220.0, "2026-12-31", "商铺门前专用"),
        ("G1-002", "地面东区", "临停车位", "空闲", None, None, "", 200.0, "", ""),
        ("G1-003", "地面西区", "月租车位", "维修", None, None, "", 200.0, "", "地锁更换中"),
    ]
    p_ids = {}
    for p in parking_spec:
        cur = conn.execute(
            """INSERT INTO parking_spots(code, zone, spot_type, status, room_id, resident_id, plate_number, monthly_fee, expire_date, notes, created_at)
               VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
            (*p, ts),
        )
        p_ids[p[0]] = cur.lastrowid

    # Sample bills for current period 2026-12 and prior period 2026-11
    bills_spec = [
        ("WY2026120001", "物业费", "2026-12", r_ids[("1幢", "甲单元", "101室")], None, "张明远", "2026-12 物业费（1幢 甲单元 101室）", 216.70, 216.70, "已缴", "2026-12-25", "2026-12-08 10:15:00", "微信", "财务专员·周明", "RC2026120001"),
        ("WY2026120002", "物业费", "2026-12", r_ids[("1幢", "甲单元", "201室")], None, "王建国", "2026-12 物业费（1幢 甲单元 201室）", 216.70, 216.70, "已缴", "2026-12-25", "2026-12-10 14:22:00", "支付宝", "财务专员·周明", "RC2026120002"),
        ("WY2026120003", "物业费", "2026-12", r_ids[("1幢", "甲单元", "301室")], None, "陈志豪", "2026-12 物业费（1幢 甲单元 301室）", 216.70, 0.0, "未缴", "2026-12-25", "", "", "", ""),
        ("WY2026120004", "物业费", "2026-12", r_ids[("1幢", "乙单元", "101室")], None, "刘德华(示例)", "2026-12 物业费（1幢 乙单元 101室）", 246.40, 100.0, "部分缴费", "2026-12-25", "2026-12-15 09:40:00", "现金", "财务专员·周明", "RC2026120003"),
        ("WY2026120005", "物业费", "2026-12", r_ids[("2幢", "甲单元", "101室")], None, "周文博", "2026-12 物业费（2幢 甲单元 101室）", 231.00, 231.00, "已缴", "2026-12-25", "2026-12-12 16:05:00", "银行转账", "财务专员·周明", "RC2026120004"),
        ("WY2026110006", "物业费", "2026-11", r_ids[("2幢", "甲单元", "301室")], None, "郑子轩", "2026-11 物业费（2幢 甲单元 301室）", 231.00, 0.0, "逾期", "2026-11-25", "", "", "", ""),
        ("WY2026120007", "物业费", "2026-12", r_ids[("3幢", "一单元", "201室")], None, "高峰", "2026-12 物业费（3幢 一单元 201室）", 327.60, 327.60, "已缴", "2026-12-25", "2026-12-05 11:30:00", "微信", "财务专员·周明", "RC2026120005"),
        ("CW2026120001", "车位费", "2026-12", r_ids[("1幢", "甲单元", "101室")], p_ids["B1-A01"], "张明远", "2026-12 车位管理费（B1-A01）", 80.00, 80.00, "已缴", "2026-12-25", "2026-12-08 10:15:30", "微信", "财务专员·周明", "RC2026120006"),
        ("CW2026120002", "车位费", "2026-12", r_ids[("1幢", "甲单元", "201室")], p_ids["B1-A02"], "王建国", "2026-12 车位月租费（B1-A02）", 320.00, 320.00, "已缴", "2026-12-25", "2026-12-10 14:22:30", "支付宝", "财务专员·周明", "RC2026120007"),
        ("CW2026120003", "车位费", "2026-12", r_ids[("1幢", "甲单元", "301室")], p_ids["B1-A03"], "陈志豪", "2026-12 车位月租费（B1-A03）", 320.00, 0.0, "未缴", "2026-12-25", "", "", "", ""),
        ("CW2026120004", "车位费", "2026-12", r_ids[("3幢", "一单元", "201室")], p_ids["B1-B02"], "高峰", "2026-12 子母车位月租（B1-B02）", 480.00, 480.00, "已缴", "2026-12-25", "2026-12-05 11:31:00", "微信", "财务专员·周明", "RC2026120008"),
    ]
    for b in bills_spec:
        conn.execute(
            """INSERT INTO bills(bill_no, bill_type, period, room_id, parking_id, payer_name, title, amount_due, amount_paid, status, due_date, paid_at, payment_method, collector, receipt_no, created_at)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (*b, ts),
        )

    conn.execute(
        "INSERT INTO audit_logs(username, role, action, target, detail, created_at) VALUES (?,?,?,?,?,?)",
        ("system", "admin", "初始化演示数据", "系统数据库", "已自动创建 3 栋楼、19 间房、17 条虚拟住户、10 个车位和 11 笔演示账单", ts),
    )
