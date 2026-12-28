# Investor Academy Micro-Episodes

All `investor_academy` episodes follow the **1–2 minute layman micro-episode standard** stored in [`qa/lessons_domains/investor_academy.json`](../qa/lessons_domains/investor_academy.json):

- **Length:** `60–120 s` (`6–12` beats × `10 s` each)
- **Scope:** `1–2` focused ideas per episode (never packed with multiple heavy topics)
- **Teaching style:** Plain layman English, one concrete everyday analogy/example, zero rushing
- **Pacing:** `130 WPM`, `<= 20` words per `10 s` beat, calm closing pause
- **Audio & framing:** Zero background music (`background_music: false`), `-16.0 LUFS` / `-1.5 dBTP`, studio-behind-mic anchor (`avatars/manoj/studio_mic_anchor.png`)

## Starter Series

| Episode | Title | Beats | Target Runtime | Topic Focus | Run Command |
| :--- | :--- | :---: | :---: | :--- | :--- |
| [`ep-101`](ep-101/video_request.json) | Price vs. True Value: The Simple Bakery Test | 10 | ~100 s | Stock price vs. intrinsic value + simple bakery math | `python3 -m entrypoints.cli harness-run --request episodes/ep-101/video_request.json --live --resume --verbose` |
| [`ep-102`](ep-102/video_request.json) | Margin of Safety: Your Built-In Cushion | 9 | ~90 s | Bridge analogy + slow-year bakery cushion | `python3 -m entrypoints.cli harness-run --request episodes/ep-102/video_request.json --live --resume --verbose` |
| [`ep-103`](ep-103/video_request.json) | Check Any Stock in 3 Easy Steps on StockMarketBench | 9 | ~90 s | Quick 3-step live check on stockmarketbench.com | `python3 -m entrypoints.cli harness-run --request episodes/ep-103/video_request.json --live --resume --verbose` |

## Validation

```bash
for ep in ep-101 ep-102 ep-103; do
  python3 -m entrypoints.cli validate --request "episodes/$ep/video_request.json"
  python3 -m entrypoints.cli plan --request "episodes/$ep/video_request.json" --out "/tmp/${ep}_manifest.json"
done
```
