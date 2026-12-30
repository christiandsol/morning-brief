"""The daily long-form video, from the channels in reading.yaml.

Uses YouTube's official API because its RSS feeds don't include a video's
length. Costs about 3 units of the free 10,000 a day for each channel.
"""
import random
import re
from concurrent.futures import ThreadPoolExecutor
from datetime import date

import requests

API = "https://youtube.googleapis.com/youtube/v3"


def minutes(duration):
    """ISO 8601 duration, such as PT1H12M30S, in whole minutes."""
    m = re.fullmatch(r"P(?:(\d+)D)?(?:T(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?)?", duration or "")
    if not m:
        return 0
    days, hours, mins, _ = (int(x or 0) for x in m.groups())
    return days * 1440 + hours * 60 + mins


def length_label(mins):
    hours, rest = divmod(mins, 60)
    if not hours:
        return f"{mins} min"
    return f"{hours} hr {rest} min" if rest else f"{hours} hr"


def call(path, key, **params):
    resp = requests.get(f"{API}/{path}", params=params, headers={"X-goog-api-key": key}, timeout=20)
    resp.raise_for_status()
    return resp.json().get("items", [])


def fetch_channel(handle, key, min_minutes):
    """Return (videos, error) from a channel's latest 50 uploads."""
    try:
        found = call("channels", key, part="contentDetails", forHandle=handle)
        if not found:
            return [], "no channel with that handle"
        uploads = found[0]["contentDetails"]["relatedPlaylists"]["uploads"]
        ids = [i["contentDetails"]["videoId"]
               for i in call("playlistItems", key, part="contentDetails", playlistId=uploads, maxResults=50)]
        out = []
        for v in call("videos", key, part="snippet,contentDetails", id=",".join(ids)) if ids else []:
            mins, info = minutes(v["contentDetails"].get("duration")), v["snippet"]
            if mins < min_minutes or info.get("liveBroadcastContent", "none") != "none":
                continue
            out.append({"title": info["title"], "url": f"https://youtu.be/{v['id']}",
                        "source": info["channelTitle"], "minutes": mins,
                        "summary": re.sub(r"\s+", " ", re.sub(r"https?://\S+", "", info.get("description", "")))[:300],
                        "date": date.fromisoformat(info["publishedAt"][:10])})
        return out, None if out else f"nothing over {min_minutes} minutes in the latest 50"
    except requests.HTTPError as err:
        return [], f"HTTP {err.response.status_code}"
    except Exception as err:
        return [], type(err).__name__


def fetch_all(vcfg, key):
    """[(handle, videos, error)] for every channel."""
    with ThreadPoolExecutor(8) as pool:
        results = pool.map(lambda h: fetch_channel(h, key, vcfg["min_minutes"]), vcfg["channels"])
        return [(h, *r) for h, r in zip(vcfg["channels"], results)]


def options(groups, seen_urls, recent_channels, today):
    """Each channel's newest unseen video plus an older one, skipping channels used lately."""
    rng = random.Random(today.isoformat())
    fresh, used_lately = [], []
    for videos in groups:
        unseen = sorted((v for v in videos if v["url"] not in seen_urls), key=lambda v: v["date"], reverse=True)
        picks = unseen[:1] + (rng.sample(unseen[1:], 1) if len(unseen) > 1 else [])
        if picks:
            (used_lately if picks[0]["source"] in recent_channels else fresh).extend(picks)
    out = fresh or used_lately
    rng.shuffle(out)
    return out
