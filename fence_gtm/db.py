"""Local SQLite store shared by the lead-gen agent and the sales agent.

Single file, stdlib-only (sqlite3), JSON columns for structured payloads.
This is the system of record: lead-gen writes leads here, the sales agent
reads them, and memory / knowledge / conversations / photos all live here so
they persist and are recalled across sessions.
"""
from __future__ import annotations

import json
import os
import sqlite3
import time
from typing import Any, Dict, List, Optional

SCHEMA = """
CREATE TABLE IF NOT EXISTS leads(
  id TEXT PRIMARY KEY,
  name TEXT, phone TEXT, email TEXT, location TEXT,
  property_type TEXT, linear_feet REAL, material TEXT, terrain TEXT,
  budget_band TEXT, has_hoa INTEGER, has_gate INTEGER, photos INTEGER,
  objection TEXT, source TEXT, stage TEXT, segment TEXT,
  quote_low REAL, quote_high REAL,
  created_at REAL, updated_at REAL,
  notes TEXT
);
CREATE TABLE IF NOT EXISTS actions(
  id TEXT PRIMARY KEY, lead_id TEXT, type TEXT, channel TEXT, angle TEXT,
  message TEXT, reasoning TEXT, decision_trace TEXT, expected_effect TEXT,
  status TEXT, rationale TEXT, outcome_result TEXT, outcome_ts REAL, cost REAL,
  created_at REAL
);
CREATE TABLE IF NOT EXISTS activity(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  ts REAL, actor TEXT, kind TEXT, lead_id TEXT, action_id TEXT,
  detail TEXT, payload TEXT
);
CREATE TABLE IF NOT EXISTS playbook(
  id INTEGER PRIMARY KEY CHECK (id = 1),
  channel_stats TEXT, angle_stats TEXT,
  global_success INTEGER, global_failure INTEGER, notes TEXT
);
CREATE TABLE IF NOT EXISTS directives(
  id TEXT PRIMARY KEY, segment TEXT, field TEXT, value TEXT,
  rationale TEXT, source TEXT, ts REAL
);
CREATE TABLE IF NOT EXISTS knowledge(
  key TEXT PRIMARY KEY, value TEXT, ts REAL
);
CREATE TABLE IF NOT EXISTS conversations(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  lead_id TEXT, role TEXT, kind TEXT, text TEXT, ts REAL
);
CREATE TABLE IF NOT EXISTS photos(
  id TEXT PRIMARY KEY, lead_id TEXT, name TEXT, data_b64 TEXT, note TEXT, ts REAL
);
CREATE INDEX IF NOT EXISTS ix_actions_lead ON actions(lead_id);
CREATE INDEX IF NOT EXISTS ix_activity_ts ON activity(ts);
CREATE INDEX IF NOT EXISTS ix_conv_lead ON conversations(lead_id);
CREATE INDEX IF NOT EXISTS ix_photos_lead ON photos(lead_id);
"""


def _j(value: Any) -> Optional[str]:
    return None if value is None else json.dumps(value)


def _load(raw: Optional[str], default: Any) -> Any:
    if raw is None or raw == "":
        return default
    try:
        return json.loads(raw)
    except Exception:
        return default


