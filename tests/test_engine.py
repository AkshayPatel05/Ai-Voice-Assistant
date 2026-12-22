"""Schedule engine: lessons, study blocks, alarms."""
import asyncio
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from app import calls, config, db, notifiers, scheduler

IST = ZoneInfo("Asia/Kolkata")


def at(d, hh, mm, ss=0):
    return datetime(2026, 12, d, hh, mm, ss, tzinfo=IST)


# 2026-12-21 is a Monday, 2026-12-22 a Tuesday
def plan(kind="lesson", days=(0,), time="07:30", **kw):
    base = {"kind": kind, "title": "", "language": "hi", "mode": "language", "level": "beginner", "topic": "",
            "days": list(days), "time": time, "duration_min": 10, "pomodoro": False, "snooze_min": 5, "max_rings": 3}
    base.update(kw)
    return db.add_plan(base)


def keys(p, now):
    return [ev["key"] for ev, _d, _t in scheduler.due_events(p, now, 10)]


# ---------- lesson timing ----------
def test_lesson_due_on_time_and_inside_grace_only():
    p = plan()
    assert keys(p, at(21, 7, 30)) == ["start"]
    assert keys(p, at(21, 7, 39, 59)) == ["start"]
    assert keys(p, at(21, 7, 40)) == []
    assert keys(p, at(21, 7, 29, 59)) == []


def test_lesson_uses_twilio_when_call_setup_is_ready(monkeypatch):
    p = plan(language="fr", duration_min=10)
    monkeypatch.setattr(calls, "readiness", lambda: "ready")

    async def started(plan, day):
        assert plan["id"] == p["id"] and day == "2026-12-21"
        return True, "call started"

    monkeypatch.setattr(calls, "start_call", started)
    ok, detail = asyncio.run(notifiers.notify(p, "start", "2026-12-21"))
    assert ok is True and detail == "call started"


def test_wrong_day_or_inactive_not_due():
    p = plan(days=(1, 2))
    assert keys(p, at(21, 7, 30)) == []
    q = db.set_active(plan()["id"], False)
    assert keys(q, at(21, 7, 30)) == []


# ---------- study blocks ----------
def test_study_without_pomodoro_has_start_and_end():
    p = plan("study", duration_min=60)
    assert [e["key"] for e in scheduler.plan_events(p, 10)] == ["start", "end"]
    assert keys(p, at(21, 7, 30)) == ["start"]


def test_study_end_event_fires_at_duration():
    p = plan("study", duration_min=60, time="07:30")
    assert keys(p, at(21, 8, 30)) == ["end"]


def test_pomodoro_events_for_60_minutes():
    p = plan("study", duration_min=60, pomodoro=True)
    got = [(e["offset"], e["key"]) for e in scheduler.plan_events(p, 10)]
    assert got == [(0, "start"), (25, "break1"), (30, "focus2"), (55, "break2"), (60, "end")]


def test_pomodoro_short_block_has_no_break():
    p = plan("study", duration_min=25, pomodoro=True)
    assert [e["key"] for e in scheduler.plan_events(p, 10)] == ["start", "end"]
    p = plan("study", duration_min=28, pomodoro=True)
    assert [e["key"] for e in scheduler.plan_events(p, 10)] == ["start", "break1", "end"]


def test_study_block_crossing_midnight_still_fires_end():
    p = plan("study", days=(0,), time="23:30", duration_min=120)   # Monday 23:30 to Tuesday 01:30
    due = scheduler.due_events(p, at(22, 1, 30), 10)
    assert [(e["key"], d) for e, d, _t in due] == [("end", "2026-12-21")]


def test_break_events_have_short_grace():
    p = plan("study", duration_min=60, pomodoro=True, time="07:00")
    assert keys(p, at(21, 7, 25, 30)) == ["break1"]
    assert keys(p, at(21, 7, 27, 1)) == []   # 2 minute grace passed


# ---------- tick: each event once ----------
def test_tick_sends_lesson_once(capsys):
    plan()
    assert asyncio.run(scheduler.tick(at(21, 7, 30))) == 1
    assert asyncio.run(scheduler.tick(at(21, 7, 31))) == 0
    assert "Hindi" in capsys.readouterr().out
    assert len(db.recent_notifications()) == 1


def test_tick_respects_pause():
    plan()
    db.set_setting("paused", "1")
    assert asyncio.run(scheduler.tick(at(21, 7, 30))) == 0
    db.set_setting("paused", "0")
    assert asyncio.run(scheduler.tick(at(21, 7, 30))) == 1


def test_failed_send_is_not_retried(monkeypatch):
    class Boom:
        name = "boom"
        async def send(self, text, rows=None):
            return False, "network down"
    from app import notifiers
    monkeypatch.setattr(notifiers, "get_notifier", lambda: Boom())
    plan()
    assert asyncio.run(scheduler.tick(at(21, 7, 30))) == 1
    assert asyncio.run(scheduler.tick(at(21, 7, 32))) == 0
    assert db.recent_notifications()[0]["ok"] is False


