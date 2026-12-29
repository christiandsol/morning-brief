from datetime import date, timedelta

import pytest
import yaml

import reads

RCFG = yaml.safe_load((reads.ROOT / "reading.yaml").read_text(encoding="utf-8"))
WED, SAT = date(2026, 12, 30), date(2027, 1, 2)
TASTE = {"writers": ["Stefan Zweig"], "music": ["R&B"]}


def entry(n, source="S", age=1, title=None, summary="", access="free", today=WED):
    return {"title": title or f"T{n}", "url": f"https://x.com/{n}?utm=1", "source": source, "access": access,
            "summary": summary, "words": 0, "date": today - timedelta(days=age)}


def found():
    out = {s: [entry(f"{s}{i}") for i in range(3)] for s in RCFG["slots"]}
    out["science"][0]["access"] = "paywalled"
    out["music"] = [entry("m0", title="Tour news"),
                    entry("m1", title='Dating – "kindofwhitetiger"', summary="A new song.")]
    return out


def run(answer=None, history=None, today=WED, monkeypatch=None, data=None):
    prompts = []

    def fake(prompt, shape, models, key):
        prompts.append(prompt)
        return answer(prompt) if callable(answer) else answer
    monkeypatch.setattr(reads, "ask_gemini", fake)
    picks, log = reads.make_picks(data or found(), RCFG, TASTE, history or {}, today, "k")
    return picks, log, prompts[0]


def test_all_slots_and_paywall_label(monkeypatch):
    picks, log, _ = run(monkeypatch=monkeypatch)
    assert [r["label"] for r in picks["reads"]] == [RCFG["slots"][s]["label"] for s in RCFG["weekday_slots"]]
    assert picks["reads"][2]["access"] == "Paywalled"
    assert not picks["by_gemini"]
    assert picks["music"]["title"] == "kindofwhitetiger"
    assert len(log["seen"]) == 6


def test_weekend_is_shorter_and_story_first(monkeypatch):
    picks, _, prompt = run(today=SAT, monkeypatch=monkeypatch)
    assert [r["label"] for r in picks["reads"]] == ["Short story", "Essay", "Out of your comfort zone"]
    assert "weekend" in prompt


def test_gemini_choice_used_and_bad_or_cross_slot_ids_rejected(monkeypatch):
    answer = {"reads": [{"slot": "essay", "id": "a2", "why": "Good."},
                        {"slot": "story", "id": "zzz", "why": "Invented."},
                        {"slot": "life", "id": "a0", "why": "Wrong slot."}], "music": {}}
    picks, _, _ = run(answer, monkeypatch=monkeypatch)
    by = {r["label"]: r for r in picks["reads"]}
    assert (by["Essay"]["title"], by["Essay"]["why"]) == ("Tessay2", "Good.")
    assert (by["Short story"]["title"], by["Short story"]["why"]) == ("Tstory0", "")
    assert by["Life"]["title"] == "Tlife0"


def test_nothing_repeats(monkeypatch):
    history = {}
    titles = []
    for _ in range(3):
        picks, log, _ = run(history=history, monkeypatch=monkeypatch)
        titles += [r["title"] for r in picks["reads"]]
        history = {k: history.get(k, []) + log[k] for k in log}
    assert len(titles) == len(set(titles)) == 15


def test_music_must_be_in_the_listing(monkeypatch):
    invented = {"reads": [], "music": {"id": "a16", "artist": "Dating", "title": "Fake Song", "why": "x"}}
    picks, _, _ = run(invented, monkeypatch=monkeypatch)
    assert picks["music"]["title"] == "kindofwhitetiger"
    assert picks["music"]["url"] == "https://open.spotify.com/search/Dating%20kindofwhitetiger"


def book(slot, piece="Kafka and His Precursors"):
    return {"slot": slot, "piece": piece, "book_title": "Labyrinths", "author": "Jorge Luis Borges", "why": "Strange."}


def test_books_allowed_in_every_slot_without_a_cap(monkeypatch):
    monkeypatch.setattr(reads, "find_isbn", lambda t, a: "9780811216999")
    past = {"books": [{"date": "2026-12-29", "piece": f"P{i}", "author": "A"} for i in range(50)]}
    answer = {"reads": [], "music": {}, "books": [book(s, f"Piece {s}") for s in RCFG["weekday_slots"]]}
    picks, log, _ = run(answer, history=past, monkeypatch=monkeypatch)
    assert [r["kind"] for r in picks["reads"]] == ["book"] * 5 and len(log["books"]) == 5


