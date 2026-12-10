import tempfile
import unittest
from pathlib import Path

import database


class AnalyticsReportingTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.old_db_name = database.DB_NAME
        database.DB_NAME = str(Path(self.tmp.name) / "analytics.db")
        database.create_tables()

    def tearDown(self):
        database.DB_NAME = self.old_db_name
        self.tmp.cleanup()

    def _save_mixed_order(self):
        return database.save_order_with_items(
            user_id=12345,
            items=[
                {
                    "type": "jozve", "teacher": "امامی", "grade": "دوازدهم",
                    "chapter": "فصل ۴", "price": 100, "_analytics_session_id": "sess-book",
                },
                {
                    "type": "exam", "teacher": "قلمچی", "provider": "قلمچی",
                    "grade": "دهم", "subject": "ریاضی", "exam_date": "آزمون آبان",
                    "exam_id": 77, "chapter": "ریاضی - آزمون آبان", "price": 300,
                    "_analytics_session_id": "sess-exam",
                },
            ],
            delivery="تحویل حضوری", address=None, phone="09120000000",
            price=360, discount_amount=40,
        )

    def test_sales_are_split_by_item_and_visible_by_product_after_payment(self):
        order_id = self._save_mixed_order()
        inserted = database.record_order_analytics(
            12345, order_id, 360, [
                {"type": "jozve", "teacher": "امامی", "grade": "دوازدهم",
                 "chapter": "فصل ۴", "price": 100, "_analytics_session_id": "sess-book"},
                {"type": "exam", "teacher": "قلمچی", "provider": "قلمچی",
                 "grade": "دهم", "subject": "ریاضی", "exam_date": "آزمون آبان",
                 "exam_id": 77, "price": 300, "_analytics_session_id": "sess-exam"},
            ]
        )
        self.assertEqual(inserted, 2)
        self.assertEqual(database.record_order_payment_analytics(order_id), 2)

        report = database.get_analytics_report(30)
        paid = {row["section"]: row["paid_amount"] for row in report["sales"]}
        self.assertEqual(paid["booklet"], 90)
        self.assertEqual(paid["exam"], 270)

        products = report["sales_by_product"]
        booklet = next(row for row in products if row["section"] == "booklet")
        exam = next(row for row in products if row["section"] == "exam")
        self.assertEqual((booklet["teacher"], booklet["grade"], booklet["item_key"], booklet["paid_amount"]),
                         ("امامی", "دوازدهم", "فصل ۴", 90))
        self.assertEqual((exam["provider"], exam["grade"], exam["subject"], exam["item_key"], exam["paid_amount"]),
                         ("قلمچی", "دهم", "ریاضی", "آزمون آبان", 270))

    def test_recovery_rebuilds_missing_analytics_from_persisted_order_item_metadata(self):
        order_id = self._save_mixed_order()
        result = database.recover_missing_order_analytics(30)
        self.assertEqual(result["recovered_orders"], 1)
        self.assertEqual(result["recovered_items"], 2)
        self.assertEqual(result["skipped_orders"], 0)
        self.assertEqual(database.recover_missing_order_analytics(30)["recovered_orders"], 0)

        report = database.get_analytics_report(30)
        self.assertEqual(sum(row["ordered_amount"] for row in report["sales"]), 360)
        self.assertEqual({row["section"] for row in report["sales"]}, {"booklet", "exam"})

    def test_conversion_counts_sessions_with_orders_not_raw_order_count(self):
        database.record_analytics_event(12345, "sess-book", "section_opened", "booklet")
        database.record_analytics_event(12345, "sess-exam", "section_opened", "exam")
        order_id = self._save_mixed_order()
        database.record_order_analytics(
            12345, order_id, 360, [
                {"type": "jozve", "teacher": "امامی", "grade": "دوازدهم",
                 "chapter": "فصل ۴", "price": 100, "_analytics_session_id": "sess-book"},
                {"type": "exam", "provider": "قلمچی", "grade": "دهم",
                 "subject": "ریاضی", "exam_date": "آزمون آبان", "price": 300,
                 "_analytics_session_id": "sess-exam"},
            ]
        )
        rows = {row["section"]: row for row in database.get_analytics_report(30)["conversion"]}
        self.assertEqual(rows["booklet"]["sessions"], 1)
        self.assertEqual(rows["booklet"]["ordered_sessions"], 1)
        self.assertEqual(rows["exam"]["sessions"], 1)
        self.assertEqual(rows["exam"]["ordered_sessions"], 1)

    def _backdate(self, order_id, days):
        import sqlite3
        conn = sqlite3.connect(database.DB_NAME)
        conn.execute("UPDATE orders SET created_at = datetime('now', ?) WHERE id = ?",
                     (f"-{days} days", order_id))
        conn.commit()
        conn.close()

    def test_recovery_uses_real_order_date_not_today(self):
        order_id = self._save_mixed_order()
        self._backdate(order_id, 20)
        database.recover_missing_order_analytics(30)
        self.assertEqual(database.get_analytics_report(7)["sales"], [])
        self.assertEqual(
            sum(row["orders"] for row in database.get_analytics_report(30)["sales"]), 2)

    def test_recovery_restores_confirmed_payment_events(self):
        order_id = self._save_mixed_order()
        payment_id = database.save_payment(order_id, 12345, 900)
        self.assertTrue(database.confirm_payment(payment_id))
        result = database.recover_missing_order_analytics(30)
        self.assertEqual(result["recovered_payments"], 1)
        sales = {row["section"]: row for row in database.get_analytics_report(30)["sales"]}
        self.assertEqual(sales["booklet"]["paid_orders"], 1)
        self.assertEqual(sales["booklet"]["paid_amount"] + sales["exam"]["paid_amount"], 360)
        # اجرای دوباره نباید چیزی اضافه کند
        self.assertEqual(database.recover_missing_order_analytics(30)["recovered_payments"], 0)

    def test_recovery_excludes_delivery_fee_from_product_revenue(self):
        items = [{"type": "jozve", "teacher": "امامی", "grade": "دهم", "chapter": "فصل ۱",
                  "price": 100, "_analytics_session_id": "s"}]
        # قیمت سفارش = 100 (جزوه) - 10 (تخفیف) + 60 (ارسال)
        database.save_order_with_items(
            user_id=7, items=items, delivery="پست", address="x", phone="0912",
            price=150, discount_amount=10)
        database.recover_missing_order_analytics(30)
        sales = database.get_analytics_report(30)["sales"]
        self.assertEqual(sum(row["ordered_amount"] for row in sales), 90)

    def test_live_order_amount_without_delivery_fee(self):
        items = [{"type": "jozve", "teacher": "امامی", "grade": "دهم", "chapter": "فصل ۱",
                  "price": 100, "_analytics_session_id": "s"}]
        order_id = database.save_order_with_items(
            user_id=8, items=items, delivery="پست", address="x", phone="0912", price=160)
        database.record_order_analytics(8, order_id, 100, items)
        database.record_order_payment_analytics(order_id)
        product = database.get_analytics_report(30)["sales_by_product"][0]
        self.assertEqual(product["paid_amount"], 100)

    def test_confirm_payment_records_confirmed_at(self):
        import sqlite3
        order_id = self._save_mixed_order()
        payment_id = database.save_payment(order_id, 12345, 901)
        database.confirm_payment(payment_id)
        conn = sqlite3.connect(database.DB_NAME)
        value = conn.execute("SELECT confirmed_at FROM payments WHERE id = ?",
                             (payment_id,)).fetchone()[0]
        conn.close()
        self.assertIsNotNone(value)


    # ------------------------------------------------------------------
    # تصحیح مبلغ قدیمی، حذف ادمین، قیف، علاقه در برابر خرید، شاخص‌های کسب‌وکار
    # ------------------------------------------------------------------

    def _sql(self, statement, params=()):
        import sqlite3
        conn = sqlite3.connect(database.DB_NAME)
        try:
            rows = conn.execute(statement, params).fetchall()
            conn.commit()
            return rows
        finally:
            conn.close()

    def test_correct_amounts_fixes_legacy_events_that_included_shipping(self):
        items = [
            {"type": "jozve", "teacher": "امامی", "grade": "دهم", "chapter": "فصل ۱",
             "price": 100, "_analytics_session_id": "s"},
            {"type": "jozve", "teacher": "امامی", "grade": "دهم", "chapter": "فصل ۲",
             "price": 300, "_analytics_session_id": "s"},
        ]
        # قیمت سفارش = 400 - 40 تخفیف + 60 ارسال = 420؛ رویداد قدیمی با 420 ثبت شده بود.
        order_id = database.save_order_with_items(
            user_id=5, items=items, delivery="پست", address="x", phone="0912",
            price=420, discount_amount=40, delivery_fee=60)
        database.record_order_analytics(5, order_id, 420, items)
        database.record_order_payment_analytics(order_id)
        self.assertEqual(sum(r["paid_amount"] for r in database.get_analytics_report(30)["sales"]), 420)

        self.assertEqual(database.correct_order_analytics_amounts(30), 1)
        sales = database.get_analytics_report(30)["sales"]
        self.assertEqual(sum(r["ordered_amount"] for r in sales), 360)
        self.assertEqual(sum(r["paid_amount"] for r in sales), 360)
        self.assertEqual(database.correct_order_analytics_amounts(30), 0)  # idempotent

    def test_delivery_fee_is_stored_on_order(self):
        order_id = self.make_simple_order(delivery_fee=60)
        self.assertEqual(self._sql("SELECT delivery_fee FROM orders WHERE id = ?", (order_id,))[0][0], 60)

    def make_simple_order(self, user_id=9, price=100, **kwargs):
        items = [{"type": "jozve", "teacher": "امامی", "grade": "دهم", "chapter": "فصل ۱",
                  "price": 100, "_analytics_session_id": "s"}]
        return database.save_order_with_items(
            user_id=user_id, items=items, delivery=kwargs.pop("delivery", "تحویل حضوری"),
            address=None, phone="0912", price=price, **kwargs)

    def test_exclude_user_ids_removes_staff_from_every_section(self):
        for uid in (1, 2):
            database.record_analytics_event(uid, f"s{uid}", "section_opened", "booklet", teacher="امامی")
            database.record_analytics_event(uid, f"s{uid}", "cart_item_added", "booklet", amount=100)
        item = [{"type": "jozve", "teacher": "امامی", "grade": "دهم", "chapter": "فصل ۱",
                 "price": 100, "_analytics_session_id": "s1"}]
        for uid in (1, 2):
            oid = database.save_order_with_items(uid, item, "تحویل حضوری", None, "0912", 100)
            database.record_order_analytics(uid, oid, 100, item)
            database.record_order_payment_analytics(oid)

        everyone = database.get_analytics_report(30)
        self.assertEqual(everyone["sections"][0]["users"], 2)
        self.assertEqual(everyone["funnel"]["paid"], 2)

        no_staff = database.get_analytics_report(30, exclude_user_ids=(1,))
        self.assertEqual(no_staff["sections"][0]["users"], 1)
        self.assertEqual(no_staff["funnel"], {"opened": 1, "carted": 1, "checkout": 0, "ordered": 1, "paid": 1})
        self.assertEqual(sum(r["paid_orders"] for r in no_staff["sales"]), 1)
        self.assertEqual(no_staff["order_value"]["paid_orders"], 1)

        insights = database.get_business_insights(30, exclude_user_ids=(1,))
        self.assertEqual(sum(r["orders"] for r in insights["delivery"]), 1)

    def test_funnel_and_abandoned_checkout(self):
        record = database.record_analytics_event
        # کاربر A تا پرداخت می‌رود؛ کاربر B در تسویه‌حساب رها می‌کند.
        for uid, amount in ((11, 500), (22, 300)):
            record(uid, f"s{uid}", "section_opened", "booklet")
            record(uid, f"s{uid}", "cart_item_added", "booklet", amount=amount)
            record(uid, f"s{uid}", "checkout_started", "checkout", amount=amount)
        record(22, "s22", "delivery_selected", "checkout", item_key="تحویل حضوری")
        record(11, "s11", "discount_applied", "checkout", item_key="OFF10", amount=50)
        item = [{"type": "jozve", "teacher": "امامی", "grade": "دهم", "chapter": "فصل ۱",
                 "price": 500, "_analytics_session_id": "s11"}]
        oid = database.save_order_with_items(11, item, "تحویل حضوری", None, "0912", 500)
        database.record_order_analytics(11, oid, 500, item)
        database.record_order_payment_analytics(oid)

        report = database.get_analytics_report(30)
        self.assertEqual(report["funnel"], {"opened": 2, "carted": 2, "checkout": 2, "ordered": 1, "paid": 1})
        self.assertEqual(report["abandoned_checkout"], {"users": 1, "amount": 300})
        self.assertEqual([(r["method"], r["users"]) for r in report["delivery_choices"]], [("تحویل حضوری", 1)])
        self.assertEqual(report["discount_users"], 1)
        self.assertEqual(report["order_value"]["avg_value"], 500)

    def test_interest_vs_sales_links_selection_to_purchase(self):
        record = database.record_analytics_event
        for uid in (1, 2, 3):
            record(uid, f"s{uid}", "booklet_chapter_selected", "booklet",
                   teacher="امامی", grade="دوازدهم", item_key="فصل ۴")
            record(uid, f"s{uid}", "booklet_chapter_selected", "booklet",
                   teacher="امامی", grade="دوازدهم", item_key="فصل ۹")
        item = [{"type": "jozve", "teacher": "امامی", "grade": "دوازدهم", "chapter": "فصل ۴",
                 "price": 100, "_analytics_session_id": "s1"}]
        oid = database.save_order_with_items(1, item, "تحویل حضوری", None, "0912", 100)
        database.record_order_analytics(1, oid, 100, item)
        database.record_order_payment_analytics(oid)

        rows = {r["item_key"]: r for r in database.get_analytics_report(30)["interest_vs_sales"]}
        self.assertEqual((rows["فصل ۴"]["users"], rows["فصل ۴"]["buyers"], rows["فصل ۴"]["paid_orders"]), (3, 1, 1))
        self.assertEqual((rows["فصل ۹"]["users"], rows["فصل ۹"]["buyers"], rows["فصل ۹"]["paid_orders"]), (3, 0, 0))

    def test_exam_date_survives_recovery_so_keys_match_live_orders(self):
        order_id = self._save_mixed_order()
        database.recover_missing_order_analytics(30)
        exam = next(r for r in database.get_analytics_report(30)["sales_by_product"]
                    if r["section"] == "exam")
        self.assertEqual(exam["item_key"], "آزمون آبان")

    def test_business_insights_customers_payments_delivery_discounts(self):
        # مشتری بازگشتی: اولین سفارش ۶۰ روز پیش، یک سفارش جدید هم در بازه دارد.
        old = self.make_simple_order(user_id=100)
        self._sql("UPDATE orders SET created_at = datetime('now', '-60 days') WHERE id = ?", (old,))
        returning = self.make_simple_order(user_id=100, price=160, delivery="پست", delivery_fee=60)
        new_a = self.make_simple_order(user_id=200, discount_code="OFF10", discount_amount=10)
        new_b = self.make_simple_order(user_id=300)

        # پرداخت کاربر ۲۰۰ تأیید می‌شود (۳۰ دقیقه بعد از ثبت سفارش)
        self._sql("UPDATE orders SET created_at = datetime('now', '-30 minutes') WHERE id = ?", (new_a,))
        pay_a = database.save_payment(new_a, 200, 801)
        self.assertTrue(database.confirm_payment(pay_a))
        pay_b = database.save_payment(new_b, 300, 802)
        self.assertTrue(database.reject_payment(pay_b, "فیش ناخوانا"))
        database.save_payment(returning, 100, 803)  # در انتظار بررسی

        info = database.get_business_insights(30)
        self.assertEqual(info["customers"], {"new_customers": 2, "returning_customers": 1})
        self.assertEqual(info["payment_quality"], {"attempts": 3, "confirmed": 1, "rejected": 1})
        self.assertEqual([(r["reason"], r["count"]) for r in info["rejection_reasons"]], [("فیش ناخوانا", 1)])
        self.assertEqual(info["confirm_time"]["count"], 1)
        self.assertTrue(29 <= info["confirm_time"]["avg_minutes"] <= 31)
        delivery = {r["method"]: r for r in info["delivery"]}
        self.assertEqual(delivery["تحویل حضوری"]["orders"], 2)
        self.assertEqual((delivery["پست"]["orders"], delivery["پست"]["fees"]), (1, 60))
        self.assertEqual(info["discount_summary"]["discounted_orders"], 1)
        self.assertEqual(info["discount_summary"]["discount_total"], 10)
        self.assertEqual(info["discount_codes"], [{"code": "OFF10", "orders": 1, "amount": 10}])

        # با حذف مشتری ۱۰۰ فقط دو مشتری جدید می‌ماند
        info2 = database.get_business_insights(30, exclude_user_ids=(100,))
        self.assertEqual(info2["customers"], {"new_customers": 2, "returning_customers": 0})

    def test_daily_trend_uses_iran_day_boundary(self):
        from datetime import datetime, timedelta, timezone
        yesterday_utc = datetime.now(timezone.utc) - timedelta(days=1)
        stamp = yesterday_utc.replace(hour=21, minute=0, second=0, microsecond=0)
        # ۲۱:۰۰ UTC = ۰۰:۳۰ بامداد روز بعد به وقت ایران
        iran_day = (stamp + timedelta(hours=3, minutes=30)).date().isoformat()
        self._sql(
            "INSERT INTO analytics_events (telegram_id, session_id, event_type, section, "
            "order_id, item_index, amount, created_at) VALUES (1, 's', 'order_created', 'booklet', "
            "999, 0, 50, ?)", (stamp.strftime("%Y-%m-%d %H:%M:%S"),))
        daily = database.get_analytics_report(30)["daily"]
        self.assertEqual([row["day"] for row in daily], [iran_day])
        self.assertEqual(daily[0]["orders"], 1)


if __name__ == "__main__":
    unittest.main()
