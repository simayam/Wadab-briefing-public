#!/usr/bin/env python3
"""
Davao briefing bot â€” runs the morning news briefing and NBA final alerts.
Usage:
    python briefing.py morning   # weather + politics + national + local (Davao)
    python briefing.py nba        # push each newly-completed NBA final once

Config comes from environment variables:
    TELEGRAM_BOT_TOKEN   (required)
    TELEGRAM_CHAT_ID     (required)

NBA state (already-sent game ids) is persisted to nba_state.json so the
workflow can commit it back to the repo between runs.
"""

import json
import os
import re
import sys
import urllib.request
import urllib.parse
from datetime import datetime, timezone, timedelta
from xml.etree import ElementTree as ET

TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
CHAT = os.environ.get("TELEGRAM_CHAT_ID", "").strip()
STATE_FILE = os.path.join(os.path.dirname(__file__), "..", "nba_state.json")

PHT = timezone(timedelta(hours=8))
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"

FEEDS = {
    "Rappler": "https://www.rappler.com/feed/",
    "Inquirer": "https://www.inquirer.net/feed",
    "Interaksyon": "https://www.interaksyon.com/feed/",
    "Davao Today": "https://davaotoday.com/feed/",
    "MindaNews": "https://mindanews.com/feed/",
}

LOCAL_FEEDS = ("Davao Today", "MindaNews")

AI_FEEDS = {
    "Hacker News": "https://news.ycombinator.com/rss",
    "MIT Technology Review": "https://www.technologyreview.com/topic/artificial-intelligence/feed",
    "Medium AI": "https://medium.com/feed/tag/artificial-intelligence",
}

# Priority AI topics: searched on Google News and shown before general AI news.
AI_PRIORITY_FEEDS = {
    "Hermes agent": "https://news.google.com/rss/search?q=%22Hermes%22+AI+agent+when:7d&hl=en-US&gl=US&ceid=US:en",
    "n8n": "https://news.google.com/rss/search?q=n8n+automation+when:7d&hl=en-US&gl=US&ceid=US:en",
    "OpenCode": "https://news.google.com/rss/search?q=OpenCode+AI+coding+when:7d&hl=en-US&gl=US&ceid=US:en",
    "Chinese open-weight AI": "https://news.google.com/rss/search?q=Chinese+open-weight+AI+model+when:7d&hl=en-US&gl=US&ceid=US:en",
}

AI_PRIORITY_RE = re.compile(
    r"\bhermes\b|\bn8n\b|\bopencode\b|deepseek|qwen|\bkimi\b|moonshot|zhipu|\bglm\b|minimax|"
    r"open[- ]?weight|chinese (?:ai|model|llm|lab|startup)",
    re.I,
)

# Markets ticker configuration
GOLD_SYMBOL = "GC=F"

POL_RE = re.compile(
    r"politic|senat|congress|presiden|marcos|duterte|impeach|bill|diplom|"
    r"china|sea|ruling|court|election|house|speaker|vice president|icc",
    re.I,
)


