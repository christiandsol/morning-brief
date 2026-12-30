"""Morning brief: calendar, reminders, weather, reads and music, sent by email.

Usage:
  python brief.py                          run for real (inside GitHub Actions)
  python brief.py --preview sample.json    write preview.html, send nothing
"""
import argparse
import json
import os
import smtplib
from datetime import date, datetime, timedelta
from email.message import EmailMessage
from pathlib import Path
from zoneinfo import ZoneInfo

import requests
import yaml
from jinja2 import Environment, FileSystemLoader

import reads

ROOT = Path(__file__).parent
STATE_FILE = ROOT / "state.json"
HISTORY_FILE = ROOT / "history.json"


# ---------- phone data ----------

def parse_phone(payload, tz, today, skip_calendars=(), skip_lists=()):
    """Turn the Shortcut's text into events and reminders.

    Returns None if the phone sent nothing. Titles come last on each line, so
    a "|" inside a title is harmless.
      events:    start|end|calendar|title
      reminders: due|list|title
    """
    if not payload or "events" not in payload:
        return None

    out = {"events": [], "due": [], "overdue": [], "unreadable": 0}

    def rows(key, width):
        for line in (payload.get(key) or "").splitlines():
            if not line.strip():
                continue
            parts = [p.strip() for p in line.split("|", width - 1)]
            if len(parts) == width:
                yield parts
            else:
                out["unreadable"] += 1

    def when(text):
        dt = datetime.fromisoformat(text)
        return dt.replace(tzinfo=tz) if dt.tzinfo is None else dt.astimezone(tz)

    for start, end, calendar, title in rows("events", 4):
        if calendar in skip_calendars:
            continue
        try:
            s, e = when(start), when(end)
        except ValueError:
            out["unreadable"] += 1
            continue
        all_day = (s.hour, s.minute) == (0, 0) and e - s >= timedelta(hours=23, minutes=59)
        out["events"].append({"start": s, "end": e, "title": title, "all_day": all_day})
    out["events"].sort(key=lambda ev: (not ev["all_day"], ev["start"]))

    for due, list_name, title in rows("reminders", 3):
        if not due or list_name in skip_lists:
            continue  # undated reminders are left out on purpose
        try:
            d = when(due)
        except ValueError:
            out["unreadable"] += 1
            continue
        item = {"due": d, "title": title, "timed": (d.hour, d.minute) != (0, 0)}
        if d.date() == today:
            out["due"].append(item)
        elif d.date() < today:
            out["overdue"].append(item)
    out["due"].sort(key=lambda r: r["due"])
    out["overdue"].sort(key=lambda r: r["due"], reverse=True)
    return out


# ---------- Good Week score ----------

PARTS = {"memory": "Memory", "note": "Something of note", "gym": "Gym",
         "words": "Reading and writing", "focus": "Focus"}


def parse_score(payload, tz, now):
    """Turn the Good Week app's score file into a line, or None to leave it out.

    The file only changes when the app is used, so one more than two days old is
    left out rather than shown as if it were current.
    """
    try:
        data = json.loads((payload or {}).get("score") or "")
        updated = datetime.fromisoformat(data["updated"]).astimezone(tz)
        week = datetime.fromisoformat(data["weekStart"]).astimezone(tz).date()
        monday = now.date() - timedelta(days=now.weekday())
        if now - updated > timedelta(days=2) or week not in (monday, monday - timedelta(days=7)):
            return None
        line = f"{round(data['score'])} of {round(data['outOf'])}. Level {data['level']}, Form {data['form']}."
        if week == monday:
            # Compare with where each part would be after the days already finished.
            gaps = {name: part["outOf"] * now.weekday() / 7 - part["points"]
                    for name, part in data["parts"].items() if name in PARTS}
            most = max(gaps, key=gaps.get, default=None)
            if most and gaps[most] >= 1:
                line += f" Most room: {PARTS[most]}."
        return {"title": "Good Week" if week == monday else "Good Week, last week", "line": line}
    except (ValueError, KeyError, TypeError, AttributeError):
        return None


