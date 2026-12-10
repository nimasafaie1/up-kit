import asyncio
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

import database

try:
    import handlers
except Exception as exc:  # pragma: no cover - وابستگی‌های تلگرام نصب نیست
    handlers = None
    IMPORT_ERROR = exc


class FakeMessage:
    def __init__(self):
        self.sent = []

    async def reply_text(self, text, **kwargs):
        self.sent.append(text)


def make_update(user_id):
    return SimpleNamespace(effective_user=SimpleNamespace(id=user_id), message=FakeMessage())


@unittest.skipIf(handlers is None, "handlers قابل import نیست")
class AnalyticsCommandTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.old_db_name = database.DB_NAME
        database.DB_NAME = str(Path(self.tmp.name) / "cmd.db")
        database.create_tables()
        self.owner = sorted(handlers.OWNER_IDS)[0]

    def tearDown(self):
        database.DB_NAME = self.old_db_name
        self.tmp.cleanup()

    def _seed(self):
        item = [{"type": "jozve", "teacher": "امامی", "grade": "دوازدهم", "chapter": "فصل ۴",
                 "price": 100, "_analytics_session_id": "s"}]
        for uid in (self.owner, 555):  # مالک (ادمین) و یک مشتری واقعی
            database.record_analytics_event(uid, f"s{uid}", "section_opened", "booklet", teacher="امامی")
            database.record_analytics_event(uid, f"s{uid}", "booklet_chapter_selected", "booklet",
                                            teacher="امامی", grade="دوازدهم", item_key="فصل ۴")
            database.record_analytics_event(uid, f"s{uid}", "checkout_started", "checkout", amount=100)
            oid = database.save_order_with_items(uid, item, "پست", "x", "0912", 160,
                                                 delivery_fee=60)
            database.record_order_analytics(uid, oid, 100, item)
            pid = database.save_payment(oid, uid, 700 + uid % 100)
            database.confirm_payment(pid)

    def _run(self, args):
        update = make_update(self.owner)
        context = SimpleNamespace(args=args)
        asyncio.run(handlers.cmd_analytics(update, context))
        return "\n".join(update.message.sent)

    def test_report_renders_all_new_sections_and_excludes_staff_by_default(self):
        self._seed()
        text = self._run([])
        for heading in ("🧭 قیف مشتری", "👥 مشتریان و ارزش سفارش", "💳 کیفیت پرداخت",
                        "🚚 روش تحویل سفارش‌ها", "🏷️ تخفیف‌ها", "📅 روند روزانه",
                        "🔍 علاقه در برابر خرید"):
            self.assertIn(heading, text)
        self.assertIn("ترافیک ادمین‌ها از آمار حذف شده است", text)
        self.assertIn("پرداخت تأییدشده: 1", text)  # فقط مشتری واقعی

        with_staff = self._run(["30", "all"])
        self.assertIn("پرداخت تأییدشده: 2", with_staff)
        self.assertIn("ترافیک ادمین‌ها در آمار شمرده شده است", with_staff)

    def test_report_renders_on_empty_database(self):
        self.assertIn("گزارش رفتار مشتری و فروش", self._run([]))

    def test_non_owner_cannot_read_report(self):
        update = make_update(123456)
        asyncio.run(handlers.cmd_analytics(update, SimpleNamespace(args=[])))
        self.assertNotIn("گزارش رفتار مشتری", "\n".join(update.message.sent))

    def test_long_report_is_split_on_line_boundaries(self):
        self._seed()
        # حتی با گزارش طولانی، هیچ قطعه‌ای از ۳۸۰۰ کاراکتر بیشتر نیست
        update = make_update(self.owner)
        asyncio.run(handlers.cmd_analytics(update, SimpleNamespace(args=["3650"])))
        self.assertTrue(all(len(chunk) <= 3800 for chunk in update.message.sent))

    def test_jalali_conversion_and_formatters(self):
        self.assertEqual(handlers._gregorian_to_jalali(2026, 12, 10), (1405, 9, 19))
        self.assertEqual(handlers._jalali_day_label("2026-03-21"), "1405/01/01")
        self.assertEqual(handlers._jalali_day_label("not-a-date"), "not-a-date")
        self.assertEqual(handlers._format_minutes(30), "30 دقیقه")
        self.assertEqual(handlers._format_minutes(90), "1.5 ساعت")
        self.assertEqual(handlers._percent(1, 4), "25٪")
        self.assertEqual(handlers._percent(1, 0), "—")


if __name__ == "__main__":
    unittest.main()
