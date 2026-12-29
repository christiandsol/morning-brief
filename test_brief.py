from datetime import datetime
from zoneinfo import ZoneInfo

import brief

TZ = ZoneInfo("America/Los_Angeles")
NOW = datetime(2026, 12, 30, 8, 0, tzinfo=TZ)
TODAY = NOW.date()


def forecast(rain_hours=(), high=60, low=45):
    return {
        "daily": {"temperature_2m_max": [high], "temperature_2m_min": [low]},
        "hourly": {
            "time": [f"2026-12-30T{h:02d}:00" for h in range(24)],
            "precipitation_probability": [80 if h - 1 in rain_hours else None for h in range(24)],
        },
    }


def parse(events="", reminders="", **kw):
    return brief.parse_phone({"events": events, "reminders": reminders}, TZ, TODAY, **kw)


def test_no_phone_differs_from_empty_day():
    assert brief.parse_phone(None, TZ, TODAY) is None
    assert parse()["events"] == []


def test_events_sorted_all_day_first_and_pipe_in_title():
    p = parse("2026-12-30T15:00:00-08:00|2026-12-30T16:00:00-08:00|Home|Dentist | bring card\n"
              "2026-12-30T00:00:00-08:00|2026-12-30T23:59:59-08:00|Home|Holiday")
    assert [e["title"] for e in p["events"]] == ["Holiday", "Dentist | bring card"]
    assert p["events"][0]["all_day"]


def test_other_timezone_is_converted():
    p = parse("2026-12-30T17:00:00+00:00|2026-12-30T18:00:00+00:00|Work|Call")
    assert brief.clock(p["events"][0]["start"]) == "9:00 AM"


def test_reminders_split_and_undated_skipped():
    p = parse(reminders="2026-12-30T17:00:00-08:00|A|today\n2026-12-28T00:00:00-08:00|A|late\n"
                        "2027-01-05T00:00:00-08:00|A|future\n|A|undated")
    assert [r["title"] for r in p["due"]] == ["today"]
    assert [r["title"] for r in p["overdue"]] == ["late"]
    assert p["unreadable"] == 0


def test_bad_lines_counted_and_skips_respected():
    p = parse("garbage\nDec 30|Dec 30|Home|x\n"
              "2026-12-30T10:00:00-08:00|2026-12-30T11:00:00-08:00|Private|secret",
              skip_calendars=["Private"])
    assert p["unreadable"] == 2 and p["events"] == []


def test_rain_names_the_event_it_hits():
    events = parse("2026-12-30T15:00:00-08:00|2026-12-30T16:00:00-08:00|Home|Dentist")["events"]
    text = brief.weather_advice(forecast({14, 15, 16}), events, NOW)
    assert "Rain likely 2 PM-5 PM." in text and "Dentist at 3:00 PM" in text


def test_rain_before_now_is_ignored():
    assert "No rain" in brief.weather_advice(forecast({3, 4}), [], NOW)


def test_should_send():
    today = TODAY.isoformat()
    send = lambda name, phone, state, now=NOW: brief.should_send(name, phone, state, now, 8)
    assert send("repository_dispatch", True, {})
    assert not send("repository_dispatch", True, {"date": today, "with_phone": True})
    assert send("repository_dispatch", True, {"date": today, "with_phone": False})
    assert send("schedule", False, {"date": "2026-12-29", "with_phone": True})
    assert not send("schedule", False, {"date": today, "with_phone": True})
    assert not send("schedule", False, {}, NOW.replace(hour=7))


def test_render_escapes_titles():
    phone = parse("2026-12-30T10:00:00-08:00|2026-12-30T11:00:00-08:00|H|<script>x")
    html = brief.render({"day": "D", "weather": "W", "phone": phone, "picks": None})
    assert "<script>" not in html


def test_weather_failure_still_builds(monkeypatch):
    def boom(*args):
        raise RuntimeError
    monkeypatch.setattr(brief, "fetch_weather", boom)
    monkeypatch.setattr(brief.reads, "daily_picks", boom)
    ctx, _ = brief.build(None, {"timezone": "America/Los_Angeles"}, NOW)
    assert "unavailable" in ctx["weather"] and "didn't check in" in brief.render(ctx)
