"""SpendWise - a student expense tracker built with Flask + SQLite (with accounts)."""
import hmac
import csv
import io
import os
import random
import re
import secrets
import sqlite3
from calendar import monthrange
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from urllib.parse import urlparse
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from flask import Flask, Response, abort, g, jsonify, redirect, render_template, request, session, url_for
from werkzeug.security import check_password_hash, generate_password_hash

try:
    IST = ZoneInfo("Asia/Kolkata")
except ZoneInfoNotFoundError:
    # Fallback for environments without tzdata; Asia/Kolkata is fixed UTC+05:30 with no DST.
    IST = timezone(timedelta(hours=5, minutes=30))


def ist_now():
    return datetime.now(IST)


def ist_today():
    return ist_now().date()


def load_env_file():
    """Load key=value pairs from a local .env file without overriding real environment variables."""
    env_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".env")
    if not os.path.exists(env_path):
        return
    with open(env_path, encoding="utf-8") as fh:
        for raw in fh:
            line = raw.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, val = line.split("=", 1)
            key = key.strip()
            val = val.strip().strip('"').strip("'")
            if key:
                os.environ.setdefault(key, val)


load_env_file()

app = Flask(__name__)
app.jinja_env.autoescape = True
os.makedirs(app.instance_path, exist_ok=True)


def configured_db_path():
    database_url = os.environ.get("DATABASE_URL", "").strip()
    if database_url:
        if not database_url.startswith("sqlite:///"):
            raise RuntimeError("SpendWise currently supports SQLite DATABASE_URL values only.")
        path = database_url[len("sqlite:///"):]
        if os.name == "nt" and re.match(r"^/[A-Za-z]:/", path):
            path = path[1:]
        if path != ":memory:" and not os.path.isabs(path):
            path = os.path.join(os.path.dirname(os.path.abspath(__file__)), path)
    else:
        path = os.environ.get("SPENDWISE_DB", os.path.join(app.instance_path, "spendwise.db"))
    if path != ":memory:":
        os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    return path


DB_PATH = configured_db_path()
IS_PROD = bool(os.environ.get("RENDER") or os.environ.get("FLASK_ENV", "").lower() == "production")


def load_secret():
    if os.environ.get("SECRET_KEY"):
        return os.environ["SECRET_KEY"]
    path = os.path.join(app.instance_path, "secret.key")
    if not os.path.exists(path):
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(secrets.token_hex(32))
    with open(path, encoding="utf-8") as fh:
        return fh.read().strip()


app.secret_key = load_secret()
app.config.update(
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    SESSION_COOKIE_SECURE=IS_PROD or os.environ.get("SESSION_COOKIE_SECURE") == "1",
    PERMANENT_SESSION_LIFETIME=timedelta(days=30),
)

# Money limits in integer paise (100 paise = ₹1). Money is never stored or computed as floats.
MAX_AMOUNT_PAISE = 1_000_000_000  # ₹1,00,00,000 (₹1 crore)
MIN_ALLOWANCE_PAISE = 10_000      # ₹100
MAX_ALLOWANCE_PAISE = 100_000_000 # ₹10,00,000
MAX_NOTE_LEN = 60
MIN_DATE = date(1970, 1, 1)
MAX_DATE = date(2100, 12, 31)

# Default category definitions seeded per user into the `categories` table
DEFAULT_CATEGORIES = {
    "expense": {
        "Food & Canteen": {"icon": "utensils", "color": "#D9822B"},
        "Hostel & Rent": {"icon": "home", "color": "#8A6D3B"},
        "Travel": {"icon": "bus", "color": "#3A86C8"},
        "Books & Stationery": {"icon": "book-open", "color": "#6A5ACD"},
        "College Fees": {"icon": "graduation-cap", "color": "#B5476B"},
        "Recharge & Internet": {"icon": "smartphone", "color": "#0E9FB0"},
        "Shopping": {"icon": "shopping-bag", "color": "#A855C7"},
        "Entertainment": {"icon": "film", "color": "#E0527A"},
        "Health": {"icon": "heart-pulse", "color": "#D64545"},
        "Other": {"icon": "more-horizontal", "color": "#7A7087"},
    },
    "income": {
        "Pocket money": {"icon": "wallet", "color": "#3F9B6A"},
        "Scholarship": {"icon": "award", "color": "#6A5ACD"},
        "Part-time job": {"icon": "briefcase", "color": "#D9822B"},
        "Internship stipend": {"icon": "laptop", "color": "#3A86C8"},
        "Other income": {"icon": "plus-circle", "color": "#7A7087"},
    },
}

# Default share (%) of monthly allowance per category
SPLIT = {
    "hostel": {
        "Food & Canteen": 30, "Hostel & Rent": 25, "Travel": 8, "Books & Stationery": 8, "College Fees": 0,
        "Recharge & Internet": 5, "Shopping": 8, "Entertainment": 8, "Health": 4, "Other": 4,
    },
    "home": {
        "Food & Canteen": 20, "Hostel & Rent": 0, "Travel": 15, "Books & Stationery": 10, "College Fees": 0,
        "Recharge & Internet": 8, "Shopping": 15, "Entertainment": 15, "Health": 5, "Other": 12,
    },
}
YEARS = ["1st year", "2nd year", "3rd year", "4th year", "Postgraduate", "Other"]
NAV = [
    ("dashboard", "Dashboard", "layout-dashboard"),
    ("transactions", "Transactions", "arrow-left-right"),
    ("analytics", "Analytics", "bar-chart-3"),
    ("budgets", "Budgets", "target"),
    ("settings", "Settings", "settings"),
]
MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
MONTH_RE = re.compile(r"^\d{4}-(0[1-9]|1[0-2])$")
HEX_COLOR_RE = re.compile(r"^#[0-9A-Fa-f]{6}$")
ICON_RE = re.compile(r"^[a-z0-9-]+$")
PUBLIC = {"login", "register", "static"}
TIPS = {
    "Food & Canteen": "Food is your biggest spend. Carrying a tiffin or sharing meals a few days a week can cut it noticeably.",
    "Hostel & Rent": "Rent is your biggest spend, which is normal. Keep an eye on the smaller categories to free up room.",
    "Travel": "Travel leads this month. A monthly student pass is usually cheaper than paying daily fares.",
    "Books & Stationery": "Books and stationery are high. Try seniors' notes, the library or second-hand books first.",
    "Recharge & Internet": "Recharges are adding up. Compare student or family data plans before your next one.",
    "Shopping": "Shopping leads this month. Try a 48-hour wait before non-essential buys and look for student discounts.",
    "Entertainment": "Entertainment is on top. Split streaming plans with friends and look for student-priced tickets.",
}

SCHEMA = """
CREATE TABLE IF NOT EXISTS users(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  email TEXT UNIQUE NOT NULL,
  name TEXT NOT NULL,
  password_hash TEXT NOT NULL,
  college TEXT DEFAULT '',
  course TEXT DEFAULT '',
  year TEXT DEFAULT '',
  living TEXT DEFAULT 'hostel',
  allowance_paise INTEGER NOT NULL DEFAULT 500000 CHECK(allowance_paise >= 0),
  allowance_day INTEGER NOT NULL DEFAULT 1 CHECK(allowance_day BETWEEN 1 AND 31),
  theme TEXT NOT NULL DEFAULT 'system' CHECK(theme IN ('system','light','dark')),
  created TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS categories(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  name TEXT NOT NULL,
  type TEXT NOT NULL CHECK(type IN ('income','expense')),
  icon TEXT NOT NULL DEFAULT 'circle',
  color TEXT NOT NULL DEFAULT '#7A7087',
  sort_order INTEGER NOT NULL DEFAULT 0,
  is_default INTEGER NOT NULL DEFAULT 1,
  UNIQUE(user_id, type, name)
);
CREATE INDEX IF NOT EXISTS idx_categories_user ON categories(user_id);

CREATE TABLE IF NOT EXISTS recurring_rules(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  category_id INTEGER NOT NULL REFERENCES categories(id) ON DELETE RESTRICT,
  type TEXT NOT NULL CHECK(type IN ('income','expense')),
  amount_paise INTEGER NOT NULL CHECK(amount_paise > 0),
  day_of_month INTEGER NOT NULL CHECK(day_of_month BETWEEN 1 AND 31),
  note TEXT DEFAULT '',
  active INTEGER NOT NULL DEFAULT 1,
  last_generated_month TEXT DEFAULT '',
  created_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS idx_rec_user ON recurring_rules(user_id);

CREATE TABLE IF NOT EXISTS transactions(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  category_id INTEGER NOT NULL REFERENCES categories(id) ON DELETE RESTRICT,
  type TEXT NOT NULL CHECK(type IN ('income','expense')),
  amount_paise INTEGER NOT NULL CHECK(amount_paise > 0),
  date TEXT NOT NULL,
  note TEXT DEFAULT '',
  recurring_rule_id INTEGER REFERENCES recurring_rules(id) ON DELETE SET NULL,
  recurring_month TEXT DEFAULT NULL,
  created_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS idx_tx_user ON transactions(user_id);
CREATE INDEX IF NOT EXISTS idx_tx_date ON transactions(date);
CREATE INDEX IF NOT EXISTS idx_tx_user_date ON transactions(user_id, date);
CREATE UNIQUE INDEX IF NOT EXISTS idx_tx_rec_unique ON transactions(user_id, recurring_rule_id, recurring_month) WHERE recurring_rule_id IS NOT NULL;

CREATE TABLE IF NOT EXISTS budgets(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  month TEXT NOT NULL,
  category_id INTEGER REFERENCES categories(id) ON DELETE CASCADE,
  amount_paise INTEGER NOT NULL CHECK(amount_paise >= 0)
);
CREATE INDEX IF NOT EXISTS idx_budgets_user ON budgets(user_id);
CREATE INDEX IF NOT EXISTS idx_budgets_user_month ON budgets(user_id, month);
CREATE UNIQUE INDEX IF NOT EXISTS idx_budgets_total_uniq ON budgets(user_id, month) WHERE category_id IS NULL;
CREATE UNIQUE INDEX IF NOT EXISTS idx_budgets_cat_uniq ON budgets(user_id, month, category_id) WHERE category_id IS NOT NULL;

CREATE TABLE IF NOT EXISTS goals(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  name TEXT NOT NULL,
  target_paise INTEGER NOT NULL CHECK(target_paise > 0),
  saved_paise INTEGER NOT NULL DEFAULT 0 CHECK(saved_paise >= 0),
  deadline TEXT DEFAULT '',
  created_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS idx_goals_user ON goals(user_id);

CREATE TABLE IF NOT EXISTS splits(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  transaction_id INTEGER NOT NULL REFERENCES transactions(id) ON DELETE CASCADE,
  friend_name TEXT NOT NULL,
  share_paise INTEGER NOT NULL CHECK(share_paise > 0),
  direction TEXT NOT NULL DEFAULT 'owed_to_me' CHECK(direction IN ('owed_to_me','i_owe')),
  settled INTEGER NOT NULL DEFAULT 0,
  settled_at TEXT DEFAULT NULL,
  created_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS idx_splits_user ON splits(user_id);
CREATE INDEX IF NOT EXISTS idx_splits_tx ON splits(transaction_id);

CREATE TABLE IF NOT EXISTS quick_presets(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  label TEXT NOT NULL,
  category_id INTEGER NOT NULL REFERENCES categories(id) ON DELETE CASCADE,
  amount_paise INTEGER NOT NULL CHECK(amount_paise > 0),
  sort_order INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_presets_user ON quick_presets(user_id);
"""

