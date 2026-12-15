"""SQLite storage: products, scripts, videos."""
from __future__ import annotations

import json
import sqlite3
import threading
import time
from pathlib import Path

_lock = threading.Lock()
_path: Path | None = None

SCHEMA = """
CREATE TABLE IF NOT EXISTS products (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  name TEXT NOT NULL,
  platform TEXT DEFAULT '',       -- tiktok | shopee | lainnya
  link TEXT DEFAULT '',           -- your affiliate link (or product page)
  price INTEGER DEFAULT 0,        -- rupiah
  commission REAL DEFAULT 0,      -- percent
  rating REAL DEFAULT 0,
  sold INTEGER DEFAULT 0,
  category TEXT DEFAULT '',
  shop TEXT DEFAULT '',
  image TEXT DEFAULT '',
  notes TEXT DEFAULT '',          -- what you know about it: benefits, drawbacks, your experience
  status TEXT DEFAULT 'ide',      -- ide | dibeli | aktif | stop
  source TEXT DEFAULT 'manual',
  created REAL
);
CREATE TABLE IF NOT EXISTS scripts (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  product_id INTEGER,
  angle TEXT DEFAULT '',
  hook TEXT DEFAULT '',
  hooks TEXT DEFAULT '[]',        -- alternative hooks to test
  body TEXT DEFAULT '',
  cta TEXT DEFAULT '',
  caption TEXT DEFAULT '',
  shots TEXT DEFAULT '',
  engine TEXT DEFAULT '',
  warnings TEXT DEFAULT '[]',
  created REAL
);
CREATE TABLE IF NOT EXISTS videos (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  product_id INTEGER,
  script_id INTEGER,
  kind TEXT DEFAULT 'rekaman',    -- rekaman (own footage) | higgsfield | gratis (full AI)
  auto INTEGER DEFAULT 0,         -- made by Autopilot
  hook TEXT DEFAULT '',           -- hook used in this video (hook test), '' = the script's hook
  status TEXT DEFAULT 'antri',    -- antri | proses | siap | gagal | diposting
  stage TEXT DEFAULT '',
  error TEXT DEFAULT '',
  path TEXT DEFAULT '',
  folder TEXT DEFAULT '',
  posted TEXT DEFAULT '[]',       -- platforms already posted to
  views INTEGER DEFAULT 0,
  orders INTEGER DEFAULT 0,
  earned INTEGER DEFAULT 0,
  created REAL
);
"""


def init(data_dir: Path) -> None:
    global _path
    _path = Path(data_dir) / "afiliasi.db"
    with _conn() as c:
        c.executescript(SCHEMA)
        for table, col, ddl in (("videos", "kind", "TEXT DEFAULT 'rekaman'"), ("videos", "auto", "INTEGER DEFAULT 0"),
                                ("scripts", "hooks", "TEXT DEFAULT '[]'"), ("videos", "hook", "TEXT DEFAULT ''")):
            try:
                c.execute(f"ALTER TABLE {table} ADD COLUMN {col} {ddl}")
            except sqlite3.OperationalError:
                pass
        # a video that was being made when the app was closed will never finish
        c.execute("UPDATE videos SET status='gagal', error='Aplikasi ditutup saat proses' WHERE status IN ('antri','proses')")


def _conn() -> sqlite3.Connection:
    c = sqlite3.connect(_path, timeout=30)
    c.row_factory = sqlite3.Row
    return c


def q(sql: str, args: tuple = ()) -> list[dict]:
    with _lock, _conn() as c:
        return [dict(r) for r in c.execute(sql, args).fetchall()]


def one(sql: str, args: tuple = ()) -> dict | None:
    r = q(sql, args)
    return r[0] if r else None


def run(sql: str, args: tuple = ()) -> int:
    with _lock, _conn() as c:
        cur = c.execute(sql, args)
        return cur.lastrowid


def insert(table: str, row: dict) -> int:
    row = {**row, "created": time.time()}
    for k, v in row.items():
        if isinstance(v, (list, dict)):
            row[k] = json.dumps(v, ensure_ascii=False)
    cols = ",".join(row)
    return run(f"INSERT INTO {table} ({cols}) VALUES ({','.join('?' * len(row))})", tuple(row.values()))


def update(table: str, id_: int, **fields) -> None:
    for k, v in fields.items():
        if isinstance(v, (list, dict)):
            fields[k] = json.dumps(v, ensure_ascii=False)
    sets = ",".join(f"{k}=?" for k in fields)
    run(f"UPDATE {table} SET {sets} WHERE id=?", (*fields.values(), id_))