# ---------- weather ----------

def fetch_weather(cfg):
    resp = requests.get(
        "https://api.open-meteo.com/v1/forecast",
        params={
            "latitude": cfg["latitude"],
            "longitude": cfg["longitude"],
            "timezone": cfg["timezone"],
            "temperature_unit": "fahrenheit",
            "forecast_days": 1,
            "daily": "temperature_2m_max,temperature_2m_min",
            "hourly": "temperature_2m,precipitation_probability",
        },
        timeout=20,
    )
    resp.raise_for_status()
    return resp.json()


def weather_advice(data, events, now, rain_threshold=50):
    """Advice for the rest of the day, tied to the calendar where possible."""
    high = round(data["daily"]["temperature_2m_max"][0])
    low = round(data["daily"]["temperature_2m_min"][0])

    wet = []
    probs = data["hourly"]["precipitation_probability"]
    for stamp, prob in zip(data["hourly"]["time"], probs):
        # Open-Meteo's value covers the hour *before* the stamp: 15:00 means 2-3 PM.
        hour = datetime.fromisoformat(stamp).hour - 1
        if now.hour <= hour <= 22 and (prob or 0) >= rain_threshold:
            wet.append(hour)

    windows = []
    for hour in wet:
        if windows and windows[-1][1] == hour:
            windows[-1][1] = hour + 1
        else:
            windows.append([hour, hour + 1])

    parts = [f"High {high}°, low {low}°."]
    if windows:
        spans = " and ".join(f"{hour_label(a)}-{hour_label(b)}" for a, b in windows)
        parts.append(f"Rain likely {spans}.")
        hit = [e for e in events if not e["all_day"] and e["start"].hour in wet]
        if hit:
            parts.append(f"Take a jacket to {hit[0]['title']} at {clock(hit[0]['start'])}.")
        else:
            parts.append("Take a jacket.")
    else:
        parts.append("No rain expected.")
        if high < 58:
            parts.append("Dress warmly.")
        elif high >= 88:
            parts.append("Bring water, and get outside early.")
    return " ".join(parts)


# ---------- formatting ----------

def clock(dt):
    return f"{dt.hour % 12 or 12}:{dt.minute:02d} {'AM' if dt.hour < 12 else 'PM'}"


def hour_label(hour):
    hour %= 24
    return f"{hour % 12 or 12} {'AM' if hour < 12 else 'PM'}"


def day_label(d):
    return f"{d:%A, %B} {d.day}"


def render(context):
    env = Environment(loader=FileSystemLoader(ROOT), autoescape=True,
                      trim_blocks=True, lstrip_blocks=True)
    env.filters["clock"] = clock
    return env.get_template("email.html").render(**context)


def plain_text(ctx):
    lines = [ctx["day"], "", ctx["weather"], ""]
    if ctx.get("score"):
        lines += [f"{ctx['score']['title']}: {ctx['score']['line']}", ""]
    phone = ctx["phone"]
    if phone is None:
        lines.append("Your phone didn't check in, so there's no calendar today.")
    else:
        for e in phone["events"]:
            lines.append(f"{'All day' if e['all_day'] else clock(e['start'])}  {e['title']}")
        lines += [f"Due: {r['title']}" for r in phone["due"]]
        lines += [f"Overdue: {r['title']}" for r in phone["overdue"][:5]]
    picks = ctx.get("picks") or {}
    for r in picks.get("reads", []):
        if r["kind"] == "book":
            lines += ["", f"{r['label']}: {r['title']} by {r['author']}",
                      f"In {r['book']}, ISBN {r['isbn']}"]
        else:
            tag = f" ({r['access']})" if r["access"] else ""
            lines += ["", f"{r['label']}: {r['title']}, {r['source']}{tag}", r["url"]]
        if r["why"]:
            lines.append(r["why"])
    if picks.get("video"):
        v = picks["video"]
        lines += ["", f"Watch: {v['title']}, {v['source']} ({v['length']})", v["url"]]
        if v["why"]:
            lines.append(v["why"])
    if picks.get("music"):
        m = picks["music"]
        lines += ["", f"Listen: {m['artist']}, {m['title']}", m["url"]]
        if m["why"]:
            lines.append(m["why"])
    return "\n".join(lines)