def test_unverified_or_repeated_book_falls_back_to_article(monkeypatch):
    answer = {"reads": [{"slot": "essay", "id": "a1", "why": "Backup."}], "music": {}, "books": [book("essay")]}
    monkeypatch.setattr(reads, "find_isbn", lambda t, a: None)
    picks, log, _ = run(answer, monkeypatch=monkeypatch)
    assert picks["reads"][0]["title"] == "Tessay1" and not log["books"]
    monkeypatch.setattr(reads, "find_isbn", lambda t, a: "9780811216999")
    past = {"books": [{"date": "2026-12-01", "piece": "Kafka and his precursors", "author": "Jorge Luis Borges"}]}
    picks, _, _ = run(answer, history=past, monkeypatch=monkeypatch)
    assert picks["reads"][0]["kind"] == "article"


def ol(monkeypatch, author, editions):
    class R:
        def __init__(self, data): self.data = data
        def raise_for_status(self): pass
        def json(self): return self.data

    def get(url, **kw):
        if "search.json" in url:
            return R({"docs": [{"key": "/works/OL1W", "title": "Labyrinths", "author_name": [author]}]})
        return R({"entries": editions})
    monkeypatch.setattr(reads.requests, "get", get)


ENG = [{"key": "/languages/eng"}]


def test_isbn_lookup(monkeypatch):
    eds = [{"title": "Labyrinthes", "languages": [{"key": "/languages/fre"}], "isbn_13": ["9782070116669"]},
           {"title": "Labyrinths", "languages": ENG, "isbn_13": ["9780811216990"]},     # bad check digit
           {"title": "Labyrinths", "languages": ENG, "isbn_13": ["978-0-8112-1699-9"], "publish_date": "May 2007"}]
    ol(monkeypatch, "Jorge Luis Borges", eds)
    assert reads.find_isbn("Labyrinths", "Jorge Luis Borges") == "9780811216999"
    ol(monkeypatch, "Someone Else", eds)
    assert reads.find_isbn("Labyrinths", "Jorge Luis Borges") is None


def test_shortlist_mixes_sources_and_filters():
    items = [entry(i, "Busy", 0) for i in range(30)] + [entry("q", "Quiet", 9), entry("old", "Quiet", 99),
             entry("w", "Quiet", 1, title="The Watchlist: December")]
    got = reads.shortlist(items, set(), WED, 30, RCFG["skip_titles"])
    assert len(got) == 12 and [e["title"] for e in got if e["source"] == "Quiet"] == ["Tq"]
    assert all(e["source"] == "Quiet" for e in reads.shortlist(items, set(), WED, 30, (), ["Busy"]))


class Resp:
    def __init__(self, code, text="{}"):
        self.status_code, self.text = code, text
    def raise_for_status(self):
        if self.status_code >= 400:
            raise reads.requests.HTTPError(response=self)
    def json(self):
        return {"candidates": [{"content": {"parts": [{"text": self.text}]}}]}


@pytest.mark.parametrize("codes,calls", [([200], 1), ([400, 200], 2), ([429, 200], 2), ([429, 503, 404], 3)])
def test_gemini_retries(monkeypatch, codes, calls):
    log = []

    def post(url, **kw):
        assert "key" not in url
        log.append(url)
        return Resp(codes[len(log) - 1], '{"reads": []}')
    monkeypatch.setattr(reads.requests, "post", post)
    got = reads.ask_gemini("p", {}, ["m1", "m2", "m3"], "k")
    assert len(log) == calls and (got == {"reads": []}) == (codes[-1] == 200)


def test_same_day_reuses_picks(monkeypatch):
    monkeypatch.setattr(reads, "gather", lambda r: found())
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    first, history = reads.daily_picks({}, {}, WED)
    monkeypatch.setattr(reads, "gather", lambda r: 1 / 0)
    assert reads.daily_picks({}, history, WED)[0] == first


def test_real_rss_is_parsed(monkeypatch):
    xml = b"""<?xml version="1.0"?><rss version="2.0"><channel><title>c</title>
    <item><title>A &amp;amp; B</title><link>https://a.com/1</link><description>&lt;p&gt;Hi &lt;b&gt;you&lt;/b&gt;&lt;/p&gt;</description>
    <pubDate>Tue, 29 Dec 2026 12:00:00 GMT</pubDate></item>
    <item><title>Bad</title><link>javascript:alert(1)</link></item></channel></rss>"""
    r = Resp(200); r.content = xml
    monkeypatch.setattr(reads.requests, "get", lambda *a, **k: r)
    got, err = reads.fetch_feed({"name": "N", "url": "u"})
    assert err is None and len(got) == 1
    assert got[0]["title"] == "A & B" and got[0]["summary"] == "Hi you" and got[0]["date"] == date(2026, 12, 29)
