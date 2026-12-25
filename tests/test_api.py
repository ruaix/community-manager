import io
import os
import tempfile
import unittest

from openpyxl import Workbook

# Isolate DB into a temp directory before importing backend modules
_TMP = tempfile.TemporaryDirectory()
os.environ["COMMUNITY_DATA_DIR"] = _TMP.name
os.environ["COMMUNITY_DB_PATH"] = os.path.join(_TMP.name, "test_community.db")

from fastapi import HTTPException

from backend.auth import validate_password_strength
from backend.database import get_conn, init_db
from backend.excel_io import build_bills_xlsx, build_residents_xlsx, import_residents_xlsx
from backend.main import (
    BillGenerateIn,
    BillPayIn,
    BuildingIn,
    LoginRequest,
    RoomIn,
    create_building,
    create_room,
    generate_monthly_bills,
    get_overview,
    list_bills,
    list_residents,
    login,
    pay_bill,
)


class CommunityManagerTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        init_db(seed_demo=True)

    def test_01_auth_and_demo_users(self):
        res = login(LoginRequest(username="admin", password="Admin@123"))
        self.assertEqual(res["user"]["role"], "admin")
        self.assertTrue(len(res["token"]) > 20)

        with self.assertRaises(Exception):
            login(LoginRequest(username="admin", password="wrong"))

    def test_01b_password_strength_policy(self):
        for weak in ["Ab1!xyz", "alllower1!", "ALLUPPER1!", "NoDigits!@", "NoSpecial12"]:
            with self.assertRaises(HTTPException):
                validate_password_strength(weak)
        validate_password_strength("Strong@2026")

    def test_02_excel_import_and_dedup(self):
        wb = Workbook()
        ws = wb.active
        ws.append(["序号", "楼栋", "单元 / 用途", "房号", "姓名", "证件号码", "手机号码"])
        ws.append([1, "8幢", "甲单元", "501室", "测试业主甲", "330106199001018881", "13900008881"])
        ws.append([2, "8幢", "甲单元", "501室", "测试家属乙", "330106199202028882", "13900008882"])
        ws.append([3, "8幢", "商铺", "S08室", "测试商户丙", "330106198803038883", "13900008883"])
        buf = io.BytesIO()
        wb.save(buf)
        xlsx_bytes = buf.getvalue()

        with get_conn() as conn:
            st1 = import_residents_xlsx(conn, xlsx_bytes)
            self.assertEqual(st1["buildings_created"], 1)
            self.assertEqual(st1["rooms_created"], 2)
            self.assertEqual(st1["residents_created"], 3)

            # Re-importing the exact same sheet should update instead of duplicating
            st2 = import_residents_xlsx(conn, xlsx_bytes)
            self.assertEqual(st2["buildings_created"], 0)
            self.assertEqual(st2["rooms_created"], 0)
            self.assertEqual(st2["residents_created"], 0)
            self.assertEqual(st2["residents_updated"], 3)

    def test_03_pii_masking_for_viewer(self):
        viewer = {"id": 4, "username": "viewer", "display_name": "访客", "role": "viewer"}
        rows = list_residents(reveal=True, user=viewer)
        self.assertTrue(len(rows) > 0)
        for r in rows:
            if r["phone"]:
                self.assertIn("****", r["phone"])
            if r["id_card"]:
                self.assertIn("****", r["id_card"])

        admin = {"id": 1, "username": "admin", "display_name": "管理员", "role": "admin"}
        rows_plain = list_residents(reveal=True, user=admin)
        self.assertTrue(any("*" not in r["phone"] and len(r["phone"]) == 11 for r in rows_plain))

    def test_04_building_room_billing_and_export(self):
        admin = {"id": 1, "username": "admin", "display_name": "系统管理员", "role": "admin"}
        b = create_building(BuildingIn(name="9幢", units_count=1, floors_count=5, property_fee_rate=2.5), user=admin)
        create_room(RoomIn(building_id=b["id"], unit_name="一单元", room_no="301室", floor=3, area=100.0, status="自住"), user=admin)

        gen = generate_monthly_bills(BillGenerateIn(period="2027-01", include_property=True, include_parking=True), user=admin)
        self.assertGreater(gen["property_created"], 0)
        self.assertGreater(gen["parking_created"], 0)

        # Idempotent re-generation skips already created bills
        gen2 = generate_monthly_bills(BillGenerateIn(period="2027-01", include_property=True, include_parking=True), user=admin)
        self.assertEqual(gen2["property_created"], 0)
        self.assertEqual(gen2["parking_created"], 0)

        bills_resp = list_bills(period="2027-01", user=admin)
        first_bill = bills_resp["items"][0]
        half = round(first_bill["amount_due"] / 2, 2)
        p1 = pay_bill(first_bill["id"], BillPayIn(amount=half, payment_method="微信"), user=admin)
        self.assertEqual(p1["status"], "部分缴费")

        remain = round(first_bill["amount_due"] - half, 2)
        p2 = pay_bill(first_bill["id"], BillPayIn(amount=remain, payment_method="支付宝"), user=admin)
        self.assertEqual(p2["status"], "已缴")
        self.assertTrue(p2["receipt_no"].startswith("RC"))

        # Verify Excel exports produce valid .xlsx binary headers (PK\x03\x04)
        xlsx_res = build_residents_xlsx(list_residents(user=admin))
        xlsx_bill = build_bills_xlsx(bills_resp["items"])
        self.assertTrue(xlsx_res.startswith(b"PK\x03\x04"))
        self.assertTrue(xlsx_bill.startswith(b"PK\x03\x04"))

        ov = get_overview(user=admin)
        self.assertGreater(ov["counts"]["buildings"], 0)

    def test_05_import_room_areas_only_updates_area(self):
        from backend.excel_io import build_area_template_xlsx, import_room_areas_xlsx

        # Snapshot resident count and existing room status before import
        with get_conn() as conn:
            res_before = conn.execute("SELECT COUNT(*) FROM residents").fetchone()[0]
            rm_before = conn.execute(
                """SELECT r.id, r.area, r.status FROM rooms r JOIN buildings b ON r.building_id = b.id
                   WHERE b.name='1幢' AND r.unit_name='甲单元' AND r.room_no='101室'"""
            ).fetchone()
            self.assertIsNotNone(rm_before)

        # Build workbook matching user's exact screenshot headers (including ignored 姓名（待核） & 面积 / ㎡)
        wb = Workbook()
        ws = wb.active
        ws.append(["楼栋", "单元 / 用途", "房号", "姓名（待核）", "面积 / ㎡"])
        ws.append(["1幢", "甲单元", "101室", "绝不应写入的姓名", 108.88])
        ws.append(["1幢", "甲单元", "201", "同样应被忽略", "115.5㎡"])
        ws.append(["1幢", "甲单元", "999室", "不存在的房号", 88.0])
        buf = io.BytesIO()
        wb.save(buf)
        raw = buf.getvalue()

        with get_conn() as conn:
            st = import_room_areas_xlsx(conn, raw, create_missing=False)
            self.assertEqual(st["rooms_updated"], 2)
            self.assertEqual(st["rooms_created"], 0)
            self.assertEqual(st["not_found_rows"], 1)
            self.assertIn("1幢 甲单元 999室", st["not_found_list"])

            rm_after = conn.execute("SELECT area, status FROM rooms WHERE id = ?", (rm_before["id"],)).fetchone()
            self.assertAlmostEqual(rm_after["area"], 108.88, places=2)
            self.assertEqual(rm_after["status"], rm_before["status"])
            res_after = conn.execute("SELECT COUNT(*) FROM residents").fetchone()[0]
            self.assertEqual(res_before, res_after)
            # Confirm ignored name was never written
            leaked = conn.execute("SELECT COUNT(*) FROM residents WHERE name = '绝不应写入的姓名'").fetchone()[0]
            self.assertEqual(leaked, 0)

            # With create_missing=True, the 999室 row is created cleanly without residents
            st2 = import_room_areas_xlsx(conn, raw, create_missing=True)
            self.assertEqual(st2["rooms_created"], 1)
            self.assertEqual(st2["rooms_unchanged"], 2)

        tpl = build_area_template_xlsx()
        self.assertTrue(tpl.startswith(b"PK\x03\x04"))


if __name__ == "__main__":
    unittest.main()