# ---------- deciding whether to send ----------

def should_send(event_name, has_phone, state, now, send_hour):
    """One brief a day. A late phone check-in may replace a calendar-less one."""
    if event_name == "workflow_dispatch":
        return True  # manual test run
    sent_today = state.get("date") == now.date().isoformat()
    if has_phone:
        return not (sent_today and state.get("with_phone"))
    return not sent_today and now.hour >= send_hour


# ---------- email ----------

def send_email(subject, text, html):
    address = os.environ["GMAIL_ADDRESS"]
    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = f"Morning Brief <{address}>"
    msg["To"] = os.environ.get("BRIEF_TO") or address
    msg.set_content(text)
    msg.add_alternative(html, subtype="html")
    with smtplib.SMTP_SSL("smtp.gmail.com", 465, timeout=30) as smtp:
        smtp.login(address, os.environ["GMAIL_APP_PASSWORD"].replace(" ", ""))
        smtp.send_message(msg)


# ---------- main ----------

def load(path):
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}


def build(payload, cfg, now, history=None, reuse=True):
    """Returns (what goes in the email, updated reading history)."""
    history = history or {}
    tz = ZoneInfo(cfg["timezone"])
    phone = parse_phone(payload, tz, now.date(),
                        cfg.get("skip_calendars") or (), cfg.get("skip_lists") or ())
    try:
        weather = weather_advice(fetch_weather(cfg), phone["events"] if phone else [], now)
    except Exception as err:  # one broken source must not stop the brief
        print(f"weather failed: {type(err).__name__}")
        weather = "Weather is unavailable this morning."
    try:
        picks, history = reads.daily_picks(cfg, history, now.date(), reuse)
    except Exception as err:
        print(f"reads failed: {type(err).__name__}: {err}")
        picks = None
    return {"day": day_label(now), "weather": weather, "phone": phone, "picks": picks,
            "score": parse_score(payload, tz, now)}, history


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--preview", metavar="SAMPLE_JSON")
    args = ap.parse_args()

    cfg = yaml.safe_load((ROOT / "config.yaml").read_text(encoding="utf-8"))
    now = datetime.now(ZoneInfo(cfg["timezone"]))

    if args.preview:
        raw = Path(args.preview).read_text().replace("TODAY", now.date().isoformat())
        raw = raw.replace("YESTERDAY", (now.date() - timedelta(days=1)).isoformat())
        ctx, _ = build(json.loads(raw), cfg, now)
        (ROOT / "preview.html").write_text(render(ctx), encoding="utf-8")
        print("wrote preview.html")
        return

    # Read the payload from GitHub's event file rather than an env var: env vars
    # are printed in the Actions log, and this is your calendar.
    event = json.loads(Path(os.environ["GITHUB_EVENT_PATH"]).read_text())
    payload = event.get("client_payload")
    has_phone = bool(payload) and "events" in payload
    state = load(STATE_FILE)

    event_name = os.environ["GITHUB_EVENT_NAME"]
    if not should_send(event_name, has_phone, state, now, cfg["send_hour"]):
        print("nothing to send")
        return

    # Manual runs always choose fresh picks and are left out of the history.
    manual = event_name == "workflow_dispatch"
    ctx, history = build(payload, cfg, now, load(HISTORY_FILE), reuse=not manual)
    send_email(f"Your brief for {ctx['day']}", plain_text(ctx), render(ctx))
    if not manual:
        HISTORY_FILE.write_text(json.dumps(history, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        STATE_FILE.write_text(json.dumps(
            {"date": now.date().isoformat(), "with_phone": has_phone}) + "\n")
    print("sent")


if __name__ == "__main__":
    main()
