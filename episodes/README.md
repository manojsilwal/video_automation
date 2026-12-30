# Investor Academy Micro-Episodes

All `investor_academy` episodes follow the **1–2 minute layman micro-episode standard** stored in [`qa/lessons_domains/investor_academy.json`](../qa/lessons_domains/investor_academy.json):

- **Course Welcome (`ep-000`):** `layout: "fullscreen_only"` — full presenter introduces the academy, curriculum, and what to expect at course completion.
- **Lesson Content (`ep-101+`):** `layout: "pip_only"` — presenter stays in the **264px glowing circular PiP at bottom-right** (`14%` caption-safe), while the main `1920x1080` canvas plays **30fps animated pictorial explanations + live StockMarketBench demo** (custom scenes can be authored via Gemini **`Neon High`** with zero Veo video quota!).
- **Length:** `60–120 s` (`6–12` beats × `10 s` each, silence-trimmed on assembly)
- **Scope:** `1–2` focused ideas per episode, plain layman English, concrete everyday example, zero rushing
- **Pacing:** `130 WPM`, `<= 20` words per `10 s` beat, calm closing pause
- **Audio:** Zero background music (`background_music: false`), `-16.0 LUFS` / `-1.5 dBTP`

## Starter Series

| Episode | Layout | Title | Beats | Target Runtime | Focus |
| :--- | :---: | :--- | :---: | :---: | :--- |
| [`ep-000`](ep-000/video_request.json) | `fullscreen_only` | Welcome to StockMarketBench Investor Academy | 6 | ~60 s | Course intro, contents, and completion outcomes |
| [`ep-101`](ep-101/video_request.json) | `pip_only` | Price vs. True Value: The Simple Bakery Test | 10 | ~84 s | Pictorial bakery math + animated live demo |
| [`ep-102`](ep-102/video_request.json) | `pip_only` | Margin of Safety: Your Built-In Cushion | 9 | ~75 s | Bridge analogy + slow-year bakery stress test |
| [`ep-103`](ep-103/video_request.json) | `pip_only` | Check Any Stock in 3 Easy Steps on StockMarketBench | 9 | ~75 s | 3-step live StockMarketBench walkthrough |

## Batch 2 — Business Quality & Cash Flow

| Episode | Layout | Title | Beats | Target Runtime | Focus |
| :--- | :---: | :--- | :---: | :---: | :--- |
| [`ep-104`](ep-104/video_request.json) | `pip_only` | Economic Moats: Why Great Businesses Stay Ahead | 9 | ~75 s | Castle moat analogy, 3 moat pillars & 5-yr margin demo |
| [`ep-105`](ep-105/video_request.json) | `pip_only` | Revenue, Profit, and Free Cash Flow: Follow the Real Cash | 9 | ~75 s | Lemonade stand cash funnel (`$100` → `$40` → `$25` FCF) |
| [`ep-106`](ep-106/video_request.json) | `pip_only` | Debt and Balance Sheets: Passing the Rainy-Day Test | 9 | ~75 s | Twin flower shops storm test & cash-vs-debt scale |

## Batch 3 — Compounding, Mindset & Course Finale

| Episode | Layout | Title | Beats | Target Runtime | Focus |
| :--- | :---: | :--- | :---: | :---: | :--- |
| [`ep-107`](ep-107/video_request.json) | `pip_only` | Compounding: The Snowball Rolling Downhill | 9 | ~75 s | Rolling snowball hill + `$1K → $17.4K` 30-yr curve |
| [`ep-108`](ep-108/video_request.json) | `pip_only` | Mr. Market: Staying Calm When Prices Swing | 9 | ~75 s | Mood swings (`$80` vs `$35`) around `$60` value + watchlist |
| [`ep-109`](ep-109/video_request.json) | `pip_only` | Your 5-Point Calm Investor Checklist & Graduation | 9 | ~75 s | 5-point checklist recap + completion crest |

## Generate a Custom Animated JS Scene with Gemini `Neon High` (Zero Video Quota)

```bash
python3 -m entrypoints.cli neon-scene-gen \
  --request episodes/ep-101/video_request.json \
  --beat ep-101_010 \
  --out jobs/ep-101/neon_scenes/ep-101_010.html \
  --profile-dir ~/.video-factory/chrome-profiles/gemini-web-2
```

Then run `harness-run --request episodes/ep-101/video_request.json --live --resume --verbose` to composite it directly into the `1080p@30fps` final video!