class Store:
    def __init__(self, path: str) -> None:
        self.path = path
        parent = os.path.dirname(os.path.abspath(path))
        if parent:
            os.makedirs(parent, exist_ok=True)
        self.conn = sqlite3.connect(path, check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA journal_mode=WAL")
        self.conn.execute("PRAGMA foreign_keys=ON")
        self.conn.executescript(SCHEMA)
        self.conn.commit()

    # ---------------- low-level ----------------
    def execute(self, sql: str, params: tuple = ()) -> sqlite3.Cursor:
        cur = self.conn.execute(sql, params)
        self.conn.commit()
        return cur

    def query(self, sql: str, params: tuple = ()) -> List[Dict[str, Any]]:
        rows = self.conn.execute(sql, params).fetchall()
        return [dict(r) for r in rows]

    def one(self, sql: str, params: tuple = ()) -> Optional[Dict[str, Any]]:
        row = self.conn.execute(sql, params).fetchone()
        return dict(row) if row else None

    def close(self) -> None:
        self.conn.commit()
        self.conn.close()

    # ---------------- leads ----------------
    def upsert_lead(self, d: Dict[str, Any]) -> None:
        d.setdefault("created_at", time.time())
        d["updated_at"] = time.time()
        d["has_hoa"] = 1 if d.get("has_hoa") else 0
        d["has_gate"] = 1 if d.get("has_gate") else 0
        d["photos"] = 1 if d.get("photos") else 0
        if d.get("notes") is not None and not isinstance(d.get("notes"), str):
            d["notes"] = _j(d["notes"])
        cols = [
            "id", "name", "phone", "email", "location", "property_type",
            "linear_feet", "material", "terrain", "budget_band", "has_hoa",
            "has_gate", "photos", "objection", "source", "stage", "segment",
            "quote_low", "quote_high", "created_at", "updated_at", "notes",
        ]
        existing = self.one("SELECT id FROM leads WHERE id=?", (d["id"],))
        if existing:
            sets = ", ".join("{}=?".format(c) for c in cols if c != "id")
            vals = [d.get(c) for c in cols if c != "id"]
            self.execute("UPDATE leads SET {} WHERE id=?".format(sets), tuple(vals + [d["id"]]))
        else:
            ph = ", ".join("?" for _ in cols)
            self.execute(
                "INSERT INTO leads ({}) VALUES ({})".format(", ".join(cols), ph),
                tuple(d.get(c) for c in cols),
            )

    def get_lead(self, lead_id: str) -> Optional[Dict[str, Any]]:
        row = self.one("SELECT * FROM leads WHERE id=?", (lead_id,))
        return _decode_lead(row)

    def all_leads(self) -> List[Dict[str, Any]]:
        rows = self.query("SELECT * FROM leads ORDER BY created_at DESC")
        return [_decode_lead(r) for r in rows]

    def delete_lead(self, lead_id: str) -> None:
        self.execute("DELETE FROM leads WHERE id=?", (lead_id,))

    # ---------------- actions ----------------
    def upsert_action(self, d: Dict[str, Any]) -> None:
        d["decision_trace"] = _j(d.get("decision_trace"))
        cols = [
            "id", "lead_id", "type", "channel", "angle", "message", "reasoning",
            "decision_trace", "expected_effect", "status", "rationale",
            "outcome_result", "outcome_ts", "cost", "created_at",
        ]
        existing = self.one("SELECT id FROM actions WHERE id=?", (d["id"],))
        if existing:
            sets = ", ".join("{}=?".format(c) for c in cols if c != "id")
            vals = [d.get(c) for c in cols if c != "id"]
            self.execute("UPDATE actions SET {} WHERE id=?".format(sets), tuple(vals + [d["id"]]))
        else:
            ph = ", ".join("?" for _ in cols)
            self.execute(
                "INSERT INTO actions ({}) VALUES ({})".format(", ".join(cols), ph),
                tuple(d.get(c) for c in cols),
            )

    def get_action(self, action_id: str) -> Optional[Dict[str, Any]]:
        row = self.one("SELECT * FROM actions WHERE id=?", (action_id,))
        return _decode_action(row) if row else None

    def all_actions(self) -> List[Dict[str, Any]]:
        rows = self.query("SELECT * FROM actions ORDER BY created_at ASC")
        return [_decode_action(r) for r in rows]

    def actions_for_lead(self, lead_id: str) -> List[Dict[str, Any]]:
        rows = self.query("SELECT * FROM actions WHERE lead_id=? ORDER BY created_at ASC", (lead_id,))
        return [_decode_action(r) for r in rows]

    # ---------------- activity ----------------
    def add_activity(self, d: Dict[str, Any]) -> None:
        d["payload"] = _j(d.get("payload"))
        self.execute(
            "INSERT INTO activity (ts, actor, kind, lead_id, action_id, detail, payload) "
            "VALUES (?,?,?,?,?,?,?)",
            (
                d.get("ts", time.time()), d.get("actor", "agent"), d.get("kind", "event"),
                d.get("lead_id"), d.get("action_id"), d.get("detail", ""), d.get("payload"),
            ),
        )

    def recent_activity(self, limit: int = 50) -> List[Dict[str, Any]]:
        rows = self.query(
            "SELECT * FROM activity ORDER BY ts DESC, id DESC LIMIT ?", (limit,)
        )
        for r in rows:
            r["payload"] = _load(r.get("payload"), {})
        return rows

    # ---------------- playbook ----------------
    def save_playbook(self, pb: Dict[str, Any]) -> None:
        self.execute(
            "INSERT INTO playbook (id, channel_stats, angle_stats, global_success, global_failure, notes) "
            "VALUES (1,?,?,?,?,?) "
            "ON CONFLICT(id) DO UPDATE SET channel_stats=excluded.channel_stats, "
            "angle_stats=excluded.angle_stats, global_success=excluded.global_success, "
            "global_failure=excluded.global_failure, notes=excluded.notes",
            (
                _j(pb.get("channel_stats")), _j(pb.get("angle_stats")),
                int(pb.get("global_success", 0)), int(pb.get("global_failure", 0)),
                _j(pb.get("notes")),
            ),
        )
        for d in pb.get("directives", []):
            self.execute(
                "INSERT INTO directives (id, segment, field, value, rationale, source, ts) "
                "VALUES (?,?,?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET "
                "segment=excluded.segment, field=excluded.field, value=excluded.value, "
                "rationale=excluded.rationale, source=excluded.source, ts=excluded.ts",
                (
                    d.get("id"), d.get("segment"), d.get("field"), _j(d.get("value")),
                    d.get("rationale", ""), d.get("source", "user"), d.get("ts", time.time()),
                ),
            )

    def load_playbook(self) -> Dict[str, Any]:
        row = self.one("SELECT * FROM playbook WHERE id=1")
        base = {
            "channel_stats": {}, "angle_stats": {},
            "global_success": 0, "global_failure": 0, "notes": [], "directives": [],
        }
        if row:
            base["channel_stats"] = _load(row.get("channel_stats"), {})
            base["angle_stats"] = _load(row.get("angle_stats"), {})
            base["global_success"] = int(row.get("global_success") or 0)
            base["global_failure"] = int(row.get("global_failure") or 0)
            base["notes"] = _load(row.get("notes"), [])
        dirs = self.query("SELECT * FROM directives ORDER BY ts ASC")
        base["directives"] = [
            {
                "id": d["id"], "segment": d["segment"], "field": d["field"],
                "value": _load(d.get("value"), d.get("value")),
                "rationale": d.get("rationale", ""), "source": d.get("source", "user"),
                "ts": d.get("ts", 0.0),
            }
            for d in dirs
        ]
        return base

    def clear_directives(self, segment: Optional[str] = None) -> None:
        if segment:
            self.execute("DELETE FROM directives WHERE segment=?", (segment,))
        else:
            self.execute("DELETE FROM directives")

    # ---------------- knowledge ----------------
    def set_knowledge(self, key: str, value: str) -> None:
        self.execute(
            "INSERT INTO knowledge (key, value, ts) VALUES (?,?,?) "
            "ON CONFLICT(key) DO UPDATE SET value=excluded.value, ts=excluded.ts",
            (key, value, time.time()),
        )

    def get_knowledge(self) -> Dict[str, str]:
        rows = self.query("SELECT key, value FROM knowledge ORDER BY key ASC")
        return {r["key"]: r["value"] for r in rows}

    def delete_knowledge(self, key: str) -> None:
        self.execute("DELETE FROM knowledge WHERE key=?", (key,))

    # ---------------- conversations ----------------
    def add_conversation(self, lead_id: str, role: str, kind: str, text: str) -> None:
        self.execute(
            "INSERT INTO conversations (lead_id, role, kind, text, ts) VALUES (?,?,?,?,?)",
            (lead_id, role, kind, text, time.time()),
        )

    def conversations_for(self, lead_id: str, limit: int = 50) -> List[Dict[str, Any]]:
        rows = self.query(
            "SELECT * FROM conversations WHERE lead_id=? ORDER BY ts ASC, id ASC LIMIT ?",
            (lead_id, limit),
        )
        return rows

    # ---------------- photos ----------------
    def add_photo(self, d: Dict[str, Any]) -> None:
        self.execute(
            "INSERT OR REPLACE INTO photos (id, lead_id, name, data_b64, note, ts) VALUES (?,?,?,?,?,?)",
            (
                d.get("id"), d.get("lead_id"), d.get("name", ""), d.get("data_b64", ""),
                d.get("note", ""), d.get("ts", time.time()),
            ),
        )

    def photos_for(self, lead_id: str) -> List[Dict[str, Any]]:
        return self.query("SELECT * FROM photos WHERE lead_id=? ORDER BY ts ASC", (lead_id,))

    # ---------------- wipe ----------------
    def reset(self) -> None:
        for table in (
            "leads", "actions", "activity", "playbook", "directives",
            "knowledge", "conversations", "photos",
        ):
            self.execute("DELETE FROM {}".format(table))


def _decode_lead(row: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    if not row:
        return None
    row["has_hoa"] = bool(row.get("has_hoa"))
    row["has_gate"] = bool(row.get("has_gate"))
    row["photos"] = bool(row.get("photos"))
    row["notes"] = _load(row.get("notes"), [])
    return row


def _decode_action(row: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    if not row:
        return None
    row["decision_trace"] = _load(row.get("decision_trace"), {})
    return row