DEFAULT_PRESETS = [
    ("Chai", "Food & Canteen", 1500),
    ("Auto", "Travel", 3000),
    ("Canteen", "Food & Canteen", 6000),
]

SPEC = [  # category, daily probability, min ₹, spread ₹, notes
    ("Food & Canteen", .55, 40, 70, ["Canteen lunch", "Tea & snacks", "Dinner with friends", "Groceries"]),
    ("Travel", .35, 15, 60, ["Metro recharge", "Bus pass", "Auto fare"]),
    ("Books & Stationery", .08, 60, 250, ["Notebooks", "Lab record", "Xerox & printouts", "Pen set"]),
    ("Shopping", .04, 300, 600, ["New sneakers", "Online order", "Backpack"]),
    ("Entertainment", .07, 100, 250, ["Movie tickets", "Streaming plan", "Game night"]),
    ("Health", .03, 100, 300, ["Pharmacy"]),
]


# ---------- money & validation helpers ----------
def parse_paise(val, min_paise=1, max_paise=MAX_AMOUNT_PAISE):
    """Parse a rupee string/number using Decimal and return exact integer paise."""
    if val is None or isinstance(val, bool):
        return None, "Enter a valid amount."
    s = str(val).strip().replace(",", "")
    if not s:
        return None, "Enter a valid amount."
    try:
        dec = Decimal(s)
    except InvalidOperation:
        return None, "Enter a valid numeric amount."
    if not dec.is_finite():
        return None, "Enter a valid numeric amount."
    # Reject values with more than 2 decimal places (sub-paise precision)
    if dec != dec.quantize(Decimal("0.01")):
        return None, "Amount can have at most 2 decimal places."
    paise = int(dec * 100)
    if paise < min_paise or paise > max_paise:
        if min_paise == 1:
            return None, f"Amount must be between ₹0.01 and {inr(max_paise)}."
        return None, f"Amount must be between {inr(min_paise)} and {inr(max_paise)}."
    return paise, None


def paise_to_rupees_str(paise):
    """Exact decimal rupee string for form inputs and JSON payloads (no floats)."""
    p = int(paise or 0)
    if p % 100 == 0:
        return str(p // 100)
    sign = "-" if p < 0 else ""
    ap = abs(p)
    return f"{sign}{ap // 100}.{ap % 100:02d}"


def inr(paise):
    """Format integer paise as ₹ with Indian grouping (e.g. ₹1,23,456 or ₹49.50)."""
    p = int(paise or 0)
    neg = p < 0
    ap = abs(p)
    rupees, rem = divmod(ap, 100)
    s = str(rupees)
    if len(s) > 3:
        head, tail, parts = s[:-3], s[-3:], []
        while len(head) > 2:
            parts.insert(0, head[-2:])
            head = head[:-2]
        if head:
            parts.insert(0, head)
        s = ",".join(parts + [tail])
    frac = f".{rem:02d}" if rem else ""
    return ("−" if neg and ap else "") + "₹" + s + frac


def dshort(d):
    return f"{int(d[8:10])} {MONTHS[int(d[5:7]) - 1]}"


def parse_valid_date(raw):
    if not isinstance(raw, str) or not raw.strip():
        return None, "Enter a valid date."
    try:
        d = date.fromisoformat(raw.strip())
    except ValueError:
        return None, "Enter a valid date."
    if d < MIN_DATE or d > MAX_DATE:
        return None, "Enter a date between 1970 and 2100."
    return d.isoformat(), None


def resolve_month(raw=None):
    if raw:
        s = str(raw).strip()
        if MONTH_RE.match(s):
            return s
    return ist_today().strftime("%Y-%m")


def shift_month(ym, delta):
    y, m = int(ym[:4]), int(ym[5:7]) + delta
    while m < 1:
        m += 12
        y -= 1
    while m > 12:
        m -= 12
        y += 1
    return f"{y:04d}-{m:02d}"


# ---------- database ----------
def get_db():
    if "db" not in g:
        g.db = sqlite3.connect(DB_PATH)
        g.db.row_factory = sqlite3.Row
        g.db.execute("PRAGMA foreign_keys = ON")
    return g.db


@app.teardown_appcontext
def close_db(_exc):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def rows(sql, args=()):
    return [dict(r) for r in get_db().execute(sql, args).fetchall()]


def uid():
    return g.user["id"]


def _table_cols(db, table):
    return [r["name"] for r in db.execute(f"PRAGMA table_info({table})").fetchall()]


def _rupee_to_paise_legacy(val):
    if val is None:
        return 0
    return int((Decimal(str(val)) * 100).quantize(Decimal("1")))


def seed_user_categories(db, user_id):
    """Populate default income and expense categories for a user."""
    order = 0
    for tx_type, items in DEFAULT_CATEGORIES.items():
        for name, meta in items.items():
            order += 1
            db.execute(
                "INSERT OR IGNORE INTO categories(user_id, name, type, icon, color, sort_order, is_default) "
                "VALUES (?,?,?,?,?,?,1)",
                (user_id, name, tx_type, meta["icon"], meta["color"], order),
            )


def _migrate_to_v2(db):
    """Migrate an existing REAL-rupee / string-category schema to integer paise + categories + monthly budgets."""
    cur_month = ist_today().strftime("%Y-%m")
    # Temporarily disable FK checks during structural table rebuild
    db.execute("PRAGMA foreign_keys = OFF")
    try:
        db.execute("BEGIN")
        # 1. Rebuild users with allowance_paise
        db.execute("ALTER TABLE users RENAME TO _old_users")
        db.execute("""
            CREATE TABLE users(
              id INTEGER PRIMARY KEY AUTOINCREMENT,
              email TEXT UNIQUE NOT NULL,
              name TEXT NOT NULL,
              password_hash TEXT NOT NULL,
              college TEXT DEFAULT '',
              course TEXT DEFAULT '',
              year TEXT DEFAULT '',
              living TEXT DEFAULT 'hostel',
              allowance_paise INTEGER NOT NULL DEFAULT 500000 CHECK(allowance_paise >= 0),
              created TEXT NOT NULL
            )
        """)
        for u in db.execute("SELECT * FROM _old_users").fetchall():
            al_paise = _rupee_to_paise_legacy(u["allowance"])
            db.execute(
                "INSERT INTO users(id, email, name, password_hash, college, course, year, living, allowance_paise, created) "
                "VALUES (?,?,?,?,?,?,?,?,?,?)",
                (u["id"], u["email"], u["name"], u["password_hash"], u["college"], u["course"],
                 u["year"], u["living"], max(0, al_paise), u["created"]),
            )

        # 2. Create categories table and seed defaults for each user
        db.execute("""
            CREATE TABLE IF NOT EXISTS categories(
              id INTEGER PRIMARY KEY AUTOINCREMENT,
              user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
              name TEXT NOT NULL,
              type TEXT NOT NULL CHECK(type IN ('income','expense')),
              icon TEXT NOT NULL DEFAULT 'circle',
              color TEXT NOT NULL DEFAULT '#7A7087',
              sort_order INTEGER NOT NULL DEFAULT 0,
              is_default INTEGER NOT NULL DEFAULT 1,
              UNIQUE(user_id, type, name)
            )
        """)
        user_ids = [r["id"] for r in db.execute("SELECT id FROM users").fetchall()]
        for u_id in user_ids:
            seed_user_categories(db, u_id)

        def resolve_cat_id(u_id, tx_type, cat_name):
            row = db.execute(
                "SELECT id FROM categories WHERE user_id=? AND type=? AND name=?",
                (u_id, tx_type, cat_name),
            ).fetchone()
            if row:
                return row["id"]
            cur = db.execute(
                "INSERT INTO categories(user_id, name, type, icon, color, sort_order, is_default) "
                "VALUES (?,?,?,'circle','#7A7087',99,0)",
                (u_id, cat_name, tx_type),
            )
            return cur.lastrowid

        # 3. Rebuild transactions with category_id & amount_paise
        db.execute("ALTER TABLE transactions RENAME TO _old_transactions")
        db.execute("""
            CREATE TABLE transactions(
              id INTEGER PRIMARY KEY AUTOINCREMENT,
              user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
              category_id INTEGER NOT NULL REFERENCES categories(id) ON DELETE RESTRICT,
              type TEXT NOT NULL CHECK(type IN ('income','expense')),
              amount_paise INTEGER NOT NULL CHECK(amount_paise > 0),
              date TEXT NOT NULL,
              note TEXT DEFAULT '',
              created_at TEXT NOT NULL DEFAULT (datetime('now'))
            )
        """)
        for tx in db.execute("SELECT * FROM _old_transactions").fetchall():
            cid = resolve_cat_id(tx["user_id"], tx["type"], tx["category"])
            amt_p = max(1, _rupee_to_paise_legacy(tx["amount"]))
            db.execute(
                "INSERT INTO transactions(id, user_id, category_id, type, amount_paise, date, note) "
                "VALUES (?,?,?,?,?,?,?)",
                (tx["id"], tx["user_id"], cid, tx["type"], amt_p, tx["date"], tx["note"] or ""),
            )

        # 4. Rebuild budgets with month & category_id & amount_paise
        has_old_budgets = bool(db.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='budgets'"
        ).fetchone())
        if has_old_budgets:
            db.execute("ALTER TABLE budgets RENAME TO _old_budgets")
        db.execute("""
            CREATE TABLE budgets(
              id INTEGER PRIMARY KEY AUTOINCREMENT,
              user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
              month TEXT NOT NULL,
              category_id INTEGER REFERENCES categories(id) ON DELETE CASCADE,
              amount_paise INTEGER NOT NULL CHECK(amount_paise >= 0)
            )
        """)
        if has_old_budgets:
            for b in db.execute("SELECT * FROM _old_budgets").fetchall():
                amt_p = max(0, _rupee_to_paise_legacy(b["amount"]))
                if b["category"] == "_total":
                    db.execute(
                        "INSERT INTO budgets(user_id, month, category_id, amount_paise) VALUES (?,?,NULL,?)",
                        (b["user_id"], cur_month, amt_p),
                    )
                else:
                    cid = resolve_cat_id(b["user_id"], "expense", b["category"])
                    db.execute(
                        "INSERT INTO budgets(user_id, month, category_id, amount_paise) VALUES (?,?,?,?)",
                        (b["user_id"], cur_month, cid, amt_p),
                    )
            db.execute("DROP TABLE _old_budgets")

        db.execute("DROP TABLE _old_transactions")
        db.execute("DROP TABLE _old_users")
        db.executescript(SCHEMA)
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.execute("PRAGMA foreign_keys = ON")


def seed_default_presets(db, user_id):
    """Seed fast student quick-add presets (chai, auto, canteen) for a user."""
    cat_rows = db.execute(
        "SELECT id, name FROM categories WHERE user_id=? AND type='expense'", (user_id,)
    ).fetchall()
    cat_ids = {r["name"]: r["id"] for r in cat_rows}
    fallback = cat_ids.get("Other") or (next(iter(cat_ids.values())) if cat_ids else None)
    if fallback is None:
        return
    for idx, (label, cat_name, amt_p) in enumerate(DEFAULT_PRESETS, start=1):
        cid = cat_ids.get(cat_name, fallback)
        db.execute(
            "INSERT INTO quick_presets(user_id, label, category_id, amount_paise, sort_order) VALUES (?,?,?,?,?)",
            (user_id, label, cid, amt_p, idx),
        )


