from __future__ import annotations

import json
import os
from pathlib import Path
import re
import shutil
import subprocess
from typing import Any

from assembly.stitcher import (
    BT709_COLOR_ARGS,
    _concat_list_file,
    _has_ffmpeg_filter,
    _probe_video_duration_sec,
    _run_ffmpeg,
    compute_speech_trim_window,
    run_two_pass_loudnorm,
    write_captions,
)

REPO_ROOT = Path(__file__).resolve().parents[1]
RENDER_SHORTS_SCRIPT = REPO_ROOT / "scripts" / "render_shorts_vertical.mjs"
YOUTUBE_PLAYLIST_URL = "https://www.youtube.com/playlist?list=PLJV2t8aCS_JQ"
DEFAULT_CTA_SUBLINE = "Full breakdown linked below ↓"

SHORTS_WIDTH = 1080
SHORTS_HEIGHT = 1920
SHORTS_PIP_DIAMETER = 350
SHORTS_PIP_X = 64
SHORTS_PIP_Y = 1176
SHORTS_STAGE_W = 980
SHORTS_STAGE_H = 552
SHORTS_STAGE_X = 50
SHORTS_STAGE_Y = 368

# Default crop from 1920x1080 animated pictorial bg removes top header bar (y<108)
# and right-side 16:9 PiP ring (x>=1604) while keeping exact 16:9 aspect ratio
# centered tightly on the main pictorial cards.
MOTION_BG_STAGE_CROP = "crop=1480:832:20:108"

_PUNCT_BREAK_RE = re.compile(r"[,.;:!?—]+$")
_NO_END_WORDS = frozenset({"a", "an", "the", "of", "in", "on", "to", "at", "by", "for", "with", "from", "and", "or", "but", "vs", "vs."})


