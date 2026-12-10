import sqlite3
import re
from pathlib import Path
from datetime import datetime, timedelta

DB_NAME = str(Path(__file__).resolve().with_name("orders.db"))

# Persian month name to number mapping
_PERSIAN_MONTHS = {
    "فروردین": 1,
    "اردیبهشت": 2,
    "خرداد": 3,
    "تیر": 4,
    "مرداد": 5,
    "شهریور": 6,
    "مهر": 7,
    "آبان": 8,
    "آذر": 9,
    "دی": 10,
    "بهمن": 11,
    "اسفند": 12,
}

# Persian digits to English digits
_PERSIAN_DIGITS = "۰۱۲۳۴۵۶۷۸۹"
_ENGLISH_DIGITS = "0123456789"
_DIGIT_TRANS = str.maketrans(_PERSIAN_DIGITS, _ENGLISH_DIGITS)


def _parse_persian_date(date_str: str):
    """
    Parse a Persian date string like '۱۸ آبان ۱۴۰۳' into (year, month, day) tuple.
    Returns (0, 0, 0) for invalid/empty dates so they sort to the end.
    """
    if not date_str or not isinstance(date_str, str):
        return (0, 0, 0)
    
    # Convert Persian digits to English
    date_str = date_str.translate(_DIGIT_TRANS).strip()
    
    # Expected format: "day month year" (e.g., "18 آبان 1403")
    parts = date_str.split()
    if len(parts) != 3:
        return (0, 0, 0)
    
    day_str, month_str, year_str = parts
    
    try:
        day = int(day_str)
        year = int(year_str)
    except ValueError:
        return (0, 0, 0)
    
    month = _PERSIAN_MONTHS.get(month_str)
    if month is None:
        return (0, 0, 0)
    
    return (year, month, day)


def _persian_date_sort_key(date_str: str):
    """
    Sort key for Persian dates: newest first (DESC).
    Invalid dates get (0, 0, 0) and sort to the end.
    """
    year, month, day = _parse_persian_date(date_str)
    # Negative for descending order
    return (-year, -month, -day)


def connect():
    return sqlite3.connect(DB_NAME)


def _add_column_if_missing(cursor, table, column, definition):
    cursor.execute(f"PRAGMA table_info({table})")
    existing = [row[1] for row in cursor.fetchall()]
    if column not in existing:
        cursor.execute(f"ALTER TABLE {table} ADD COLUMN {column} {definition}")


def create_tables():
    conn = connect()
    cursor = conn.cursor()

    cursor.execute("""
    CREATE TABLE IF NOT EXISTS users (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        telegram_id INTEGER UNIQUE,
        username TEXT,
        full_name TEXT,
        phone TEXT
    )
    """)

    cursor.execute("""
    CREATE TABLE IF NOT EXISTS orders (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id INTEGER,
        teacher TEXT,
        grade TEXT,
        chapter TEXT,
        print_type TEXT,
        copies INTEGER,
        delivery TEXT,
        address TEXT,
        price INTEGER,
        pages INTEGER,
        file_name TEXT,
        phone TEXT,
        status TEXT DEFAULT 'در انتظار پرداخت',
        discount_code TEXT,
        discount_amount INTEGER DEFAULT 0,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    )
    """)

    cursor.execute("""
    CREATE TABLE IF NOT EXISTS payments (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        order_id INTEGER,
        user_chat_id INTEGER,
        group_message_id INTEGER,
        confirmed INTEGER DEFAULT 0,
        shipped INTEGER DEFAULT 0,
        reminded INTEGER DEFAULT 0,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    )
    """)

    cursor.execute("""
    CREATE TABLE IF NOT EXISTS order_items (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        order_id INTEGER,
        teacher TEXT,
        grade TEXT,
        chapter TEXT,
        print_type TEXT,
        price INTEGER,
        pages INTEGER,
        file_name TEXT,
        binding TEXT,
        quantity INTEGER DEFAULT 1
    )
    """)

    cursor.execute("""
    CREATE TABLE IF NOT EXISTS discount_codes (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        code TEXT UNIQUE,
        percent INTEGER,
        amount INTEGER,
        active INTEGER DEFAULT 1,
        max_uses INTEGER,
        used_count INTEGER DEFAULT 0,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    )
    """)

    cursor.execute("""
    CREATE TABLE IF NOT EXISTS chapter_interest (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id INTEGER,
        teacher TEXT,
        grade TEXT,
        chapter TEXT,
        notified INTEGER DEFAULT 0,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    )
    """)

    cursor.execute("""
    CREATE TABLE IF NOT EXISTS exams (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        provider TEXT NOT NULL,
        subject TEXT NOT NULL,
        grade TEXT NOT NULL,
        exam_date TEXT NOT NULL,
        question_file_id TEXT,
        question_pages INTEGER,
        answer_file_id TEXT,
        answer_pages INTEGER,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    )
    """)

    cursor.execute("""
    CREATE INDEX IF NOT EXISTS idx_exams_lookup ON exams(provider, subject, grade)
    """)

    # ================================================================
    # جدول جزوه‌ها (برای ثبت دستی توسط ادمین)
    # ================================================================
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS booklets (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        teacher TEXT NOT NULL,
        subject TEXT NOT NULL,
        grade TEXT NOT NULL,
        chapter TEXT NOT NULL,
        title TEXT NOT NULL,
        has_bw INTEGER DEFAULT 0,
        has_color INTEGER DEFAULT 0,
        price_bw INTEGER,
        price_color INTEGER,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        UNIQUE(teacher, subject, grade, chapter, title)
    )
    """)

    cursor.execute("""
    CREATE INDEX IF NOT EXISTS idx_booklets_lookup ON booklets(teacher, subject, grade, chapter)
    """)

    # ================================================================
    # میگریشن‌های ایمن برای کنکور سراسری
    # اگر ستون از قبل وجود داشته باشد، دوباره ایجاد نمی‌شود.
    # ================================================================
    _add_column_if_missing(cursor, "exams", "exam_type", "TEXT")
    _add_column_if_missing(cursor, "exams", "year", "TEXT")
    _add_column_if_missing(cursor, "exams", "session", "TEXT")


    # میگریشن‌های ایمن برای آرشیو جامع امتحان نهایی
    _add_column_if_missing(cursor, "exams", "year_from", "TEXT")
    _add_column_if_missing(cursor, "exams", "year_to", "TEXT")
    _add_column_if_missing(cursor, "exams", "is_archive", "INTEGER DEFAULT 0")

    # Payment attempt lifecycle: rejected receipts remain in history, while a
    # replacement receipt is stored as a new attempt for the same order.
    _add_column_if_missing(cursor, "payments", "rejected", "INTEGER DEFAULT 0")
    _add_column_if_missing(cursor, "payments", "rejection_reason", "TEXT")
    _add_column_if_missing(cursor, "payments", "rejected_at", "TIMESTAMP")
    # زمان واقعی تأیید پرداخت؛ برای تحلیل درآمد و بازیابی آمار لازم است.
    _add_column_if_missing(cursor, "payments", "confirmed_at", "TIMESTAMP")
    # هزینه‌ی ارسال جدا از قیمت محصولات ذخیره می‌شود تا تحلیل درآمد را آلوده نکند.
    _add_column_if_missing(cursor, "orders", "delivery_fee", "INTEGER DEFAULT 0")
    _add_column_if_missing(cursor, "payments", "ready_for_pickup", "INTEGER DEFAULT 0")
    _add_column_if_missing(cursor, "payments", "handed_over", "INTEGER DEFAULT 0")

    # Preserve item metadata needed to rebuild analytics if an analytics write fails.
    _add_column_if_missing(cursor, "order_items", "item_type", "TEXT")
    _add_column_if_missing(cursor, "order_items", "provider", "TEXT")
    _add_column_if_missing(cursor, "order_items", "subject", "TEXT")
    _add_column_if_missing(cursor, "order_items", "exam_id", "TEXT")
    _add_column_if_missing(cursor, "order_items", "analytics_session_id", "TEXT")
    # تاریخ آزمون برای هم‌کلید بودن سفارش‌های بازیابی‌شده با سفارش‌های زنده در آمار.
    _add_column_if_missing(cursor, "order_items", "exam_date", "TEXT")

    cursor.execute("""
    CREATE TABLE IF NOT EXISTS import_progress (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        channel_id INTEGER,
        message_id INTEGER,
        status TEXT,
        attempts INTEGER DEFAULT 0,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        UNIQUE(channel_id, message_id)
    )
    """)

    # ================================================================
    # جدول فعالیت کاربران — برای آمار DAU / MAU / کاربران جدید
    # actividad هر کاربر در هر روز فقط یک بار ثبت می‌شود (UNIQUE).
    # ================================================================
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS user_activity (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        telegram_id INTEGER NOT NULL,
        activity_date TEXT NOT NULL,
        activity_type TEXT NOT NULL DEFAULT 'message',
        is_first_seen INTEGER DEFAULT 0,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        UNIQUE(telegram_id, activity_date, activity_type)
    )
    """)

    # رویدادهای تحلیلی: کلیک‌ها، انتخاب‌ها، ثبت سفارش و پرداخت تأییدشده.
    # هیچ نام، شماره تلفن یا محتوای پیام مشتری در این جدول ذخیره نمی‌شود.
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS analytics_events (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        telegram_id INTEGER NOT NULL,
        session_id TEXT,
        event_type TEXT NOT NULL,
        section TEXT NOT NULL,
        teacher TEXT,
        provider TEXT,
        grade TEXT,
        subject TEXT,
        item_key TEXT,
        item_id TEXT,
        order_id INTEGER,
        item_index INTEGER,
        amount INTEGER DEFAULT 0,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    )
    """)
    cursor.execute("""
    CREATE INDEX IF NOT EXISTS idx_analytics_events_lookup
    ON analytics_events(event_type, section, created_at)
    """)
    cursor.execute("""
    CREATE INDEX IF NOT EXISTS idx_analytics_events_user
    ON analytics_events(telegram_id, created_at)
    """)
    cursor.execute("""
    CREATE UNIQUE INDEX IF NOT EXISTS idx_analytics_order_event_unique
    ON analytics_events(event_type, order_id, item_index)
    WHERE order_id IS NOT NULL AND item_index IS NOT NULL
    """)

    conn.commit()
    conn.close()


# ================================================================
# توابع کاربران
# ================================================================

def save_user(telegram_id, username, full_name, phone):
    conn = connect()
    cursor = conn.cursor()
    cursor.execute("""
        INSERT INTO users (telegram_id, username, full_name, phone)
        VALUES (?, ?, ?, ?)
        ON CONFLICT(telegram_id) DO UPDATE SET
            username = excluded.username,
            full_name = excluded.full_name,
            phone = excluded.phone
    """, (telegram_id, username, full_name, phone))
    conn.commit()
    conn.close()


def get_user(telegram_id):
    conn = connect()
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM users WHERE telegram_id = ?", (telegram_id,))
    user = cursor.fetchone()
    conn.close()
    return user


def update_user_phone(telegram_id, phone):
    conn = connect()
    cursor = conn.cursor()
    cursor.execute("UPDATE users SET phone = ? WHERE telegram_id = ?", (phone, telegram_id))
    conn.commit()
    conn.close()


# ================================================================
# توابع آمار و فعالیت کاربران
# ================================================================

def get_local_date() -> str:
    """تاریخ امروز به صورت YYYY-MM-DD در زمان محلی سرور."""
    return datetime.now().strftime("%Y-%m-%d")


def record_user_activity(telegram_id, activity_type="message"):
    """
    ثبت فعالیت یک کاربر در روز جاری.

    هر کاربر در هر روز و برای هر نوع فعالیت فقط یک بار شمارش می‌شود
    (به‌دلیل محدودیت UNIQUE). اجرای مکرر /start در یک روز کاربر را
    چند بار نمی‌شمارند.
    """
    today = get_local_date()
    conn = connect()
    cursor = conn.cursor()

    # آیا این کاربر قبلاً هرگونه فعالیت ثبت کرده باشد؟
    cursor.execute("SELECT 1 FROM user_activity WHERE telegram_id = ? LIMIT 1", (telegram_id,))
    ever_seen = cursor.fetchone() is not None

    cursor.execute("""
        INSERT OR IGNORE INTO user_activity (telegram_id, activity_date, activity_type, is_first_seen)
        VALUES (?, ?, ?, ?)
    """, (telegram_id, today, activity_type, 0 if ever_seen else 1))

    conn.commit()
    conn.close()


def record_analytics_event(
    telegram_id, session_id, event_type, section, teacher=None, provider=None,
    grade=None, subject=None, item_key=None, item_id=None, order_id=None,
    item_index=None, amount=0,
):
    """ثبت یک رویداد تحلیلی؛ خطاها باید در لایه‌ی handler مدیریت شوند."""
    conn = connect()
    try:
        cursor = conn.cursor()
        cursor.execute("""
            INSERT OR IGNORE INTO analytics_events (
                telegram_id, session_id, event_type, section, teacher, provider,
                grade, subject, item_key, item_id, order_id, item_index, amount
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (
            int(telegram_id), session_id, event_type, section, teacher, provider,
            grade, subject, item_key, str(item_id) if item_id is not None else None,
            order_id, item_index, int(amount or 0),
        ))
        conn.commit()
        return cursor.rowcount > 0
    finally:
        conn.close()