def test_full_pomodoro_morning_sends_all_events():
    plan("study", duration_min=60, pomodoro=True, time="07:00", title="Maths")
    sent = 0
    for hh, mm in [(7, 0), (7, 25), (7, 30), (7, 55), (8, 0)]:
        sent += asyncio.run(scheduler.tick(at(21, hh, mm)))
    assert sent == 5


# ---------- alarms ----------
def test_alarm_rings_then_repeats_then_expires():
    p = plan("alarm", title="Wake up", time="06:00", snooze_min=5, max_rings=3)
    assert asyncio.run(scheduler.tick(at(21, 6, 0))) == 1
    r = db.ringing_now()[0]
    assert r["count"] == 1 and r["title"] == "Wake up"
    assert asyncio.run(scheduler.tick(at(21, 6, 4))) == 0          # not yet
    assert asyncio.run(scheduler.tick(at(21, 6, 5))) == 1           # ring 2
    assert asyncio.run(scheduler.tick(at(21, 6, 10))) == 1          # ring 3
    assert db.ringing_now()[0]["count"] == 3
    assert asyncio.run(scheduler.tick(at(21, 6, 15))) == 0          # unanswered: expires quietly
    assert db.get_ring(r["id"])["state"] == "expired"
    assert db.ringing_now() == []
    assert p["id"]


def test_alarm_dismiss_stops_ringing():
    plan("alarm", title="Wake up", time="06:00")
    asyncio.run(scheduler.tick(at(21, 6, 0)))
    rid = db.ringing_now()[0]["id"]
    assert scheduler.dismiss_ring(rid) is True
    assert scheduler.dismiss_ring(rid) is False
    assert asyncio.run(scheduler.tick(at(21, 6, 6))) == 0


def test_alarm_snooze_hides_then_rings_again_without_using_a_ring():
    plan("alarm", title="Wake up", time="06:00", snooze_min=10, max_rings=2)
    asyncio.run(scheduler.tick(at(21, 6, 0)))
    rid = db.ringing_now()[0]["id"]
    assert scheduler.snooze_ring(rid, at(21, 6, 1)) is True
    assert db.ringing_now() == []                                    # hidden while snoozed
    assert asyncio.run(scheduler.tick(at(21, 6, 10))) == 0           # snooze runs to 06:11
    assert asyncio.run(scheduler.tick(at(21, 6, 11))) == 1
    ring = db.ringing_now()[0]
    assert ring["count"] == 1                                        # snooze did not use up a ring


def test_deleting_a_plan_silences_its_ring():
    p = plan("alarm", title="Wake up", time="06:00")
    asyncio.run(scheduler.tick(at(21, 6, 0)))
    db.delete_plan(p["id"])
    assert db.ringing_now() == []


# ---------- next run ----------
def test_next_run():
    assert scheduler.next_run(plan(days=(0,), time="19:00"), at(21, 7, 30)) == at(21, 19, 0)
    assert scheduler.next_run(plan(days=(0,), time="07:00"), at(21, 7, 30)) == at(28, 7, 0)
    assert scheduler.next_run(db.set_active(plan()["id"], False), at(21, 7, 30)) is None


# ---------- study logging and agenda ----------
def test_log_study_done_only_once():
    p = plan("study", duration_min=45)
    assert scheduler.log_study_done(p["id"], "2026-12-21") is True
    assert scheduler.log_study_done(p["id"], "2026-12-21") is False
    assert db.study_minutes_total() == 45
    assert scheduler.log_study_done(999, "2026-12-21") is False


def test_agenda_statuses():
    plan("alarm", time="06:00", title="Wake")
    plan(language="gu", time="09:00")
    s = plan("study", time="10:00", duration_min=60, title="Maths")
    items = {i["title"]: i["status"] for i in scheduler.agenda(at(21, 9, 5))}
    assert items == {"Wake": "passed", "Gujarati practice": "now", "Maths": "upcoming"}
    items = {i["title"]: i["status"] for i in scheduler.agenda(at(21, 9, 30))}
    assert items["Gujarati practice"] == "missed"
    db.add_session("2026-12-21", "lesson", "gu", "language", "beginner", 6, 5)
    db.add_session("2026-12-21", "study", "", "", "", 60, 0, ref=f"plan:{s['id']}:2026-12-21")
    items = {i["title"]: i["status"] for i in scheduler.agenda(at(21, 12, 0))}
    assert items["Gujarati practice"] == "done" and items["Maths"] == "done"
    items = {i["title"]: i["status"] for i in scheduler.agenda(at(21, 23, 0))}
    assert items["Gujarati practice"] == "done"