SHORT_RECUT_CONFIGS: dict[str, dict[str, Any]] = {
    "ep-101": {
        "episode_number": 1,
        "slug": "price-vs-true-value",
        "beat_indices": [5, 6, 7, 8, 9],
        "series_tag": "STOCK MATH #1",
        "youtube_short_title": "Why a $40 Stock Can Actually Be Worth $60",
        "alt_titles": [
            "Stock Price vs. Real Value (60-Second Math Check)",
            "Never Confuse a Stock's Price Tag With Its Value",
        ],
        "hook_eyebrow": "PRICE VS. VALUE",
        "hook_headline": "On sale for $40K — earns $6K a year in cash",
        "hook_tone": "cyan",
        "cta_eyebrow": "YOUR TURN",
        "cta_headline": "Drop a ticker below — I'll check its real value",
        "highlight_words": ["$40", "$60", "$40K", "$60K", "$6K", "value", "price", "cash", "shares", "10x"],
        "beat_stats": {
            5: ("THE PRICE TAG", "$40 / share", "1,000 shares available today", "amber"),
            6: ("BUY THE WHOLE SHOP", "$40,000", "1,000 shares × $40 price tag", "amber"),
            7: ("REAL YEARLY CASH", "$6,000 / yr", "Kept after rent, flour & staff", "emerald"),
            8: ("10× CASH VALUE", "$60,000", "10 × $6,000 yearly profit", "emerald"),
            9: ("REAL WORTH PER SHARE", "$60 vs. $40", "Clear $20 gap below true value", "cyan"),
        },
        "tiktok_caption": "Price tag ≠ true value. One quick 40-second math check before you buy any stock. Drop a ticker below and I'll run it next!",
        "reels_caption": "Would you pay $40 for a business worth $60? Here is the simplest way to separate stock price from real business cash value.",
        "pinned_comment": "Drop a stock ticker you're watching — I'll run its Price vs. Value check next!",
        "hashtags": ["#investing", "#stockmarket", "#valueinvesting", "#personalfinance", "#stocks"],
    },
    "ep-102": {
        "episode_number": 5,
        "slug": "margin-of-safety",
        "beat_indices": [2, 3, 4, 5, 6, 7, 8],
        "series_tag": "RISK RULE #5",
        "youtube_short_title": "The 10-Ton Bridge Rule for Not Overpaying on Stocks",
        "alt_titles": [
            "What Happens When Your Stock Math Is Wrong by $10?",
            "Why Smart Investors Demand a 33% Cushion",
        ],
        "hook_eyebrow": "MARGIN OF SAFETY",
        "hook_headline": "Build a 10-ton bridge for a 2-ton car",
        "hook_tone": "emerald",
        "cta_eyebrow": "YOUR TURN",
        "cta_headline": "Drop a ticker — let's check its safety cushion",
        "highlight_words": ["10", "2-ton", "10-ton", "$60", "$40", "$50", "$10", "33%", "cushion", "safety"],
        "beat_stats": {
            2: ("BRIDGE ENGINEERING", "10t vs. 2t", "Extra strength built for surprises", "cyan"),
            3: ("INVESTOR MINDSET", "Plan for Bad Years", "One slow year shouldn't break you", "amber"),
            4: ("PRICE VS. ESTIMATE", "$40 vs. $60", "Market tag sits below true value", "cyan"),
            5: ("MARGIN OF SAFETY", "33% Cushion", "$20 gap below $60 estimate", "emerald"),
            6: ("SLOW YEAR TEST", "$5K Cash", "Down from $6K in a tough year", "rose"),
            7: ("NEW TRUE VALUE", "$50 / share", "10 × $5K = $50K total worth", "amber"),
            8: ("STILL PROTECTED", "+$10 Safe Gap", "$50 worth vs. $40 you paid", "emerald"),
        },
        "tiktok_caption": "Engineers never build a 2-ton bridge for a 2-ton car. Investors shouldn't skip a margin of safety either. Drop a ticker below!",
        "reels_caption": "Even if your business estimate drops in a slow year, a margin of safety keeps you protected. Save this rule before you buy.",
        "pinned_comment": "What % discount below fair value do you wait for before buying? Comment below!",
        "hashtags": ["#investing", "#marginofsafety", "#valueinvesting", "#stockmarket", "#riskmanagement"],
    },
    "ep-103": {
        "episode_number": 8,
        "slug": "3-step-stock-check",
        "beat_indices": [3, 4, 5, 6, 7, 8],
        "series_tag": "3-STEP CHECK",
        "youtube_short_title": "How I Sanity-Check Any Stock in Under 60 Seconds",
        "alt_titles": [
            "3-Step Stock Check (No Spreadsheets Needed)",
            "Cheap or Overpriced? Check Any Stock Fast",
        ],
        "hook_eyebrow": "60-SEC CHECK",
        "hook_headline": "Check any stock in 3 steps — zero spreadsheets",
        "hook_tone": "cyan",
        "cta_eyebrow": "YOUR TURN",
        "cta_headline": "Comment a ticker — I'll run these 3 steps live",
        "highlight_words": ["three", "price", "value", "below", "above", "watchlist", "cushion", "steps"],
        "beat_stats": {
            3: ("START HERE", "Search Any Ticker", "Pick a company you already know", "cyan"),
            4: ("STEP 1", "Today's Price Tag", "What the market charges right now", "amber"),
            5: ("STEP 2", "Value Estimate", "What the business may be worth", "emerald"),
            6: ("STEP 3", "Compare Both", "Is price clearly below value?", "cyan"),
            7: ("GREEN SIGNAL", "Below Value ✓", "Safety cushion worth studying", "emerald"),
            8: ("PATIENCE RULE", "Above Value → Wait", "Save to watchlist, don't chase", "amber"),
        },
        "tiktok_caption": "No complex Excel models required. Here's the exact 3-step sanity check to see if a stock looks cheap or pricey. Comment a ticker!",
        "reels_caption": "Before buying any stock, check price tag vs. value estimate side by side. Save this 3-step checklist.",
        "pinned_comment": "Drop ONE ticker in the comments — I'll run this exact 3-step check on the top comment!",
        "hashtags": ["#stockmarket", "#investingforbeginners", "#stocks", "#stockanalysis", "#investing"],
    },
    "ep-104": {
        "episode_number": 4,
        "slug": "economic-moats",
        "beat_indices": [3, 4, 5, 6, 7, 8],
        "series_tag": "MOAT CHECK #4",
        "youtube_short_title": "3 Reasons Competitors Can't Steal a Company's Customers",
        "alt_titles": [
            "How to Spot a Real Moat (Without Guessing)",
            "Why Great Stocks Keep Winning Year After Year",
        ],
        "hook_eyebrow": "ECONOMIC MOAT",
        "hook_headline": "High profits attract copycats — here's the shield",
        "hook_tone": "amber",
        "cta_eyebrow": "YOUR TURN",
        "cta_headline": "Comment a company with a moat you can't quit",
        "highlight_words": ["copycats", "moat", "brand", "switching", "costs", "steady", "margins", "5-year"],
        "beat_stats": {
            3: ("THE THREAT", "Profits Draw Rivals", "Copycats attack fat margins fast", "rose"),
            4: ("REAL TEST", "Morning Habit", "Loyal regulars beat random corners", "amber"),
            5: ("3 MOAT TYPES", "Habit · Switch · Cost", "The 3 shields that last decades", "cyan"),
            6: ("STICKY REVENUE", "Hard to Leave", "Auto-reorders protect yearly sales", "emerald"),
            7: ("THE PROOF", "Steady Margins", "Holds firm even in tough seasons", "emerald"),
            8: ("CHECK 5-YR TREND", "Flat or Rising ✓", "Customers still choose them first", "cyan"),
        },
        "tiktok_caption": "Two coffee shops, same block. Why can one raise prices without losing customers? Here are the 3 moats to look for.",
        "reels_caption": "Copycats kill average businesses. Check these 3 durable advantages + 5-year margin stability before investing.",
        "pinned_comment": "Name ONE company whose product you literally refuse to switch away from!",
        "hashtags": ["#investing", "#economicmoat", "#warrenbuffett", "#stocks", "#businessstrategy"],
    },
    "ep-105": {
        "episode_number": 2,
        "slug": "free-cash-flow",
        "beat_indices": [2, 3, 4, 5, 6, 7],
        "series_tag": "CASH CHECK #2",
        "youtube_short_title": "Why 'Profitable' Companies Still Run Out of Cash",
        "alt_titles": [
            "Revenue vs. Profit vs. Free Cash Flow in 45 Seconds",
            "Watch $100 Shrink to the Only Cash That Stays",
        ],
        "hook_eyebrow": "FOLLOW THE CASH",
        "hook_headline": "$100 in sales — only $25 stays in the bank",
        "hook_tone": "emerald",
        "cta_eyebrow": "YOUR TURN",
        "cta_headline": "Drop a ticker — let's check its real free cash",
        "highlight_words": ["$100", "$60", "$40", "$15", "$25", "revenue", "profit", "cash", "flow", "cooler"],
        "beat_stats": {
            2: ("THE TRAP", "Busy ≠ Rich", "Looks great outside, empty bank", "rose"),
            3: ("TOP LINE", "$100 Revenue", "Total cash collected at the table", "cyan"),
            4: ("AFTER SUPPLIES", "$40 Profit", "$100 − $60 lemons, cups & ice", "amber"),
            5: ("EQUIPMENT BILL", "−$15 Cooler", "CapEx needed to keep running", "rose"),
            6: ("REAL EARNINGS", "$25 Free Cash", "Actual spendable cash left over", "emerald"),
            7: ("THE TRUTH", "Cash > Paper Profit", "FCF shows what truly stays", "emerald"),
        },
        "tiktok_caption": "A company can brag about 'profit' while equipment bills drain its bank account. Always follow the cash down to Free Cash Flow.",
        "reels_caption": "Revenue → Operating Profit → Free Cash Flow, explained in 45 seconds using $100. Save this before reading earnings!",
        "pinned_comment": "Do you check Net Income or Free Cash Flow first? Drop a ticker to test!",
        "hashtags": ["#freecashflow", "#investing", "#stockmarket", "#earnings", "#financialfreedom"],
    },
    "ep-106": {
        "episode_number": 3,
        "slug": "debt-rainy-day-test",
        "beat_indices": [3, 4, 5, 6, 7, 8],
        "series_tag": "DEBT CHECK #3",
        "youtube_short_title": "$50K Cash vs. $90K Debt: Which Business Survives?",
        "alt_titles": [
            "The 10-Second Debt Check Before You Buy Any Stock",
            "Why 'Profitable' Companies Still Go Broke",
        ],
        "hook_eyebrow": "RAINY-DAY TEST",
        "hook_headline": "$50K cash vs. $90K debt — one slow month decides",
        "hook_tone": "rose",
        "cta_eyebrow": "YOUR TURN",
        "cta_headline": "Drop a ticker — I'll run its rainy-day test next",
        "highlight_words": ["$50K", "$90K", "50,000", "90,000", "5,000", "10,000", "cash", "debt", "stormy"],
        "beat_stats": {
            3: ("SAME SALES", "Twin Shops", "Identical revenue on sunny days", "cyan"),
            4: ("SHOP A · SAFE", "$50K Cash", "Only $10K debt · sleeps calmly", "emerald"),
            5: ("SHOP B · RISKY", "$90K Debt", "Only $5K cash · heavy loan bills", "rose"),
            6: ("SLOW MONTH HITS", "A Calm · B Panic", "Cash buys time when sales drop", "rose"),
            7: ("SURVIVAL RULE", "Cash > Debt", "Cushion beats risky leverage", "emerald"),
            8: ("QUICK CHECK", "Cash vs. Debt", "Compare both side by side first", "cyan"),
        },
        "tiktok_caption": "Same exact sales in spring. One sleeps fine; one scrambles to survive a slow month. Drop a ticker and I'll run its rainy-day test!",
        "reels_caption": "Two numbers on the balance sheet tell you who survives a recession. Save this 45-second rainy-day debt test!",
        "pinned_comment": "Drop a stock ticker in the comments — I'll run its cash vs. debt rainy-day test next!",
        "hashtags": ["#investing", "#balancesheet", "#stockmarket", "#debt", "#investingtips"],
    },
    "ep-107": {
        "episode_number": 6,
        "slug": "compounding-1k-to-17k",
        "beat_indices": [5, 6, 7, 8],
        "series_tag": "COMPOUNDING #6",
        "youtube_short_title": "How $1,000 Turns Into $17,000 Without Adding a Dollar",
        "alt_titles": [
            "Why Waiting 10 Years Breaks Most Investors' Math",
            "The Quiet Secret Behind 30-Year Compounding",
        ],
        "hook_eyebrow": "COMPOUNDING MATH",
        "hook_headline": "$1,000 at 10% becomes $17,000 — zero extra cash",
        "hook_tone": "emerald",
        "cta_eyebrow": "YOUR TURN",
        "cta_headline": "Comment a ticker with smooth 10-year compounding",
        "highlight_words": ["1,000", "17,000", "10%", "10", "30", "doubles", "patience", "compounding"],
        "beat_stats": {
            5: ("YEAR 10 · 10%/YR", "$2,594 (2.6×)", "More than doubles in decade 1", "cyan"),
            6: ("YEAR 30 · 10%/YR", "$17,449+", "Zero extra dollars added!", "emerald"),
            7: ("BIGGEST MISTAKE", "Stopping Early", "Resets the curve back to zero", "rose"),
            8: ("CHART CHECK", "10-Yr Cash Trend", "Smooth upward curves = compounder", "emerald"),
        },
        "tiktok_caption": "$1,000 left alone at 10% turns into $17,000+ without adding another dollar. The hardest part is not quitting in Decade 1.",
        "reels_caption": "Time does the heavy lifting in compounding — if you stay patient long enough for Year 30 math to kick in.",
        "pinned_comment": "Are you investing for 1 year, 10 years, or 30 years? Comment below!",
        "hashtags": ["#compounding", "#investing", "#wealthbuilding", "#personalfinance", "#stockmarket"],
    },
    "ep-108": {
        "episode_number": 7,
        "slug": "emotional-stock-swings",
        "beat_indices": [2, 3, 4, 5, 6, 7],
        "series_tag": "MINDSET #7",
        "youtube_short_title": "Same Business: $80 Monday, $35 Friday. What Changed?",
        "alt_titles": [
            "Why Stock Prices Swing Wildly When Value Barely Moves",
            "How Calm Investors Beat Daily Market Panic",
        ],
        "hook_eyebrow": "MARKET MOODS",
        "hook_headline": "Same stock: $80 Monday, $35 Friday — nothing changed",
        "hook_tone": "amber",
        "cta_eyebrow": "YOUR TURN",
        "cta_headline": "Which stock's mood swing tested your patience?",
        "highlight_words": ["$80", "$35", "$60", "eighty", "thirty-five", "sixty", "panics", "ignore", "discount"],
        "beat_stats": {
            2: ("DAILY KNOCK", "Moody Partner", "Quotes a fresh price every morning", "cyan"),
            3: ("EMOTIONAL SWINGS", "Thrill ↔ Panic", "Moods change faster than businesses", "amber"),
            4: ("CHEERFUL MONDAY", "$80 / share", "Overpriced vs. $60 real worth", "rose"),
            5: ("SCARY FRIDAY", "$35 / share", "Panic quote on the exact same shop", "emerald"),
            6: ("REAL BUSINESS", "Still $60 Worth", "Customers kept buying all week", "cyan"),
            7: ("THE SECRET", "Ignore or Buy Low", "Use his mood — never obey it", "emerald"),
        },
        "tiktok_caption": "Monday he offers $80. Friday one scary headline drops him to $35. Inside the business? Nothing changed.",
        "reels_caption": "Price swings are often just mood swings. Learn to smile at discounts instead of panicking on red Fridays.",
        "pinned_comment": "What stock made you panic-check your phone this year? Drop it below!",
        "hashtags": ["#investingmindset", "#stockmarket", "#volatility", "#valueinvesting", "#stocks"],
    },
    "ep-109": {
        "episode_number": 9,
        "slug": "5-point-stock-checklist",
        "beat_indices": [2, 3, 4, 5, 6, 7],
        "series_tag": "START HERE · 5 CHECKS",
        "youtube_short_title": "5 Checks Before You Buy Any Stock (Save This List)",
        "alt_titles": [
            "The 60-Second Checklist for First-Time Investors",
            "If a Stock Fails 2 of These 5 Checks, Walk Away",
        ],
        "hook_eyebrow": "SAVE THIS CHECKLIST",
        "hook_headline": "5 checks before you buy any stock",
        "hook_tone": "emerald",
        "cta_eyebrow": "COMMENT A TICKER",
        "cta_headline": "Drop a stock — I'll score it 1 to 5 next",
        "highlight_words": ["one", "two", "three", "four", "five", "moat", "cash", "safety", "balance", "checklist"],
        "beat_stats": {
            2: ("CHECK 1 OF 5", "Understand It", "Can't explain it simply? Skip it", "cyan"),
            3: ("CHECK 2 OF 5", "Durable Moat", "Loyal habits + steady margins", "amber"),
            4: ("CHECK 3 OF 5", "Free Cash Flow", "Sales turn into spendable cash", "emerald"),
            5: ("CHECK 4 OF 5", "Rainy-Day Cash", "Strong cash buffer vs. debt", "cyan"),
            6: ("CHECK 5 OF 5", "Margin of Safety", "Pay comfortably below true value", "emerald"),
            7: ("ALL ON ONE SCREEN", "5-Min Habit", "Calm research beats daily noise", "emerald"),
        },
        "tiktok_caption": "Before you hit buy on ANY stock, run it through these 5 quick checks. If it fails two, walk away. Drop a ticker to score!",
        "reels_caption": "Save this 5-point stock checklist so you never buy a hyped company blindly again.",
        "pinned_comment": "Drop a ticker below — I'll score it out of 5 using this exact checklist!",
        "hashtags": ["#stockchecklist", "#investing", "#investingforbeginners", "#stockmarket", "#valueinvesting"],
    },
}

