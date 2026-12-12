# Davao Briefing Bot ☀️🏀

Always-on daily news briefing + NBA final alerts delivered to Telegram.
Runs in the cloud on **GitHub Actions** — your laptop can be off.

- **Morning briefing** — every day at **6:00 AM PHT**: Davao City weather,
  a markets ticker (crypto and gold), politics, national, AI, and local news,
  each headline linking to the full article.
  AI news prioritises Hermes agent, n8n, OpenCode, and Chinese open-weight
  frontier models (via Google News), then Hacker News, MIT Technology Review,
  and Medium; local news from Davao Today with MindaNews as fallback;
  market data from Yahoo Finance and CoinGecko.
- **Sunday Digest** — every **Sunday at 8:00 AM PHT**: a week-in-review with a
  3-day weather outlook, markets snapshot, top stories of the week, and weekend
  reads. Arrives in addition to the regular morning briefing.
- **NBA Game Final Scores** — every **3–5 minutes** during game windows (8 AM–11 PM PHT),
  one card per game the moment it goes final, with each team's top points/rebounds/assists
  leaders and a link to the full game.

---

## One-time setup (~5 minutes)

### 1. Create a GitHub repo
Create a new **public** repo (public = unlimited Actions minutes, needed for the
every-5-min NBA job). Push this folder to it:

```bash
cd davao-briefing
git init
git add .
git commit -m "initial"
git branch -M main
git remote add origin https://github.com/<you>/<repo>.git
git push -u origin main
```

### 2. Add your Telegram credentials as secrets
In the repo: **Settings → Secrets and variables → Actions → New repository secret**.
Add two secrets:

| Name | Value |
|------|-------|
| `TELEGRAM_BOT_TOKEN` | your @BotFather token |
| `TELEGRAM_CHAT_ID`   | your chat id (e.g. `6107651499`) |

### 3. Enable Actions
Repo **Actions** tab → enable workflows if prompted.

### 4. Test immediately (optional)
**Actions → "Morning Briefing" → Run workflow** (and same for "NBA Results").
A message should land in your Telegram within a minute.

That's it — it now runs 24/7, laptop off or not.

---

## Notes & limits

- **GitHub cron can be delayed** by a few minutes (it's best-effort, not exact).
  The morning briefing may arrive a little after 6:00; NBA cards within ~5–10 min
  of the final.
- **Scheduled workflows disable after 60 days of repo inactivity.** Push any commit
  (or run manually) at least every couple of months to keep them alive.
- **Make the repo public** for unlimited minutes. Secrets are encrypted and not
  visible to others, even on public repos.
- **NBA first run seeds silently** (records already-finished games without sending),
  so you only get *new* finals going forward.
- To change sources, times, or section sizes, edit `scripts/briefing.py` and the
  `cron` lines in `.github/workflows/*.yml`.

## Files
- `scripts/briefing.py` — all the logic (stdlib only, no dependencies)
- `.github/workflows/morning.yml` — daily 6:00 AM PHT
- `.github/workflows/sunday.yml` — Sundays 8:00 AM PHT (week in review)
- `.github/workflows/nba.yml` — every 5 min during game windows
- `nba_state.json` — tracks sent games (auto-managed)