def _allocate_amounts(items, total_amount):
    """تقسیم مبلغ کل بین آیتم‌ها به نسبت قیمت اولیه‌ی آن‌ها (جمع دقیقاً برابر مبلغ کل)."""
    weights = [max(0, int(item.get("price") or 0)) for item in items]
    weight_total = sum(weights)
    total_amount = max(0, int(total_amount or 0))
    allocations = [0] * len(items)
    if weight_total:
        remaining = total_amount
        positive = [i for i, weight in enumerate(weights) if weight > 0]
        for i in positive[:-1]:
            allocations[i] = (total_amount * weights[i]) // weight_total
            remaining -= allocations[i]
        if positive:
            allocations[positive[-1]] = remaining
    elif items:
        allocations[0] = total_amount
    return allocations


def analytics_section_for_item(item):
    """نام بخش تحلیلی یک آیتم سبد (booklet/exam/custom/other)."""
    return _analytics_section_for_item(item)


def _analytics_section_for_item(item):
    item_type = item.get("type")
    if item_type == "exam":
        return "exam"
    if item_type in ("jozve", "nazari"):
        return "booklet"
    if item_type == "custom":
        return "custom"
    return "other"


def record_order_analytics(telegram_id, order_id, total_amount, items, created_at=None):
    """ثبت آیتم‌های سفارش با تخصیص متناسب مبلغ نهایی؛ برای سفارش چندبخشی.

    total_amount باید مبلغ «محصولات پس از تخفیف» باشد و هزینه‌ی ارسال را شامل نشود.
    created_at (اختیاری) زمان واقعی سفارش است؛ برای بازیابی آمار قدیمی استفاده می‌شود
    تا رویدادها به‌جای «اکنون» در تاریخ درست خود ثبت شوند.
    """
    valid_items = [item for item in items if isinstance(item, dict)]
    if not valid_items:
        return 0

    allocations = _allocate_amounts(valid_items, total_amount)

    conn = connect()
    inserted = 0
    try:
        cursor = conn.cursor()
        for index, (item, amount) in enumerate(zip(valid_items, allocations)):
            section = _analytics_section_for_item(item)
            teacher = item.get("teacher")
            provider = item.get("provider") or (teacher if section == "exam" else None)
            subject = item.get("subject")
            item_key = item.get("exam_date") or item.get("chapter") or item.get("file_name")
            item_id = item.get("exam_id")
            cursor.execute("""
                INSERT OR IGNORE INTO analytics_events (
                    telegram_id, session_id, event_type, section, teacher, provider,
                    grade, subject, item_key, item_id, order_id, item_index, amount,
                    created_at
                ) VALUES (?, ?, 'order_created', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?,
                          COALESCE(?, CURRENT_TIMESTAMP))
            """, (
                int(telegram_id), item.get("_analytics_session_id"), section,
                teacher, provider, item.get("grade"), subject, item_key,
                str(item_id) if item_id is not None else None,
                int(order_id), index, amount, created_at,
            ))
            inserted += max(cursor.rowcount, 0)
        conn.commit()
        return inserted
    finally:
        conn.close()


def record_order_payment_analytics(order_id, created_at=None):
    """کپی رویدادهای آیتم سفارش به پرداخت تأییدشده؛ تکرارپذیر و idempotent.

    created_at (اختیاری) زمان واقعی تأیید پرداخت است؛ بدون آن زمان فعلی ثبت می‌شود.
    """
    conn = connect()
    try:
        cursor = conn.cursor()
        cursor.execute("""
            INSERT OR IGNORE INTO analytics_events (
                telegram_id, session_id, event_type, section, teacher, provider,
                grade, subject, item_key, item_id, order_id, item_index, amount,
                created_at
            )
            SELECT telegram_id, session_id, 'payment_confirmed', section, teacher,
                   provider, grade, subject, item_key, item_id, order_id, item_index, amount,
                   COALESCE(?, CURRENT_TIMESTAMP)
            FROM analytics_events
            WHERE event_type = 'order_created' AND order_id = ?
        """, (created_at, int(order_id)))
        inserted = cursor.rowcount
        conn.commit()
        return inserted
    finally:
        conn.close()


def correct_order_analytics_amounts(days=3650):
    """تصحیح یک‌باره و تکرارپذیر مبلغ رویدادهای قدیمی که هزینه‌ی ارسال را شامل بودند.

    مبلغ درست هر سفارش = جمع قیمت آیتم‌ها - تخفیف (بدون ارسال)، تقسیم‌شده بین آیتم‌ها.
    فقط سفارش‌هایی که مبلغ رویدادشان با مقدار درست فرق دارد به‌روزرسانی می‌شوند؛
    اجرای دوباره چیزی را تغییر نمی‌دهد. خروجی: تعداد سفارش‌های تصحیح‌شده.
    """
    days = max(1, min(int(days), 3650))
    conn = connect()
    conn.row_factory = sqlite3.Row
    corrected = 0
    try:
        orders = conn.execute("""
            SELECT DISTINCT o.id, o.discount_amount
            FROM orders o
            JOIN analytics_events a
              ON a.order_id = o.id AND a.event_type = 'order_created'
            WHERE o.created_at >= datetime('now', ?)
            ORDER BY o.id
        """, (f"-{days} days",)).fetchall()
        for order in orders:
            item_rows = conn.execute(
                "SELECT price FROM order_items WHERE order_id = ? ORDER BY id", (order["id"],)
            ).fetchall()
            events = conn.execute("""
                SELECT id, item_index, amount FROM analytics_events
                WHERE event_type = 'order_created' AND order_id = ?
                ORDER BY item_index
            """, (order["id"],)).fetchall()
            if not item_rows or len(item_rows) != len(events):
                continue  # ساختار آیتم‌ها با رویدادها هم‌خوان نیست؛ دست نمی‌زنیم.
            items = [{"price": row["price"]} for row in item_rows]
            items_total = sum(max(0, int(item["price"] or 0)) for item in items)
            product_total = max(0, items_total - max(0, int(order["discount_amount"] or 0)))
            expected = _allocate_amounts(items, product_total)
            if all(int(ev["amount"] or 0) == amount for ev, amount in zip(events, expected)):
                continue
            for ev, amount in zip(events, expected):
                conn.execute(
                    "UPDATE analytics_events SET amount = ? "
                    "WHERE order_id = ? AND item_index = ? "
                    "AND event_type IN ('order_created', 'payment_confirmed')",
                    (amount, order["id"], ev["item_index"]),
                )
            corrected += 1
        conn.commit()
        return corrected
    finally:
        conn.close()


