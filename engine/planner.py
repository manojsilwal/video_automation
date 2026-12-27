from __future__ import annotations

import hashlib
import re
from typing import Any

from .models import Beat, BeatManifest

CHAPTER_RE = re.compile(r"^#\s*(?:\[(\d{2}:\d{2})\]\s*)?(.+?)\s*$")
SENTENCE_SPLIT_RE = re.compile(r"(?<=[.!?])\s+")


def sanitize_text(text: str, replacements: dict[str, str]) -> str:
    out = text
    for old, new in replacements.items():
        if old:
            out = out.replace(old, new)
    return out


def parse_chapters(source_markdown: str) -> list[tuple[int, str, str]]:
    chapters: list[tuple[int, str, str]] = []
    cur_title = "Main"
    buf: list[str] = []

    for raw_line in source_markdown.splitlines():
        line = raw_line.strip()
        m = CHAPTER_RE.match(line)
        if m:
            if buf:
                chapters.append((len(chapters) + 1, cur_title, " ".join(buf).strip()))
                buf = []
            cur_title = m.group(2).strip()
            continue
        if line:
            buf.append(line)

    if buf:
        chapters.append((len(chapters) + 1, cur_title, " ".join(buf).strip()))

    return chapters


def group_sentences_into_beats(
    text: str,
    target_min_words: int = 18,
    target_max_words: int = 38,
) -> list[str]:
    sentences = [s.strip() for s in SENTENCE_SPLIT_RE.split(text.strip()) if s.strip()]
    if not sentences:
        return []

    chunks: list[str] = []
    cur: list[str] = []
    cur_words = 0

    flush_at = min(30, max(target_min_words, target_max_words - 4))
    for sent in sentences:
        w = len(sent.split())
        if cur and cur_words + w > target_max_words:
            chunks.append(" ".join(cur))
            cur = [sent]
            cur_words = w
        else:
            cur.append(sent)
            cur_words += w
            if cur_words >= flush_at:
                chunks.append(" ".join(cur))
                cur = []
                cur_words = 0

    if cur:
        chunks.append(" ".join(cur))
    return chunks


def _beat_hash(text: str, adapter: str, voice_ref: str, preset: str, resolution: str) -> str:
    raw = f"{text}|{adapter}|{voice_ref}|{preset}|{resolution}".encode("utf-8")
    return hashlib.sha256(raw).hexdigest()[:16]


def build_manifest(payload: dict[str, Any]) -> BeatManifest:
    content = payload["content"]
    duration = payload["duration"]
    taste = payload["taste"]
    presenter = payload["presenter"]
    constraints = payload["constraints"]

    replacements = content.get("brand_replacements") or {}
    clean_md = sanitize_text(content["source_markdown"], replacements)
    clean_title = sanitize_text(content["title"], replacements)

    scene_map: dict[int, str] = {
        int(h["chapter"]): str(h["primitive"]) for h in (content.get("scene_hints") or [])
    }

    chapters = parse_chapters(clean_md)
    wpm = float(duration["target_wpm"])
    max_clip_sec = float(duration.get("max_clip_sec", 15.0))
    if "max_beat_words" in duration:
        max_beat_words = int(duration["max_beat_words"])
    elif max_clip_sec < 15.0:
        max_beat_words = max(14, int((max_clip_sec - 1.2) * (wpm / 60.0)))
    else:
        max_beat_words = 38
    min_beat_words = max(10, min(18, max_beat_words - 8))

    raw_beats: list[tuple[int, str, str]] = []
    for chap_idx, chap_title, body in chapters:
        for chunk in group_sentences_into_beats(
            body,
            target_min_words=min_beat_words,
            target_max_words=max_beat_words,
        ):
            raw_beats.append((chap_idx, chap_title, chunk))

    beats: list[Beat] = []
    total_sec = 0.0
    n = len(raw_beats)
    layout_mode = taste["layout"]

    for i, (chap_idx, chap_title, chunk) in enumerate(raw_beats, start=1):
        role = "intro" if i == 1 else ("outro" if i == n and n > 1 else "body")
        if layout_mode == "fullscreen_only":
            layout = "fullscreen"
        elif layout_mode == "pip_only":
            layout = "pip"
        else:
            layout = "fullscreen" if role in {"intro", "outro"} else "pip"

        res = (
            constraints["clip_res_intro_outro"]
            if role in {"intro", "outro"}
            else constraints["clip_res_pip"]
        )
        words = len(chunk.split())
        pad_cushion = 0.9 if max_clip_sec <= 10.5 else 0.4
        est = round(min(max_clip_sec, (words / wpm) * 60.0 + pad_cushion), 2)
        total_sec += est

        primitive = (
            "fullscreen_avatar"
            if layout == "fullscreen"
            else scene_map.get(chap_idx, "generic_cards_2d")
        )
        beat_id = f"{payload['job_id']}_{i:03d}"
        anchor_ref = None if i == 1 else "IntroStudioAnchor"
        beats.append(
            Beat(
                beat_id=beat_id,
                chapter=chap_idx,
                chapter_title=chap_title,
                role=role,
                layout=layout,
                resolution=res,
                text=chunk,
                word_count=words,
                estimated_sec=est,
                visual_primitive=primitive,
                content_hash=_beat_hash(
                    chunk,
                    presenter["adapter"],
                    presenter["voice_ref"],
                    taste["preset"],
                    res,
                ),
                anchor_ref=anchor_ref,
            )
        )

    return BeatManifest(
        schema="beat_manifest.v1",
        job_id=payload["job_id"],
        title=clean_title,
        adapter=presenter["adapter"],
        background_music=bool(constraints["background_music"]),
        seam_mode=constraints["seam_mode"],
        target_wpm=wpm,
        estimated_total_sec=round(total_sec, 2),
        beats=beats,
    )