_RELATED_VIDEO_MAP: dict[str, tuple[str, str]] = {
    "ep-101": ("ru7BcaHSAYs", "Stock Price vs. Real Value (60-Second Math Check)"),
    "ep-102": ("j72R-jvz3ig", "What Happens When Your Stock Math Is Wrong by $10?"),
    "ep-103": ("u8nJVxnk6oQ", "Check Any Stock in 3 Easy Steps (No Spreadsheets)"),
    "ep-104": ("ggo9SsRayyM", "How to Spot a Real Economic Moat (Without Guessing)"),
    "ep-105": ("3Z5UyDiwnss", "Revenue vs. Profit vs. Free Cash Flow in 60 Seconds"),
    "ep-106": ("XOOM6IOYHRk", "The 10-Second Debt Check Before You Buy Any Stock"),
    "ep-107": ("UB8fjJxILkg", "Why Waiting 10 Years Breaks Most Investors' Math"),
    "ep-108": ("XOGkyrmKCN0", "Why Stock Prices Swing Wildly When Value Barely Moves"),
    "ep-109": ("M93WdJxq6WU", "The 5-Point Stock Checklist for First-Time Investors"),
}


def build_youtube_short_description(cfg: dict[str, Any]) -> str:
    tags = " ".join(cfg.get("hashtags") or [])
    related_url = cfg.get("related_youtube_url") or ""
    lines = [
        str(cfg.get("tiktok_caption") or cfg.get("hook_headline") or "").strip(),
        "",
    ]
    if related_url:
        lines.append(f"Full breakdown: {related_url}")
    lines.append(f"Full series playlist: {YOUTUBE_PLAYLIST_URL}")
    lines.append("Free stock checks: https://stockmarketbench.com")
    lines.append("")
    lines.append("Not financial advice — educational examples only.")
    if tags:
        lines.append("")
        lines.append(tags)
    return "\n".join(lines).strip()


