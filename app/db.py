"""Small SQLite layer. One short-lived connection per call keeps threads simple."""
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone

from . import config

SCHEMA = """
CREATE TABLE IF NOT EXISTS plans (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    kind         TEXT    NOT NULL,            -- lesson | study | alarm
    title        TEXT    NOT NULL DEFAULT '',
    language     TEXT    NOT NULL DEFAULT 'en',
    mode         TEXT    NOT NULL DEFAULT 'language',
    level        TEXT    NOT NULL DEFAULT 'beginner',
    topic        TEXT    NOT NULL DEFAULT '',
    days         TEXT    NOT NULL,            -- comma list, Monday=0 ... Sunday=6
    time         TEXT    NOT NULL,            -- HH:MM, 24 hour, in TZ_NAME
    duration_min INTEGER NOT NULL DEFAULT 10,
    pomodoro     INTEGER NOT NULL DEFAULT 0,
    snooze_min   INTEGER NOT NULL DEFAULT 5,
    max_rings    INTEGER NOT NULL DEFAULT 3,
    active       INTEGER NOT NULL DEFAULT 1,
    created_at   TEXT    NOT NULL
);
CREATE TABLE IF NOT EXISTS fired (
    plan_id INTEGER NOT NULL,
    day     TEXT    NOT NULL,
    key     TEXT    NOT NULL,
    PRIMARY KEY (plan_id, day, key)
);
CREATE TABLE IF NOT EXISTS rings (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    plan_id    INTEGER NOT NULL,
    day        TEXT    NOT NULL,
    title      TEXT    NOT NULL,
    started_at TEXT    NOT NULL,
    count      INTEGER NOT NULL DEFAULT 1,
    max_rings  INTEGER NOT NULL,
    snooze_min INTEGER NOT NULL,
    next_at    TEXT    NOT NULL,
    state      TEXT    NOT NULL              -- ringing | snoozed | dismissed | expired
);
CREATE TABLE IF NOT EXISTS settings (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS notifications (
    id      INTEGER PRIMARY KEY AUTOINCREMENT,
    plan_id INTEGER,
    sent_at TEXT NOT NULL,
    channel TEXT NOT NULL,
    ok      INTEGER NOT NULL,
    detail  TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS sessions (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    started_at TEXT    NOT NULL,
    day        TEXT    NOT NULL,
    kind       TEXT    NOT NULL,             -- lesson | study
    language   TEXT    NOT NULL DEFAULT '',
    mode       TEXT    NOT NULL DEFAULT '',
    level      TEXT    NOT NULL DEFAULT '',
    minutes    REAL    NOT NULL DEFAULT 0,
    turns      INTEGER NOT NULL DEFAULT 0,
    ref        TEXT    NOT NULL DEFAULT ''
);
CREATE UNIQUE INDEX IF NOT EXISTS sessions_ref ON sessions(ref) WHERE ref != '';
CREATE TABLE IF NOT EXISTS learner_profiles (
    id         TEXT PRIMARY KEY,
    display_name TEXT NOT NULL DEFAULT '',
    goals      TEXT NOT NULL DEFAULT '',
    preferences TEXT NOT NULL DEFAULT '',
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS learner_memories (
    profile_id TEXT NOT NULL,
    memory_key TEXT NOT NULL,
    content    TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (profile_id, memory_key)
);
CREATE TABLE IF NOT EXISTS coaching_turns (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    profile_id    TEXT NOT NULL,
    created_at    TEXT NOT NULL,
    language      TEXT NOT NULL,
    mode          TEXT NOT NULL,
    level         TEXT NOT NULL,
    topic         TEXT NOT NULL DEFAULT '',
    learner_text  TEXT NOT NULL,
    coach_text    TEXT NOT NULL,
    feedback      TEXT NOT NULL DEFAULT '',
    improvement   TEXT NOT NULL DEFAULT '',
    provider      TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS coaching_turns_profile_created ON coaching_turns(profile_id, id DESC);
CREATE TABLE IF NOT EXISTS call_sessions (
    call_sid   TEXT PRIMARY KEY,
    plan_id    INTEGER NOT NULL,
    day        TEXT NOT NULL,
    started_at TEXT NOT NULL,
    expires_at TEXT NOT NULL,
    history    TEXT NOT NULL DEFAULT '[]',
    state      TEXT NOT NULL DEFAULT 'active'
);
"""


