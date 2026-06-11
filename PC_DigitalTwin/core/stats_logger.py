"""
Statistics Logger — SQLite persistent event storage (E4 extension).
"""

import os
import sqlite3
from datetime import datetime


class StatsLogger:
    """Persistent event logger using SQLite for E4 data visualization."""

    def __init__(self, db_path=None):
        if db_path is None:
            db_path = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                   "..", "s800_stats.db")
        self._db_path = os.path.abspath(db_path)
        self._init_db()

    def _init_db(self):
        with sqlite3.connect(self._db_path) as conn:
            conn.execute("""CREATE TABLE IF NOT EXISTS events (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                ts TEXT NOT NULL,
                type TEXT NOT NULL,
                category TEXT,
                data TEXT
            )""")
            conn.commit()

    def log(self, event_type, category=None, data=""):
        ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        try:
            with sqlite3.connect(self._db_path) as conn:
                conn.execute(
                    "INSERT INTO events (ts, type, category, data) VALUES (?,?,?,?)",
                    (ts, event_type, category or "", str(data))
                )
                conn.commit()
        except Exception:
            pass

    def get_counts(self):
        try:
            with sqlite3.connect(self._db_path) as conn:
                rows = conn.execute(
                    "SELECT type, COUNT(*) as cnt FROM events GROUP BY type ORDER BY cnt DESC"
                ).fetchall()
            return dict(rows)
        except Exception:
            return {}

    def get_alarm_hours(self):
        try:
            with sqlite3.connect(self._db_path) as conn:
                rows = conn.execute(
                    "SELECT CAST(substr(ts,12,2) AS INTEGER) as hr, COUNT(*) "
                    "FROM events WHERE type='alarm' GROUP BY hr ORDER BY hr"
                ).fetchall()
            return [(int(h), c) for h, c in rows if h is not None]
        except Exception:
            return []

    def get_daily_counts(self, days=7):
        try:
            with sqlite3.connect(self._db_path) as conn:
                rows = conn.execute(
                    "SELECT substr(ts,1,10) as day, type, COUNT(*) "
                    "FROM events WHERE ts >= date('now', ?) "
                    "GROUP BY day, type ORDER BY day, type",
                    (f"-{days} days",)
                ).fetchall()
            return rows
        except Exception:
            return []

    def get_recent(self, limit=100):
        try:
            with sqlite3.connect(self._db_path) as conn:
                rows = conn.execute(
                    "SELECT ts, type, category, data FROM events "
                    "ORDER BY id DESC LIMIT ?", (limit,)
                ).fetchall()
            return rows
        except Exception:
            return []

    def export_csv(self, path):
        import csv
        with sqlite3.connect(self._db_path) as conn:
            rows = conn.execute(
                "SELECT ts, type, category, data FROM events ORDER BY id"
            ).fetchall()
        with open(path, 'w', newline='', encoding='utf-8') as f:
            w = csv.writer(f)
            w.writerow(['Timestamp', 'Type', 'Category', 'Data'])
            w.writerows(rows)
        return len(rows)