def init_db():
    with app.app_context():
        db = get_db()
        tx_cols = _table_cols(db, "transactions")
        if tx_cols and "user_id" not in tx_cols:  # very old single-user prototype DB
            db.executescript("DROP TABLE transactions; DROP TABLE IF EXISTS budgets; DROP TABLE IF EXISTS settings;")
            tx_cols = []
        if tx_cols and "amount_paise" not in tx_cols:
            _migrate_to_v2(db)

        had_presets = bool(db.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='quick_presets'"
        ).fetchone())

        # Ensure Phase 4 columns exist on upgraded databases before creating indexes
        user_cols = _table_cols(db, "users")
        if user_cols and "allowance_day" not in user_cols:
            db.execute("ALTER TABLE users ADD COLUMN allowance_day INTEGER NOT NULL DEFAULT 1")
        if user_cols and "theme" not in user_cols:
            db.execute("ALTER TABLE users ADD COLUMN theme TEXT NOT NULL DEFAULT 'system'")
        tx_cols = _table_cols(db, "transactions")
        if tx_cols and "recurring_rule_id" not in tx_cols:
            db.execute("ALTER TABLE transactions ADD COLUMN recurring_rule_id INTEGER REFERENCES recurring_rules(id) ON DELETE SET NULL")
            db.execute("ALTER TABLE transactions ADD COLUMN recurring_month TEXT DEFAULT NULL")

        db.executescript(SCHEMA)
        if not had_presets:
            for u in db.execute("SELECT id FROM users").fetchall():
                seed_default_presets(db, u["id"])
        db.commit()