@contextmanager
def conn():
    c = sqlite3.connect(config.db_path(), timeout=10)
    c.row_factory = sqlite3.Row
    try:
        yield c
        c.commit()
    finally:
        c.close()


def init() -> None:
    with conn() as c:
        c.executescript(SCHEMA)


def utc_iso(dt: datetime | None = None) -> str:
    return (dt or datetime.now(timezone.utc)).astimezone(timezone.utc).isoformat(timespec="seconds")


# ---------------- plans ----------------
def _plan(r):
    d = dict(r)
    d["days"] = [int(x) for x in d["days"].split(",") if x != ""]
    d["active"] = bool(d["active"])
    d["pomodoro"] = bool(d["pomodoro"])
    return d


def list_plans(kind: str | None = None):
    with conn() as c:
        if kind:
            rows = c.execute("SELECT * FROM plans WHERE kind=? ORDER BY time, id", (kind,)).fetchall()
        else:
            rows = c.execute("SELECT * FROM plans ORDER BY time, id").fetchall()
    return [_plan(r) for r in rows]


def get_plan(pid: int):
    with conn() as c:
        r = c.execute("SELECT * FROM plans WHERE id=?", (pid,)).fetchone()
    return _plan(r) if r else None


_PLAN_FIELDS = ("kind", "title", "language", "mode", "level", "topic", "days", "time",
                "duration_min", "pomodoro", "snooze_min", "max_rings")


def _plan_values(d: dict):
    return (d["kind"], d["title"], d["language"], d["mode"], d["level"], d["topic"],
            ",".join(str(x) for x in sorted(set(d["days"]))), d["time"], d["duration_min"],
            1 if d["pomodoro"] else 0, d["snooze_min"], d["max_rings"])


def add_plan(d: dict):
    with conn() as c:
        cur = c.execute(
            "INSERT INTO plans (" + ",".join(_PLAN_FIELDS) + ", created_at) VALUES (" + ",".join("?" * 13) + ")",
            _plan_values(d) + (utc_iso(),),
        )
        pid = cur.lastrowid
    return get_plan(pid)


def update_plan(pid: int, d: dict):
    with conn() as c:
        cur = c.execute(
            "UPDATE plans SET " + ",".join(f + "=?" for f in _PLAN_FIELDS) + " WHERE id=?",
            _plan_values(d) + (pid,),
        )
        if cur.rowcount == 0:
            return None
    return get_plan(pid)


def set_active(pid: int, active: bool):
    with conn() as c:
        c.execute("UPDATE plans SET active=? WHERE id=?", (1 if active else 0, pid))
    return get_plan(pid)


def delete_plan(pid: int) -> bool:
    with conn() as c:
        cur = c.execute("DELETE FROM plans WHERE id=?", (pid,))
        c.execute("DELETE FROM fired WHERE plan_id=?", (pid,))
        c.execute("UPDATE rings SET state='dismissed' WHERE plan_id=? AND state IN ('ringing','snoozed')", (pid,))
        return cur.rowcount > 0


# ---------------- fired events ----------------
def claim(plan_id: int, day: str, key: str) -> bool:
    """Atomically record that an event fired. True only for the first caller."""
    with conn() as c:
        cur = c.execute("INSERT OR IGNORE INTO fired (plan_id, day, key) VALUES (?,?,?)", (plan_id, day, key))
        return cur.rowcount == 1


def was_fired(plan_id: int, day: str, key: str) -> bool:
    with conn() as c:
        return c.execute("SELECT 1 FROM fired WHERE plan_id=? AND day=? AND key=?", (plan_id, day, key)).fetchone() is not None


def purge_fired_before(day: str) -> None:
    with conn() as c:
        c.execute("DELETE FROM fired WHERE day < ?", (day,))


# ---------------- rings ----------------
def create_ring(plan: dict, day: str, next_at: str) -> dict:
    with conn() as c:
        cur = c.execute(
            "INSERT INTO rings (plan_id, day, title, started_at, count, max_rings, snooze_min, next_at, state)"
            " VALUES (?,?,?,?,1,?,?,?, 'ringing')",
            (plan["id"], day, plan["title"], utc_iso(), plan["max_rings"], plan["snooze_min"], next_at),
        )
        rid = cur.lastrowid
    return get_ring(rid)