for _ep_id, _cfg in SHORT_RECUT_CONFIGS.items():
    _vid, _htitle = _RELATED_VIDEO_MAP[_ep_id]
    _cfg.setdefault("related_youtube_video_id", _vid)
    _cfg["related_youtube_url"] = f"https://www.youtube.com/watch?v={_vid}"
    _cfg["playlist_url"] = YOUTUBE_PLAYLIST_URL
    _cfg.setdefault("horizontal_new_title", _htitle)
    _cfg.setdefault("cta_subline", DEFAULT_CTA_SUBLINE)
    _cfg["youtube_description"] = build_youtube_short_description(_cfg)


SHORT_V2_CONFIGS: dict[str, dict[str, Any]] = {
    "short-101": {
        "series_tag": "PRICE VS. VALUE · V2",
        "youtube_short_title": "Why a $150 Stock Can Actually Be Cheaper Than a $20 Stock",
        "hook_eyebrow": "AAPL & GOOG",
        "hook_headline": "Same headline price — totally different real cash",
        "hook_tone": "cyan",
        "cta_eyebrow": "YOUR TURN",
        "cta_headline": "Drop a ticker — I'll check its real cash gap",
        "cta_subline": DEFAULT_CTA_SUBLINE,
        "related_youtube_video_id": "ru7BcaHSAYs",
        "related_youtube_url": "https://www.youtube.com/watch?v=ru7BcaHSAYs",
        "playlist_url": YOUTUBE_PLAYLIST_URL,
        "highlight_words": ["price", "cash", "shares", "google", "apple", "cheap", "cost", "value"],
        "beat_stats": {
            1: ("PRICE TRAP", "Share Price ≠ Value", "Same tag, very different yearly cash", "rose"),
            2: ("REAL COST", "Price × Shares", "Check total market cap, not one share", "cyan"),
            3: ("TICKER CHECK", "GOOG vs. AAPL", "Compare operating cash side by side", "emerald"),
            4: ("WHAT CHEAP MEANS", "Big Cash vs. Cost", "Yearly cash relative to whole price", "amber"),
            5: ("DROP A TICKER", "Price vs. Cash", "Comment below — I'll check its gap", "emerald"),
        },
        "hashtags": ["#investing", "#AAPL", "#GOOG", "#valueinvesting", "#stocks"],
    },
    "short-102": {
        "series_tag": "CASH FLOW · V2",
        "youtube_short_title": "Why 'Profitable' Companies Still Run Out of Cash",
        "hook_eyebrow": "AMZN & MSFT",
        "hook_headline": "$40M profit on paper — empty bank account",
        "hook_tone": "rose",
        "cta_eyebrow": "YOUR TURN",
        "cta_headline": "Comment a ticker — I'll check its free cash flow",
        "cta_subline": DEFAULT_CTA_SUBLINE,
        "related_youtube_video_id": "3Z5UyDiwnss",
        "related_youtube_url": "https://www.youtube.com/watch?v=3Z5UyDiwnss",
        "playlist_url": YOUTUBE_PLAYLIST_URL,
        "highlight_words": ["profit", "cash", "revenue", "factories", "servers", "amazon", "microsoft"],
        "beat_stats": {
            1: ("PAPER PROFIT TRAP", "$40M Profit?", "Can still run low on real cash", "rose"),
            2: ("CHECKOUT TO PROFIT", "Revenue − Bills", "What stays after daily running costs", "cyan"),
            3: ("HIDDEN DRAIN", "CapEx Bills", "Factories, servers & gear eat cash", "amber"),
            4: ("REAL TICKER CHECK", "AMZN & MSFT", "Free cash flow = spendable dollars", "emerald"),
            5: ("COMMENT A TICKER", "Cash > Headlines", "Drop one below to check next", "emerald"),
        },
        "hashtags": ["#freecashflow", "#AMZN", "#MSFT", "#investing", "#stocks"],
    },
    "short-103": {
        "series_tag": "DEBT CHECK · V2",
        "youtube_short_title": "$95B Cash vs. Heavy Debt: Who Survives the Next Crash?",
        "hook_eyebrow": "GOOG VS. BA",
        "hook_headline": "$95B cash vs. heavy debt — who survives a crash?",
        "hook_tone": "rose",
        "cta_eyebrow": "YOUR TURN",
        "cta_headline": "Drop a ticker — I'll run its cash vs. debt test",
        "cta_subline": DEFAULT_CTA_SUBLINE,
        "related_youtube_video_id": "XOOM6IOYHRk",
        "related_youtube_url": "https://www.youtube.com/watch?v=XOOM6IOYHRk",
        "playlist_url": YOUTUBE_PLAYLIST_URL,
        "highlight_words": ["$95B", "cash", "debt", "google", "boeing", "crash", "recessions"],
        "beat_stats": {
            1: ("REAL TICKER TEST", "GOOG vs. BA", "Same billions — totally different risk", "cyan"),
            2: ("CASH FORTRESS", "Google (GOOG)", "Cash dwarfs total debt obligations", "emerald"),
            3: ("DEBT TRAP", "Boeing (BA)", "Quarterly loan bills never pause", "rose"),
            4: ("10-SECOND CHECK", "Cash vs. Debt", "Check both side by side first", "amber"),
            5: ("DROP A TICKER", "Next Episode?", "Comment below — I'll test it next", "emerald"),
        },
        "hashtags": ["#investing", "#GOOG", "#BA", "#balancesheet", "#stocks"],
    },
    "short-104": {
        "series_tag": "MOAT CHECK · V2",
        "youtube_short_title": "3 Reasons Competitors Can't Steal Costco or Apple Customers",
        "hook_eyebrow": "COST & AAPL",
        "hook_headline": "3 shields that keep copycats from stealing customers",
        "hook_tone": "amber",
        "cta_eyebrow": "YOUR TURN",
        "cta_headline": "Name a brand you can't quit — I'll check its moat",
        "cta_subline": DEFAULT_CTA_SUBLINE,
        "related_youtube_video_id": "ggo9SsRayyM",
        "related_youtube_url": "https://www.youtube.com/watch?v=ggo9SsRayyM",
        "playlist_url": YOUTUBE_PLAYLIST_URL,
        "highlight_words": ["profits", "copycats", "shields", "costco", "apple", "microsoft", "margins", "moats"],
        "beat_stats": {
            1: ("HIGH PROFITS", "Copycats Arrive", "3 shields keep customers loyal", "amber"),
            2: ("SHIELD 1 · COST", "Costco (COST)", "Memberships beat rival price tags", "emerald"),
            3: ("SHIELD 2 · SWITCH", "AAPL & MSFT", "Moving years of files feels painful", "cyan"),
            4: ("MOAT PROOF", "5-Yr Margins", "Flat or climbing in tough seasons", "emerald"),
            5: ("COMMENT A BRAND", "Check Its Moat", "Which product can you never quit?", "amber"),
        },
        "hashtags": ["#economicmoat", "#COST", "#AAPL", "#investing", "#stocks"],
    },
    "short-105": {
        "series_tag": "SAFETY RULE · V2",
        "youtube_short_title": "The 10-Ton Bridge Rule for Not Overpaying on Stocks",
        "hook_eyebrow": "MARGIN OF SAFETY",
        "hook_headline": "Build a 10-ton bridge for a 2-ton car",
        "hook_tone": "emerald",
        "cta_eyebrow": "YOUR TURN",
        "cta_headline": "Drop a ticker — I'll check its safety cushion",
        "cta_subline": DEFAULT_CTA_SUBLINE,
        "related_youtube_video_id": "j72R-jvz3ig",
        "related_youtube_url": "https://www.youtube.com/watch?v=j72R-jvz3ig",
        "playlist_url": YOUTUBE_PLAYLIST_URL,
        "highlight_words": ["ten", "two-ton", "cushion", "sixty", "forty", "thirty-three", "fifty", "safety"],
        "beat_stats": {
            1: ("BRIDGE RULE", "10t vs. 2t Car", "Extra strength protects against shock", "emerald"),
            2: ("STOCK CUSHION", "Buy Below Value", "Keep mistakes harmless long term", "cyan"),
            3: ("SIMPLE MATH", "$40 vs. $60", "33% margin of safety cushion", "emerald"),
            4: ("STRESS TEST", "Drops to $50", "Still +$10 ahead of $40 paid", "amber"),
            5: ("DROP A TICKER", "Margin Check", "Test today's safety cushion next", "emerald"),
        },
        "hashtags": ["#marginofsafety", "#MSFT", "#COST", "#valueinvesting", "#stocks"],
    },
    "short-106": {
        "series_tag": "COMPOUNDING · V2",
        "youtube_short_title": "How $1,000 Turns Into $17,000 Without Adding a Dollar",
        "hook_eyebrow": "SPY & MSFT",
        "hook_headline": "$1,000 at 10% becomes $17,000 — zero extra cash",
        "hook_tone": "emerald",
        "cta_eyebrow": "YOUR TIMELINE",
        "cta_headline": "Investing for 1, 10, or 30 years? Comment below",
        "cta_subline": DEFAULT_CTA_SUBLINE,
        "related_youtube_video_id": "UB8fjJxILkg",
        "related_youtube_url": "https://www.youtube.com/watch?v=UB8fjJxILkg",
        "playlist_url": YOUTUBE_PLAYLIST_URL,
        "highlight_words": ["thousand", "seventeen", "ten", "thirty", "compounding", "spy", "microsoft"],
        "beat_stats": {
            1: ("NO EXTRA CASH", "$1K → $17K", "10% steady pace over 30 years", "emerald"),
            2: ("DECADE 1", "Feels Painfully Slow", "Most impatient investors quit early", "rose"),
            3: ("YR 10 VS. YR 30", "$2.6K → $17.4K", "Time does the heavy lifting", "cyan"),
            4: ("REAL PROOF", "SPY & MSFT", "Smooth 10-year compounding curves", "emerald"),
            5: ("YOUR HORIZON", "1 · 10 · 30 Yrs?", "Quitting early resets the clock", "amber"),
        },
        "hashtags": ["#compounding", "#SPY", "#MSFT", "#wealthbuilding", "#investing"],
    },
    "short-107": {
        "series_tag": "MARKET MOODS · V2",
        "youtube_short_title": "Same Company: Up 30% Monday, Down 25% Friday. What Changed?",
        "hook_eyebrow": "META & NVDA",
        "hook_headline": "Up 30% Monday, down 25% Friday — nothing changed",
        "hook_tone": "amber",
        "cta_eyebrow": "YOUR TURN",
        "cta_headline": "Which stock's mood swing tested your patience?",
        "cta_subline": DEFAULT_CTA_SUBLINE,
        "related_youtube_video_id": "XOGkyrmKCN0",
        "related_youtube_url": "https://www.youtube.com/watch?v=XOGkyrmKCN0",
        "playlist_url": YOUTUBE_PLAYLIST_URL,
        "highlight_words": ["monday", "friday", "emotional", "hype", "panic", "meta", "nvidia", "watchlist"],
        "beat_stats": {
            1: ("WILD SWING", "Mon +30% · Fri −25%", "Nothing inside the business changed", "rose"),
            2: ("MOOD VS. VALUE", "Hype ↔ Fear", "Quotes act like an emotional partner", "amber"),
            3: ("52-WEEK RANGE", "META & NVDA", "Big swings around real cash flows", "cyan"),
            4: ("CALM PLAYBOOK", "Watchlist & Wait", "Never obey daily market moods", "emerald"),
            5: ("DROP A TICKER", "Wildest Swing?", "Comment the stock that tested you", "amber"),
        },
        "hashtags": ["#META", "#NVDA", "#volatility", "#investingmindset", "#stocks"],
    },
    "short-108": {
        "series_tag": "3-STEP CHECK · V2",
        "youtube_short_title": "Is Apple Overpriced? 3-Step Reality Check in 45 Seconds",
        "hook_eyebrow": "AAPL REALITY CHECK",
        "hook_headline": "Is Apple cheap or overpriced? 3 quick steps",
        "hook_tone": "cyan",
        "cta_eyebrow": "YOUR TURN",
        "cta_headline": "Drop one ticker — I'll run these 3 steps next",
        "cta_subline": DEFAULT_CTA_SUBLINE,
        "related_youtube_video_id": "u8nJVxnk6oQ",
        "related_youtube_url": "https://www.youtube.com/watch?v=u8nJVxnk6oQ",
        "playlist_url": YOUTUBE_PLAYLIST_URL,
        "highlight_words": ["apple", "aapl", "price", "value", "three", "watchlist", "cushion"],
        "beat_stats": {
            1: ("NO SPREADSHEETS", "AAPL Check", "Cheap or pricey? Skip the hype", "cyan"),
            2: ("STEP 1", "Live Price Tag", "What the market charges today", "amber"),
            3: ("STEP 2", "Value Estimate", "Anchored to free cash flow trend", "emerald"),
            4: ("STEP 3", "Price vs. Value", "Below = cushion · Above = watchlist", "cyan"),
            5: ("CALM MATH", "Not Advice", "Drop a ticker to test next!", "emerald"),
        },
        "hashtags": ["#AAPL", "#apple", "#stockanalysis", "#investing", "#stocks"],
    },
    "short-109": {
        "series_tag": "5-POINT CHECK · V2",
        "youtube_short_title": "5 Checks Before You Buy Any Stock (Save This List)",
        "hook_eyebrow": "SAVE THIS LIST",
        "hook_headline": "5 checks before you buy — fail 2, walk away",
        "hook_tone": "emerald",
        "cta_eyebrow": "COMMENT A TICKER",
        "cta_headline": "Drop a stock — I'll score it 1 to 5 next",
        "cta_subline": DEFAULT_CTA_SUBLINE,
        "related_youtube_video_id": "M93WdJxq6WU",
        "related_youtube_url": "https://www.youtube.com/watch?v=M93WdJxq6WU",
        "playlist_url": YOUTUBE_PLAYLIST_URL,
        "highlight_words": ["five", "one", "two", "three", "four", "moat", "cash", "safety", "checklist"],
        "beat_stats": {
            1: ("RULE OF THUMB", "Fail 2 → Skip", "Run every stock through 5 checks", "rose"),
            2: ("CHECKS 1 & 2", "Simple + Moat", "Easy model & steady 5-yr margins", "amber"),
            3: ("CHECKS 3 & 4", "FCF + Cash", "Real cash flow beats debt load", "emerald"),
            4: ("CHECK 5 OF 5", "Safety Cushion", "Pay comfortably below fair value", "cyan"),
            5: ("SCORE YOUR PICK", "1 to 5 Score", "Comment a ticker below!", "emerald"),
        },
        "hashtags": ["#stockchecklist", "#investing", "#COST", "#MSFT", "#stocks"],
    },
}


