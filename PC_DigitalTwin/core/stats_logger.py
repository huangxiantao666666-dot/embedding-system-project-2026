"""
Statistics Logger — SQLite + CSV dual persistence for §28 data visualization.
"""

import csv
import os
import sqlite3
from datetime import datetime


class StatsLogger:
    """Persistent event logger using SQLite + CSV for §28 data visualization."""

    def __init__(self, db_path=None):
        if db_path is None:
            base = os.path.dirname(os.path.abspath(__file__))
            db_path = os.path.join(base, "..", "s800_stats.db")
            self._csv_path = os.path.join(base, "..", "events.csv")
        else:
            self._csv_path = os.path.join(os.path.dirname(db_path), "events.csv")
        self._db_path = os.path.abspath(db_path)
        self._csv_path = os.path.abspath(self._csv_path)
        self._init_db()
        self._init_csv()

    def _init_db(self):
        with sqlite3.connect(self._db_path) as conn:
            conn.execute("""CREATE TABLE IF NOT EXISTS events (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                ts TEXT NOT NULL,
                type TEXT NOT NULL,
                category TEXT,
                data TEXT,
                delta_ms INTEGER
            )""")
            # Migration: add delta_ms column if upgrading from old schema
            cols = [r[1] for r in conn.execute("PRAGMA table_info(events)").fetchall()]
            if 'delta_ms' not in cols:
                conn.execute("ALTER TABLE events ADD COLUMN delta_ms INTEGER")
            conn.commit()

    def _init_csv(self):
        if not os.path.exists(self._csv_path):
            with open(self._csv_path, 'w', newline='', encoding='utf-8-sig') as f:
                w = csv.writer(f)
                w.writerow(['Timestamp', 'Type', 'Category', 'Data', 'Delta_ms'])

    def log(self, event_type, category=None, data="", delta_ms=None):
        ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        try:
            with sqlite3.connect(self._db_path) as conn:
                conn.execute(
                    "INSERT INTO events (ts, type, category, data, delta_ms) "
                    "VALUES (?,?,?,?,?)",
                    (ts, event_type, category or "", str(data), delta_ms)
                )
                conn.commit()
        except Exception:
            pass
        try:
            with open(self._csv_path, 'a', newline='', encoding='utf-8-sig') as f:
                w = csv.writer(f)
                w.writerow([ts, event_type, category or "", str(data),
                            str(delta_ms) if delta_ms is not None else ""])
        except Exception:
            pass

    def clear(self):
        """Delete all event records from DB and CSV."""
        try:
            with sqlite3.connect(self._db_path) as conn:
                conn.execute("DELETE FROM events")
                conn.commit()
        except Exception:
            pass
        try:
            with open(self._csv_path, 'w', newline='', encoding='utf-8-sig') as f:
                w = csv.writer(f)
                w.writerow(['Timestamp', 'Type', 'Category', 'Data', 'Delta_ms'])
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

    def get_ntp_deltas(self):
        """Return NTP sync records: (ts, server, delta_ms)."""
        try:
            with sqlite3.connect(self._db_path) as conn:
                rows = conn.execute(
                    "SELECT ts, category, COALESCE(delta_ms, 0) FROM events "
                    "WHERE type='timesync' AND category!='local_fallback' "
                    "ORDER BY ts"
                ).fetchall()
            return [(ts, cat, d) for ts, cat, d in rows]
        except Exception:
            return []

    def get_key_counts(self):
        """Return key press counts: [(key_name, count), ...]."""
        try:
            with sqlite3.connect(self._db_path) as conn:
                rows = conn.execute(
                    "SELECT category, COUNT(*) FROM events WHERE type='key' "
                    "GROUP BY category ORDER BY COUNT(*) DESC"
                ).fetchall()
            return [(cat, cnt) for cat, cnt in rows if cat]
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
        with sqlite3.connect(self._db_path) as conn:
            rows = conn.execute(
                "SELECT ts, type, category, data, delta_ms FROM events ORDER BY id"
            ).fetchall()
        with open(path, 'w', newline='', encoding='utf-8-sig') as f:
            w = csv.writer(f)
            w.writerow(['Timestamp', 'Type', 'Category', 'Data', 'Delta_ms'])
            w.writerows(rows)
        return len(rows)
