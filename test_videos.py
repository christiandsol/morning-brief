from datetime import date

import brief
import reads
import videos
from test_reads import RCFG, SAT, TASTE, WED, found


def vid(n, source="C", mins=45, day=1):
    return {"title": f"V{n}", "url": f"https://youtu.be/{n}", "source": source, "minutes": mins,
            "summary": "", "date": date(2026, 12, day)}


def test_durations():
    assert [videos.minutes(d) for d in ("PT1H12M30S", "PT59S", "PT2H", "P1DT1M", "P0D", None)] == [72, 0, 120, 1441, 0, 0]
    assert [videos.length_label(m) for m in (45, 60, 72)] == ["45 min", "1 hr", "1 hr 12 min"]


def test_short_and_upcoming_videos_are_dropped(monkeypatch):
    def item(i, duration, live="none"):
        return {"id": i, "contentDetails": {"duration": duration}, "snippet": {
            "title": i, "channelTitle": "C", "publishedAt": "2026-12-01T00:00:00Z", "liveBroadcastContent": live}}
    data = {"channels": [{"contentDetails": {"relatedPlaylists": {"uploads": "UU1"}}}],
            "playlistItems": [{"contentDetails": {"videoId": "x"}}],
            "videos": [item("long", "PT41M"), item("short", "PT50S"), item("mid", "PT19M59S"),
                       item("soon", "PT41M", "upcoming")]}
    monkeypatch.setattr(videos, "call", lambda path, key, **p: data[path])
    got, err = videos.fetch_channel("@c", "k", 20)
    assert [v["title"] for v in got] == ["long"] and err is None
    monkeypatch.setattr(videos, "call", lambda *a, **k: [])
    assert videos.fetch_channel("@nope", "k", 20) == ([], "no channel with that handle")


def test_options_skip_seen_and_recent_channels():
    groups = [[vid("a1", "A", day=9), vid("a2", "A", day=2)], [vid("b1", "B")]]
    assert {v["title"] for v in videos.options(groups, {"https://youtu.be/a1"}, [], WED)} == {"Va2", "Vb1"}
    assert {v["title"] for v in videos.options(groups, set(), ["A"], WED)} == {"Vb1"}
    assert videos.options(groups, set(), ["A", "B"], WED)


def test_video_every_day_and_never_repeated(monkeypatch):
    monkeypatch.setattr(reads, "ask_gemini", lambda *a: None)
    data = found()
    data["video"] = [[vid(f"{c}{i}", c) for i in range(3)] for c in "ABC"]
    history, sent = {}, []
    for day in (WED, SAT, date(2027, 1, 3), date(2027, 1, 4)):
        picks, log = reads.make_picks(data, RCFG, TASTE, history, day, "k")
        sent.append(picks["video"]["url"])
        history = {k: history.get(k, []) + log[k] for k in log}
    assert len(set(sent)) == 4


def test_gemini_choice_and_rendering(monkeypatch):
    seen = {}

    def fake(prompt, shape, models, key):
        assert "VIDEO" in prompt and "video" in shape["required"]
        seen["id"] = next(l for l in prompt.splitlines() if '"title": "V<b>2"' in l).split('"')[3]
        return {"reads": [], "music": {}, "video": {"id": seen["id"], "why": "Worth an hour."}}
    monkeypatch.setattr(reads, "ask_gemini", fake)
    data = found()
    data["video"] = [[vid("1", "A")], [vid("<b>2", "B", 72)]]
    picks, _ = reads.make_picks(data, RCFG, TASTE, {}, WED, "k")
    assert (picks["video"]["length"], picks["video"]["why"]) == ("1 hr 12 min", "Worth an hour.")
    ctx = {"day": "D", "weather": "W", "phone": None, "picks": picks}
    assert "To watch" in brief.render(ctx) and "1 hr 12 min" in brief.plain_text(ctx)


def test_no_key_means_no_video(monkeypatch):
    monkeypatch.delenv("YOUTUBE_API_KEY", raising=False)
    assert reads.gather_videos(RCFG) == []
    monkeypatch.setattr(reads, "ask_gemini", lambda *a: None)
    picks, _ = reads.make_picks(found(), RCFG, TASTE, {}, WED, "k")
    assert picks["video"] is None
    assert "To watch" not in brief.render({"day": "D", "weather": "W", "phone": None, "picks": picks})
