"""The schedule engine: turns plans into timed events and fires them once.

Three kinds of plan share one mechanism.
  lesson  one event at the start time
  study   a start event, optional focus/break events (25/5), and an end event
  alarm   one ring event, then repeat rings until dismissed (snooze supported)
Every fired event is claimed in the database first, so it can never send twice.
"""
import asyncio
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from . import config, db
from .messages import BREAK_MIN, FOCUS_MIN, plan_title
from .notifiers import notify


def now_local() -> datetime:
    return datetime.now(ZoneInfo(config.tz_name()))


def plan_events(p: dict, grace: int) -> list[dict]:
    """Events of one plan, as offsets in minutes from its start time."""
    if p["kind"] == "alarm":
        return [{"offset": 0, "key": "ring", "grace": 3}]
    if p["kind"] == "lesson":
        return [{"offset": 0, "key": "start", "grace": grace}]
    events = [{"offset": 0, "key": "start", "grace": grace}]
    total = p["duration_min"]
    if p["pomodoro"]:
        t, n = 0, 1
        while True:
            focus_end = t + FOCUS_MIN
            if focus_end >= total:
                break
            events.append({"offset": focus_end, "key": f"break{n}", "grace": 2})
            resume = focus_end + BREAK_MIN
            if resume >= total:
                break
            events.append({"offset": resume, "key": f"focus{n + 1}", "grace": 2})
            t, n = resume, n + 1
    events.append({"offset": total, "key": "end", "grace": 5})
    return events


def _start_on(p: dict, base_day, now: datetime) -> datetime:
    hh, mm = (int(x) for x in p["time"].split(":"))
    return now.replace(year=base_day.year, month=base_day.month, day=base_day.day,
                       hour=hh, minute=mm, second=0, microsecond=0)


def due_events(p: dict, now: datetime, grace: int):
    """(event, start_day_iso, target_time) for every event of this plan that should fire right now.

    Looks at today and yesterday, because a study block started late at night can end after midnight.
    """
    if not p["active"]:
        return []
    out = []
    for back in (0, 1):
        base = (now - timedelta(days=back)).date()
        if base.weekday() not in p["days"]:
            continue
        start = _start_on(p, base, now)
        for ev in plan_events(p, grace):
            target = start + timedelta(minutes=ev["offset"])
            late = (now - target).total_seconds()
            if 0 <= late < ev["grace"] * 60:
                out.append((ev, base.isoformat(), target))
    return out


def next_run(p: dict, now: datetime):
    """Next start time of this plan, or None when it is off."""
    if not p["active"] or not p["days"]:
        return None
    for offset in range(0, 8):
        day = now.date() + timedelta(days=offset)
        if day.weekday() in p["days"]:
            start = _start_on(p, day, now)
            if start > now:
                return start
    return None


# ---------------- alarm actions (used by the API and the Telegram buttons) ----------------
def dismiss_ring(rid: int) -> bool:
    r = db.get_ring(rid)
    if not r or r["state"] not in ("ringing", "snoozed"):
        return False
    db.update_ring(rid, state="dismissed")
    return True


def snooze_ring(rid: int, now: datetime | None = None) -> bool:
    r = db.get_ring(rid)
    if not r or r["state"] not in ("ringing", "snoozed"):
        return False
    now = now or now_local()
    db.update_ring(rid, state="snoozed", next_at=db.utc_iso(now + timedelta(minutes=r["snooze_min"])))
    return True


def log_study_done(plan_id: int, day: str) -> bool:
    """Record a finished study block once. False if it was already logged or the plan is gone."""
    p = db.get_plan(plan_id)
    if not p or p["kind"] != "study":
        return False
    return db.add_session(day, "study", "", "", "", float(p["duration_min"]), 0, ref=f"plan:{plan_id}:{day}") is not None


# ---------------- the loop ----------------
async def _process_rings(now: datetime) -> int:
    sent = 0
    for r in db.due_rings(db.utc_iso(now)):
        if r["state"] == "ringing" and r["count"] >= r["max_rings"]:
            db.update_ring(r["id"], state="expired")   # nobody answered: stop quietly
            continue
        count = r["count"] + (1 if r["state"] == "ringing" else 0)   # a snooze does not use up a ring
        db.update_ring(r["id"], state="ringing", count=count,
                       next_at=db.utc_iso(now + timedelta(minutes=r["snooze_min"])))
        plan = db.get_plan(r["plan_id"])
        if plan:
            await notify(plan, "ring", day=r["day"], ring=db.get_ring(r["id"]))
            sent += 1
    return sent


async def tick(now: datetime | None = None) -> int:
    """Check everything once. Returns how many messages were sent."""
    now = now or now_local()
    if db.get_setting("paused") == "1":
        return 0
    sent = 0
    grace = config.grace_minutes()
    for p in db.list_plans():
        for ev, day, _target in due_events(p, now, grace):
            if not db.claim(p["id"], day, ev["key"]):
                continue   # claimed before sending, so a slow network can never cause a double
            ring = None
            if p["kind"] == "alarm":
                ring = db.create_ring(p, day, db.utc_iso(now + timedelta(minutes=p["snooze_min"])))
            await notify(p, ev["key"], day=day, ring=ring)
            sent += 1
    sent += await _process_rings(now)
    return sent


async def run_forever(interval_seconds: int = 15) -> None:
    last_purge = ""
    while True:
        try:
            await tick()
            today = now_local().date().isoformat()
            if today != last_purge:
                db.purge_fired_before((now_local() - timedelta(days=14)).date().isoformat())
                last_purge = today
        except Exception as e:  # keep the loop alive no matter what
            print(f"[scheduler] error: {type(e).__name__}: {e}")
        await asyncio.sleep(interval_seconds)


# ---------------- today's agenda ----------------
def agenda(now: datetime | None = None) -> list[dict]:
    """Everything planned for today with a status the app can show."""
    now = now or now_local()
    today = now.date().isoformat()
    todays = db.sessions_since(today)
    items = []
    for p in db.list_plans():
        if not p["active"] or now.weekday() not in p["days"]:
            continue
        start = _start_on(p, now.date(), now)
        item = {"plan_id": p["id"], "kind": p["kind"], "title": plan_title(p), "time": p["time"],
                "language": p["language"], "level": p["level"], "end_time": None}
        if p["kind"] == "alarm":
            item["status"] = "upcoming" if now < start else "passed"
        elif p["kind"] == "lesson":
            end = start + timedelta(minutes=max(p["duration_min"], 10))
            done = any(s["kind"] == "lesson" and s["language"] == p["language"] for s in todays)
            item["status"] = "done" if done else "upcoming" if now < start else "now" if now < end else "missed"
        else:
            end = start + timedelta(minutes=p["duration_min"])
            item["end_time"] = end.strftime("%H:%M")
            done = any(s["ref"] == f"plan:{p['id']}:{today}" for s in todays)
            item["status"] = "done" if done else "upcoming" if now < start else "now" if now < end else "missed"
        items.append(item)
    return sorted(items, key=lambda i: i["time"])