def chunk_beat_narration(
    text: str,
    duration_sec: float,
    *,
    max_words: int = 6,
    min_chunk_sec: float = 1.0,
) -> list[dict[str, Any]]:
    """Split narration into punchy 4–6 word kinetic caption chunks sized to duration_sec."""
    clean = re.sub(r"\s+", " ", str(text or "")).strip()
    if not clean:
        return [{"text": "", "duration_sec": round(max(0.5, float(duration_sec)), 4)}]

    words = clean.split(" ")
    phrases: list[str] = []
    cur: list[str] = []
    for i, w in enumerate(words):
        cur.append(w)
        remaining = len(words) - (i + 1)
        hit_punct = bool(_PUNCT_BREAK_RE.search(w)) and len(cur) >= 3
        trailing_glue = w.lower().rstrip(",.;:!?—") in _NO_END_WORDS
        if len(cur) >= max_words or hit_punct:
            if remaining == 1:
                # Avoid a lonely 1-word orphan chunk
                continue
            if not hit_punct and trailing_glue:
                # Carry trailing articles/prepositions forward to the next caption chunk
                carry: list[str] = []
                while len(cur) > 2 and cur[-1].lower().rstrip(",.;:!?—") in _NO_END_WORDS:
                    carry.insert(0, cur.pop())
                if cur:
                    phrases.append(" ".join(cur))
                    cur = carry
                    continue
            phrases.append(" ".join(cur))
            cur = []
    if cur:
        if phrases and len(cur) <= 2 and len(phrases[-1].split()) <= max_words:
            phrases[-1] = f"{phrases[-1]} {' '.join(cur)}"
        else:
            phrases.append(" ".join(cur))

    dur = max(0.5, float(duration_sec))
    weights = [max(4, len(p)) for p in phrases]
    total_w = float(sum(weights))
    raw_durs = [dur * (w / total_w) for w in weights]

    if len(raw_durs) > 1 and dur >= len(raw_durs) * min_chunk_sec:
        # Smooth tiny chunks upward without changing total sum
        clamped = [max(min_chunk_sec, d) for d in raw_durs]
        scale = dur / sum(clamped)
        raw_durs = [d * scale for d in clamped]

    # Snap all durations cleanly; absorb rounding remainder in final chunk
    out: list[dict[str, Any]] = []
    cursor = 0.0
    for i, (phrase, d) in enumerate(zip(phrases, raw_durs)):
        if i == len(phrases) - 1:
            cd = max(0.2, round(dur - cursor, 4))
        else:
            cd = max(0.2, round(d, 4))
            cursor += cd
        out.append({"text": phrase, "duration_sec": cd})
    return out


