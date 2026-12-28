#!/usr/bin/env node
/**
 * Render crisp 1920x1080 Obsidian Institutional HTML5 slide backgrounds
 * and an anti-aliased circular PiP alpha mask using ephemeral headless Chrome.
 * Zero Chrome profile lock (uses chromium.launch, NOT launchPersistentContext).
 *
 * Usage:
 *   node scripts/render_slides.mjs --spec <slides_spec.json> --out-dir <dir>
 */

import fs from "node:fs";
import path from "node:path";
import { chromium } from "playwright";

function parseArgs(argv) {
  const args = { spec: "", outDir: "" };
  for (let i = 0; i < argv.length; i++) {
    const a = argv[i];
    if (a === "--spec") args.spec = path.resolve(argv[++i]);
    else if (a === "--out-dir") args.outDir = path.resolve(argv[++i]);
    else if (a === "--help" || a === "-h") {
      console.log("Usage: node scripts/render_slides.mjs --spec <slides_spec.json> --out-dir <dir>");
      process.exit(0);
    }
  }
  if (!args.spec || !args.outDir) {
    throw new Error("render_slides.mjs requires --spec <file.json> and --out-dir <dir>");
  }
  return args;
}

function esc(s) {
  return String(s ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;");
}

function toneColor(tone, accent) {
  if (tone === "emerald") return "#34d399";
  if (tone === "amber") return "#fbbf24";
  return accent;
}

function renderCardHtml(card, accent) {
  const type = card.type || "hero_card";
  const cAccent = toneColor(card.tone, accent);

  if (type === "comparison") {
    const left = card.left || {};
    const right = card.right || {};
    const box = (side) => {
      const col = toneColor(side.tone, accent);
      const isAct = side.active !== false;
      return `
        <div class="cmp-card ${isAct ? "active" : "dim"}" style="--card-accent:${col}">
          <div class="cmp-tag" style="color:${col}">${esc(side.tag || "")}</div>
          <div class="cmp-value">${esc(side.value || "")}</div>
          <div class="cmp-note">${esc(side.note || "")}</div>
        </div>
      `;
    };
    return `
      <div class="headline">${esc(card.headline || "")}</div>
      <div class="cmp-grid">
        ${box(left)}
        <div class="cmp-vs">VS</div>
        ${box(right)}
      </div>
    `;
  }

  if (type === "formula") {
    const parts = Array.isArray(card.parts) ? card.parts : [];
    const tokens = parts
      .map((p) => {
        const isOp = ["×", "x", "÷", "+", "-", "=", "@"].includes(String(p).trim());
        return isOp
          ? `<div class="fm-op">${esc(p)}</div>`
          : `<div class="fm-chip">${esc(p)}</div>`;
      })
      .join("");
    return `
      ${card.kicker ? `<div class="kicker" style="color:${cAccent}">${esc(card.kicker)}</div>` : ""}
      <div class="headline">${esc(card.headline || "")}</div>
      <div class="fm-row">
        ${tokens}
        <div class="fm-eq">=</div>
        <div class="fm-result" style="border-color:${cAccent};color:${cAccent}">${esc(card.result || "")}</div>
      </div>
      ${card.subtitle ? `<div class="subtitle">${esc(card.subtitle)}</div>` : ""}
    `;
  }

  if (type === "pipeline") {
    const steps = Array.isArray(card.steps) ? card.steps : [];
    const cards = steps
      .map((st, idx) => {
        const col = toneColor(st.tone, accent);
        const isAct = Boolean(st.active);
        const arrow = idx < steps.length - 1 ? `<div class="pipe-arrow">→</div>` : "";
        return `
          <div class="pipe-step ${isAct ? "active" : "dim"}" style="--card-accent:${col}">
            <div class="pipe-num" style="${isAct ? `background:${col};color:#070b14` : ""}">${esc(st.num ?? idx + 1)}</div>
            <div class="pipe-label">${esc(st.label || "")}</div>
            <div class="pipe-note">${esc(st.note || "")}</div>
          </div>
          ${arrow}
        `;
      })
      .join("");
    return `
      <div class="headline">${esc(card.headline || "")}</div>
      <div class="pipe-row">${cards}</div>
    `;
  }

  // hero_card default
  return `
    ${card.kicker ? `<div class="kicker" style="color:${cAccent}">${esc(card.kicker)}</div>` : ""}
    <div class="headline hero-head">${esc(card.headline || "")}</div>
    ${card.highlight ? `<div class="hero-highlight" style="color:${cAccent};border-color:${cAccent}33;background:${cAccent}14">${esc(card.highlight)}</div>` : ""}
    ${card.subtitle ? `<div class="subtitle">${esc(card.subtitle)}</div>` : ""}
  `;
}

function buildSlidePageHtml(slide, spec) {
  const bg = spec.palette?.bg || "#070b14";
  const surface = spec.palette?.surface || "#0f172a";
  const accent = spec.palette?.accent || "#38bdf8";
  const pip = spec.pip || {};
  const pipDiameter = Number(pip.diameter_px || 264);
  const pipRight = Number(pip.right_px || 48);
  const captionSafePct = Number(pip.caption_safe_pct || 14);
  const ringBorder = 5;
  const ringSize = pipDiameter + ringBorder * 2;
  const ringRight = pipRight - ringBorder;
  const ringBottomPx = Math.round(1080 * (captionSafePct / 100)) - ringBorder;
  const safeRightContent = pipDiameter + pipRight + 56;
  const safeBottomContent = Math.round(1080 * (captionSafePct / 100)) + 28;

  return `<!doctype html>
<html>
<head>
<meta charset="utf-8" />
<style>
  * { box-sizing: border-box; margin: 0; padding: 0; }
  html, body {
    width: 1920px;
    height: 1080px;
    overflow: hidden;
    background: ${bg};
    font-family: -apple-system, BlinkMacSystemFont, "SF Pro Display", "Segoe UI", Roboto, Helvetica, Arial, sans-serif;
    color: #f8fafc;
  }
  .canvas {
    position: relative;
    width: 1920px;
    height: 1080px;
    background:
      radial-gradient(960px 640px at 28% 22%, ${accent}1a 0%, transparent 65%),
      radial-gradient(720px 540px at 84% 82%, #1e293b88 0%, transparent 70%),
      linear-gradient(155deg, ${bg} 0%, #0b1222 52%, ${bg} 100%);
  }
  .grid {
    position: absolute;
    inset: 0;
    background-image:
      linear-gradient(rgba(148,163,184,0.045) 1px, transparent 1px),
      linear-gradient(90deg, rgba(148,163,184,0.045) 1px, transparent 1px);
    background-size: 64px 64px;
    mask-image: linear-gradient(to bottom, rgba(0,0,0,0.85), rgba(0,0,0,0.25));
  }
  .topbar {
    position: absolute;
    top: 44px;
    left: 72px;
    right: 72px;
    display: flex;
    align-items: center;
    justify-content: space-between;
    padding-bottom: 20px;
    border-bottom: 1px solid rgba(148,163,184,0.18);
  }
  .brand-row { display: flex; align-items: center; gap: 14px; }
  .brand-dot {
    width: 12px;
    height: 12px;
    border-radius: 999px;
    background: ${accent};
    box-shadow: 0 0 18px ${accent};
  }
  .brand-title { font-size: 24px; font-weight: 600; color: #e2e8f0; letter-spacing: -0.01em; }
  .chapter-pill {
    padding: 8px 18px;
    border-radius: 999px;
    background: ${surface}cc;
    border: 1px solid rgba(148,163,184,0.24);
    font-size: 18px;
    font-weight: 600;
    color: #94a3b8;
    letter-spacing: 0.04em;
    text-transform: uppercase;
  }
  .stage {
    position: absolute;
    top: 136px;
    left: 88px;
    right: ${safeRightContent}px;
    bottom: ${safeBottomContent}px;
    display: flex;
    flex-direction: column;
    justify-content: center;
    gap: 28px;
  }
  .kicker {
    font-size: 22px;
    font-weight: 700;
    letter-spacing: 0.14em;
    text-transform: uppercase;
  }
  .headline {
    font-size: 62px;
    font-weight: 700;
    line-height: 1.08;
    letter-spacing: -0.025em;
    color: #f8fafc;
  }
  .hero-head { font-size: 74px; }
  .hero-highlight {
    display: inline-flex;
    align-self: flex-start;
    padding: 20px 36px;
    border-radius: 22px;
    border: 2px solid;
    font-size: 56px;
    font-weight: 700;
    letter-spacing: -0.02em;
  }
  .subtitle {
    font-size: 32px;
    font-weight: 400;
    color: #cbd5e1;
    line-height: 1.35;
    max-width: 1120px;
  }
  .cmp-grid {
    display: flex;
    align-items: stretch;
    gap: 28px;
    margin-top: 10px;
  }
  .cmp-card {
    flex: 1;
    padding: 44px 40px;
    border-radius: 28px;
    background: ${surface}ee;
    border: 2px solid rgba(148,163,184,0.18);
    box-shadow: 0 24px 60px rgba(0,0,0,0.35);
    display: flex;
    flex-direction: column;
    gap: 16px;
  }
  .cmp-card.active {
    border-color: var(--card-accent);
    box-shadow: 0 24px 60px rgba(0,0,0,0.42), 0 0 0 1px var(--card-accent), 0 0 36px color-mix(in srgb, var(--card-accent) 22%, transparent);
  }
  .cmp-card.dim { opacity: 0.56; }
  .cmp-tag {
    font-size: 20px;
    font-weight: 700;
    letter-spacing: 0.12em;
    text-transform: uppercase;
  }
  .cmp-value {
    font-size: 68px;
    font-weight: 800;
    letter-spacing: -0.03em;
    color: #f8fafc;
    line-height: 1.05;
  }
  .cmp-note {
    font-size: 26px;
    color: #cbd5e1;
    line-height: 1.35;
  }
  .cmp-vs {
    align-self: center;
    font-size: 24px;
    font-weight: 800;
    letter-spacing: 0.1em;
    color: #64748b;
  }
  .fm-row {
    display: flex;
    align-items: center;
    flex-wrap: nowrap;
    gap: 20px;
    margin-top: 8px;
  }
  .fm-chip {
    padding: 28px 34px;
    border-radius: 22px;
    background: ${surface}f0;
    border: 2px solid rgba(148,163,184,0.22);
    font-size: 42px;
    font-weight: 700;
    color: #f8fafc;
    white-space: nowrap;
    box-shadow: 0 18px 44px rgba(0,0,0,0.32);
  }
  .fm-op, .fm-eq {
    font-size: 46px;
    font-weight: 700;
    color: #94a3b8;
  }
  .fm-result {
    padding: 28px 38px;
    border-radius: 22px;
    background: rgba(15,23,42,0.95);
    border: 3px solid;
    font-size: 46px;
    font-weight: 800;
    white-space: nowrap;
    box-shadow: 0 20px 52px rgba(0,0,0,0.38);
  }
  .pipe-row {
    display: flex;
    align-items: stretch;
    gap: 18px;
    margin-top: 12px;
  }
  .pipe-step {
    flex: 1;
    padding: 36px 28px;
    border-radius: 26px;
    background: ${surface}ee;
    border: 2px solid rgba(148,163,184,0.18);
    display: flex;
    flex-direction: column;
    gap: 14px;
  }
  .pipe-step.active {
    border-color: var(--card-accent);
    box-shadow: 0 20px 48px rgba(0,0,0,0.4), 0 0 30px color-mix(in srgb, var(--card-accent) 22%, transparent);
  }
  .pipe-step.dim { opacity: 0.52; }
  .pipe-num {
    width: 54px;
    height: 54px;
    border-radius: 999px;
    display: flex;
    align-items: center;
    justify-content: center;
    font-size: 26px;
    font-weight: 800;
    background: rgba(148,163,184,0.18);
    color: #e2e8f0;
  }
  .pipe-label { font-size: 36px; font-weight: 700; color: #f8fafc; line-height: 1.15; }
  .pipe-note { font-size: 24px; color: #cbd5e1; line-height: 1.3; }
  .pipe-arrow {
    align-self: center;
    font-size: 38px;
    font-weight: 700;
    color: #475569;
  }
  .pip-ring {
    position: absolute;
    right: ${ringRight}px;
    bottom: ${ringBottomPx}px;
    width: ${ringSize}px;
    height: ${ringSize}px;
    border-radius: 50%;
    border: ${ringBorder}px solid ${accent};
    box-shadow: 0 20px 60px rgba(0,0,0,0.55), 0 0 34px ${accent}55;
    background: ${surface};
  }
</style>
</head>
<body>
  <div class="canvas">
    <div class="grid"></div>
    <div class="topbar">
      <div class="brand-row">
        <span class="brand-dot"></span>
        <span class="brand-title">${esc(spec.title || "")}</span>
      </div>
      <div class="chapter-pill">${esc(slide.chapter_pill || "")}</div>
    </div>
    <div class="stage">
      ${renderCardHtml(slide.card || {}, accent)}
    </div>
    <div class="pip-ring"></div>
  </div>
</body>
</html>`;
}

function buildMaskHtml(diameter) {
  return `<!doctype html>
<html>
<head>
<meta charset="utf-8" />
<style>
  * { margin: 0; padding: 0; }
  html, body { width: ${diameter}px; height: ${diameter}px; background: #000000; overflow: hidden; }
  .circle { width: ${diameter}px; height: ${diameter}px; border-radius: 50%; background: #ffffff; }
</style>
</head>
<body><div class="circle"></div></body>
</html>`;
}

async function main() {
  const args = parseArgs(process.argv.slice(2));
  const spec = JSON.parse(fs.readFileSync(args.spec, "utf-8"));
  fs.mkdirSync(args.outDir, { recursive: true });

  const diameter = Number(spec.pip?.diameter_px || 264);
  const browser = await chromium.launch({ channel: "chrome", headless: true });
  try {
    const maskPage = await browser.newPage({ viewport: { width: diameter, height: diameter }, deviceScaleFactor: 1 });
    await maskPage.setContent(buildMaskHtml(diameter), { waitUntil: "load" });
    const maskPath = path.join(args.outDir, "pip_mask.png");
    await maskPage.screenshot({ path: maskPath });
    await maskPage.close();

    const page = await browser.newPage({ viewport: { width: 1920, height: 1080 }, deviceScaleFactor: 1 });
    const beatSlides = {};
    for (const slide of spec.slides || []) {
      await page.setContent(buildSlidePageHtml(slide, spec), { waitUntil: "load" });
      const outPng = path.join(args.outDir, `${slide.beat_id}_slide.png`);
      await page.screenshot({ path: outPng });
      beatSlides[slide.beat_id] = outPng;
    }
    await page.close();

    const result = { pip_mask_png: maskPath, beat_slides: beatSlides };
    console.log(JSON.stringify(result));
  } finally {
    await browser.close();
  }
}

main().catch((err) => {
  console.error("[render_slides ERROR]", err);
  process.exit(1);
});