def recover_missing_order_analytics(days=3650):
    """Rebuild analytics for recent orders using metadata persisted with each order item.

    Older rows without item_type/session metadata are deliberately skipped because
    their original product category/provider cannot be reconstructed reliably.
    """
    days = max(1, min(int(days), 3650))
    conn = connect()
    conn.row_factory = sqlite3.Row
    try:
        orders = conn.execute("""
            SELECT o.id, o.user_id, o.price, o.discount_amount, o.created_at
            FROM orders o
            WHERE o.created_at >= datetime('now', ?)
              AND NOT EXISTS (
                  SELECT 1 FROM analytics_events a
                  WHERE a.event_type = 'order_created' AND a.order_id = o.id
              )
            ORDER BY o.id
        """, (f"-{days} days",)).fetchall()
        recovered_orders = 0
        recovered_items = 0
        skipped_orders = 0
        for order in orders:
            rows = conn.execute("""
                SELECT teacher, grade, chapter, print_type, price, pages,
                       file_name, binding, quantity, item_type, provider,
                       subject, exam_id, analytics_session_id, exam_date
                FROM order_items
                WHERE order_id = ?
                ORDER BY id
            """, (order["id"],)).fetchall()
            if not rows or any(not row["item_type"] for row in rows):
                skipped_orders += 1
                continue
            items = []
            for row in rows:
                item = dict(row)
                item["type"] = item.pop("item_type")
                item["exam_id"] = item.pop("exam_id")
                item["_analytics_session_id"] = item.pop("analytics_session_id")
                items.append(item)
            # orders.price شامل هزینه‌ی ارسال است؛ درآمد محصول = جمع آیتم‌ها - تخفیف.
            items_total = sum(max(0, int(item.get("price") or 0)) for item in items)
            product_total = max(0, items_total - max(0, int(order["discount_amount"] or 0)))
            inserted = record_order_analytics(
                order["user_id"], order["id"], product_total, items,
                created_at=order["created_at"],
            )
            if inserted:
                recovered_orders += 1
                recovered_items += inserted

        # مبلغ رویدادهای قدیمی که هزینه‌ی ارسال را شامل بودند تصحیح می‌شود.
        corrected_orders = correct_order_analytics_amounts(days)

        # پرداخت‌های تأییدشده‌ای که رویداد payment_confirmed ندارند (سفارش‌های تازه‌بازیابی‌شده
        # یا سفارش‌هایی که ثبت آمار پرداخت‌شان خطا داده بود).
        unpaid_events = conn.execute("""
            SELECT o.id AS order_id,
                   MIN(COALESCE(p.confirmed_at, p.created_at)) AS paid_at
            FROM orders o
            JOIN payments p
              ON ',' || p.order_id || ',' LIKE '%,' || o.id || ',%'
            WHERE p.confirmed = 1
              AND o.created_at >= datetime('now', ?)
              AND EXISTS (
                  SELECT 1 FROM analytics_events a
                  WHERE a.event_type = 'order_created' AND a.order_id = o.id
              )
              AND NOT EXISTS (
                  SELECT 1 FROM analytics_events a
                  WHERE a.event_type = 'payment_confirmed' AND a.order_id = o.id
              )
            GROUP BY o.id
            ORDER BY o.id
        """, (f"-{days} days",)).fetchall()
        recovered_payments = 0
        for row in unpaid_events:
            if record_order_payment_analytics(row["order_id"], created_at=row["paid_at"]):
                recovered_payments += 1
        return {
            "checked_orders": len(orders),
            "recovered_orders": recovered_orders,
            "recovered_items": recovered_items,
            "recovered_payments": recovered_payments,
            "corrected_orders": corrected_orders,
            "skipped_orders": skipped_orders,
        }
    finally:
        conn.close()


def get_analytics_report(days=30, exclude_user_ids=()):
    """خلاصه‌ی آمار بازدید، انتخاب‌ها، سفارش‌ها و پرداخت‌های تأییدشده.

    exclude_user_ids: شناسه‌ی کاربرانی (مثلاً ادمین‌ها) که از همه‌ی آمار حذف می‌شوند.
    """
    days = max(1, min(int(days), 3650))
    since_modifier = f"-{days} days"
    conn = connect()
    conn.row_factory = sqlite3.Row
    try:
        excluded = [int(i) for i in (exclude_user_ids or ())]
        where_ex = (" WHERE telegram_id NOT IN (%s)" % ",".join(str(i) for i in excluded)
                    if excluded else "")
        # نمای موقت: همه‌ی کوئری‌های زیر از رویدادهای بدون کاربران مستثنا می‌خوانند.
        conn.execute("DROP VIEW IF EXISTS temp.ae")
        conn.execute("CREATE TEMP VIEW ae AS SELECT * FROM main.analytics_events" + where_ex)

        def fetch_all(sql, params=(since_modifier,)):
            return [dict(row) for row in conn.execute(sql, params).fetchall()]

        section_summary = fetch_all("""
            SELECT section, COUNT(*) AS clicks,
                   COUNT(DISTINCT telegram_id) AS users,
                   COUNT(DISTINCT session_id) AS sessions
            FROM ae
            WHERE event_type = 'section_opened'
              AND created_at >= datetime('now', ?)
            GROUP BY section ORDER BY clicks DESC
        """)
        booklet_teachers = fetch_all("""
            SELECT teacher, COUNT(*) AS clicks,
                   COUNT(DISTINCT telegram_id) AS users
            FROM ae
            WHERE event_type = 'section_opened' AND section = 'booklet'
              AND created_at >= datetime('now', ?)
            GROUP BY teacher ORDER BY clicks DESC
        """)
        booklet_grades = fetch_all("""
            SELECT teacher, grade, COUNT(*) AS selections,
                   COUNT(DISTINCT telegram_id) AS users
            FROM ae
            WHERE event_type = 'booklet_grade_selected'
              AND created_at >= datetime('now', ?)
            GROUP BY teacher, grade ORDER BY selections DESC
        """)
        booklet_items = fetch_all("""
            SELECT teacher, grade, item_key,
                   COUNT(*) AS selections,
                   COUNT(DISTINCT telegram_id) AS users
            FROM ae
            WHERE event_type IN ('booklet_chapter_selected', 'booklet_item_selected')
              AND created_at >= datetime('now', ?)
            GROUP BY teacher, grade, item_key
            ORDER BY selections DESC LIMIT 12
        """)
        exam_providers = fetch_all("""
            SELECT provider, COUNT(*) AS selections,
                   COUNT(DISTINCT telegram_id) AS users
            FROM ae
            WHERE event_type = 'exam_provider_selected'
              AND created_at >= datetime('now', ?)
            GROUP BY provider ORDER BY selections DESC
        """)
        exam_grades = fetch_all("""
            SELECT provider, grade, COUNT(*) AS selections,
                   COUNT(DISTINCT telegram_id) AS users
            FROM ae
            WHERE event_type = 'exam_grade_selected'
              AND created_at >= datetime('now', ?)
            GROUP BY provider, grade ORDER BY selections DESC
        """)
        exam_items = fetch_all("""
            SELECT provider, grade, subject, item_key,
                   COUNT(*) AS selections,
                   COUNT(DISTINCT telegram_id) AS users
            FROM ae
            WHERE event_type = 'exam_selected'
              AND created_at >= datetime('now', ?)
            GROUP BY provider, grade, subject, item_key
            ORDER BY selections DESC LIMIT 12
        """)
        sales = fetch_all("""
            SELECT section,
                   COUNT(DISTINCT CASE WHEN event_type = 'order_created' THEN order_id END) AS orders,
                   COUNT(DISTINCT CASE WHEN event_type = 'payment_confirmed' THEN order_id END) AS paid_orders,
                   COALESCE(SUM(CASE WHEN event_type = 'order_created' THEN amount ELSE 0 END), 0) AS ordered_amount,
                   COALESCE(SUM(CASE WHEN event_type = 'payment_confirmed' THEN amount ELSE 0 END), 0) AS paid_amount
            FROM ae
            WHERE event_type IN ('order_created', 'payment_confirmed')
              AND created_at >= datetime('now', ?)
            GROUP BY section ORDER BY paid_amount DESC, ordered_amount DESC
        """)
        sales_by_product = fetch_all("""
            SELECT section, teacher, provider, grade, subject, item_key,
                   COUNT(DISTINCT CASE WHEN event_type = 'order_created' THEN order_id END) AS orders,
                   COUNT(DISTINCT CASE WHEN event_type = 'payment_confirmed' THEN order_id END) AS paid_orders,
                   COALESCE(SUM(CASE WHEN event_type = 'order_created' THEN amount ELSE 0 END), 0) AS ordered_amount,
                   COALESCE(SUM(CASE WHEN event_type = 'payment_confirmed' THEN amount ELSE 0 END), 0) AS paid_amount
            FROM ae
            WHERE event_type IN ('order_created', 'payment_confirmed')
              AND created_at >= datetime('now', ?)
            GROUP BY section, teacher, provider, grade, subject, item_key
            ORDER BY paid_amount DESC, ordered_amount DESC
            LIMIT 40
        """)
        conversion = fetch_all("""
            WITH opened AS (
                SELECT section, COUNT(DISTINCT session_id) AS sessions,
                       COUNT(DISTINCT telegram_id) AS visitors
                FROM ae
                WHERE event_type = 'section_opened'
                  AND session_id IS NOT NULL
                  AND created_at >= datetime('now', ?)
                GROUP BY section
            ),
            ordered AS (
                SELECT section, COUNT(DISTINCT session_id) AS ordered_sessions,
                       COUNT(DISTINCT order_id) AS orders
                FROM ae
                WHERE event_type = 'order_created'
                  AND session_id IS NOT NULL
                  AND created_at >= datetime('now', ?)
                GROUP BY section
            ),
            paid AS (
                SELECT section, COUNT(DISTINCT session_id) AS paid_sessions,
                       COUNT(DISTINCT order_id) AS paid_orders
                FROM ae
                WHERE event_type = 'payment_confirmed'
                  AND session_id IS NOT NULL
                  AND created_at >= datetime('now', ?)
                GROUP BY section
            )
            SELECT opened.section, opened.sessions, opened.visitors,
                   COALESCE(ordered.ordered_sessions, 0) AS ordered_sessions,
                   COALESCE(ordered.orders, 0) AS orders,
                   COALESCE(paid.paid_sessions, 0) AS paid_sessions,
                   COALESCE(paid.paid_orders, 0) AS paid_orders
            FROM opened
            LEFT JOIN ordered ON ordered.section = opened.section
            LEFT JOIN paid ON paid.section = opened.section
            ORDER BY opened.sessions DESC
        """, (since_modifier, since_modifier, since_modifier))

        funnel_row = conn.execute("""
            SELECT
              COUNT(DISTINCT CASE WHEN event_type = 'section_opened' THEN telegram_id END) AS opened,
              COUNT(DISTINCT CASE WHEN event_type = 'cart_item_added' THEN telegram_id END) AS carted,
              COUNT(DISTINCT CASE WHEN event_type = 'checkout_started' THEN telegram_id END) AS checkout,
              COUNT(DISTINCT CASE WHEN event_type = 'order_created' THEN telegram_id END) AS ordered,
              COUNT(DISTINCT CASE WHEN event_type = 'payment_confirmed' THEN telegram_id END) AS paid
            FROM ae
            WHERE created_at >= datetime('now', ?)
        """, (since_modifier,)).fetchone()
        funnel = dict(funnel_row)
        delivery_choices = fetch_all("""
            SELECT item_key AS method, COUNT(DISTINCT telegram_id) AS users
            FROM ae
            WHERE event_type = 'delivery_selected'
              AND created_at >= datetime('now', ?)
            GROUP BY item_key ORDER BY users DESC
        """)
        discount_users = conn.execute("""
            SELECT COUNT(DISTINCT telegram_id) FROM ae
            WHERE event_type = 'discount_applied' AND created_at >= datetime('now', ?)
        """, (since_modifier,)).fetchone()[0]
        abandoned = dict(conn.execute("""
            WITH last_cs AS (
                SELECT telegram_id, MAX(id) AS mid FROM ae
                WHERE event_type = 'checkout_started'
                  AND created_at >= datetime('now', ?)
                GROUP BY telegram_id
            )
            SELECT COUNT(*) AS users, COALESCE(SUM(e.amount), 0) AS amount
            FROM last_cs
            JOIN ae e ON e.id = last_cs.mid
            WHERE NOT EXISTS (
                SELECT 1 FROM ae o
                WHERE o.telegram_id = last_cs.telegram_id
                  AND o.event_type = 'order_created'
                  AND o.created_at >= e.created_at
            )
        """, (since_modifier,)).fetchone())
        order_value = dict(conn.execute("""
            SELECT COUNT(*) AS paid_orders,
                   COALESCE(AVG(total), 0) AS avg_value,
                   COALESCE(SUM(total), 0) AS total_value
            FROM (
                SELECT order_id, SUM(amount) AS total FROM ae
                WHERE event_type = 'payment_confirmed'
                  AND created_at >= datetime('now', ?)
                GROUP BY order_id
            )
        """, (since_modifier,)).fetchone())
        # روند روزانه با مرز روز به وقت ایران (UTC+3:30)؛ SQLite زمان را UTC نگه می‌دارد.
        daily = fetch_all("""
            SELECT date(created_at, '+210 minutes') AS day,
                   COUNT(DISTINCT CASE WHEN event_type = 'order_created' THEN order_id END) AS orders,
                   COUNT(DISTINCT CASE WHEN event_type = 'payment_confirmed' THEN order_id END) AS paid_orders,
                   COALESCE(SUM(CASE WHEN event_type = 'payment_confirmed' THEN amount ELSE 0 END), 0) AS paid_amount
            FROM ae
            WHERE event_type IN ('order_created', 'payment_confirmed')
              AND created_at >= datetime('now', ?)
            GROUP BY day ORDER BY day DESC LIMIT 14
        """)
        interest_vs_sales = fetch_all("""
            WITH interest AS (
                SELECT section,
                       CASE WHEN section = 'exam' THEN COALESCE(provider, teacher, '')
                            ELSE COALESCE(teacher, '') END AS owner,
                       COALESCE(grade, '') AS grade, COALESCE(subject, '') AS subject,
                       COALESCE(item_key, '') AS item_key,
                       COUNT(*) AS selections, COUNT(DISTINCT telegram_id) AS users
                FROM ae
                WHERE event_type IN ('booklet_chapter_selected', 'booklet_item_selected', 'exam_selected')
                  AND created_at >= datetime('now', ?)
                GROUP BY 1, 2, 3, 4, 5
            ),
            sold AS (
                SELECT section,
                       CASE WHEN section = 'exam' THEN COALESCE(provider, teacher, '')
                            ELSE COALESCE(teacher, '') END AS owner,
                       COALESCE(grade, '') AS grade, COALESCE(subject, '') AS subject,
                       COALESCE(item_key, '') AS item_key,
                       COUNT(DISTINCT CASE WHEN event_type = 'order_created' THEN order_id END) AS orders,
                       COUNT(DISTINCT CASE WHEN event_type = 'payment_confirmed' THEN order_id END) AS paid_orders,
                       COUNT(DISTINCT CASE WHEN event_type = 'payment_confirmed' THEN telegram_id END) AS buyers
                FROM ae
                WHERE event_type IN ('order_created', 'payment_confirmed')
                  AND created_at >= datetime('now', ?)
                GROUP BY 1, 2, 3, 4, 5
            )
            SELECT i.section, i.owner, i.grade, i.subject, i.item_key, i.selections, i.users,
                   COALESCE(s.orders, 0) AS orders,
                   COALESCE(s.paid_orders, 0) AS paid_orders,
                   COALESCE(s.buyers, 0) AS buyers
            FROM interest i
            LEFT JOIN sold s
              ON s.section = i.section AND s.owner = i.owner AND s.grade = i.grade
             AND s.subject = i.subject AND s.item_key = i.item_key
            ORDER BY i.users DESC, i.selections DESC LIMIT 15
        """, (since_modifier, since_modifier))
        return {
            "days": days,
            "sections": section_summary,
            "booklet_teachers": booklet_teachers,
            "booklet_grades": booklet_grades,
            "booklet_items": booklet_items,
            "exam_providers": exam_providers,
            "exam_grades": exam_grades,
            "exam_items": exam_items,
            "sales": sales,
            "sales_by_product": sales_by_product,
            "conversion": conversion,
            "funnel": funnel,
            "delivery_choices": delivery_choices,
            "discount_users": discount_users,
            "abandoned_checkout": abandoned,
            "order_value": order_value,
            "daily": daily,
            "interest_vs_sales": interest_vs_sales,
        }
    finally:
        conn.close()