def _write_chunks_concat_file(
    chunk_files: list[dict[str, Any]],
    list_path: Path,
) -> None:
    lines: list[str] = []
    for i, ch in enumerate(chunk_files):
        p = str(Path(ch["png_path"]).resolve()).replace("'", "'\\''")
        dur = float(ch["duration_sec"])
        # Pad last frame by +1.5s so overlay never cuts short before audio/video ends
        if i == len(chunk_files) - 1:
            dur += 1.5
        lines.append(f"file '{p}'")
        lines.append(f"duration {dur:.6f}")
    if chunk_files:
        last_p = str(Path(chunk_files[-1]["png_path"]).resolve()).replace("'", "'\\''")
        lines.append(f"file '{last_p}'")
    list_path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def _normalize_vertical_beat(
    *,
    src_clip: Path,
    bg_video: Path,
    chunks_list_path: Path,
    pip_mask_png: Path,
    stage_mask_png: Path,
    output_mp4: Path,
    trim_start: float | None = None,
    trim_end: float | None = None,
    crf: int = 18,
    sample_rate: int = 48000,
) -> Path:
    output_mp4.parent.mkdir(parents=True, exist_ok=True)
    has_trim = trim_start is not None and trim_end is not None and trim_end > trim_start
    v_trim = f"trim=start={trim_start:.6f}:end={trim_end:.6f},setpts=PTS-STARTPTS," if has_trim else ""
    a_trim = f"atrim=start={trim_start:.6f}:end={trim_end:.6f},asetpts=PTS-STARTPTS" if has_trim else ""
    color_filter = (
        "zscale=t=bt709:m=bt709:p=bt709:r=tv,format=yuv420p"
        if _has_ffmpeg_filter("zscale")
        else "scale=out_color_matrix=bt709:out_range=tv,format=yuv420p"
    )
    fc = ";".join(
        [
            f"[1:v]fps=30,scale={SHORTS_WIDTH}:{SHORTS_HEIGHT}:flags=lanczos,setsar=1,format=rgba[base]",
            f"[2:v]fps=30,{MOTION_BG_STAGE_CROP},scale={SHORTS_STAGE_W}:{SHORTS_STAGE_H}:flags=lanczos,format=rgba[stg_raw]",
            "[stg_raw][4:v]alphamerge[stg_rr]",
            f"[0:v]{v_trim}fps=30,crop=ih*0.82:ih*0.82:(iw-ih*0.82)/2:ih*0.04,"
            f"scale={SHORTS_PIP_DIAMETER}:{SHORTS_PIP_DIAMETER}:flags=lanczos,format=rgba[pip_sq]",
            "[pip_sq][3:v]alphamerge[pip_circ]",
            f"[base][stg_rr]overlay=x={SHORTS_STAGE_X}:y={SHORTS_STAGE_Y}:eof_action=repeat:format=auto[with_stg]",
            f"[with_stg][pip_circ]overlay=x={SHORTS_PIP_X}:y={SHORTS_PIP_Y}:shortest=1:format=auto,"
            f"fps=30,settb=1/30000,setsar=1,{color_filter}[vout]",
            f"[0:a]{a_trim + ',' if a_trim else ''}aresample={sample_rate}[aout]",
        ]
    )
    cmd = [
        "ffmpeg",
        "-hide_banner",
        "-y",
        "-i",
        str(src_clip),
        "-f",
        "concat",
        "-safe",
        "0",
        "-i",
        str(chunks_list_path),
        "-i",
        str(bg_video),
        "-loop",
        "1",
        "-framerate",
        "30",
        "-i",
        str(pip_mask_png),
        "-loop",
        "1",
        "-framerate",
        "30",
        "-i",
        str(stage_mask_png),
        "-filter_complex",
        fc,
        "-map",
        "[vout]",
        "-map",
        "[aout]",
        "-r",
        "30",
        "-fps_mode",
        "cfr",
        *BT709_COLOR_ARGS,
        "-c:v",
        "libx264",
        "-profile:v",
        "high",
        "-pix_fmt",
        "yuv420p",
        "-crf",
        str(crf),
        "-c:a",
        "aac",
        "-ar",
        str(sample_rate),
        "-ac",
        "2",
        "-shortest",
        str(output_mp4),
    ]
    _run_ffmpeg(cmd)
    if not output_mp4.exists() or output_mp4.stat().st_size == 0:
        raise RuntimeError(f"Vertical normalized clip missing or empty: {output_mp4}")
    return output_mp4


def _render_vertical_overlays(spec: dict[str, Any], work_dir: Path) -> dict[str, Any]:
    node_bin = os.environ.get("VIDEO_AUTO_GEMINI_NODE_BIN", "node")
    if shutil.which(node_bin) is None:
        raise RuntimeError(f"Node binary not found: {node_bin}")
    if not RENDER_SHORTS_SCRIPT.exists():
        raise FileNotFoundError(f"Missing renderer script: {RENDER_SHORTS_SCRIPT}")

    work_dir.mkdir(parents=True, exist_ok=True)
    spec_path = work_dir / "vertical_spec.json"
    spec_path.write_text(json.dumps(spec, indent=2) + "\n", encoding="utf-8")

    proc = subprocess.run(
        [node_bin, str(RENDER_SHORTS_SCRIPT), "--spec", str(spec_path.resolve()), "--out-dir", str(work_dir.resolve())],
        text=True,
        capture_output=True,
        cwd=str(REPO_ROOT / "scripts"),
        check=False,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"render_shorts_vertical.mjs failed ({proc.returncode}):\n{proc.stderr[-1500:]}")
    last_line = next((ln.strip() for ln in reversed(proc.stdout.splitlines()) if ln.strip()), "{}")
    return json.loads(last_line)