def get_ring(rid: int):
    with conn() as c:
        r = c.execute("SELECT * FROM rings WHERE id=?", (rid,)).fetchone()
    return dict(r) if r else None


def update_ring(rid: int, **fields) -> None:
    allowed = {"count", "next_at", "state"}
    keys = [k for k in fields if k in allowed]
    if not keys:
        return
    with conn() as c:
        c.execute("UPDATE rings SET " + ",".join(k + "=?" for k in keys) + " WHERE id=?", [fields[k] for k in keys] + [rid])


def due_rings(now_iso: str):
    with conn() as c:
        rows = c.execute("SELECT * FROM rings WHERE state IN ('ringing','snoozed') AND next_at <= ?", (now_iso,)).fetchall()
    return [dict(r) for r in rows]


def ringing_now():
    with conn() as c:
        rows = c.execute("SELECT * FROM rings WHERE state='ringing' ORDER BY id").fetchall()
    return [dict(r) for r in rows]


# ---------------- premium learner profile, memory, and coaching feedback ----------------
def get_profile(profile_id: str = "default") -> dict:
    with conn() as c:
        row = c.execute("SELECT * FROM learner_profiles WHERE id=?", (profile_id,)).fetchone()
    return dict(row) if row else {"id": profile_id, "display_name": "", "goals": "", "preferences": ""}


def save_profile(profile_id: str, display_name: str, goals: str, preferences: str) -> dict:
    now = utc_iso()
    with conn() as c:
        c.execute(
            "INSERT INTO learner_profiles (id, display_name, goals, preferences, updated_at) VALUES (?,?,?,?,?) "
            "ON CONFLICT(id) DO UPDATE SET display_name=excluded.display_name, goals=excluded.goals, "
            "preferences=excluded.preferences, updated_at=excluded.updated_at",
            (profile_id, display_name.strip()[:80], goals.strip()[:500], preferences.strip()[:500], now),
        )
    return get_profile(profile_id)


def save_memory(profile_id: str, memory_key: str, content: str) -> None:
    if not content.strip():
        return
    with conn() as c:
        c.execute(
            "INSERT INTO learner_memories (profile_id, memory_key, content, updated_at) VALUES (?,?,?,?) "
            "ON CONFLICT(profile_id, memory_key) DO UPDATE SET content=excluded.content, updated_at=excluded.updated_at",
            (profile_id, memory_key[:60], content.strip()[:800], utc_iso()),
        )


def coaching_context(profile_id: str) -> str:
    profile = get_profile(profile_id)
    with conn() as c:
        memories = c.execute(
            "SELECT memory_key, content FROM learner_memories WHERE profile_id=? ORDER BY updated_at DESC LIMIT 5",
            (profile_id,),
        ).fetchall()
    facts = [f"Name: {profile['display_name']}" if profile["display_name"] else "",
             f"Goals: {profile['goals']}" if profile["goals"] else "",
             f"Preferences: {profile['preferences']}" if profile["preferences"] else ""]
    facts.extend(f"{row['memory_key']}: {row['content']}" for row in memories)
    return " | ".join(fact for fact in facts if fact)


def add_coaching_turn(profile_id: str, language: str, mode: str, level: str, topic: str,
                      learner_text: str, coach_text: str, feedback: str, improvement: str, provider: str) -> int:
    with conn() as c:
        cur = c.execute(
            "INSERT INTO coaching_turns (profile_id, created_at, language, mode, level, topic, learner_text, "
            "coach_text, feedback, improvement, provider) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            (profile_id, utc_iso(), language, mode, level, topic[:120], learner_text[:1500], coach_text[:1500],
             feedback[:1000], improvement[:500], provider),
        )
        return int(cur.lastrowid)


def recent_feedback(profile_id: str, limit: int = 20) -> list[dict]:
    with conn() as c:
        rows = c.execute(
            "SELECT id, created_at, language, mode, topic, learner_text, coach_text, feedback, improvement, provider "
            "FROM coaching_turns WHERE profile_id=? ORDER BY id DESC LIMIT ?",
            (profile_id, limit),
        ).fetchall()
    return [dict(row) for row in rows]