def _exclusion_sql(column, exclude_user_ids):
    ids = [int(i) for i in (exclude_user_ids or ())]
    if not ids:
        return "", ()
    return f" AND {column} NOT IN ({','.join('?' for _ in ids)})", tuple(ids)


def get_business_insights(days=30, exclude_user_ids=()):
    """شاخص‌های مشتری، پرداخت، تحویل و تخفیف از جدول‌های orders و payments."""
    days = max(1, min(int(days), 3650))
    since = f"-{days} days"
    conn = connect()
    conn.row_factory = sqlite3.Row
    try:
        ex_o, p_o = _exclusion_sql("o.user_id", exclude_user_ids)
        ex_p, p_p = _exclusion_sql("p.user_chat_id", exclude_user_ids)

        customers = dict(conn.execute(f"""
            WITH first_order AS (
                SELECT user_id, MIN(created_at) AS first_at FROM orders GROUP BY user_id
            ),
            active AS (
                SELECT DISTINCT o.user_id FROM orders o
                WHERE o.created_at >= datetime('now', ?){ex_o}
            )
            SELECT COALESCE(SUM(CASE WHEN f.first_at >= datetime('now', ?) THEN 1 ELSE 0 END), 0) AS new_customers,
                   COALESCE(SUM(CASE WHEN f.first_at <  datetime('now', ?) THEN 1 ELSE 0 END), 0) AS returning_customers
            FROM active a JOIN first_order f ON f.user_id = a.user_id
        """, (since, *p_o, since, since)).fetchone())

        rows = conn.execute(f"""
            SELECT p.id,
                   (julianday(p.confirmed_at) - julianday(MIN(o.created_at))) * 1440.0 AS minutes
            FROM payments p
            JOIN orders o ON ',' || p.order_id || ',' LIKE '%,' || o.id || ',%'
            WHERE p.confirmed = 1 AND p.confirmed_at IS NOT NULL
              AND p.confirmed_at >= datetime('now', ?){ex_p}
            GROUP BY p.id
        """, (since, *p_p)).fetchall()
        minutes = sorted(max(0.0, r["minutes"]) for r in rows if r["minutes"] is not None)
        if minutes:
            mid = len(minutes) // 2
            median = minutes[mid] if len(minutes) % 2 else (minutes[mid - 1] + minutes[mid]) / 2
            confirm_time = {"count": len(minutes), "avg_minutes": sum(minutes) / len(minutes),
                            "median_minutes": median}
        else:
            confirm_time = {"count": 0, "avg_minutes": 0.0, "median_minutes": 0.0}

        payment_quality = dict(conn.execute(f"""
            SELECT COUNT(*) AS attempts,
                   COALESCE(SUM(CASE WHEN p.confirmed = 1 THEN 1 ELSE 0 END), 0) AS confirmed,
                   COALESCE(SUM(CASE WHEN COALESCE(p.rejected, 0) = 1 THEN 1 ELSE 0 END), 0) AS rejected
            FROM payments p
            WHERE p.created_at >= datetime('now', ?){ex_p}
        """, (since, *p_p)).fetchone())
        rejection_reasons = [dict(r) for r in conn.execute(f"""
            SELECT COALESCE(NULLIF(p.rejection_reason, ''), 'نامشخص') AS reason, COUNT(*) AS count
            FROM payments p
            WHERE COALESCE(p.rejected, 0) = 1
              AND p.created_at >= datetime('now', ?){ex_p}
            GROUP BY reason ORDER BY count DESC
        """, (since, *p_p)).fetchall()]

        delivery = [dict(r) for r in conn.execute(f"""
            SELECT COALESCE(o.delivery, 'نامشخص') AS method, COUNT(*) AS orders,
                   COALESCE(SUM(o.delivery_fee), 0) AS fees
            FROM orders o
            WHERE o.created_at >= datetime('now', ?){ex_o}
            GROUP BY method ORDER BY orders DESC
        """, (since, *p_o)).fetchall()]

        discount_summary = dict(conn.execute(f"""
            SELECT COUNT(*) AS orders,
                   COALESCE(SUM(CASE WHEN o.discount_code IS NOT NULL AND o.discount_code != '' THEN 1 ELSE 0 END), 0) AS discounted_orders,
                   COALESCE(SUM(o.discount_amount), 0) AS discount_total
            FROM orders o
            WHERE o.created_at >= datetime('now', ?){ex_o}
        """, (since, *p_o)).fetchone())
        discount_codes = [dict(r) for r in conn.execute(f"""
            SELECT o.discount_code AS code, COUNT(*) AS orders,
                   COALESCE(SUM(o.discount_amount), 0) AS amount
            FROM orders o
            WHERE o.discount_code IS NOT NULL AND o.discount_code != ''
              AND o.created_at >= datetime('now', ?){ex_o}
            GROUP BY o.discount_code ORDER BY orders DESC LIMIT 5
        """, (since, *p_o)).fetchall()]

        return {
            "days": days,
            "customers": customers,
            "confirm_time": confirm_time,
            "payment_quality": payment_quality,
            "rejection_reasons": rejection_reasons,
            "delivery": delivery,
            "discount_summary": discount_summary,
            "discount_codes": discount_codes,
        }
    finally:
        conn.close()


def count_total_users():
    """تعداد کل کاربران ثبت‌شده در جدول users."""
    conn = connect()
    cursor = conn.cursor()
    cursor.execute("SELECT COUNT(*) FROM users")
    count = cursor.fetchone()[0]
    conn.close()
    return count