def assemble_vertical_short(
    beat_entries: list[dict[str, Any]],
    output_dir: Path,
    *,
    job_id: str,
    short_config: dict[str, Any],
    target_lufs: float = -16.0,
    true_peak: float = -1.5,
    captions: list[str] | None = None,
    crf: int = 18,
    sample_rate: int = 48000,
    trim_silence: bool = True,
) -> dict[str, Any]:
    """Assemble a native 1080x1920@30/1 CFR BT.709 vertical Short with kinetic captions and two-pass loudnorm."""
    if not beat_entries:
        raise ValueError("assemble_vertical_short requires at least one beat entry")

    output_dir.mkdir(parents=True, exist_ok=True)
    norm_dir = output_dir / "norm"
    overlay_dir = output_dir / "overlays"
    norm_dir.mkdir(parents=True, exist_ok=True)
    overlay_dir.mkdir(parents=True, exist_ok=True)

    # 1. Pre-compute snappy Shorts speech trim windows and exact durations
    prepared: list[dict[str, Any]] = []
    total_chunks = 0
    for idx, entry in enumerate(beat_entries):
        src = Path(entry["clip_path"])
        if not src.exists():
            raise FileNotFoundError(f"Clip missing for vertical Short: {src}")
        role = "intro" if idx == 0 else ("outro" if idx == len(beat_entries) - 1 else "body")
        win = (
            compute_speech_trim_window(
                src,
                role=role,
                keep_lead_sec=0.14,
                keep_tail_sec=0.35,
                intro_lead_sec=0.16,
                outro_tail_sec=0.42,
            )
            if trim_silence
            else None
        )
        dur = round(win[1] - win[0], 4) if win is not None else _probe_video_duration_sec(src)
        chunks = chunk_beat_narration(str(entry.get("text") or ""), dur, max_words=6)
        total_chunks += len(chunks)
        prepared.append({**entry, "trim_window": win, "duration_sec": dur, "chunks": chunks})

    # 2. Build overlay spec with smooth global progress and ending CTA switch
    cursor_chunk = 0
    spec_beats: list[dict[str, Any]] = []
    total_beats = len(prepared)
    beat_stats = short_config.get("beat_stats") or {}
    for bi, item in enumerate(prepared):
        orig_idx = int(item.get("original_index", bi + 1))
        stat = beat_stats.get(orig_idx) or beat_stats.get(str(orig_idx)) or ("KEY IDEA", short_config.get("series_tag", "SHORT"), "", "cyan")
        kicker, val, note, tone = stat
        is_last_beat = bi == total_beats - 1
        chunk_specs: list[dict[str, Any]] = []
        n_ch = len(item["chunks"])
        for ci, ch in enumerate(item["chunks"]):
            cursor_chunk += 1
            is_cta = bool(is_last_beat and ci >= max(1, n_ch - 2))
            chunk_specs.append(
                {
                    "text": ch["text"],
                    "duration_sec": ch["duration_sec"],
                    "progress": round(cursor_chunk / max(1, total_chunks), 4),
                    "is_cta": is_cta,
                }
            )
        spec_beats.append(
            {
                "beat_id": item["beat_id"],
                "step_label": f"STEP {bi + 1}/{total_beats}",
                "stat_kicker": kicker,
                "stat_value": val,
                "stat_note": note,
                "stat_tone": tone,
                "chunks": chunk_specs,
            }
        )

    vertical_spec = {
        "job_id": job_id,
        "series_tag": short_config.get("series_tag", "INVESTOR SHORTS"),
        "accent": "#38bdf8",
        "hook_eyebrow": short_config.get("hook_eyebrow", "KEY LESSON"),
        "hook_headline": short_config.get("hook_headline", ""),
        "hook_tone": short_config.get("hook_tone", "emerald"),
        "cta_eyebrow": short_config.get("cta_eyebrow", "YOUR TURN"),
        "cta_headline": short_config.get("cta_headline", "Drop a ticker below — I'll test it next"),
        "cta_subline": short_config.get("cta_subline", DEFAULT_CTA_SUBLINE),
        "highlight_words": list(short_config.get("highlight_words") or []),
        "pip": {"diameter_px": SHORTS_PIP_DIAMETER},
        "stage": {"width": SHORTS_STAGE_W, "height": SHORTS_STAGE_H, "radius": 24},
        "beats": spec_beats,
    }

    assets = _render_vertical_overlays(vertical_spec, overlay_dir)
    pip_mask_png = Path(assets["pip_mask_png"])
    stage_mask_png = Path(assets["stage_mask_png"])
    beat_chunks = assets["beat_chunks"]

    # 3. Composite each beat cleanly at 1080x1920@30/1 CFR BT.709
    norm_v_paths: list[Path] = []
    wav_paths: list[Path] = []
    caption_entries: list[dict[str, Any]] = []
    clip_durations: dict[str, float] = {}

    for item in prepared:
        bid = str(item["beat_id"])
        src_clip = Path(item["clip_path"])
        bg_video = Path(item["bg_video"])
        if not bg_video.exists():
            raise FileNotFoundError(f"Motion background missing for {bid}: {bg_video}")

        clist = norm_dir / f"{bid}_chunks.txt"
        _write_chunks_concat_file(beat_chunks[bid], clist)

        win = item["trim_window"]
        norm_mp4 = norm_dir / f"{bid}_v9x16.mp4"
        _normalize_vertical_beat(
            src_clip=src_clip,
            bg_video=bg_video,
            chunks_list_path=clist,
            pip_mask_png=pip_mask_png,
            stage_mask_png=stage_mask_png,
            output_mp4=norm_mp4,
            trim_start=win[0] if win else None,
            trim_end=win[1] if win else None,
            crf=crf,
            sample_rate=sample_rate,
        )
        dur = _probe_video_duration_sec(norm_mp4)
        clip_durations[bid] = dur

        norm_v = norm_dir / f"{bid}_v.mp4"
        _run_ffmpeg(
            [
                "ffmpeg", "-hide_banner", "-y", "-i", str(norm_mp4),
                "-map", "0:v:0", "-an", "-c:v", "copy", *BT709_COLOR_ARGS, str(norm_v),
            ]
        )
        norm_v_paths.append(norm_v)

        wav_path = norm_dir / f"{bid}.wav"
        fade_out_st = max(0.0, dur - 0.005)
        _run_ffmpeg(
            [
                "ffmpeg", "-hide_banner", "-y", "-i", str(norm_mp4),
                "-vn",
                "-af", f"apad,atrim=0:{dur:.6f},afade=t=in:st=0:d=0.005,afade=t=out:st={fade_out_st:.6f}:d=0.005",
                "-ac", "2", "-ar", str(sample_rate), "-c:a", "pcm_s16le",
                str(wav_path),
            ]
        )
        wav_paths.append(wav_path)
        caption_entries.append({"beat_id": bid, "duration_sec": dur, "text": str(item.get("text", ""))})

    # 4. Concat video-only + PCM WAVs, two-pass linear loudnorm, faststart mux
    video_only = output_dir / "video_only_9x16.mp4"
    vlist = norm_dir / "video_concat.txt"
    _concat_list_file(norm_v_paths, vlist)
    _run_ffmpeg(
        [
            "ffmpeg", "-hide_banner", "-y", "-f", "concat", "-safe", "0", "-i", str(vlist),
            "-an", "-c:v", "copy", *BT709_COLOR_ARGS, str(video_only),
        ]
    )

    master_raw_wav = output_dir / "master_raw.wav"
    alist = norm_dir / "audio_concat.txt"
    _concat_list_file(wav_paths, alist)
    _run_ffmpeg(
        [
            "ffmpeg", "-hide_banner", "-y", "-f", "concat", "-safe", "0", "-i", str(alist),
            "-c:a", "pcm_s16le", str(master_raw_wav),
        ]
    )

    master_norm_wav = output_dir / "master_norm.wav"
    loudnorm_stats = run_two_pass_loudnorm(
        master_raw_wav,
        master_norm_wav,
        target_lufs=target_lufs,
        true_peak=true_peak,
        sample_rate=sample_rate,
    )

    short_stem = f"{job_id}_short_9x16"
    final_mp4 = output_dir / f"{short_stem}.mp4"
    _run_ffmpeg(
        [
            "ffmpeg", "-hide_banner", "-y",
            "-i", str(video_only), "-i", str(master_norm_wav),
            "-map", "0:v:0", "-map", "1:a:0",
            "-c:v", "copy", *BT709_COLOR_ARGS,
            "-c:a", "aac", "-b:a", "192k", "-ar", str(sample_rate), "-ac", "2",
            "-movflags", "+faststart", "-shortest",
            str(final_mp4),
        ]
    )

    written_captions = write_captions(caption_entries, output_dir, short_stem, captions or ["srt", "vtt"])
    total_dur = round(sum(clip_durations.values()), 3)

    metadata = {
        "schema": "short_recut_meta.v1",
        "episode_id": job_id,
        "format": "1080x1920@30cfr_h264",
        "duration_sec": total_dur,
        "beat_indices_kept": [int(p.get("original_index", 0)) for p in prepared],
        "final_video_path": str(final_mp4),
        "captions": written_captions,
        "youtube_short_title": short_config.get("youtube_short_title", ""),
        "alt_titles": list(short_config.get("alt_titles") or []),
        "hook_headline": short_config.get("hook_headline", ""),
        "cta_headline": short_config.get("cta_headline", ""),
        "cta_subline": short_config.get("cta_subline", DEFAULT_CTA_SUBLINE),
        "related_youtube_video_id": short_config.get("related_youtube_video_id", ""),
        "related_youtube_url": short_config.get("related_youtube_url", ""),
        "playlist_url": short_config.get("playlist_url", YOUTUBE_PLAYLIST_URL),
        "horizontal_new_title": short_config.get("horizontal_new_title", ""),
        "youtube_description": short_config.get("youtube_description", build_youtube_short_description(short_config)),
        "tiktok_caption": short_config.get("tiktok_caption", ""),
        "reels_caption": short_config.get("reels_caption", ""),
        "pinned_comment": short_config.get("pinned_comment", ""),
        "hashtags": list(short_config.get("hashtags") or []),
        "loudnorm_stats": loudnorm_stats,
    }
    meta_path = output_dir / "metadata.json"
    meta_path.write_text(json.dumps(metadata, indent=2) + "\n", encoding="utf-8")

    return {
        **metadata,
        "metadata_path": str(meta_path),
        "clip_durations": clip_durations,
        "expected_script": " ".join(str(p.get("text", "")).strip() for p in prepared).strip(),
    }