def http_get(url, headers=None):
    req = urllib.request.Request(url, headers=headers or {"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=30) as r:
        return r.read().decode("utf-8", "replace")


def http_json(url, headers=None):
    return json.loads(http_get(url, headers))


def telegram(text):
    if not TOKEN or not CHAT:
        print("Missing TELEGRAM_BOT_TOKEN / TELEGRAM_CHAT_ID", file=sys.stderr)
        sys.exit(1)
    payload = json.dumps(
        {
            "chat_id": CHAT,
            "text": text,
            "parse_mode": "HTML",
            "disable_web_page_preview": True,
        }
    ).encode("utf-8")
    req = urllib.request.Request(
        f"https://api.telegram.org/bot{TOKEN}/sendMessage",
        data=payload,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.loads(r.read().decode("utf-8", "replace"))


def esc(s):
    return (
        str(s)
        .replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
    )


def parse_rss(xml):
    items = []
    try:
        root = ET.fromstring(xml)
    except ET.ParseError:
        return items
    # RSS 2.0 <item>
    for item in root.iter("item"):
        title = (item.findtext("title") or "").strip()
        link = (item.findtext("link") or "").strip()
        title = re.sub(r"\s+", " ", title)
        if title:
            items.append({"title": title, "link": link})
    # Atom <entry>
    ATOM = "{http://www.w3.org/2005/Atom}"
    for entry in root.iter(ATOM + "entry"):
        title = (entry.findtext(ATOM + "title") or "").strip()
        link = ""
        for l in entry.findall(ATOM + "link"):
            href = l.get("href")
            if href:
                link = href
                break
        title = re.sub(r"\s+", " ", title)
        if title:
            items.append({"title": title, "link": link})
    return items


def grab(url):
    try:
        return parse_rss(http_get(url))
    except Exception:
        return []


def grab_mixed(feeds, per_feed=3):
    """Round-robin items across feeds so every source gets a turn in the list."""
    lists = [grab(url) for url in feeds.values()]
    out = []
    for i in range(per_feed):
        for items in lists:
            if i < len(items):
                out.append(items[i])
    return out


def local_headlines(data):
    """Davao Today + MindaNews fallback, de-duplicated by title."""
    seen, out = set(), []
    for name in LOCAL_FEEDS:
        for item in data.get(name, []):
            if item["title"] in seen:
                continue
            seen.add(item["title"])
            out.append(item)
    return out


def grab_ai(limit=4):
    """AI headlines with priority topics (Hermes, n8n, OpenCode, Chinese
    open-weight models) ranked first, round-robin across sources."""
    seen = set()

    def dedupe(items):
        fresh = []
        for item in items:
            title = (item.get("title") or "").strip()
            key = title.lower()
            if not title or key in seen:
                continue
            seen.add(key)
            fresh.append(item)
        return fresh

    priority_lists = [grab(url) for url in AI_PRIORITY_FEEDS.values()]
    priority = []
    for i in range(max((len(lst) for lst in priority_lists), default=0)):
        for lst in priority_lists:
            if i < len(lst):
                priority.append(lst[i])
    priority = dedupe(
        [i for i in priority if AI_PRIORITY_RE.search(i["title"])]
    )

    general = dedupe(grab_mixed(AI_FEEDS, per_feed=5))
    return (priority + general)[:limit]


def yahoo_quote(symbol):
    try:
        q = urllib.parse.quote(symbol)
        data = http_json(
            f"https://query1.finance.yahoo.com/v8/finance/chart/{q}?interval=1d&range=1d"
        )
        meta = data["chart"]["result"][0]["meta"]
        return meta.get("regularMarketPrice")
    except Exception:
        return None


def crypto_prices():
    try:
        return http_json(
            "https://api.coingecko.com/api/v3/simple/price?"
            "ids=bitcoin,ethereum&vs_currencies=usd&include_24hr_change=true"
        )
    except Exception:
        return {}


def fmt_price(x):
    if x is None:
        return "\u2014"
    if x >= 1000:
        return f"{x:,.0f}"
    return f"{x:,.2f}"


def build_markets():
    lines = []
    crypto = crypto_prices()
    btc = crypto.get("bitcoin", {})
    eth = crypto.get("ethereum", {})
    if btc or eth:
        seg = []
        if btc:
            chg = btc.get("usd_24h_change")
            chg_s = f" ({chg:+.1f}%)" if chg is not None else ""
            seg.append(f"BTC ${fmt_price(btc.get('usd'))}{chg_s}")
        if eth:
            chg = eth.get("usd_24h_change")
            chg_s = f" ({chg:+.1f}%)" if chg is not None else ""
            seg.append(f"ETH ${fmt_price(eth.get('usd'))}{chg_s}")
        if seg:
            lines.append("Crypto: " + " \u00b7 ".join(seg))

    gold = yahoo_quote(GOLD_SYMBOL)
    if gold is not None:
        lines.append(f"Gold: ${fmt_price(gold)}/oz")

    return "\n".join(lines)


# ---------------------------------------------------------------- morning
def run_morning():
    data = {name: grab(url) for name, url in FEEDS.items()}
    ai = grab_ai()

    weather = None
    try:
        geo = http_json(
            "https://geocoding-api.open-meteo.com/v1/search?name=Davao%20City&count=1"
        )
        loc = geo["results"][0]
        weather = http_json(
            "https://api.open-meteo.com/v1/forecast?"
            f"latitude={loc['latitude']}&longitude={loc['longitude']}"
            "&current=temperature_2m,relative_humidity_2m"
            "&daily=temperature_2m_max,temperature_2m_min,precipitation_probability_max"
            "&timezone=Asia/Manila&forecast_days=1"
        )
    except Exception:
        weather = None

    local = local_headlines(data)
    national_all = [i for name, items in data.items() if name not in LOCAL_FEEDS for i in items]
    pol = [i for i in national_all if POL_RE.search(i["title"])]
    pol_titles = {i["title"] for i in pol}
    national = [i for i in national_all if i["title"] not in pol_titles]

    def line(i):
        return f"\u2022 <a href=\"{esc(i['link'] or '#')}\">{esc(i['title'])}</a>"

    def block(items, n, empty):
        return "\n".join(line(i) for i in items[:n]) or f"<i>{empty}</i>"

    now = datetime.now(PHT)
    date_str = f"{now.strftime('%A, %b')} {now.day}"

    msg = f"<b>\u2600\ufe0f Good morning \u2014 Davao City</b>\n<i>{esc(date_str)} \u00b7 6:00 AM PHT</i>\n"

    if weather and weather.get("current"):
        c = weather["current"]
        d = weather["daily"]
        msg += (
            f"\n\n<b>WEATHER</b>\nNow {c['temperature_2m']}\u00b0C, "
            f"humidity {c['relative_humidity_2m']}%.\n"
            f"High {d['temperature_2m_max'][0]}\u00b0 / Low {d['temperature_2m_min'][0]}\u00b0.\n"
            f"Rain chance: {d['precipitation_probability_max'][0]}%."
        )

    markets = build_markets()

    if markets:
        msg += "\n\n<b>MARKETS</b>\n" + markets

    msg += "\n\n<b>POLITICS</b>\n" + block(pol, 3, "No major political headlines today.")
    msg += "\n\n<b>NATIONAL</b>\n" + block(national, 4, "No major national headlines today.")
    msg += "\n\n<b>AI NEWS</b>\n" + block(ai, 4, "No major AI headlines today.")
    msg += "\n\n<b>LOCAL \u2014 DAVAO</b>\n" + block(local, 3, "No local headlines today.")
    msg += "\n\n<i>Sources: Rappler, Inquirer, Interaksyon, Davao Today, MindaNews, Hacker News, MIT Technology Review, Medium, Google News (priority AI topics)</i>"

    if len(msg) > 4000:
        msg = msg[:3990] + "\u2026"

    telegram(msg)
    print("morning briefing sent")


# ---------------------------------------------------------------- nba
def load_state():
    try:
        with open(STATE_FILE, "r", encoding="utf-8") as f:
            return set(json.load(f))
    except Exception:
        return set()


def save_state(ids):
    with open(STATE_FILE, "w", encoding="utf-8") as f:
        json.dump(sorted(ids)[-300:], f)


NBA_STATS = {"points": "p", "rebounds": "r", "assists": "a"}


def nba_leaders(competitor):
    """Compact stat-leader line for one team, e.g. 'Alperen Sengun 35p 12r 8a'."""
    order, by_name = [], {}
    for cat in competitor.get("leaders") or []:
        key = cat.get("name")
        if key not in NBA_STATS:
            continue
        top = (cat.get("leaders") or [{}])[0]
        name = (top.get("athlete") or {}).get("displayName") or ""
        val = top.get("displayValue") or ""
        if not name or not val:
            continue
        if name not in by_name:
            by_name[name] = []
            order.append(name)
        by_name[name].append(f"{val}{NBA_STATS[key]}")
    return " \u00b7 ".join(f"{esc(n)} {' '.join(by_name[n])}" for n in order[:2])


def run_nba():
    board = http_json(
        "https://site.api.espn.com/apis/site/v2/sports/basketball/nba/scoreboard",
        headers={"User-Agent": UA},
    )
    events = board.get("events", [])

    # First ever run: seed silently so we don't dump old results.
    if not os.path.exists(STATE_FILE):
        seed = {
            e["id"]
            for e in events
            if e.get("status", {}).get("type", {}).get("completed")
        }
        save_state(seed)
        print("nba state seeded")
        return

    sent = load_state()
    finals = []
    for e in events:
        status = e.get("status", {}).get("type", {})
        if not status.get("completed") or e["id"] in sent:
            continue
        comp = (e.get("competitions") or [{}])[0].get("competitors", [])
        away = next((c for c in comp if c.get("homeAway") == "away"), None)
        home = next((c for c in comp if c.get("homeAway") == "home"), None)
        if not away or not home:
            continue
        a, h = float(away["score"]), float(home["score"])
        winner, loser = (away, home) if a > h else (home, away)
        ot = ""
        if re.search(r"OT", status.get("name", ""), re.I):
            ot = " (OT)"
        link = (e.get("links") or [{}])[0].get("href", "")
        text = (
            f"\U0001F3C0 <b>FINAL{ot}</b>\n"
            f"{esc(winner['team']['displayName'])} <b>{winner['score']}</b> \u2014 "
            f"{esc(loser['team']['displayName'])} {loser['score']}\n"
        )
        for side in (winner, loser):
            stats = nba_leaders(side)
            if stats:
                team = side.get("team") or {}
                abbr = team.get("abbreviation") or team.get("shortDisplayName") or ""
                text += f"{esc(abbr)}: {stats}\n"
        text += link
        finals.append((e["id"], text))
        sent.add(e["id"])

    for _id, text in finals:
        telegram(text)

    if finals:
        save_state(sent)
    print(f"nba finals sent: {len(finals)}")


# ---------------------------------------------------------------- sunday digest
def run_sunday():
    data = {name: grab(url) for name, url in FEEDS.items()}
    ai = grab_ai()

    # Weekend / next-days weather outlook
    outlook = None
    try:
        geo = http_json(
            "https://geocoding-api.open-meteo.com/v1/search?name=Davao%20City&count=1"
        )
        loc = geo["results"][0]
        outlook = http_json(
            "https://api.open-meteo.com/v1/forecast?"
            f"latitude={loc['latitude']}&longitude={loc['longitude']}"
            "&daily=temperature_2m_max,temperature_2m_min,precipitation_probability_max"
            "&timezone=Asia/Manila&forecast_days=3"
        )
    except Exception:
        outlook = None

    local = local_headlines(data)
    national_all = [i for name, items in data.items() if name not in LOCAL_FEEDS for i in items]
    pol = [i for i in national_all if POL_RE.search(i["title"])]
    pol_titles = {i["title"] for i in pol}
    national = [i for i in national_all if i["title"] not in pol_titles]

    # De-dupe across everything for the "top stories" and "worth a read" pools
    seen = set()
    top_pool = []
    for i in pol + national + ai:
        if i["title"] in seen:
            continue
        seen.add(i["title"])
        top_pool.append(i)
    reads_pool = [i for i in local if i["title"] not in seen]

    def line(i):
        return f"\u2022 <a href=\"{esc(i['link'] or '#')}\">{esc(i['title'])}</a>"

    def block(items, n, empty):
        return "\n".join(line(i) for i in items[:n]) or f"<i>{empty}</i>"

    now = datetime.now(PHT)
    date_str = f"{now.strftime('%A, %b')} {now.day}"

    msg = f"<b>\U0001F4F0 Sunday Digest \u2014 Week in Review</b>\n<i>{esc(date_str)} \u00b7 8:00 AM PHT</i>\n"

    if outlook and outlook.get("daily"):
        d = outlook["daily"]
        days = []
        for idx in range(len(d["time"])):
            try:
                day = datetime.strptime(d["time"][idx], "%Y-%m-%d").strftime("%a")
            except Exception:
                day = d["time"][idx]
            days.append(
                f"{day} {d['temperature_2m_max'][idx]}\u00b0/{d['temperature_2m_min'][idx]}\u00b0 "
                f"({d['precipitation_probability_max'][idx]}% rain)"
            )
        msg += "\n\n<b>OUTLOOK</b>\n" + "\n".join(days)

    markets = build_markets()
    if markets:
        msg += "\n\n<b>MARKETS</b>\n" + markets

    msg += "\n\n<b>TOP STORIES THIS WEEK</b>\n" + block(top_pool, 9, "No major stories this week.")
    msg += "\n\n<b>WORTH A READ</b>\n" + block(reads_pool, 3, "Nothing long-form this week.")
    msg += "\n\n<i>Sources: Rappler, Inquirer, Interaksyon, Davao Today, MindaNews, Hacker News, MIT Technology Review, Medium, Google News (priority AI topics)</i>"

    if len(msg) > 4000:
        msg = msg[:3990] + "\u2026"

    telegram(msg)
    print("sunday digest sent")


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    if cmd == "morning":
        run_morning()
    elif cmd == "nba":
        run_nba()
    elif cmd == "sunday":
        run_sunday()
    else:
        print("usage: briefing.py [morning|nba|sunday]", file=sys.stderr)
        sys.exit(2)