def count_users_with_phone():
    """تعداد کاربران ثبت‌شده که شماره تلفن دارند."""
    conn = connect()
    cursor = conn.cursor()
    cursor.execute("SELECT COUNT(*) FROM users WHERE phone IS NOT NULL AND phone != ''")
    count = cursor.fetchone()[0]
    conn.close()
    return count


def count_total_orders():
    """تعداد کل سفارش‌ها در جدول orders."""
    conn = connect()
    cursor = conn.cursor()
    cursor.execute("SELECT COUNT(*) FROM orders")
    count = cursor.fetchone()[0]
    conn.close()
    return count


def count_orders_today():
    """تعداد سفارش‌های ثبت‌شده امروز (بر اساس created_at)."""
    today = get_local_date()
    conn = connect()
    cursor = conn.cursor()
    cursor.execute("SELECT COUNT(*) FROM orders WHERE date(created_at) = ?", (today,))
    count = cursor.fetchone()[0]
    conn.close()
    return count


def count_dau(date_str=None):
    """
    Daily Active Users — تعداد کاربران فعال یک روز خاص (بر اساس telegram_id یکتا).
    """
    if date_str is None:
        date_str = get_local_date()
    conn = connect()
    cursor = conn.cursor()
    cursor.execute(
        "SELECT COUNT(DISTINCT telegram_id) FROM user_activity WHERE activity_date = ?",
        (date_str,),
    )
    count = cursor.fetchone()[0]
    conn.close()
    return count


def count_mau(reference_date_str=None):
    """
    Monthly Active Users — تعداد کاربران فعال در ۳۰ روز گذشته (شامل روز مرجع).
    """
    if reference_date_str is None:
        reference_date_str = get_local_date()
    ref = datetime.strptime(reference_date_str, "%Y-%m-%d")
    start = (ref - timedelta(days=29)).strftime("%Y-%m-%d")
    conn = connect()
    cursor = conn.cursor()
    cursor.execute(
        """
        SELECT COUNT(DISTINCT telegram_id) FROM user_activity
        WHERE activity_date BETWEEN ? AND ?
        """,
        (start, reference_date_str),
    )
    count = cursor.fetchone()[0]
    conn.close()
    return count


def count_new_users(date_str=None):
    """
    تعداد کاربران جدید (اوّلین بار دیده‌شده) در یک روز خاص.
    این tally از tally کاربران فعال جدا نگه‌داشته می‌شود.
    """
    if date_str is None:
        date_str = get_local_date()
    conn = connect()
    cursor = conn.cursor()
    cursor.execute(
        "SELECT COUNT(*) FROM user_activity WHERE activity_date = ? AND is_first_seen = 1",
        (date_str,),
    )
    count = cursor.fetchone()[0]
    conn.close()
    return count


# ================================================================
# توابع سفارشات
# ================================================================