def recut_episode_to_short(
    job_id: str,
    *,
    jobs_dir: str | Path = "jobs",
    run_qa: bool = True,
    run_whisper: bool = False,
) -> dict[str, Any]:
    """Zero-quota recut of an existing completed episode job into a tight 9:16 vertical Short."""
    cfg = SHORT_RECUT_CONFIGS.get(job_id)
    if cfg is None:
        raise ValueError(f"No SHORT_RECUT_CONFIGS entry for episode '{job_id}'")

    job_root = Path(jobs_dir) / job_id
    manifest_path = job_root / "beat_manifest.json"
    if not manifest_path.exists():
        raise FileNotFoundError(f"Missing beat_manifest.json for {job_id}: {manifest_path}")

    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    beats = manifest.get("beats") or []

    beat_entries: list[dict[str, Any]] = []
    for idx in cfg["beat_indices"]:
        if idx < 1 or idx > len(beats):
            raise IndexError(f"Beat index {idx} out of range for {job_id} ({len(beats)} beats)")
        b = beats[idx - 1]
        bid = str(b["beat_id"])
        clip_path = job_root / "clips" / f"{bid}.mp4"
        bg_video = job_root / "build" / "motion" / f"{bid}_bg.mp4"
        beat_entries.append(
            {
                "beat_id": bid,
                "original_index": idx,
                "clip_path": str(clip_path),
                "bg_video": str(bg_video),
                "text": str(b.get("text") or ""),
            }
        )

    out_dir = job_root / "shorts"
    asm = assemble_vertical_short(
        beat_entries,
        out_dir,
        job_id=job_id,
        short_config=cfg,
        captions=["srt", "vtt"],
        trim_silence=True,
    )

    qa_report_path: str | None = None
    qa_passed: bool | None = None
    qa_summary: dict[str, Any] | None = None
    if run_qa:
        from qa.video_inspector import inspect_video

        qa = inspect_video(
            asm["final_video_path"],
            mode="final",
            job_id=f"{job_id}-short",
            beat_id="short_9x16",
            role="pip",
            expected_script=asm["expected_script"],
            forbidden_terms=["TradeTalk"],
            target_lufs=-16.0,
            zero_bgm=True,
            max_wpm=175.0,
            run_whisper=run_whisper,
            expected_width=SHORTS_WIDTH,
            expected_height=SHORTS_HEIGHT,
        )
        qp = out_dir / "qa_short_9x16.json"
        qp.write_text(json.dumps(qa, indent=2) + "\n", encoding="utf-8")
        qa_report_path = str(qp)
        qa_passed = bool(qa.get("passed"))
        audio = qa.get("metrics", {}).get("audio") or {}
        qa_summary = {
            "passed": qa_passed,
            "duration_sec": qa.get("duration_sec"),
            "lufs": audio.get("integrated_lufs"),
            "true_peak_dbtp": audio.get("true_peak_dbtp"),
            "noise_floor_db": audio.get("quiet_floor_dbfs"),
            "errors": [f["detail"] for f in qa.get("findings") or [] if f.get("severity") == "error"],
            "warnings": [f["detail"] for f in qa.get("findings") or [] if f.get("severity") == "warning"],
        }

    return {
        "job_id": job_id,
        "youtube_short_title": cfg["youtube_short_title"],
        "duration_sec": asm["duration_sec"],
        "beat_indices_kept": asm["beat_indices_kept"],
        "final_video_path": asm["final_video_path"],
        "captions": asm["captions"],
        "metadata_path": asm["metadata_path"],
        "qa_report_path": qa_report_path,
        "qa_passed": qa_passed,
        "qa_summary": qa_summary,
    }
