import sqlite3
from pathlib import Path

DB_PATH = Path(__file__).resolve().parent.parent / "budget.db"


def get_conn():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    with get_conn() as conn:
        conn.execute(
            """CREATE TABLE IF NOT EXISTS expenses (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                amount REAL NOT NULL,
                purpose TEXT NOT NULL,
                spent_on TEXT NOT NULL  -- YYYY-MM-DD
            )"""
        )
        cols = [r["name"] for r in conn.execute("PRAGMA table_info(expenses)")]
        if "currency" not in cols:
            conn.execute("ALTER TABLE expenses ADD COLUMN currency TEXT NOT NULL DEFAULT 'TZS'")
        if "amount_tzs" not in cols:
            conn.execute("ALTER TABLE expenses ADD COLUMN amount_tzs REAL")
            conn.execute("UPDATE expenses SET amount_tzs = amount")
        conn.execute(
            "CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value REAL)"
        )