def save_order_with_items(user_id, items, delivery, address, phone, price,
                            discount_code=None, discount_amount=0, delivery_fee=0):
    conn = connect()
    cursor = conn.cursor()

    cursor.execute("""
        INSERT INTO orders
        (user_id, copies, delivery, address, price, phone, discount_code, discount_amount,
         delivery_fee)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
    """, (user_id, len(items), delivery, address, price, phone, discount_code, discount_amount,
          int(delivery_fee or 0)))

    order_id = cursor.lastrowid

    for item in items:
        cursor.execute("""
            INSERT INTO order_items
            (order_id, teacher, grade, chapter, print_type, price, pages, file_name,
             binding, quantity, item_type, provider, subject, exam_id, analytics_session_id,
             exam_date)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (
            order_id,
            item.get("teacher"),
            item.get("grade"),
            item.get("chapter"),
            item.get("print_type"),
            item.get("price"),
            item.get("pages"),
            item.get("file_name"),
            item.get("binding"),
            item.get("quantity", 1),
            item.get("type"),
            item.get("provider"),
            item.get("subject"),
            str(item.get("exam_id")) if item.get("exam_id") is not None else None,
            item.get("_analytics_session_id"),
            item.get("exam_date"),
        ))

    conn.commit()
    conn.close()
    return order_id


def save_payment(order_id, user_chat_id, group_message_id):
    if isinstance(order_id, (list, tuple)):
        order_id = ",".join(str(i) for i in order_id)
    conn = connect()
    cursor = conn.cursor()
    cursor.execute("BEGIN IMMEDIATE")
    cursor.execute("""
        INSERT INTO payments (order_id, user_chat_id, group_message_id)
        VALUES (?, ?, ?)
    """, (order_id, user_chat_id, group_message_id))
    payment_id = cursor.lastrowid
    # شروع تلاش جایگزین باید وضعیت قدیمی «پرداخت رد شد» را از سفارش بردارد.
    order_ids = [int(x) for x in str(order_id).split(",") if x.strip().isdigit()]
    if order_ids:
        placeholders = ",".join("?" for _ in order_ids)
        cursor.execute(
            f"UPDATE orders SET status = 'در انتظار پرداخت' "
            f"WHERE id IN ({placeholders}) AND status = 'پرداخت رد شد'",
            order_ids,
        )
    conn.commit()
    conn.close()
    return payment_id


def get_payment_by_id(payment_id):
    conn = connect()
    conn.row_factory = sqlite3.Row
    row = conn.execute("SELECT * FROM payments WHERE id = ?", (payment_id,)).fetchone()
    conn.close()
    return dict(row) if row else None


def get_payment_by_group_message(group_message_id):
    """جدیدترین تلاش پرداخت مربوط به پیام گروه را برمی‌گرداند."""
    conn = connect()
    conn.row_factory = sqlite3.Row
    row = conn.execute(
        "SELECT * FROM payments WHERE group_message_id = ? ORDER BY id DESC LIMIT 1",
        (group_message_id,),
    ).fetchone()
    conn.close()
    return row


def get_payment_by_order(order_id):
    """جدیدترین تلاش پرداخت یک سفارش را برمی‌گرداند؛ تلاش‌های ردشده حفظ می‌شوند."""
    conn = connect()
    conn.row_factory = sqlite3.Row
    row = conn.execute(
        "SELECT * FROM payments WHERE ',' || order_id || ',' LIKE ? ORDER BY id DESC LIMIT 1",
        (f"%,{order_id},%",),
    ).fetchone()
    conn.close()
    return row


def reject_payment(payment_id, reason):
    """رد اتمیک یک تلاش پرداختِ تأییدنشده؛ در صورت تکرار False برمی‌گرداند."""
    conn = connect()
    cursor = conn.cursor()
    cursor.execute("BEGIN IMMEDIATE")
    cursor.execute(
        "UPDATE payments SET rejected = 1, rejection_reason = ?, rejected_at = CURRENT_TIMESTAMP "
        "WHERE id = ? AND confirmed = 0 AND COALESCE(rejected, 0) = 0",
        (reason, payment_id),
    )
    changed = cursor.rowcount == 1
    if changed:
        row = cursor.execute("SELECT order_id FROM payments WHERE id = ?", (payment_id,)).fetchone()
        order_ids = [int(x) for x in str(row[0]).split(",") if x.strip().isdigit()] if row else []
        if order_ids:
            placeholders = ",".join("?" for _ in order_ids)
            cursor.execute(
                f"UPDATE orders SET status = 'پرداخت رد شد' WHERE id IN ({placeholders})",
                order_ids,
            )
    conn.commit()
    conn.close()
    return changed


def confirm_payment(payment_id):
    """فقط پرداخت را تأیید می‌کند؛ هیچ مرحله‌ای از آماده‌سازی/تحویل را جلو نمی‌برد."""
    conn = connect()
    cursor = conn.cursor()
    cursor.execute("BEGIN IMMEDIATE")
    cursor.execute(
        "UPDATE payments SET confirmed = 1, confirmed_at = CURRENT_TIMESTAMP "
        "WHERE id = ? AND COALESCE(rejected, 0) = 0 AND confirmed = 0",
        (payment_id,),
    )
    changed = cursor.rowcount == 1
    if changed:
        row = cursor.execute("SELECT order_id FROM payments WHERE id = ?", (payment_id,)).fetchone()
        order_ids = [int(x) for x in str(row[0]).split(",") if x.strip().isdigit()] if row else []
        if order_ids:
            placeholders = ",".join("?" for _ in order_ids)
            cursor.execute(
                f"UPDATE orders SET status = 'پرداخت تایید شد' WHERE id IN ({placeholders})",
                order_ids,
            )
    conn.commit()
    conn.close()
    return changed


def _payment_order_rows(cursor, payment_id):
    row = cursor.execute("SELECT order_id FROM payments WHERE id = ?", (payment_id,)).fetchone()
    order_ids = [int(x) for x in str(row[0]).split(",") if x.strip().isdigit()] if row else []
    if not order_ids:
        return []
    placeholders = ",".join("?" for _ in order_ids)
    return cursor.execute(f"SELECT id, delivery FROM orders WHERE id IN ({placeholders})", order_ids).fetchall()


def mark_order_ready_for_pickup(payment_id):
    """مرحله آماده‌تحویل فقط برای سفارش تحویل حضوری."""
    conn = connect()
    cursor = conn.cursor()
    cursor.execute("BEGIN IMMEDIATE")
    payment = cursor.execute("SELECT confirmed, rejected, ready_for_pickup FROM payments WHERE id = ?", (payment_id,)).fetchone()
    orders = _payment_order_rows(cursor, payment_id)
    valid = bool(payment and payment[0] and not payment[1] and not payment[2] and orders
                 and all(row[1] == "تحویل حضوری" for row in orders))
    if valid:
        cursor.execute("UPDATE payments SET ready_for_pickup = 1 WHERE id = ?", (payment_id,))
        cursor.executemany("UPDATE orders SET status = 'آماده تحویل' WHERE id = ?", [(row[0],) for row in orders])
    conn.commit()
    conn.close()
    return valid


def mark_order_handed_over(payment_id):
    """ثبت تحویل حضوری پس از آماده‌تحویل‌شدن سفارش."""
    conn = connect()
    cursor = conn.cursor()
    cursor.execute("BEGIN IMMEDIATE")
    payment = cursor.execute("SELECT confirmed, rejected, ready_for_pickup, handed_over FROM payments WHERE id = ?", (payment_id,)).fetchone()
    orders = _payment_order_rows(cursor, payment_id)
    valid = bool(payment and payment[0] and not payment[1] and payment[2] and not payment[3]
                 and orders and all(row[1] == "تحویل حضوری" for row in orders))
    if valid:
        cursor.execute("UPDATE payments SET handed_over = 1 WHERE id = ?", (payment_id,))
        cursor.executemany("UPDATE orders SET status = 'تحویل حضوری انجام شد' WHERE id = ?", [(row[0],) for row in orders])
    conn.commit()
    conn.close()
    return valid


def mark_order_shipped(payment_id):
    """ثبت ارسال فقط برای سفارش‌های غیرحضوری و پس از تأیید پرداخت."""
    conn = connect()
    cursor = conn.cursor()
    cursor.execute("BEGIN IMMEDIATE")
    payment = cursor.execute("SELECT confirmed, rejected, shipped FROM payments WHERE id = ?", (payment_id,)).fetchone()
    orders = _payment_order_rows(cursor, payment_id)
    shipping_methods = {"ارسال به آموزشگاه پگاه و پویا", "ارسال به آدرس شخصی"}
    valid = bool(payment and payment[0] and not payment[1] and not payment[2]
                 and orders and all(row[1] in shipping_methods for row in orders))
    if valid:
        cursor.execute("UPDATE payments SET shipped = 1 WHERE id = ?", (payment_id,))
        cursor.executemany("UPDATE orders SET status = 'ارسال شد' WHERE id = ?", [(row[0],) for row in orders])
    conn.commit()
    conn.close()
    return valid


def get_order_by_id(order_id):
    conn = connect()
    conn.row_factory = sqlite3.Row
    row = conn.execute("SELECT * FROM orders WHERE id = ?", (order_id,)).fetchone()
    conn.close()
    return dict(row) if row else None


# ================================================================
# توابع آزمون‌ها
# ================================================================

def save_exam(provider, subject, grade, exam_date,
              question_file_id=None, question_pages=None,
              answer_file_id=None, answer_pages=None):
    conn = connect()
    cursor = conn.cursor()
    cursor.execute("""
        INSERT INTO exams
        (provider, subject, grade, exam_date, question_file_id, question_pages,
         answer_file_id, answer_pages)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
    """, (provider, subject, grade, exam_date, question_file_id, question_pages,
          answer_file_id, answer_pages))
    exam_id = cursor.lastrowid
    conn.commit()
    conn.close()
    return exam_id


def get_exam_id_by_details(provider, subject, grade, exam_date):
    conn = connect()
    conn.row_factory = sqlite3.Row
    cursor = conn.cursor()
    cursor.execute("""
        SELECT id, question_file_id, question_pages FROM exams
        WHERE provider = ? AND subject = ? AND grade = ? AND exam_date = ?
        ORDER BY id DESC LIMIT 1
    """, (provider, subject, grade, exam_date))
    row = cursor.fetchone()
    conn.close()
    return dict(row) if row else None


def update_exam_file_id(exam_id, question_file_id, question_pages):
    conn = connect()
    cursor = conn.cursor()
    cursor.execute("""
        UPDATE exams SET question_file_id = ?, question_pages = ?
        WHERE id = ?
    """, (question_file_id, question_pages, exam_id))
    conn.commit()
    conn.close()


def get_exam_dates(provider, subject, grade):
    """
    همه‌ی تاریخ‌های ثبت‌شده برای یک ترکیب، بدون حذف تکراری.

    این تابع عمداً خام باقی مانده (بدون DISTINCT) چون برای گزارش‌ها و
    بررسی‌های داده به همه‌ی رکوردها نیاز است.
    مرتب‌سازی بر اساس تاریخ شمسی (جدیدترین اول)، و برای تاریخ‌های یکسان بر اساس ID نزولی.
    """
    conn = connect()
    conn.row_factory = sqlite3.Row
    cursor = conn.cursor()
    cursor.execute("""
        SELECT id, exam_date FROM exams
        WHERE provider = ? AND subject = ? AND grade = ?
    """, (provider, subject, grade))
    rows = [dict(row) for row in cursor.fetchall()]
    conn.close()

    # Sort by Persian date (newest first), then by ID DESC for tiebreaking
    rows.sort(key=lambda r: (_persian_date_sort_key(r["exam_date"]), -r["id"]))
    return rows


def get_unique_exam_dates(provider, subject, grade):
    """
    تاریخ‌های یکتا برای نمایش به کاربر.

    چرا این تابع لازم است:
        در دیتابیس برای بعضی تاریخ‌ها بیش از یک رکورد وجود دارد (مثلاً واردکردن
        دوباره‌ی همان آزمون از کانال). چون get_exam_dates ترتیب «id DESC» دارد،
        برای یک تاریخِ تکراری دکمه‌ی یکسان چند بار ساخته می‌شد و کاربر چند
        دکمه‌ی هم‌نام می‌دید.

    این تابع فقط در «نمایش» تکراری‌ها را یکی می‌کند و هیچ داده‌ای را حذف یا
    ادغام نمی‌کند.

    انتخاب اینکه کدام رکورد برای تاریخ تکراری نمایش داده شود:
        دقیقاً همان رکوردی که منطق قبلی انتخاب می‌کرد، یعنی بالاترین id
        (جدیدترین رکورد). با این کار رفتار انتخابِ کاربر دقیقاً مثل قبل
        می‌ماند و فقط دکمه‌ی تکراری از کیبورد حذف می‌شود.

        توجه: اگر دو رکورد یک تاریخ، فایل‌های متفاوتی داشته باشند، این تابع
        نمی‌تواند تشخیص دهد کدام فایل «درست» است؛ این تصمیم داده‌ای است و
        باید جداگانه و با تأیید مالک داده گرفته شود.

    خروجی: دیکشنری‌های {id, exam_date, duplicate_ids}
        duplicate_ids فهرست id رکوردهای هم‌تاریخِ پنهان‌شده است (برای گزارش).
    مرتب‌سازی بر اساس تاریخ شمسی (جدیدترین اول).

    اگر subject = None باشد، فیلتر فقط بر اساس provider و grade اعمال
    می‌شود (برای مسیر آرمان که مستقیماً پایه را انتخاب می‌کند).
    """
    conn = connect()
    conn.row_factory = sqlite3.Row
    cursor = conn.cursor()

    if subject is None:
        cursor.execute("""
            SELECT id, exam_date FROM exams
            WHERE provider = ? AND grade = ?
        """, (provider, grade))
    else:
        cursor.execute("""
            SELECT id, exam_date FROM exams
            WHERE provider = ? AND subject = ? AND grade = ?
        """, (provider, subject, grade))
    rows = [dict(r) for r in cursor.fetchall()]
    conn.close()

    # Sort by Persian date (newest first), then by ID DESC for tiebreaking
    rows.sort(key=lambda r: (_persian_date_sort_key(r["exam_date"]), -r["id"]))

    result = []
    seen = {}

    for row in rows:
        exam_date = row["exam_date"]
        if exam_date in seen:
            seen[exam_date]["duplicate_ids"].append(row["id"])
            continue
        entry = {"id": row["id"], "exam_date": exam_date, "duplicate_ids": []}
        seen[exam_date] = entry
        result.append(entry)

    return result


def get_exam(exam_id):
    conn = connect()
    conn.row_factory = sqlite3.Row
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM exams WHERE id = ?", (exam_id,))
    row = cursor.fetchone()
    conn.close()
    return dict(row) if row else None


# ================================================================
# توابع کنکور سراسری
# ================================================================

def get_konkur_exam(exam_type, year, session, subject):
    """
    رکورد آزمون کنکور سراسری را بر اساس ترکیب زیر پیدا می‌کند.
    - exam_type: داخلی یا خارجی
    - year: سال (مثلاً ۱۴۰۴)
    - session: '1' یا '2' یا None
    - subject: ریاضی / تجربی / انسانی
    """
    conn = connect()
    conn.row_factory = sqlite3.Row
    cursor = conn.cursor()

    if session:
        cursor.execute("""
            SELECT * FROM exams
            WHERE provider = 'کنکور سراسری'
              AND exam_type = ?
              AND year = ?
              AND session = ?
              AND subject = ?
            ORDER BY id DESC LIMIT 1
        """, (exam_type, year, session, subject))
    else:
        cursor.execute("""
            SELECT * FROM exams
            WHERE provider = 'کنکور سراسری'
              AND exam_type = ?
              AND year = ?
              AND session IS NULL
              AND subject = ?
            ORDER BY id DESC LIMIT 1
        """, (exam_type, year, subject))

    row = cursor.fetchone()
    conn.close()
    return dict(row) if row else None


def get_konkur_years(exam_type):
    """
    لیست سال‌های کنکور سراسری که در دیتابیس برای یک نوع (داخلی/خارجی) ثبت شده‌اند.
    """
    conn = connect()
    cursor = conn.cursor()
    cursor.execute("""
        SELECT DISTINCT year FROM exams
        WHERE provider = 'کنکور سراسری'
          AND exam_type = ?
          AND year IS NOT NULL
        ORDER BY CAST(year AS INTEGER) DESC
    """, (exam_type,))
    rows = [row[0] for row in cursor.fetchall()]
    conn.close()
    return rows


def get_konkur_sessions(exam_type, year):
    """
    لیست نوبت‌های موجود برای یک ترکیب نوع + سال.
    خروجی: لیست رشته‌های نوبت ('1' یا '2') — اگر فقط نوبتی بدون session NULL داشته باشد.
    """
    conn = connect()
    cursor = conn.cursor()
    cursor.execute("""
        SELECT DISTINCT session FROM exams
        WHERE provider = 'کنکور سراسری'
          AND exam_type = ?
          AND year = ?
          AND session IS NOT NULL
        ORDER BY CAST(session AS INTEGER) ASC
    """, (exam_type, year))
    rows = [row[0] for row in cursor.fetchall()]
    conn.close()
    return rows


def save_konkur_exam(exam_type, year, session, subject,
                     question_file_id=None, question_pages=None,
                     answer_file_id=None, answer_pages=None,
                     exam_date=None):
    """
    ثبت آزمون کنکور سراسری جدید.
    """
    conn = connect()
    cursor = conn.cursor()
    cursor.execute("""
        INSERT INTO exams
        (provider, subject, grade, exam_date, exam_type, year, session,
         question_file_id, question_pages, answer_file_id, answer_pages)
        VALUES ('کنکور سراسری', ?, '-', ?, ?, ?, ?, ?, ?, ?, ?)
    """, (subject, exam_date or '', exam_type, year, session,
          question_file_id, question_pages, answer_file_id, answer_pages))
    exam_id = cursor.lastrowid
    conn.commit()
    conn.close()
    return exam_id


def update_konkur_question_file(exam_id, question_file_id, question_pages):
    """
    به‌روزرسانی file_id و صفحات دفترچه سؤال برای رکورد کنکور.
    """
    conn = connect()
    cursor = conn.cursor()
    cursor.execute("""
        UPDATE exams
        SET question_file_id = ?, question_pages = ?
        WHERE id = ?
    """, (question_file_id, question_pages, exam_id))
    conn.commit()
    conn.close()


def update_konkur_answer_file(exam_id, answer_file_id, answer_pages):
    """
    به‌روزرسانی file_id و صفحات کلیدنامه برای رکورد کنکور.
    """
    conn = connect()
    cursor = conn.cursor()
    cursor.execute("""
        UPDATE exams
        SET answer_file_id = ?, answer_pages = ?
        WHERE id = ?
    """, (answer_file_id, answer_pages, exam_id))
    conn.commit()
    conn.close()


def update_konkur_file(exam_id, file_type, file_id, pages):
    """
    به‌روزرسانی یک فایل (سوال یا پاسخ) برای رکورد کنکور.
    file_type: 'question' یا 'answer'
    """
    if file_type == 'question':
        update_konkur_question_file(exam_id, file_id, pages)
    else:
        update_konkur_answer_file(exam_id, file_id, pages)


def get_exam(exam_id):
    conn = connect()
    conn.row_factory = sqlite3.Row
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM exams WHERE id = ?", (exam_id,))
    row = cursor.fetchone()
    conn.close()
    return dict(row) if row else None


def exam_exists(provider, subject, grade, exam_date):
    conn = connect()
    cursor = conn.cursor()
    cursor.execute("""
        SELECT id FROM exams
        WHERE provider = ? AND subject = ? AND grade = ? AND exam_date = ?
    """, (provider, subject, grade, exam_date))
    row = cursor.fetchone()
    conn.close()
    return row is not None


def get_all_exams():
    conn = connect()
    conn.row_factory = sqlite3.Row
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM exams ORDER BY provider, subject, grade, id")
    rows = cursor.fetchall()
    conn.close()
    return [dict(row) for row in rows]



def get_final_exam_archive(subject):
    """
    پیدا کردن رکورد آرشیو جامع امتحان نهایی برای یک درس خاص.
    فقط رکوردی برمی‌گرداند که:
      provider = 'نهایی'
      grade = 'دوازدهم'
      subject = subject
      is_archive = 1
    """
    conn = connect()
    conn.row_factory = sqlite3.Row
    cursor = conn.cursor()
    cursor.execute("""
        SELECT * FROM exams
        WHERE provider = 'نهایی'
          AND grade = 'دوازدهم'
          AND subject = ?
          AND is_archive = 1
        ORDER BY id DESC LIMIT 1
    """, (subject,))
    row = cursor.fetchone()
    conn.close()
    return dict(row) if row else None


def get_exam_coverage_summary():
    conn = connect()
    cursor = conn.cursor()
    cursor.execute("""
        SELECT provider, subject, grade, COUNT(*)
        FROM exams GROUP BY provider, subject, grade
    """)
    counts = {(row[0], row[1], row[2]): row[3] for row in cursor.fetchall()}
    conn.close()
    return counts


# ================================================================
# توابع جزوه‌ها (برای ثبت دستی توسط ادمین)
# ================================================================

def save_booklet(teacher, subject, grade, chapter, title, has_bw, has_color, price_bw=None, price_color=None):
    """ذخیره جزوه جدید در دیتابیس."""
    conn = connect()
    cursor = conn.cursor()
    cursor.execute("""
        INSERT OR IGNORE INTO booklets
        (teacher, subject, grade, chapter, title, has_bw, has_color, price_bw, price_color)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
    """, (teacher, subject, grade, chapter, title, int(has_bw), int(has_color), price_bw, price_color))
    booklet_id = cursor.lastrowid if cursor.rowcount > 0 else None
    conn.commit()
    conn.close()
    return booklet_id


def booklet_exists(teacher, subject, grade, chapter, title):
    """بررسی وجود جزوه تکراری."""
    conn = connect()
    cursor = conn.cursor()
    cursor.execute("""
        SELECT id FROM booklets
        WHERE teacher = ? AND subject = ? AND grade = ? AND chapter = ? AND title = ?
    """, (teacher, subject, grade, chapter, title))
    row = cursor.fetchone()
    conn.close()
    return row is not None


def get_booklets_by_teacher_grade_chapter(teacher, grade, chapter):
    """دریافت جزوه‌های یک ترکیب استاد/پایه/فصل."""
    conn = connect()
    conn.row_factory = sqlite3.Row
    cursor = conn.cursor()
    cursor.execute("""
        SELECT * FROM booklets
        WHERE teacher = ? AND grade = ? AND chapter = ?
        ORDER BY id
    """, (teacher, grade, chapter))
    rows = cursor.fetchall()
    conn.close()
    return [dict(row) for row in rows]


def get_booklet_price(teacher, grade, chapter, color):
    """
    دریافت قیمت جزوه از دیتابیس.
    اگر در دیتابیس نباشد، None برمی‌گرداند (برای fallback به JOZVE_PRICES).
    """
    conn = connect()
    conn.row_factory = sqlite3.Row
    cursor = conn.cursor()
    if color == "رنگی":
        cursor.execute("""
            SELECT price_color FROM booklets
            WHERE teacher = ? AND grade = ? AND chapter = ? AND has_color = 1
            ORDER BY id DESC LIMIT 1
        """, (teacher, grade, chapter))
    else:
        cursor.execute("""
            SELECT price_bw FROM booklets
            WHERE teacher = ? AND grade = ? AND chapter = ? AND has_bw = 1
            ORDER BY id DESC LIMIT 1
        """, (teacher, grade, chapter))
    row = cursor.fetchone()
    conn.close()
    return row[0] if row and row[0] is not None else None


def get_booklet_options(teacher, grade, chapter):
    """
    دریافت گزینه‌های موجود برای یک ترکیب (سیاه‌وسفید/رنگی).
    برمی‌گرداند لیست تاپل‌های (color, price, label).
    """
    options = []
    # Check DB for registered booklets
    booklets = get_booklets_by_teacher_grade_chapter(teacher, grade, chapter)
    for b in booklets:
        if b.get("has_bw") and b.get("price_bw"):
            options.append(("سیاه‌وسفید", b["price_bw"], f"سیاه‌وسفید — {b['price_bw']:,} تومان".replace(",", "٬")))
        if b.get("has_color") and b.get("price_color"):
            options.append(("رنگی", b["price_color"], f"رنگی — {b['price_color']:,} تومان".replace(",", "٬")))
    return options


# ================================================================
# توابع کد تخفیف
# ================================================================

def get_discount_code(code):
    conn = connect()
    conn.row_factory = sqlite3.Row
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM discount_codes WHERE code = ? AND active = 1", (code,))
    row = cursor.fetchone()
    conn.close()
    if not row:
        return None
    row = dict(row)
    if row["max_uses"] is not None and row["used_count"] >= row["max_uses"]:
        return None
    return row


def increment_discount_usage(code):
    conn = connect()
    cursor = conn.cursor()
    cursor.execute("UPDATE discount_codes SET used_count = used_count + 1 WHERE code = ?", (code,))
    conn.commit()
    conn.close()


def add_discount_code(code, percent=None, amount=None, max_uses=None):
    conn = connect()
    cursor = conn.cursor()
    cursor.execute("""
        INSERT INTO discount_codes (code, percent, amount, max_uses)
        VALUES (?, ?, ?, ?)
        ON CONFLICT(code) DO UPDATE SET
            percent = excluded.percent,
            amount = excluded.amount,
            max_uses = excluded.max_uses,
            active = 1
    """, (code, percent, amount, max_uses))
    conn.commit()
    conn.close()


def deactivate_discount_code(code):
    conn = connect()
    cursor = conn.cursor()
    cursor.execute("UPDATE discount_codes SET active = 0 WHERE code = ?", (code,))
    conn.commit()
    conn.close()


# ================================================================
# توابع علاقه‌مندی به فصل‌ها
# ================================================================

def save_chapter_interest(user_id, teacher, grade, chapter):
    """درخواست فعال یک کاربر برای یک فصل را فقط یک‌بار نگه می‌دارد."""
    conn = connect()
    try:
        cursor = conn.cursor()
        cursor.execute("BEGIN IMMEDIATE")
        cursor.execute("""
            SELECT id FROM chapter_interest
            WHERE user_id = ? AND teacher = ? AND grade = ? AND chapter = ?
              AND notified = 0
            ORDER BY id LIMIT 1
        """, (user_id, teacher, grade, chapter))
        existing = cursor.fetchone()
        if existing:
            conn.commit()
            return existing[0]
        cursor.execute("""
            INSERT INTO chapter_interest (user_id, teacher, grade, chapter)
            VALUES (?, ?, ?, ?)
        """, (user_id, teacher, grade, chapter))
        interest_id = cursor.lastrowid
        conn.commit()
        return interest_id
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def get_uninotified_interest(teacher, grade, chapter):
    conn = connect()
    conn.row_factory = sqlite3.Row
    cursor = conn.cursor()
    cursor.execute("""
        SELECT * FROM chapter_interest
        WHERE teacher = ? AND grade = ? AND chapter = ? AND notified = 0
    """, (teacher, grade, chapter))
    rows = cursor.fetchall()
    conn.close()
    return [dict(row) for row in rows]


def mark_interest_notified(ids):
    if not ids:
        return
    conn = connect()
    cursor = conn.cursor()
    placeholders = ",".join("?" for _ in ids)
    cursor.execute(f"UPDATE chapter_interest SET notified = 1 WHERE id IN ({placeholders})", ids)
    conn.commit()
    conn.close()


# ================================================================
# توابع سفارشات کاربر
# ================================================================

def get_orders_by_user(telegram_id, limit=5):
    conn = connect()
    conn.row_factory = sqlite3.Row
    cursor = conn.cursor()
    cursor.execute("""
        SELECT * FROM orders
        WHERE user_id = ? ORDER BY id DESC LIMIT ?
    """, (telegram_id, limit))
    order_rows = cursor.fetchall()
    results = []
    for row in order_rows:
        cursor.execute("SELECT * FROM order_items WHERE order_id = ?", (row["id"],))
        items = cursor.fetchall()
        results.append({
            "order": dict(row),
            "items": [dict(item) for item in items],
        })
    conn.close()
    return results


# ================================================================
# توابع پرداخت‌های تاییدنشده
# ================================================================

def get_unconfirmed_payments_older_than(hours):
    conn = connect()
    conn.row_factory = sqlite3.Row
    cursor = conn.cursor()
    cursor.execute("""
        SELECT * FROM payments
        WHERE confirmed = 0 AND reminded = 0 AND COALESCE(rejected, 0) = 0
        AND datetime(created_at) <= datetime('now', ?)
    """, (f"-{hours} hours",))
    rows = cursor.fetchall()
    conn.close()
    return [dict(row) for row in rows]


def mark_payment_reminded(payment_id):
    conn = connect()
    cursor = conn.cursor()
    cursor.execute("UPDATE payments SET reminded = 1 WHERE id = ?", (payment_id,))
    conn.commit()
    conn.close()


# ================================================================
# پاک‌سازی سفارش‌های یتیم (سفارش بدون پرداخت)
#
# «یتیمِ قابل حذف» یعنی سفارشی که **همه‌ی** شرط‌های زیر را داشته باشد:
#   ۱) وضعیتش «در انتظار پرداخت» باشد،
#   ۲) از حداقل سن مشخص‌شده (پیش‌فرض ۷۲ ساعت) قدیمی‌تر باشد،
#   ۳) هیچ رکورد پرداختی نداشته باشد (حتی confirmed=0 هم پرداخت محسوب می‌شود)،
#   ۴) هیچ آیتمی در order_items نداشته باشد  ← محافظ اصلیِ سفارش واقعی مشتری،
#   ۵) هیچ اطلاعات مشتری/سفارشی نداشته باشد (تلفن، آدرس، شیوه‌ی ارسال،
#      مبلغ، تعداد، نام فایل، صفحه، کد تخفیف) ← یعنی یک پوسته‌ی خالی و بی‌مصرف،
#   ۶) شناسه‌اش در PROTECTED_ORDER_IDS نباشد.
#
# نتیجه: هر سفارشی که واقعاً اطلاعاتی از مشتری دارد (حتی اگر پرداخت نکرده باشد)
# هرگز صرفاً به دلیل «پرداخت‌نشدن» حذف نمی‌شود.
# ================================================================

WAITING_PAYMENT_STATUS = "در انتظار پرداخت"

# سفارش‌هایی که تحت هیچ شرایطی نباید حذف شوند (سفارش‌های واقعی مشتریان).
PROTECTED_ORDER_IDS = (2, 3)


def _protected_ids_clause(alias="o"):
    """بخش SQL که سفارش‌های محافظت‌شده را از نامزدها حذف می‌کند."""
    if not PROTECTED_ORDER_IDS:
        return ""
    ids = ", ".join(str(int(i)) for i in PROTECTED_ORDER_IDS)
    return f"AND {alias}.id NOT IN ({ids})\n          "


def _orphan_orders_where(hours):
    """
    شرط مشترک نامزدهای پاک‌سازی.

    تطبیق order_id با الگوی کاما-دار انجام می‌شود، چون payments.order_id از نظر
    ساختار می‌تواند چند شماره سفارش را با کاما نگه دارد.
    """
    return f"""
        WHERE o.status = '{WAITING_PAYMENT_STATUS}'
          AND datetime(o.created_at) <= datetime('now', ?)
          {_protected_ids_clause("o")}
          AND NOT EXISTS (
              SELECT 1 FROM payments p
              WHERE ',' || p.order_id || ',' LIKE '%,' || o.id || ',%'
          )
          AND NOT EXISTS (
              SELECT 1 FROM order_items oi WHERE oi.order_id = o.id
          )
          AND COALESCE(o.phone, '') = ''
          AND COALESCE(o.address, '') = ''
          AND COALESCE(o.delivery, '') = ''
          AND COALESCE(o.file_name, '') = ''
          AND COALESCE(o.discount_code, '') = ''
          AND COALESCE(o.discount_amount, 0) = 0
          AND COALESCE(o.price, 0) = 0
          AND COALESCE(o.pages, 0) = 0
          AND COALESCE(o.copies, 0) = 0
    """


def get_orphan_orders_older_than(hours):
    """
    فهرست سفارش‌های یتیمِ قدیمی — فقط خواندن، برای dry-run و گزارش.
    خروجی: دیکشنری‌هایی با کلیدهای id / user_id / created_at / price /
    discount_code / discount_amount / copies
    """
    conn = connect()
    conn.row_factory = sqlite3.Row
    cursor = conn.cursor()
    cursor.execute(
        f"""SELECT o.id, o.user_id, o.created_at, o.price, o.discount_code,
                   o.discount_amount, o.copies
            FROM orders o
            {_orphan_orders_where(hours)}
            ORDER BY o.id ASC""",
        (f"-{int(hours)} hours",)
    )
    rows = [dict(row) for row in cursor.fetchall()]
    conn.close()
    return rows


def delete_order_if_orphan(order_id, hours):
    """
    حذف شرطی و اتمیک یک سفارش یتیمِ «خالی».

    شرط‌ها داخل خودِ DELETE تکرار می‌شوند تا اگر در فاصله‌ی «شناسایی نامزد» تا
    «حذف»، پرداختی ثبت شده یا وضعیت سفارش عوض شده باشد، چیزی حذف نشود.

    نکته‌ی مهم: شرط‌های سخت‌گیرانه‌ی _orphan_orders_where (نداشتن آیتم و نداشتن
    اطلاعات مشتری) عیناً داخل DELETE هم آمده‌اند، پس حتی اگر این تابع مستقیم و
    با شماره‌ی سفارش صدا زده شود، سفارش واقعی مشتری حذف نمی‌شود.

    خروجی: dict(id=..., deleted=bool, reason=str)
    """
    conn = connect()
    cursor = conn.cursor()

    try:
        cursor.execute(
            f"""DELETE FROM orders AS o
                WHERE o.id = ?
                  AND o.status = '{WAITING_PAYMENT_STATUS}'
                  AND datetime(o.created_at) <= datetime('now', ?)
                  {_protected_ids_clause("o")}
                  AND NOT EXISTS (
                      SELECT 1 FROM payments p
                      WHERE ',' || p.order_id || ',' LIKE '%,' || o.id || ',%'
                  )
                  AND NOT EXISTS (
                      SELECT 1 FROM order_items oi WHERE oi.order_id = o.id
                  )
                  AND COALESCE(o.phone, '') = ''
                  AND COALESCE(o.address, '') = ''
                  AND COALESCE(o.delivery, '') = ''
                  AND COALESCE(o.file_name, '') = ''
                  AND COALESCE(o.discount_code, '') = ''
                  AND COALESCE(o.discount_amount, 0) = 0
                  AND COALESCE(o.price, 0) = 0
                  AND COALESCE(o.pages, 0) = 0
                  AND COALESCE(o.copies, 0) = 0""",
            (order_id, f"-{int(hours)} hours")
        )
        deleted = cursor.rowcount > 0

        if deleted:
            cursor.execute("DELETE FROM order_items WHERE order_id = ?", (order_id,))
            reason = "deleted"
        else:
            reason = "skipped_not_orphan"

        conn.commit()
        return {"id": order_id, "deleted": deleted, "reason": reason}

    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


# ================================================================
# توابع واردات از کانال
# ================================================================

def get_processed_message_ids(channel_id):
    """
    برگرداندن پیام‌های واقعاً پردازش‌شده (نه پیام‌هایی که قابل تلاش مجدّد هستند).
    
    فقط پیام‌هایی با status='imported' یا 'duplicate' به عنوان پردازش‌شده در نظر گرفته می‌شوند.
    پیام‌های 'parse_failed'، 'not_found' و 'network_retry' دوباره قابل پردازش هستند.
    """
    conn = connect()
    cursor = conn.cursor()
    cursor.execute(
        "SELECT message_id FROM import_progress "
        "WHERE channel_id = ? AND status IN ('imported', 'duplicate')",
        (channel_id,)
    )
    ids = {row[0] for row in cursor.fetchall()}
    conn.close()
    return ids


def mark_message_processed(channel_id, message_id, status):
    conn = connect()
    cursor = conn.cursor()
    cursor.execute("""
        INSERT INTO import_progress (channel_id, message_id, status)
        VALUES (?, ?, ?)
        ON CONFLICT(channel_id, message_id) DO UPDATE SET status = excluded.status
    """, (channel_id, message_id, status))
    conn.commit()
    conn.close()


def record_network_failure(channel_id, message_id):
    conn = connect()
    cursor = conn.cursor()
    cursor.execute("""
        INSERT INTO import_progress (channel_id, message_id, status, attempts)
        VALUES (?, ?, 'network_retry', 1)
        ON CONFLICT(channel_id, message_id) DO UPDATE SET
            attempts = attempts + 1
    """, (channel_id, message_id))
    cursor.execute(
        "SELECT attempts FROM import_progress WHERE channel_id = ? AND message_id = ?",
        (channel_id, message_id)
    )
    attempts = cursor.fetchone()[0]
    conn.commit()
    conn.close()
    return attempts


def get_orders_by_date(date_str):
    conn = connect()
    conn.row_factory = sqlite3.Row
    cursor = conn.cursor()
    cursor.execute("""
        SELECT orders.*, users.full_name, users.phone AS reg_phone, users.username
        FROM orders
        LEFT JOIN users ON users.telegram_id = orders.user_id
        WHERE date(orders.created_at) = ?
        ORDER BY orders.id ASC
    """, (date_str,))
    order_rows = cursor.fetchall()
    results = []
    for row in order_rows:
        cursor.execute("SELECT * FROM order_items WHERE order_id = ?", (row["id"],))
        items = cursor.fetchall()
        results.append({
            "order": dict(row),
            "items": [dict(item) for item in items],
        })
    conn.close()
    return results


def get_order_items(order_id):
    conn = connect()
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM order_items WHERE order_id = ?", (order_id,))
    items = cursor.fetchall()
    conn.close()
    return items


def save_order(user_id, teacher, grade, chapter, print_type, delivery, address,
                price=None, pages=None, file_name=None, phone=None):
    conn = connect()
    cursor = conn.cursor()
    cursor.execute("""
        INSERT INTO orders
        (user_id, teacher, grade, chapter, print_type, copies, delivery, address,
         price, pages, file_name, phone)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
    """, (user_id, teacher, grade, chapter, print_type, 1, delivery, address,
          price, pages, file_name, phone))
    order_id = cursor.lastrowid
    conn.commit()
    conn.close()
    return order_id