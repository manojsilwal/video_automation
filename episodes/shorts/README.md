# StockMarketBench Shorts / TikTok / Reels

Two complementary workflows built on the native `1080×1920@30/1 CFR yuv420p BT.709` (`-16.0 LUFS` / `-1.5 dBTP`, zero BGM) vertical pipeline:

1. **Instant zero-quota 9:16 re-cuts of all 9 existing episodes** (`ep-101`–`ep-109`):
   - Strips every 7–17s greeting intro, cliché filler, and dead-end `"thanks for watching"` outro.
   - Refreshes kinetic burned-in captions every ~2 seconds, strictly clear of right-edge buttons (`x <= 918`) and bottom 20% UI (`y <= 1540`).
   - Adds a frame-0 viral hook banner, live key-stat card next to the circular presenter, and ending comment-trigger CTA banner.
   - Run: `python3 -m entrypoints.cli shorts-recut --all --run-qa --no-whisper`
   - Outputs: `jobs/<ep>/shorts/<ep>_short_9x16.mp4`, `.vtt`, `.srt`, and `metadata.json`.

2. **Next-gen real-ticker viral-hook v2 templates** (`short-101`–`short-109`):
   - Domain-scoped under `qa/lessons_domains/investor_academy_shorts.json`.
   - Zero greetings, zero dead-end outros, zero cross-episode callbacks, real public tickers side by side (`AAPL`, `MSFT`, `GOOG`, `AMZN`, `COST`, `BA`, `META`, `NVDA`, `SPY`).
   - Run any pilot when Gemini Web quota is available:
     `python3 -m entrypoints.cli harness-run --request episodes/shorts/short-103/video_request.json --live --resume --verbose`

## Recommended Posting Priority (from YouTube Audit)
1. **#9 — 5-Point Checklist** (`ep-109` / `short-109`): *Pin as standalone entry point.*
2. **#3 — Rainy-Day Debt Test** (`ep-106` / `short-103`): *Strongest contrast hook (`$50K Cash vs. $90K Debt`).*
3. **#8 — 3-Step Stock Check** (`ep-103` / `short-108`): *Live walkthrough on `AAPL`.*
4. **#6 — Compounding** (`ep-107` / `short-106`): *`$1,000 → $17,000` math hook.*
5. **#2 — Free Cash Flow** (`ep-105` / `short-102`): *Why "profitable" companies run out of cash.*
6. **#5 — Margin of Safety** (`ep-102` / `short-105`): *10-ton bridge rule.*
7. **#7 — Emotional Swings** (`ep-108` / `short-107`): *`$80 Monday, $35 Friday`.*
8. **#1 — Price vs. Value** (`ep-101` / `short-101`): *Price tag vs. real cash.*
9. **#4 — Economic Moats** (`ep-104` / `short-104`): *3 shields vs. copycats.*

See `episodes/shorts/shorts_catalog.json` for full YouTube Shorts titles, A/B alt titles, TikTok/Reels captions, pinned comments, and hashtags.