# ---------------- scheduled phone calls ----------------
def create_call_session(call_sid: str, plan_id: int, day: str, expires_at: str) -> dict:
    with conn() as c:
        c.execute(
            "INSERT INTO call_sessions (call_sid, plan_id, day, started_at, expires_at) VALUES (?,?,?,?,?) "
            "ON CONFLICT(call_sid) DO NOTHING",
            (call_sid, plan_id, day, utc_iso(), expires_at),
        )
    return get_call_session(call_sid)


def get_call_session(call_sid: str) -> dict | None:
    with conn() as c:
        row = c.execute("SELECT * FROM call_sessions WHERE call_sid=?", (call_sid,)).fetchone()
    return dict(row) if row else None


def update_call_session(call_sid: str, history: str | None = None, state: str | None = None) -> None:
    fields, values = [], []
    if history is not None:
        fields.append("history=?")
        values.append(history)
    if state is not None:
        fields.append("state=?")
        values.append(state)
    if not fields:
        return
    with conn() as c:
        c.execute("UPDATE call_sessions SET " + ",".join(fields) + " WHERE call_sid=?", values + [call_sid])


# ---------------- settings ----------------
def get_setting(key: str, default: str = "") -> str:
    with conn() as c:
        r = c.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
    return r["value"] if r else default


def set_setting(key: str, value: str) -> None:
    with conn() as c:
        c.execute(
            "INSERT INTO settings (key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
            (key, value),
        )


def del_setting(key: str) -> None:
    with conn() as c:
        c.execute("DELETE FROM settings WHERE key=?", (key,))


# ---------------- notifications ----------------
def add_notification(plan_id, channel: str, ok: bool, detail: str = "") -> None:
    with conn() as c:
        c.execute(
            "INSERT INTO notifications (plan_id, sent_at, channel, ok, detail) VALUES (?,?,?,?,?)",
            (plan_id, utc_iso(), channel, 1 if ok else 0, detail[:300]),
        )


def recent_notifications(limit: int = 12):
    with conn() as c:
        rows = c.execute(
            "SELECT n.*, p.title, p.kind, p.language FROM notifications n "
            "LEFT JOIN plans p ON p.id = n.plan_id ORDER BY n.id DESC LIMIT ?", (limit,)
        ).fetchall()
    return [dict(r, ok=bool(r["ok"])) for r in rows]


# ---------------- sessions (progress) ----------------
def add_session(day: str, kind: str, language: str, mode: str, level: str, minutes: float, turns: int, ref: str = ""):
    """Returns the new id, or None if a session with the same ref already exists."""
    with conn() as c:
        cur = c.execute(
            "INSERT OR IGNORE INTO sessions (started_at, day, kind, language, mode, level, minutes, turns, ref)"
            " VALUES (?,?,?,?,?,?,?,?,?)",
            (utc_iso(), day, kind, language, mode, level, minutes, turns, ref),
        )
        return cur.lastrowid if cur.rowcount == 1 else None


def sessions_since(day: str):
    with conn() as c:
        rows = c.execute("SELECT * FROM sessions WHERE day >= ? ORDER BY id", (day,)).fetchall()
    return [dict(r) for r in rows]


def all_session_days():
    with conn() as c:
        rows = c.execute("SELECT DISTINCT day FROM sessions").fetchall()
    return {r["day"] for r in rows}


def recent_sessions(limit: int = 10):
    with conn() as c:
        rows = c.execute("SELECT * FROM sessions ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
    return [dict(r) for r in rows]


def totals_by_language():
    with conn() as c:
        rows = c.execute(
            "SELECT language, ROUND(SUM(minutes),1) AS minutes, COUNT(*) AS sessions "
            "FROM sessions WHERE kind='lesson' GROUP BY language ORDER BY minutes DESC"
        ).fetchall()
    return [dict(r) for r in rows]


def study_minutes_total() -> float:
    with conn() as c:
        r = c.execute("SELECT COALESCE(SUM(minutes),0) AS m FROM sessions WHERE kind='study'").fetchone()
    return round(r["m"], 1)