def default_limits(allowance_paise, living):
    """Compute default per-category limits in integer paise rounded to nearest ₹50."""
    allowance_rupees = allowance_paise // 100
    out = {}
    for cat, pct in SPLIT[living].items():
        rupees = ((allowance_rupees * pct) // 100 + 25) // 50 * 50
        out[cat] = rupees * 100
    return out


def create_user(db, name, email, pw, college, course, year, living, allowance_paise, sample, allowance_day=1):
    cur = db.execute(
        "INSERT INTO users(email,name,password_hash,college,course,year,living,allowance_paise,allowance_day,created) "
        "VALUES (?,?,?,?,?,?,?,?,?,?)",
        (email, name, generate_password_hash(pw), college, course, year, living, allowance_paise, allowance_day, ist_today().isoformat()),
    )
    user_id = cur.lastrowid
    seed_user_categories(db, user_id)
    seed_default_presets(db, user_id)

    cat_rows = db.execute(
        "SELECT id, name FROM categories WHERE user_id=? AND type='expense'", (user_id,)
    ).fetchall()
    cat_ids = {r["name"]: r["id"] for r in cat_rows}
    cur_month = ist_today().strftime("%Y-%m")
    limits = default_limits(allowance_paise, living)

    db.execute(
        "INSERT INTO budgets(user_id, month, category_id, amount_paise) VALUES (?,?,NULL,?)",
        (user_id, cur_month, allowance_paise),
    )
    db.executemany(
        "INSERT INTO budgets(user_id, month, category_id, amount_paise) VALUES (?,?,?,?)",
        [(user_id, cur_month, cat_ids[c], v) for c, v in limits.items() if c in cat_ids],
    )
    if sample:
        seed_sample(db, user_id, allowance_paise, living)
    db.commit()
    return user_id


def seed_sample(db, user_id, allowance_paise, living):
    rng, today, out = random.Random(user_id * 7 + 11), ist_today(), []
    cat_rows = db.execute("SELECT id, name, type FROM categories WHERE user_id=?", (user_id,)).fetchall()
    cat_map = {(r["type"], r["name"]): r["id"] for r in cat_rows}
    allowance_rupees = allowance_paise // 100
    factor = max(40, allowance_rupees * 100 // 5000)  # percentage scale (100 = 1.0x)

    def add(d, t, c, rupee_amt, n):
        cid = cat_map.get((t, c))
        if cid is None:
            return
        paise = max(1000, int(round(rupee_amt)) * 100)
        out.append((user_id, cid, t, paise, d.isoformat(), n))

    for back in range(149, -1, -1):
        d = today - timedelta(days=back)
        if d.day == 1:
            add(d, "income", "Pocket money", allowance_rupees, "Monthly allowance")
        if d.day == 2 and living == "hostel":
            add(d, "expense", "Hostel & Rent", allowance_rupees // 5, "Hostel mess & rent")
        if d.day == 5:
            add(d, "expense", "Recharge & Internet", 299, "Mobile recharge")
        if d.day == 15 and rng.random() < .7:
            add(d, "income", "Part-time job", (1500 * factor) // 100, "Weekend tutoring")
        for cat, p, lo, spread, notes in SPEC:
            if rng.random() < p:
                rupee_val = ((lo + rng.random() * spread) * factor) / 100
                add(d, "expense", cat, rupee_val, rng.choice(notes))
    db.executemany(
        "INSERT INTO transactions(user_id,category_id,type,amount_paise,date,note) VALUES (?,?,?,?,?,?)",
        out,
    )


# ---------- category & calculation helpers (always scoped to logged-in user) ----------
def user_categories(user_id):
    """Load categories owned by user_id from SQLite."""
    by_type = {"expense": {}, "income": {}}
    by_id = {}
    for r in rows(
        "SELECT id, name, type, icon, color, sort_order, is_default FROM categories "
        "WHERE user_id=? ORDER BY sort_order, id",
        (user_id,),
    ):
        by_type[r["type"]][r["name"]] = {"id": r["id"], "icon": r["icon"], "color": r["color"], "is_default": bool(r["is_default"])}
        by_id[r["id"]] = r
    return by_type, by_id


def sums(prefix=""):
    out = {"income": 0, "expense": 0}
    for r in rows(
        "SELECT type, COALESCE(SUM(amount_paise), 0) s FROM transactions "
        "WHERE user_id=? AND date LIKE ? GROUP BY type",
        (uid(), prefix + "%"),
    ):
        out[r["type"]] = int(r["s"])
    return out


def cat_totals(prefix):
    cats = g.cats_by_type["expense"]
    return [
        {
            "name": r["category"],
            "value": int(r["s"]),
            "color": cats.get(r["category"], {}).get("color", "#7A7087"),
        }
        for r in rows(
            "SELECT c.name AS category, SUM(t.amount_paise) s "
            "FROM transactions t JOIN categories c ON c.id = t.category_id "
            "WHERE t.user_id=? AND t.type='expense' AND t.date LIKE ? "
            "GROUP BY t.category_id ORDER BY s DESC",
            (uid(), prefix + "%"),
        )
    ]


def month_keys(n, end_month=None):
    base = resolve_month(end_month)
    return [shift_month(base, -i) for i in range(n - 1, -1, -1)]


def daily():
    t = ist_today()
    by_day = {
        r["date"]: int(r["s"])
        for r in rows(
            "SELECT date, SUM(amount_paise) s FROM transactions "
            "WHERE user_id=? AND type='expense' AND date LIKE ? GROUP BY date",
            (uid(), t.strftime("%Y-%m") + "%"),
        )
    }
    days = range(1, t.day + 1)
    return {"labels": list(days), "values": [by_day.get(t.strftime("%Y-%m-") + f"{d:02d}", 0) for d in days]}


def weekly(n=8, end_date=None):
    t = end_date or ist_today()
    vals = [0] * n
    start_d = (t - timedelta(days=n * 7)).isoformat()
    end_d = t.isoformat()
    for r in rows(
        "SELECT date, amount_paise FROM transactions "
        "WHERE user_id=? AND type='expense' AND date >= ? AND date <= ?",
        (uid(), start_d, end_d),
    ):
        w = (t - date.fromisoformat(r["date"])).days // 7
        if 0 <= w < n:
            vals[n - 1 - w] += int(r["amount_paise"])
    end_lbl = "This wk" if t == ist_today() else "End wk"
    return {"labels": [end_lbl if i == n - 1 else f"{n - 1 - i}w ago" for i in range(n)], "values": vals}


def monthly(n=6, end_month=None):
    keys = month_keys(n, end_month)
    s = [sums(k) for k in keys]
    return {
        "labels": [MONTHS[int(k[5:]) - 1] for k in keys],
        "expense": [x["expense"] for x in s],
        "income": [x["income"] for x in s],
    }


def budget_info(month=None):
    """Return (total_paise, {cat_name: limit_paise}) for a given YYYY-MM month.

    If the requested month has no explicit rows yet, falls back to the latest prior month's
    saved budgets (or user allowance / default splits).
    """
    m = resolve_month(month)
    expense_cats = g.cats_by_type["expense"]
    defaults = default_limits(g.user["allowance_paise"], g.user["living"])

    # Latest total budget at or before month `m`
    tot_row = get_db().execute(
        "SELECT amount_paise FROM budgets WHERE user_id=? AND category_id IS NULL AND month <= ? "
        "ORDER BY month DESC LIMIT 1",
        (uid(), m),
    ).fetchone()
    if tot_row is None:
        tot_row = get_db().execute(
            "SELECT amount_paise FROM budgets WHERE user_id=? AND category_id IS NULL ORDER BY month DESC LIMIT 1",
            (uid(),),
        ).fetchone()
    total_paise = int(tot_row["amount_paise"]) if tot_row else int(g.user["allowance_paise"])

    # Latest per-category limits at or before month `m`
    limits = {}
    for cat_name, meta in expense_cats.items():
        cid = meta["id"]
        r = get_db().execute(
            "SELECT amount_paise FROM budgets WHERE user_id=? AND category_id=? AND month <= ? "
            "ORDER BY month DESC LIMIT 1",
            (uid(), cid, m),
        ).fetchone()
        if r is None:
            r = get_db().execute(
                "SELECT amount_paise FROM budgets WHERE user_id=? AND category_id=? ORDER BY month DESC LIMIT 1",
                (uid(), cid),
            ).fetchone()
        limits[cat_name] = int(r["amount_paise"]) if r else defaults.get(cat_name, 0)
    return total_paise, limits


def ensure_month_budgets(db, user_id, month):
    """Materialize a month's budget snapshot from effective defaults if none exist for that month yet."""
    exists = db.execute(
        "SELECT 1 FROM budgets WHERE user_id=? AND month=? LIMIT 1", (user_id, month)
    ).fetchone()
    if exists:
        return
    total_paise, limits = budget_info(month)
    db.execute(
        "INSERT OR IGNORE INTO budgets(user_id, month, category_id, amount_paise) VALUES (?,?,NULL,?)",
        (user_id, month, total_paise),
    )
    for cat_name, meta in g.cats_by_type["expense"].items():
        db.execute(
            "INSERT OR IGNORE INTO budgets(user_id, month, category_id, amount_paise) VALUES (?,?,?,?)",
            (user_id, month, meta["id"], limits.get(cat_name, 0)),
        )


def budget_status_for_month(month=None):
    """Return total budget, total month spend, and per-category limit/spent in paise."""
    m = resolve_month(month)
    total_paise, limits = budget_info(m)
    spent_map = {c["name"]: c["value"] for c in cat_totals(m)}
    cats = {
        c: {"id": meta["id"], "limit_paise": limits.get(c, 0), "spent_paise": spent_map.get(c, 0)}
        for c, meta in g.cats_by_type["expense"].items()
    }
    return {
        "month": m,
        "total_paise": total_paise,
        "month_spent_paise": sum(spent_map.values()),
        "categories": cats,
    }


def student_tip(top, pct):
    if pct >= 100:
        return "You’ve crossed your monthly budget. Pause shopping and outings until your next allowance arrives."
    if pct >= 80:
        return "More than 80% of your budget is gone. Cook or carry food and use student passes to stretch the rest."
    return TIPS.get(top, "Move a little into savings on the day your allowance arrives. Even ₹200 adds up over a semester.")


def allowance_cycle_info(allowance_day=1):
    """Return days until next allowance and remaining cycle days in Asia/Kolkata."""
    t = ist_today()
    day = max(1, min(31, int(allowance_day or 1)))
    cur_payday = date(t.year, t.month, min(day, monthrange(t.year, t.month)[1]))
    ny, nm = (t.year + 1, 1) if t.month == 12 else (t.year, t.month + 1)
    next_month_payday = date(ny, nm, min(day, monthrange(ny, nm)[1]))

    if t < cur_payday:
        py, pm = (t.year - 1, 12) if t.month == 1 else (t.year, t.month - 1)
        cycle_start = date(py, pm, min(day, monthrange(py, pm)[1]))
        days_until = (cur_payday - t).days
        cycle_days_left = days_until
        next_date = cur_payday
    else:
        cycle_start = cur_payday
        next_date = next_month_payday
        days_until = 0
        if t != cur_payday:
            days_until = (next_month_payday - t).days
        cycle_days_left = (next_month_payday - t).days

    return {
        "allowance_day": day,
        "days_until": days_until,
        "cycle_days_left": max(1, cycle_days_left),
        "cycle_start": cycle_start.isoformat(),
        "is_today": t == cur_payday,
        "next_date_label": f"{next_date.day} {MONTHS[next_date.month - 1]}",
    }


def process_recurring_rules(user_id):
    """Auto-generate due recurring transactions for the current IST month with zero duplicates."""
    t = ist_today()
    cur_month = t.strftime("%Y-%m")
    days_in_m = monthrange(t.year, t.month)[1]
    db = get_db()
    due_rules = db.execute(
        "SELECT * FROM recurring_rules WHERE user_id=? AND active=1 AND last_generated_month != ?",
        (user_id, cur_month),
    ).fetchall()
    if not due_rules:
        return
    changed = False
    for rule in due_rules:
        due_day = min(int(rule["day_of_month"]), days_in_m)
        if t.day >= due_day:
            due_date = date(t.year, t.month, due_day).isoformat()
            cur = db.execute(
                "INSERT OR IGNORE INTO transactions("
                "user_id, category_id, type, amount_paise, date, note, recurring_rule_id, recurring_month"
                ") VALUES (?,?,?,?,?,?,?,?)",
                (user_id, rule["category_id"], rule["type"], rule["amount_paise"], due_date,
                 rule["note"] or "", rule["id"], cur_month),
            )
            db.execute(
                "UPDATE recurring_rules SET last_generated_month=? WHERE id=? AND user_id=?",
                (cur_month, rule["id"], user_id),
            )
            changed = True
    if changed:
        db.commit()


def serialize_tx(r, splits=None):
    out = {
        "id": r["id"],
        "user_id": r["user_id"],
        "category_id": r["category_id"],
        "category": r["category"],
        "type": r["type"],
        "amount_paise": int(r["amount_paise"]),
        "amount": paise_to_rupees_str(r["amount_paise"]),
        "date": r["date"],
        "note": r["note"] or "",
    }
    if splits is not None:
        out["splits"] = splits
    return out


def splits_by_tx_ids(tx_ids):
    if not tx_ids:
        return {}
    placeholders = ",".join("?" for _ in tx_ids)
    out = {tid: [] for tid in tx_ids}
    for r in rows(
        f"SELECT id, transaction_id, friend_name, share_paise, direction, settled "
        f"FROM splits WHERE user_id=? AND transaction_id IN ({placeholders}) ORDER BY id",
        [uid(), *tx_ids],
    ):
        out[r["transaction_id"]].append({
            "id": r["id"],
            "friend_name": r["friend_name"],
            "share_paise": int(r["share_paise"]),
            "share": paise_to_rupees_str(r["share_paise"]),
            "direction": r["direction"],
            "settled": bool(r["settled"]),
        })
    return out


def csrf_token():
    if "csrf" not in session:
        session["csrf"] = secrets.token_hex(16)
    return session["csrf"]


def check_csrf():
    expected = session.get("csrf")
    provided = request.headers.get("X-CSRF-Token") or request.form.get("csrf") or ""
    return bool(expected) and hmac.compare_digest(provided, expected)


app.jinja_env.filters.update(inr=inr, dshort=dshort, rupees=paise_to_rupees_str)
app.jinja_env.globals.update(csrf_token=csrf_token)


@app.before_request
def load_user():
    g.user = None
    g.cats_by_type = DEFAULT_CATEGORIES
    g.cats_by_id = {}
    if session.get("uid"):
        r = get_db().execute("SELECT * FROM users WHERE id=?", (session["uid"],)).fetchone()
        if r:
            g.user = dict(r)
            g.cats_by_type, g.cats_by_id = user_categories(g.user["id"])
            process_recurring_rules(g.user["id"])

    is_api = request.path.startswith("/api/")
    if request.method in ("POST", "PUT", "PATCH", "DELETE") and request.endpoint is not None:
        if not check_csrf():
            if is_api:
                return jsonify(error="Invalid or missing CSRF token. Please refresh the page."), 403
            abort(403)

    if g.user is None and request.endpoint not in PUBLIC and request.endpoint is not None:
        if is_api:
            return jsonify(error="Please log in again."), 401
        next_url = request.path + (("?" + request.query_string.decode("utf-8", "ignore")) if request.query_string else "")
        return redirect(url_for("login", next=next_url))
    if is_api and request.method in ("POST", "PUT") and request.content_length and not request.is_json:
        return jsonify(error="JSON required."), 400


@app.context_processor
def inject():
    u = g.get("user")
    cats = g.get("cats_by_type", DEFAULT_CATEGORIES)
    cfg = {"categories": cats, "today": ist_today().isoformat()}
    if u:
        cfg["theme"] = u.get("theme", "system")
        cfg["budgetStatus"] = budget_status_for_month()
    return {
        "nav": NAV,
        "user": u,
        "name": u["name"] if u else "",
        "CATEGORIES": cats,
        "cfg": cfg,
        "years": YEARS,
    }


# ---------- auth ----------
def safe_next():
    n = request.args.get("next", "").strip()
    if not n or "\\" in n:
        return url_for("dashboard")
    parsed = urlparse(n)
    if parsed.scheme or parsed.netloc or not n.startswith("/") or n.startswith("//"):
        return url_for("dashboard")
    return n


def start_user_session(user_id):
    session.clear()
    session["uid"] = user_id
    session["csrf"] = secrets.token_hex(16)
    session.permanent = True


@app.route("/login", methods=["GET", "POST"])
def login():
    if g.user:
        return redirect(url_for("dashboard"))
    error, email = None, ""
    if request.method == "POST":
        email = request.form.get("email", "").strip().lower()
        r = get_db().execute("SELECT * FROM users WHERE email=?", (email,)).fetchone()
        if r and check_password_hash(r["password_hash"], request.form.get("password", "")):
            start_user_session(r["id"])
            return redirect(safe_next())
        error = "Incorrect email or password."
    return render_template("login.html", error=error, email=email)


@app.route("/register", methods=["GET", "POST"])
def register():
    if g.user:
        return redirect(url_for("dashboard"))
    f, error = {"living": "hostel", "allowance": "5000", "sample": "1"}, None
    if request.method == "POST":
        f = request.form.to_dict()
        name = f.get("name", "").strip()[:40]
        email = f.get("email", "").strip().lower()
        pw = f.get("password", "")
        allowance_paise, al_err = parse_paise(f.get("allowance"), min_paise=MIN_ALLOWANCE_PAISE, max_paise=MAX_ALLOWANCE_PAISE)
        living, year = f.get("living", "hostel"), f.get("year", "")
        try:
            allowance_day = int(f.get("allowance_day") or 1)
        except ValueError:
            allowance_day = 0
        if not name:
            error = "Please enter your name."
        elif not EMAIL_RE.match(email):
            error = "Enter a valid email address."
        elif len(pw) < 8:
            error = "Use a password with at least 8 characters."
        elif al_err:
            error = "Enter your monthly allowance (₹100 to ₹10,00,000)."
        elif not 1 <= allowance_day <= 31:
            error = "Allowance day must be between 1 and 31."
        elif living not in SPLIT or year not in YEARS + [""]:
            error = "Please choose valid options."
        elif get_db().execute("SELECT 1 FROM users WHERE email=?", (email,)).fetchone():
            error = "An account with this email already exists. Try logging in."
        else:
            try:
                user_id = create_user(
                    get_db(), name, email, pw,
                    f.get("college", "").strip()[:60],
                    f.get("course", "").strip()[:60],
                    year, living, allowance_paise, bool(f.get("sample")), allowance_day,
                )
            except sqlite3.IntegrityError:
                error = "An account with this email already exists. Try logging in."
            else:
                start_user_session(user_id)
                return redirect(safe_next())
    return render_template("register.html", f=f, error=error)


@app.post("/logout")
def logout():
    session.clear()
    return redirect(url_for("login"))


# ---------- pages ----------
@app.route("/")
def dashboard():
    t = ist_today()
    prefix, a = t.strftime("%Y-%m"), sums()
    m, (total_paise, limits) = sums(prefix), budget_info(prefix)
    cats = cat_totals(prefix)
    spent_map = {c["name"]: c["value"] for c in cats}
    cycle = allowance_cycle_info(g.user.get("allowance_day", 1))
    days_left = cycle["cycle_days_left"]
    pct = int((Decimal(m["expense"]) * 100 / Decimal(total_paise)).quantize(Decimal("1"))) if total_paise else 0
    remaining = total_paise - m["expense"]
    cycle_spent = get_db().execute(
        "SELECT COALESCE(SUM(amount_paise),0) FROM transactions "
        "WHERE user_id=? AND type='expense' AND date>=? AND date<=?",
        (uid(), cycle["cycle_start"], t.isoformat()),
    ).fetchone()[0]
    cycle_remaining = int(g.user["allowance_paise"]) - int(cycle_spent)
    per_day = max(0, cycle_remaining // days_left)
    hour = ist_now().hour
    u = g.user

    # Build 80% warning and 100% exceeded alerts for the dashboard banner
    alerts = []
    if total_paise > 0:
        if m["expense"] > total_paise:
            alerts.append(f"Monthly budget exceeded by {inr(m['expense'] - total_paise)}.")
        elif pct >= 80:
            alerts.append(f"You have used {pct}% of your monthly budget ({inr(remaining)} left).")
    over_cats = [c for c, lim in limits.items() if lim > 0 and spent_map.get(c, 0) > lim]
    near_cats = [
        c for c, lim in limits.items()
        if lim > 0 and spent_map.get(c, 0) <= lim and (spent_map.get(c, 0) * 100 >= lim * 80)
    ]
    if over_cats:
        alerts.append(f"Over limit: {', '.join(over_cats)}.")
    if near_cats:
        alerts.append(f"Near limit (80%+): {', '.join(near_cats)}.")

    recent = rows(
        "SELECT t.*, c.name AS category FROM transactions t "
        "JOIN categories c ON c.id = t.category_id "
        "WHERE t.user_id=? ORDER BY t.date DESC, t.id DESC LIMIT 5",
        (uid(),),
    )
    presets = rows(
        "SELECT p.id, p.label, p.amount_paise, p.category_id, c.name AS category, c.icon, c.color "
        "FROM quick_presets p JOIN categories c ON c.id = p.category_id "
        "WHERE p.user_id=? ORDER BY p.sort_order, p.id",
        (uid(),),
    )
    user_goals = rows(
        "SELECT id, name, target_paise, saved_paise, deadline FROM goals WHERE user_id=? ORDER BY id DESC",
        (uid(),),
    )
    return render_template(
        "dashboard.html",
        page="dashboard",
        income=m["income"],
        expense=m["expense"],
        net_month=m["income"] - m["expense"],
        balance=a["income"] - a["expense"],
        total=total_paise,
        pct=pct,
        days_left=days_left,
        cycle=cycle,
        remaining=remaining,
        cycle_remaining=cycle_remaining,
        per_day=per_day,
        alerts=alerts,
        is_danger_alert=(m["expense"] > total_paise > 0 or bool(over_cats)),
        tip=student_tip(cats[0]["name"] if cats else "", pct),
        profile_line=" · ".join(x for x in (u["course"], u["year"], u["college"]) if x),
        greeting="Good morning" if hour < 12 else "Good afternoon" if hour < 17 else "Good evening",
        month_label=t.strftime("%B %Y"),
        recent=recent,
        presets=presets,
        goals=user_goals,
        data={"daily": daily(), "monthly": monthly(), "cats": cats},
    )


@app.route("/transactions")
def transactions():
    return render_template("transactions.html", page="transactions", data={})


@app.route("/analytics")
def analytics():
    t = ist_today()
    cur_month = t.strftime("%Y-%m")
    month = resolve_month(request.args.get("month"))
    y, m_num = int(month[:4]), int(month[5:7])
    days_in_m = monthrange(y, m_num)[1]
    denom_days = t.day if month == cur_month else days_in_m
    end_date = t if month == cur_month else date(y, m_num, days_in_m)

    m, cats = sums(month), cat_totals(month)
    saved = m["income"] - m["expense"]
    rate = int((Decimal(saved) * 100 / Decimal(m["income"])).quantize(Decimal("1"))) if m["income"] else 0
    summary = {
        "income": m["income"],
        "expense": m["expense"],
        "saved": saved,
        "rate": rate,
        "top": cats[0]["name"] if cats else "—",
        "avg": m["expense"] // max(1, denom_days),
    }
    return render_template(
        "analytics.html",
        page="analytics",
        month=month,
        prev_month=shift_month(month, -1),
        next_month=shift_month(month, 1),
        is_current_month=(month == cur_month),
        s=summary,
        cats=cats,
        month_label=f"{MONTHS[m_num - 1]} {y}",
        data={"weekly": weekly(8, end_date), "monthly": monthly(6, month), "cats": cats},
    )


@app.route("/budgets")
def budgets():
    month = resolve_month(request.args.get("month"))
    total_paise, limits = budget_info(month)
    spent = {c["name"]: c["value"] for c in cat_totals(month)}
    items = [
        {"name": c, "limit": limits[c], "spent": spent.get(c, 0), **meta}
        for c, meta in g.cats_by_type["expense"].items()
    ]
    allocated_paise = sum(limits.values())
    unallocated_paise = total_paise - allocated_paise
    y, m_num = int(month[:4]), int(month[5:7])
    month_label = f"{MONTHS[m_num - 1]} {y}"
    return render_template(
        "budgets.html",
        page="budgets",
        month=month,
        prev_month=shift_month(month, -1),
        next_month=shift_month(month, 1),
        total=total_paise,
        month_spent=sum(spent.values()),
        allocated_paise=allocated_paise,
        unallocated_paise=unallocated_paise,
        items=items,
        over=[i["name"] for i in items if i["spent"] > i["limit"]],
        month_label=month_label,
        data={},
    )


@app.route("/settings")
def settings():
    tx_count = get_db().execute("SELECT COUNT(*) FROM transactions WHERE user_id=?", (uid(),)).fetchone()[0]
    cats = rows(
        "SELECT c.id, c.name, c.type, c.icon, c.color, c.is_default, COUNT(t.id) AS tx_count "
        "FROM categories c LEFT JOIN transactions t ON t.category_id = c.id AND t.user_id = c.user_id "
        "WHERE c.user_id=? GROUP BY c.id ORDER BY c.type, c.sort_order, c.id",
        (uid(),),
    )
    return render_template("settings.html", page="settings", tx_count=tx_count, user_cats=cats, data={})


# ---------- JSON API ----------
def clean_tx(d):
    """Validate transaction payload on the server and resolve category belonging to current user."""
    if not isinstance(d, dict):
        return None, "Invalid request body."
    if "amount_paise" in d and "amount" not in d:
        try:
            raw_amount = Decimal(int(d["amount_paise"])) / Decimal(100)
        except (TypeError, ValueError):
            return None, "Enter a valid amount."
    else:
        raw_amount = d.get("amount")
    amount_paise, err = parse_paise(raw_amount, min_paise=1, max_paise=MAX_AMOUNT_PAISE)
    if err:
        return None, err

    tx_type = d.get("type")
    if tx_type not in ("income", "expense"):
        return None, "Choose income or expense."

    cat_name = d.get("category")
    cat_id = d.get("category_id")
    cat_meta = None
    if cat_id is not None:
        row = g.cats_by_id.get(int(cat_id)) if str(cat_id).isdigit() else None
        if row and row["type"] == tx_type:
            cat_meta = {"id": row["id"], "name": row["name"]}
    elif isinstance(cat_name, str) and cat_name in g.cats_by_type[tx_type]:
        cat_meta = {"id": g.cats_by_type[tx_type][cat_name]["id"], "name": cat_name}
    if not cat_meta:
        return None, "Choose a valid category from your account."

    day, date_err = parse_valid_date(d.get("date"))
    if date_err:
        return None, date_err

    raw_note = d.get("note")
    if raw_note is None:
        note = ""
    elif not isinstance(raw_note, str):
        return None, "Note must be text."
    else:
        note = raw_note.strip()
        if len(note) > MAX_NOTE_LEN:
            return None, f"Note must be {MAX_NOTE_LEN} characters or fewer."

    return {
        "type": tx_type,
        "amount_paise": amount_paise,
        "amount": paise_to_rupees_str(amount_paise),
        "category_id": cat_meta["id"],
        "category": cat_meta["name"],
        "date": day,
        "note": note,
    }, None


TX_SORT_SQL = {
    "date_desc": "t.date DESC, t.id DESC",
    "date_asc": "t.date ASC, t.id ASC",
    "amount_desc": "t.amount_paise DESC, t.date DESC, t.id DESC",
    "amount_asc": "t.amount_paise ASC, t.date DESC, t.id DESC",
}


def transaction_filter_sql():
    where = "FROM transactions t JOIN categories c ON c.id = t.category_id WHERE t.user_id=?"
    args = [uid()]
    q = request.args.get("q", "").strip()
    if q:
        where += " AND (t.note LIKE ? OR c.name LIKE ?)"
        args += [f"%{q}%", f"%{q}%"]
    if request.args.get("category"):
        where += " AND c.name = ?"
        args.append(request.args["category"])
    if request.args.get("type"):
        tx_type = request.args["type"]
        if tx_type not in ("income", "expense"):
            return jsonify(error="Invalid type filter."), 400
        where += " AND t.type = ?"
        args.append(tx_type)
    month = request.args.get("month", "").strip()
    if month:
        if not MONTH_RE.match(month):
            return None, None, "Month must be in YYYY-MM format."
        where += " AND substr(t.date,1,7) = ?"
        args.append(month)
    for key, op in (("from", ">="), ("to", "<=")):
        if request.args.get(key):
            day, err = parse_valid_date(request.args[key])
            if err:
                return None, None, f"Invalid {key} date filter."
            where += f" AND t.date {op} ?"
            args.append(day)
    return where, args, None


@app.get("/api/transactions")
def api_list():
    where, args, error = transaction_filter_sql()
    if error:
        return jsonify(error=error), 400

    sort_key = request.args.get("sort", "date_desc")
    if sort_key not in TX_SORT_SQL:
        return jsonify(error="Invalid sort option."), 400
    try:
        limit = min(100, max(1, int(request.args.get("limit", 25))))
        offset = max(0, int(request.args.get("offset", 0)))
    except ValueError:
        return jsonify(error="Invalid pagination parameters."), 400

    total = get_db().execute(f"SELECT COUNT(*) {where}", args).fetchone()[0]
    fetched = rows(
        f"SELECT t.*, c.name AS category {where} ORDER BY {TX_SORT_SQL[sort_key]} LIMIT ? OFFSET ?",
        args + [limit, offset],
    )
    s_map = splits_by_tx_ids([r["id"] for r in fetched])
    return jsonify(
        items=[serialize_tx(r, s_map.get(r["id"], [])) for r in fetched],
        total=int(total),
        has_more=(offset + len(fetched) < total),
    )


def csv_safe_cell(value):
    text = str(value or "")
    if text.lstrip().startswith(("=", "+", "-", "@", "\t", "\r")):
        return "'" + text
    return text


@app.get("/api/export.csv")
def api_export_csv():
    where, args, error = transaction_filter_sql()
    if error:
        return jsonify(error=error), 400
    fetched = rows(
        f"SELECT t.date, t.type, c.name AS category, t.amount_paise, t.note {where} "
        "ORDER BY t.date DESC, t.id DESC",
        args,
    )
    output = io.StringIO(newline="")
    writer = csv.writer(output)
    writer.writerow(("Date", "Type", "Category", "Amount (INR)", "Note"))
    for tx in fetched:
        writer.writerow((
            tx["date"],
            tx["type"],
            csv_safe_cell(tx["category"]),
            paise_to_rupees_str(tx["amount_paise"]),
            csv_safe_cell(tx["note"]),
        ))
    month = request.args.get("month", "").strip()
    filename = f"spendwise-transactions-{month}.csv" if month else "spendwise-transactions.csv"
    return Response(
        "\ufeff" + output.getvalue(),
        mimetype="text/csv",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


def clean_splits(raw_splits, tx_type, total_paise):
    if raw_splits is None:
        return None, None
    if not isinstance(raw_splits, list):
        return None, "Splits must be a list."
    if raw_splits and tx_type != "expense":
        return None, "Only expense transactions can be split with friends."
    cleaned = []
    sum_paise = 0
    for item in raw_splits:
        if not isinstance(item, dict):
            return None, "Invalid split entry."
        fname = (item.get("friend_name") or "").strip() if isinstance(item.get("friend_name"), str) else ""
        if not 1 <= len(fname) <= 30:
            return None, "Friend name must be 1 to 30 characters."
        direction = item.get("direction", "owed_to_me")
        if direction not in ("owed_to_me", "i_owe"):
            return None, "Invalid split direction."
        if "share_paise" in item and "share" not in item:
            try:
                raw_s = Decimal(int(item["share_paise"])) / Decimal(100)
            except (TypeError, ValueError):
                return None, "Invalid split amount."
        else:
            raw_s = item.get("share")
        share_p, s_err = parse_paise(raw_s, min_paise=1, max_paise=total_paise)
        if s_err:
            return None, f"Invalid split amount for {fname}."
        sum_paise += share_p
        cleaned.append((fname, share_p, direction, 1 if item.get("settled") else 0))
    if sum_paise > total_paise:
        return None, "Split shares cannot exceed the total transaction amount."
    return cleaned, None


@app.post("/api/transactions")
def api_create():
    payload = request.get_json(silent=True) or {}
    c, err = clean_tx(payload)
    if err:
        return jsonify(error=err), 400
    sp, sp_err = clean_splits(payload.get("splits"), c["type"], c["amount_paise"])
    if sp_err:
        return jsonify(error=sp_err), 400
    db = get_db()
    cur = db.execute(
        "INSERT INTO transactions(user_id,category_id,type,amount_paise,date,note) VALUES (?,?,?,?,?,?)",
        (uid(), c["category_id"], c["type"], c["amount_paise"], c["date"], c["note"]),
    )
    tx_id = cur.lastrowid
    if sp:
        db.executemany(
            "INSERT INTO splits(user_id,transaction_id,friend_name,share_paise,direction,settled) VALUES (?,?,?,?,?,?)",
            [(uid(), tx_id, fn, sh, dr, st) for fn, sh, dr, st in sp],
        )
    db.commit()
    return jsonify(id=tx_id, splits=splits_by_tx_ids([tx_id]).get(tx_id, []), **c), 201


@app.get("/api/transactions/<int:tid>")
def api_get_tx(tid):
    r = get_db().execute(
        "SELECT t.*, c.name AS category FROM transactions t "
        "JOIN categories c ON c.id = t.category_id WHERE t.id=? AND t.user_id=?",
        (tid, uid()),
    ).fetchone()
    if r is None:
        return jsonify(error="Transaction not found."), 404
    return jsonify(serialize_tx(dict(r), splits_by_tx_ids([tid]).get(tid, [])))


@app.put("/api/transactions/<int:tid>")
def api_update(tid):
    payload = request.get_json(silent=True) or {}
    c, err = clean_tx(payload)
    if err:
        return jsonify(error=err), 400
    sp, sp_err = clean_splits(payload.get("splits"), c["type"], c["amount_paise"])
    if sp_err:
        return jsonify(error=sp_err), 400
    db = get_db()
    cur = db.execute(
        "UPDATE transactions SET category_id=?, type=?, amount_paise=?, date=?, note=? WHERE id=? AND user_id=?",
        (c["category_id"], c["type"], c["amount_paise"], c["date"], c["note"], tid, uid()),
    )
    if cur.rowcount == 0:
        return jsonify(error="Transaction not found."), 404
    if sp is not None:
        db.execute("DELETE FROM splits WHERE user_id=? AND transaction_id=?", (uid(), tid))
        if sp:
            db.executemany(
                "INSERT INTO splits(user_id,transaction_id,friend_name,share_paise,direction,settled) VALUES (?,?,?,?,?,?)",
                [(uid(), tid, fn, sh, dr, st) for fn, sh, dr, st in sp],
            )
    db.commit()
    return jsonify(id=tid, splits=splits_by_tx_ids([tid]).get(tid, []), **c)


@app.delete("/api/transactions/<int:tid>")
def api_delete(tid):
    db = get_db()
    r = db.execute(
        "SELECT t.*, c.name AS category FROM transactions t "
        "JOIN categories c ON c.id = t.category_id WHERE t.id=? AND t.user_id=?",
        (tid, uid()),
    ).fetchone()
    if r is None:
        return jsonify(error="Transaction not found."), 404
    existing_splits = splits_by_tx_ids([tid]).get(tid, [])
    db.execute("DELETE FROM transactions WHERE id=? AND user_id=?", (tid, uid()))
    db.commit()
    return jsonify(serialize_tx(dict(r), existing_splits))


# ---------- Categories API ----------
@app.get("/api/categories")
def api_categories_list():
    items = rows(
        "SELECT c.id, c.name, c.type, c.icon, c.color, c.sort_order, c.is_default, COUNT(t.id) AS tx_count "
        "FROM categories c LEFT JOIN transactions t ON t.category_id = c.id AND t.user_id = c.user_id "
        "WHERE c.user_id=? GROUP BY c.id ORDER BY c.type, c.sort_order, c.id",
        (uid(),),
    )
    return jsonify(items=items)


@app.post("/api/categories")
def api_categories_create():
    d = request.get_json(silent=True) or {}
    tx_type = d.get("type")
    name = (d.get("name") or "").strip() if isinstance(d.get("name"), str) else ""
    icon = (d.get("icon") or "circle").strip()
    color = (d.get("color") or "#75568F").strip()
    if tx_type not in ("income", "expense"):
        return jsonify(error="Category type must be income or expense."), 400
    if not 1 <= len(name) <= 30:
        return jsonify(error="Category name must be 1 to 30 characters."), 400
    if not ICON_RE.match(icon):
        return jsonify(error="Invalid icon identifier."), 400
    if not HEX_COLOR_RE.match(color):
        return jsonify(error="Invalid hex colour."), 400
    db = get_db()
    try:
        cur = db.execute(
            "INSERT INTO categories(user_id, name, type, icon, color, sort_order, is_default) "
            "VALUES (?,?,?,?,?,100,0)",
            (uid(), name, tx_type, icon, color),
        )
        db.commit()
    except sqlite3.IntegrityError:
        return jsonify(error="A category with this name already exists."), 400
    return jsonify(id=cur.lastrowid, name=name, type=tx_type, icon=icon, color=color), 201


@app.get("/api/categories/<int:cid>")
def api_categories_get(cid):
    row = g.cats_by_id.get(cid)
    if not row:
        return jsonify(error="Category not found."), 404
    return jsonify(row)


@app.put("/api/categories/<int:cid>")
def api_categories_update(cid):
    d = request.get_json(silent=True) or {}
    row = g.cats_by_id.get(cid)
    if not row:
        return jsonify(error="Category not found."), 404
    name = (d.get("name") if "name" in d else row["name"])
    name = name.strip() if isinstance(name, str) else ""
    icon = (d.get("icon") if "icon" in d else row["icon"]).strip()
    color = (d.get("color") if "color" in d else row["color"]).strip()
    if not 1 <= len(name) <= 30:
        return jsonify(error="Category name must be 1 to 30 characters."), 400
    if not ICON_RE.match(icon):
        return jsonify(error="Invalid icon identifier."), 400
    if not HEX_COLOR_RE.match(color):
        return jsonify(error="Invalid hex colour."), 400
    db = get_db()
    try:
        db.execute(
            "UPDATE categories SET name=?, icon=?, color=? WHERE id=? AND user_id=?",
            (name, icon, color, cid, uid()),
        )
        db.commit()
    except sqlite3.IntegrityError:
        return jsonify(error="A category with this name already exists."), 400
    return jsonify(id=cid, name=name, type=row["type"], icon=icon, color=color)


@app.delete("/api/categories/<int:cid>")
def api_categories_delete(cid):
    row = g.cats_by_id.get(cid)
    if not row:
        return jsonify(error="Category not found."), 404
    same_type = [meta["id"] for meta in g.cats_by_type[row["type"]].values() if meta["id"] != cid]
    if not same_type:
        return jsonify(error=f"You must keep at least one {row['type']} category."), 400

    db = get_db()
    tx_count = db.execute(
        "SELECT COUNT(*) FROM transactions WHERE user_id=? AND category_id=?", (uid(), cid)
    ).fetchone()[0]
    rec_count = db.execute(
        "SELECT COUNT(*) FROM recurring_rules WHERE user_id=? AND category_id=?", (uid(), cid)
    ).fetchone()[0]

    body = request.get_json(silent=True) or {}
    reassign_raw = body.get("reassign_to") if "reassign_to" in body else request.args.get("reassign_to")
    fallback_name = "Other" if row["type"] == "expense" else "Other income"
    default_target = g.cats_by_type[row["type"]].get(fallback_name, {}).get("id")
    if default_target == cid or default_target is None:
        default_target = same_type[0]

    if tx_count > 0:
        if reassign_raw is None or str(reassign_raw).strip() == "":
            return jsonify(
                error=f"This category has {tx_count} transaction(s). Choose a category to reassign them to.",
                needs_reassign=True,
                tx_count=tx_count,
                default_target_id=default_target,
            ), 409
        if not str(reassign_raw).isdigit():
            return jsonify(error="Choose a valid target category."), 400
        target_id = int(reassign_raw)
        target = g.cats_by_id.get(target_id)
        if not target or target["type"] != row["type"] or target_id == cid:
            return jsonify(error="Target category must be a different category of the same type."), 400
        db.execute(
            "UPDATE transactions SET category_id=? WHERE user_id=? AND category_id=?",
            (target_id, uid(), cid),
        )
        if rec_count > 0:
            db.execute(
                "UPDATE recurring_rules SET category_id=? WHERE user_id=? AND category_id=?",
                (target_id, uid(), cid),
            )
    elif rec_count > 0:
        db.execute(
            "UPDATE recurring_rules SET category_id=? WHERE user_id=? AND category_id=?",
            (default_target, uid(), cid),
        )

    db.execute("DELETE FROM quick_presets WHERE user_id=? AND category_id=?", (uid(), cid))
    db.execute("DELETE FROM budgets WHERE user_id=? AND category_id=?", (uid(), cid))
    db.execute("DELETE FROM categories WHERE id=? AND user_id=?", (cid, uid()))
    db.commit()
    return jsonify(ok=True, reassigned=tx_count)


# ---------- Budgets API ----------
@app.get("/api/budgets/status")
def api_budgets_status():
    month = resolve_month(request.args.get("month"))
    return jsonify(budget_status_for_month(month))
@app.get("/api/budgets")
def api_budgets_get():
    month = resolve_month(request.args.get("month"))
    total_paise, limits = budget_info(month)
    return jsonify(
        month=month,
        total_paise=total_paise,
        total=paise_to_rupees_str(total_paise),
        limits={k: paise_to_rupees_str(v) for k, v in limits.items()},
        limits_paise=limits,
    )


@app.put("/api/budgets")
def api_budgets():
    d = request.get_json(silent=True) or {}
    month_raw = d.get("month")
    if month_raw is not None and not MONTH_RE.match(str(month_raw).strip()):
        return jsonify(error="Month must be in YYYY-MM format."), 400
    month = resolve_month(month_raw)

    updates_total = None
    if "total" in d:
        v, err = parse_paise(d["total"], min_paise=100, max_paise=MAX_AMOUNT_PAISE)
        if err:
            return jsonify(error="Budget must be at least ₹1."), 400
        updates_total = v

    updates_cats = {}
    expense_cats = g.cats_by_type["expense"]
    for cat, val in (d.get("limits") or {}).items():
        if cat not in expense_cats:
            return jsonify(error="Invalid category limit."), 400
        v, err = parse_paise(val, min_paise=0, max_paise=MAX_AMOUNT_PAISE)
        if err:
            return jsonify(error=f"Invalid limit for {cat}."), 400
        updates_cats[expense_cats[cat]["id"]] = v

    db = get_db()
    ensure_month_budgets(db, uid(), month)
    if updates_total is not None:
        db.execute(
            "INSERT INTO budgets(user_id, month, category_id, amount_paise) VALUES (?,?,NULL,?) "
            "ON CONFLICT(user_id, month) WHERE category_id IS NULL DO UPDATE SET amount_paise=excluded.amount_paise",
            (uid(), month, updates_total),
        )
    for cid, amt_p in updates_cats.items():
        db.execute(
            "INSERT INTO budgets(user_id, month, category_id, amount_paise) VALUES (?,?,?,?) "
            "ON CONFLICT(user_id, month, category_id) WHERE category_id IS NOT NULL "
            "DO UPDATE SET amount_paise=excluded.amount_paise",
            (uid(), month, cid, amt_p),
        )
    db.commit()
    return jsonify(ok=True, month=month)


# ---------- Profile, Password, Data & Import API ----------
@app.put("/api/profile")
def api_profile():
    d, db = request.get_json(silent=True) or {}, get_db()
    name = (d.get("name") or "").strip()[:40]
    allowance_paise, al_err = parse_paise(
        d.get("allowance"), min_paise=MIN_ALLOWANCE_PAISE, max_paise=MAX_ALLOWANCE_PAISE
    )
    try:
        allowance_day = int(d.get("allowance_day", g.user.get("allowance_day", 1)))
    except (TypeError, ValueError):
        allowance_day = 0
    if not name:
        return jsonify(error="Please enter your name."), 400
    if al_err:
        return jsonify(error="Enter your monthly allowance (₹100 to ₹10,00,000)."), 400
    if not 1 <= allowance_day <= 31:
        return jsonify(error="Allowance day must be between 1 and 31."), 400
    if d.get("living") not in SPLIT or d.get("year", "") not in YEARS + [""]:
        return jsonify(error="Please choose valid options."), 400

    cur_month = ist_today().strftime("%Y-%m")
    total_paise, _ = budget_info(cur_month)
    db.execute(
        "UPDATE users SET name=?, college=?, course=?, year=?, living=?, allowance_paise=?, allowance_day=? WHERE id=?",
        (name, (d.get("college") or "").strip()[:60], (d.get("course") or "").strip()[:60],
         d.get("year", ""), d["living"], allowance_paise, allowance_day, uid()),
    )
    if total_paise == g.user["allowance_paise"]:  # budget still matches old allowance: keep current month in sync
        ensure_month_budgets(db, uid(), cur_month)
        db.execute(
            "INSERT INTO budgets(user_id, month, category_id, amount_paise) VALUES (?,?,NULL,?) "
            "ON CONFLICT(user_id, month) WHERE category_id IS NULL DO UPDATE SET amount_paise=excluded.amount_paise",
            (uid(), cur_month, allowance_paise),
        )
    db.commit()
    return jsonify(ok=True)


@app.put("/api/theme")
def api_theme():
    d = request.get_json(silent=True) or {}
    theme = d.get("theme")
    if theme not in ("system", "light", "dark"):
        return jsonify(error="Theme must be system, light or dark."), 400
    get_db().execute("UPDATE users SET theme=? WHERE id=?", (theme, uid()))
    get_db().commit()
    return jsonify(theme=theme)


@app.post("/api/password")
def api_password():
    d = request.get_json(silent=True) or {}
    if not check_password_hash(g.user["password_hash"], d.get("current", "")):
        return jsonify(error="Current password is incorrect."), 400
    if len(d.get("new", "")) < 8:
        return jsonify(error="Use a new password with at least 8 characters."), 400
    db = get_db()
    db.execute("UPDATE users SET password_hash=? WHERE id=?", (generate_password_hash(d["new"]), uid()))
    db.commit()
    return jsonify(ok=True)


@app.post("/api/account/delete")
def api_account_delete():
    d = request.get_json(silent=True) or {}
    pw = d.get("password", "")
    if not pw or not check_password_hash(g.user["password_hash"], pw):
        return jsonify(error="Incorrect password. Your account was not deleted."), 400
    db = get_db()
    user_id = uid()
    # Delete child tables in safe FK order (transactions/recurring_rules reference categories with ON DELETE RESTRICT)
    db.execute("DELETE FROM splits WHERE user_id=?", (user_id,))
    db.execute("DELETE FROM goals WHERE user_id=?", (user_id,))
    db.execute("DELETE FROM quick_presets WHERE user_id=?", (user_id,))
    db.execute("DELETE FROM budgets WHERE user_id=?", (user_id,))
    db.execute("DELETE FROM transactions WHERE user_id=?", (user_id,))
    db.execute("DELETE FROM recurring_rules WHERE user_id=?", (user_id,))
    db.execute("DELETE FROM categories WHERE user_id=?", (user_id,))
    db.execute("DELETE FROM users WHERE id=?", (user_id,))
    db.commit()
    session.clear()
    return jsonify(ok=True, redirect=url_for("login"))


@app.post("/api/demo")
def api_demo():
    """Load sample student transactions only when the user's account has no transactions."""
    db = get_db()
    existing = db.execute("SELECT COUNT(*) FROM transactions WHERE user_id=?", (uid(),)).fetchone()[0]
    if existing > 0:
        return jsonify(error="Load demo data only works on an empty account. Clear transactions first if needed."), 400
    seed_sample(db, uid(), g.user["allowance_paise"], g.user["living"])
    db.commit()
    return jsonify(ok=True)


@app.post("/api/clear")
def api_clear():
    db = get_db()
    db.execute("DELETE FROM transactions WHERE user_id=?", (uid(),))
    db.commit()
    return jsonify(ok=True)


@app.post("/api/import")
def api_import():
    """One-time import of legacy browser/localStorage JSON transactions and optional budgets."""
    payload = request.get_json(silent=True)
    if isinstance(payload, list):
        raw_txs, raw_budgets = payload, None
    elif isinstance(payload, dict):
        raw_txs = payload.get("transactions")
        if raw_txs is None and isinstance(payload.get("items"), list):
            raw_txs = payload.get("items")
        raw_budgets = payload.get("budgets")
    else:
        return jsonify(error="Paste a JSON array of transactions or an object with a 'transactions' list."), 400

    if raw_txs is None:
        raw_txs = []
    if not isinstance(raw_txs, list):
        return jsonify(error="'transactions' must be a JSON list."), 400
    if len(raw_txs) > 5000:
        return jsonify(error="Import limit is 5,000 transactions at once."), 400

    # Case-insensitive lookup for mapping legacy category names to this user's DB categories
    cat_lookup = {
        t: {name.lower(): meta["id"] for name, meta in items.items()}
        for t, items in g.cats_by_type.items()
    }
    fallback_cat = {
        "expense": cat_lookup["expense"].get("other") or next(iter(cat_lookup["expense"].values())),
        "income": cat_lookup["income"].get("other income") or next(iter(cat_lookup["income"].values())),
    }

    rows_to_insert = []
    skipped = 0
    for item in raw_txs:
        if not isinstance(item, dict):
            skipped += 1
            continue
        tx_type = str(item.get("type", "expense")).strip().lower()
        if tx_type not in ("income", "expense"):
            skipped += 1
            continue
        amt_p, err = parse_paise(item.get("amount"), min_paise=1, max_paise=MAX_AMOUNT_PAISE)
        if err:
            skipped += 1
            continue
        day, d_err = parse_valid_date(str(item.get("date", ""))[:10])
        if d_err:
            skipped += 1
            continue
        cat_raw = str(item.get("category", "")).strip().lower()
        cid = cat_lookup[tx_type].get(cat_raw, fallback_cat[tx_type])
        note = str(item.get("note") or item.get("description") or "").strip()[:MAX_NOTE_LEN]
        rows_to_insert.append((uid(), cid, tx_type, amt_p, day, note))

    db = get_db()
    if rows_to_insert:
        db.executemany(
            "INSERT INTO transactions(user_id, category_id, type, amount_paise, date, note) VALUES (?,?,?,?,?,?)",
            rows_to_insert,
        )

    budgets_imported = 0
    if isinstance(raw_budgets, dict):
        cur_month = ist_today().strftime("%Y-%m")
        ensure_month_budgets(db, uid(), cur_month)
        total_raw = raw_budgets.get("total") or raw_budgets.get("_total")
        if total_raw is not None:
            tp, err = parse_paise(total_raw, min_paise=100, max_paise=MAX_AMOUNT_PAISE)
            if not err:
                db.execute(
                    "INSERT INTO budgets(user_id, month, category_id, amount_paise) VALUES (?,?,NULL,?) "
                    "ON CONFLICT(user_id, month) WHERE category_id IS NULL "
                    "DO UPDATE SET amount_paise=excluded.amount_paise",
                    (uid(), cur_month, tp),
                )
                budgets_imported += 1
        cat_limits = raw_budgets.get("limits") if isinstance(raw_budgets.get("limits"), dict) else raw_budgets
        for k, v in cat_limits.items():
            if k in ("total", "_total", "limits"):
                continue
            cid = cat_lookup["expense"].get(str(k).strip().lower())
            if cid is None:
                continue
            lp, err = parse_paise(v, min_paise=0, max_paise=MAX_AMOUNT_PAISE)
            if not err:
                db.execute(
                    "INSERT INTO budgets(user_id, month, category_id, amount_paise) VALUES (?,?,?,?) "
                    "ON CONFLICT(user_id, month, category_id) WHERE category_id IS NOT NULL "
                    "DO UPDATE SET amount_paise=excluded.amount_paise",
                    (uid(), cur_month, cid, lp),
                )
                budgets_imported += 1

    db.commit()
    return jsonify(
        imported=len(rows_to_insert),
        skipped=skipped,
        budgets_imported=budgets_imported,
        message=f"Imported {len(rows_to_insert)} transaction(s)" + (f" ({skipped} skipped)" if skipped else "") + ".",
    )


# ---------- Recurring Rules API ----------
def clean_recurring(d):
    tx_type = d.get("type")
    if tx_type not in ("income", "expense"):
        return None, "Choose income or expense."
    amt_p, err = parse_paise(d.get("amount"), min_paise=1, max_paise=MAX_AMOUNT_PAISE)
    if err:
        return None, err
    cat_name = d.get("category")
    cat_id = d.get("category_id")
    cat_meta = None
    if cat_id is not None and str(cat_id).isdigit():
        row = g.cats_by_id.get(int(cat_id))
        if row and row["type"] == tx_type:
            cat_meta = {"id": row["id"], "name": row["name"]}
    elif isinstance(cat_name, str) and cat_name in g.cats_by_type[tx_type]:
        cat_meta = {"id": g.cats_by_type[tx_type][cat_name]["id"], "name": cat_name}
    if not cat_meta:
        return None, "Choose a valid category."
    try:
        dom = int(d.get("day_of_month"))
    except (TypeError, ValueError):
        dom = 0
    if not 1 <= dom <= 31:
        return None, "Day of month must be between 1 and 31."
    note = (d.get("note") or "").strip() if isinstance(d.get("note"), str) else ""
    if len(note) > MAX_NOTE_LEN:
        return None, f"Note must be {MAX_NOTE_LEN} characters or fewer."
    return {
        "type": tx_type,
        "amount_paise": amt_p,
        "amount": paise_to_rupees_str(amt_p),
        "category_id": cat_meta["id"],
        "category": cat_meta["name"],
        "day_of_month": dom,
        "note": note,
    }, None


@app.get("/api/recurring")
def api_recurring_list():
    items = rows(
        "SELECT r.id, r.type, r.amount_paise, r.day_of_month, r.note, r.active, r.last_generated_month, "
        "r.category_id, c.name AS category, c.icon, c.color "
        "FROM recurring_rules r JOIN categories c ON c.id = r.category_id "
        "WHERE r.user_id=? ORDER BY r.active DESC, r.day_of_month, r.id",
        (uid(),),
    )
    for it in items:
        it["amount"] = paise_to_rupees_str(it["amount_paise"])
        it["active"] = bool(it["active"])
    return jsonify(items=items)


@app.post("/api/recurring")
def api_recurring_create():
    c, err = clean_recurring(request.get_json(silent=True) or {})
    if err:
        return jsonify(error=err), 400
    db = get_db()
    cur = db.execute(
        "INSERT INTO recurring_rules(user_id, category_id, type, amount_paise, day_of_month, note) "
        "VALUES (?,?,?,?,?,?)",
        (uid(), c["category_id"], c["type"], c["amount_paise"], c["day_of_month"], c["note"]),
    )
    db.commit()
    process_recurring_rules(uid())
    return jsonify(id=cur.lastrowid, active=True, **c), 201


@app.put("/api/recurring/<int:rid>")
def api_recurring_update(rid):
    d = request.get_json(silent=True) or {}
    db = get_db()
    existing = db.execute(
        "SELECT * FROM recurring_rules WHERE id=? AND user_id=?", (rid, uid())
    ).fetchone()
    if not existing:
        return jsonify(error="Recurring rule not found."), 404
    if set(d.keys()) == {"active"}:
        active = 1 if d["active"] else 0
        db.execute("UPDATE recurring_rules SET active=? WHERE id=? AND user_id=?", (active, rid, uid()))
        db.commit()
        if active:
            process_recurring_rules(uid())
        return jsonify(id=rid, active=bool(active))

    c, err = clean_recurring(d)
    if err:
        return jsonify(error=err), 400
    active = 1 if d.get("active", existing["active"]) else 0
    db.execute(
        "UPDATE recurring_rules SET category_id=?, type=?, amount_paise=?, day_of_month=?, note=?, active=? "
        "WHERE id=? AND user_id=?",
        (c["category_id"], c["type"], c["amount_paise"], c["day_of_month"], c["note"], active, rid, uid()),
    )
    db.commit()
    return jsonify(id=rid, active=bool(active), **c)


@app.delete("/api/recurring/<int:rid>")
def api_recurring_delete(rid):
    db = get_db()
    cur = db.execute("DELETE FROM recurring_rules WHERE id=? AND user_id=?", (rid, uid()))
    db.commit()
    if cur.rowcount == 0:
        return jsonify(error="Recurring rule not found."), 404
    return jsonify(ok=True)


# ---------- Savings Goals API ----------
@app.get("/api/goals")
def api_goals_list():
    items = rows("SELECT id, name, target_paise, saved_paise, deadline FROM goals WHERE user_id=? ORDER BY id DESC", (uid(),))
    for g_item in items:
        g_item["target"] = paise_to_rupees_str(g_item["target_paise"])
        g_item["saved"] = paise_to_rupees_str(g_item["saved_paise"])
    return jsonify(items=items)


@app.post("/api/goals")
def api_goals_create():
    d = request.get_json(silent=True) or {}
    name = (d.get("name") or "").strip() if isinstance(d.get("name"), str) else ""
    if not 1 <= len(name) <= 40:
        return jsonify(error="Goal name must be 1 to 40 characters."), 400
    target_p, err = parse_paise(d.get("target"), min_paise=100, max_paise=MAX_AMOUNT_PAISE)
    if err:
        return jsonify(error="Target amount must be at least ₹1."), 400
    saved_p = 0
    if d.get("saved") not in (None, ""):
        saved_p, s_err = parse_paise(d.get("saved"), min_paise=0, max_paise=MAX_AMOUNT_PAISE)
        if s_err:
            return jsonify(error="Invalid starting saved amount."), 400
    deadline = ""
    if d.get("deadline"):
        deadline, d_err = parse_valid_date(str(d["deadline"]))
        if d_err:
            return jsonify(error="Enter a valid deadline date."), 400
    db = get_db()
    cur = db.execute(
        "INSERT INTO goals(user_id, name, target_paise, saved_paise, deadline) VALUES (?,?,?,?,?)",
        (uid(), name, target_p, saved_p, deadline),
    )
    db.commit()
    return jsonify(id=cur.lastrowid, name=name, target_paise=target_p, saved_paise=saved_p, deadline=deadline), 201


@app.post("/api/goals/<int:gid>/contribute")
def api_goals_contribute(gid):
    d = request.get_json(silent=True) or {}
    amt_p, err = parse_paise(d.get("amount"), min_paise=1, max_paise=MAX_AMOUNT_PAISE)
    if err:
        return jsonify(error=err), 400
    db = get_db()
    cur = db.execute(
        "UPDATE goals SET saved_paise = MIN(?, saved_paise + ?) WHERE id=? AND user_id=?",
        (MAX_AMOUNT_PAISE, amt_p, gid, uid()),
    )
    db.commit()
    if cur.rowcount == 0:
        return jsonify(error="Goal not found."), 404
    row = dict(db.execute("SELECT id, name, target_paise, saved_paise, deadline FROM goals WHERE id=?", (gid,)).fetchone())
    return jsonify(row)


@app.delete("/api/goals/<int:gid>")
def api_goals_delete(gid):
    db = get_db()
    cur = db.execute("DELETE FROM goals WHERE id=? AND user_id=?", (gid, uid()))
    db.commit()
    if cur.rowcount == 0:
        return jsonify(error="Goal not found."), 404
    return jsonify(ok=True)


# ---------- Friend Splits API ----------
@app.get("/api/splits")
def api_splits_list():
    items = rows(
        "SELECT s.id, s.transaction_id, s.friend_name, s.share_paise, s.direction, s.settled, s.settled_at, "
        "t.date, t.note, t.amount_paise AS tx_amount_paise, c.name AS category "
        "FROM splits s JOIN transactions t ON t.id = s.transaction_id "
        "JOIN categories c ON c.id = t.category_id "
        "WHERE s.user_id=? ORDER BY s.settled ASC, t.date DESC, s.id DESC",
        (uid(),),
    )
    balances = {}
    for it in items:
        it["share"] = paise_to_rupees_str(it["share_paise"])
        it["settled"] = bool(it["settled"])
        if not it["settled"]:
            key = it["friend_name"]
            balances.setdefault(key, 0)
            balances[key] += int(it["share_paise"]) if it["direction"] == "owed_to_me" else -int(it["share_paise"])
    summary = [{"friend_name": k, "net_paise": v} for k, v in sorted(balances.items()) if v != 0]
    return jsonify(items=items, summary=summary)


@app.post("/api/splits/<int:sid>/settle")
def api_splits_settle(sid):
    d = request.get_json(silent=True) or {}
    settled = 1 if d.get("settled", True) else 0
    settled_at = ist_today().isoformat() if settled else None
    db = get_db()
    cur = db.execute(
        "UPDATE splits SET settled=?, settled_at=? WHERE id=? AND user_id=?",
        (settled, settled_at, sid, uid()),
    )
    db.commit()
    if cur.rowcount == 0:
        return jsonify(error="Split not found."), 404
    return jsonify(id=sid, settled=bool(settled), settled_at=settled_at)


@app.delete("/api/splits/<int:sid>")
def api_splits_delete(sid):
    db = get_db()
    cur = db.execute("DELETE FROM splits WHERE id=? AND user_id=?", (sid, uid()))
    db.commit()
    if cur.rowcount == 0:
        return jsonify(error="Split not found."), 404
    return jsonify(ok=True)


# ---------- Quick-Add Presets API ----------
@app.get("/api/presets")
def api_presets_list():
    items = rows(
        "SELECT p.id, p.label, p.amount_paise, p.category_id, c.name AS category, c.icon, c.color "
        "FROM quick_presets p JOIN categories c ON c.id = p.category_id "
        "WHERE p.user_id=? ORDER BY p.sort_order, p.id",
        (uid(),),
    )
    for it in items:
        it["amount"] = paise_to_rupees_str(it["amount_paise"])
    return jsonify(items=items)


def clean_preset(d):
    label = (d.get("label") or "").strip() if isinstance(d.get("label"), str) else ""
    if not 1 <= len(label) <= 24:
        return None, "Preset label must be 1 to 24 characters."
    amt_p, err = parse_paise(d.get("amount"), min_paise=1, max_paise=MAX_AMOUNT_PAISE)
    if err:
        return None, err
    cat_name = d.get("category")
    cat_id = d.get("category_id")
    cat_meta = None
    if cat_id is not None and str(cat_id).isdigit():
        row = g.cats_by_id.get(int(cat_id))
        if row and row["type"] == "expense":
            cat_meta = {"id": row["id"], "name": row["name"]}
    elif isinstance(cat_name, str) and cat_name in g.cats_by_type["expense"]:
        cat_meta = {"id": g.cats_by_type["expense"][cat_name]["id"], "name": cat_name}
    if not cat_meta:
        return None, "Choose a valid expense category."
    return {"label": label, "amount_paise": amt_p, "amount": paise_to_rupees_str(amt_p),
            "category_id": cat_meta["id"], "category": cat_meta["name"]}, None


@app.post("/api/presets")
def api_presets_create():
    c, err = clean_preset(request.get_json(silent=True) or {})
    if err:
        return jsonify(error=err), 400
    db = get_db()
    cur = db.execute(
        "INSERT INTO quick_presets(user_id, label, category_id, amount_paise, sort_order) VALUES (?,?,?,?,100)",
        (uid(), c["label"], c["category_id"], c["amount_paise"]),
    )
    db.commit()
    return jsonify(id=cur.lastrowid, **c), 201


@app.put("/api/presets/<int:pid>")
def api_presets_update(pid):
    c, err = clean_preset(request.get_json(silent=True) or {})
    if err:
        return jsonify(error=err), 400
    db = get_db()
    cur = db.execute(
        "UPDATE quick_presets SET label=?, category_id=?, amount_paise=? WHERE id=? AND user_id=?",
        (c["label"], c["category_id"], c["amount_paise"], pid, uid()),
    )
    db.commit()
    if cur.rowcount == 0:
        return jsonify(error="Preset not found."), 404
    return jsonify(id=pid, **c)


@app.delete("/api/presets/<int:pid>")
def api_presets_delete(pid):
    db = get_db()
    cur = db.execute("DELETE FROM quick_presets WHERE id=? AND user_id=?", (pid, uid()))
    db.commit()
    if cur.rowcount == 0:
        return jsonify(error="Preset not found."), 404
    return jsonify(ok=True)


init_db()

if __name__ == "__main__":
    debug = not IS_PROD and os.environ.get("FLASK_DEBUG", "").lower() in ("1", "true", "yes")
    app.run(debug=debug)
