#!/usr/bin/env node
/**
 * Render 1920x1080 @ 30fps animated pictorial HTML5/Canvas explainer videos per beat
 * using ephemeral headless Chrome piped straight into FFmpeg (bt709, 30/1 CFR).
 * Zero Chrome profile lock. Supports custom Gemini Neon-authored HTML scenes
 * implementing `window.__renderFrame(progress, timeSec)`.
 *
 * Usage:
 *   node scripts/render_pictorial_video.mjs --spec <motion_spec.json> --out-dir <dir>
 */

import fs from "node:fs";
import path from "node:path";
import { spawn } from "node:child_process";
import { chromium } from "playwright";

function parseArgs(argv) {
  const args = { spec: "", outDir: "", concurrency: 2 };
  for (let i = 0; i < argv.length; i++) {
    const a = argv[i];
    if (a === "--spec") args.spec = path.resolve(argv[++i]);
    else if (a === "--out-dir") args.outDir = path.resolve(argv[++i]);
    else if (a === "--concurrency") args.concurrency = Math.max(1, Math.min(4, Number(argv[++i]) || 2));
    else if (a === "--help" || a === "-h") {
      console.log("Usage: node scripts/render_pictorial_video.mjs --spec <motion_spec.json> --out-dir <dir>");
      process.exit(0);
    }
  }
  if (!args.spec || !args.outDir) {
    throw new Error("render_pictorial_video.mjs requires --spec <file.json> and --out-dir <dir>");
  }
  return args;
}

function buildMaskHtml(diameter) {
  return `<!doctype html><html><head><meta charset="utf-8"/><style>
    *{margin:0;padding:0}html,body{width:${diameter}px;height:${diameter}px;background:#000;overflow:hidden}
    .c{width:${diameter}px;height:${diameter}px;border-radius:50%;background:#fff}
  </style></head><body><div class="c"></div></body></html>`;
}

function buildSceneHostHtml(beat, spec) {
  const payload = JSON.stringify({ beat, spec }).replace(/</g, "\\u003c");
  return `<!doctype html>
<html>
<head>
<meta charset="utf-8" />
<style>
  * { box-sizing: border-box; margin: 0; padding: 0; }
  html, body { width: 1920px; height: 1080px; overflow: hidden; background: #070b14; }
  canvas { display: block; width: 1920px; height: 1080px; }
</style>
</head>
<body>
<canvas id="c" width="1920" height="1080"></canvas>
<script>
const DATA = ${payload};
const BEAT = DATA.beat;
const SPEC = DATA.spec;
const CARD = BEAT.card || {};
const PAL = SPEC.palette || { bg: "#070b14", surface: "#0f172a", accent: "#38bdf8" };
const ACCENT = PAL.accent || "#38bdf8";
const EMERALD = "#34d399";
const AMBER = "#fbbf24";
const ROSE = "#fb7185";
const PIP = SPEC.pip || { diameter_px: 264, right_px: 48, caption_safe_pct: 14 };
const PIP_D = Number(PIP.diameter_px || 264);
const PIP_R = Number(PIP.right_px || 48);
const CAP_SAFE = Math.round(1080 * (Number(PIP.caption_safe_pct || 14) / 100));
const PIP_CX = 1920 - PIP_R - PIP_D / 2;
const PIP_CY = 1080 - CAP_SAFE - PIP_D / 2;
const STAGE_RIGHT = 1920 - PIP_R - PIP_D - 52;
const STAGE_W = STAGE_RIGHT - 88;
const STAGE_TOP = 136;
const STAGE_BOT = 1080 - CAP_SAFE - 24;
const STAGE_H = STAGE_BOT - STAGE_TOP;
const FONT = '-apple-system, BlinkMacSystemFont, "SF Pro Display", "Segoe UI", Roboto, Helvetica, Arial, sans-serif';

const canvas = document.getElementById("c");
const ctx = canvas.getContext("2d");

const clamp = (v, lo = 0, hi = 1) => Math.max(lo, Math.min(hi, v));
const easeOutCubic = (t) => 1 - Math.pow(1 - clamp(t), 3);
const easeOutBack = (t) => {
  const x = clamp(t);
  const c1 = 1.70158, c3 = c1 + 1;
  return 1 + c3 * Math.pow(x - 1, 3) + c1 * Math.pow(x - 1, 2);
};
const seg = (p, a, b) => clamp((p - a) / Math.max(0.0001, b - a));

function roundRect(x, y, w, h, r, fill, stroke, lw = 2) {
  ctx.beginPath();
  ctx.roundRect(x, y, w, h, r);
  if (fill) { ctx.fillStyle = fill; ctx.fill(); }
  if (stroke) { ctx.strokeStyle = stroke; ctx.lineWidth = lw; ctx.stroke(); }
}

function drawText(txt, x, y, size, weight, color, align = "left", maxW = null) {
  ctx.font = \`\${weight} \${size}px \${FONT}\`;
  ctx.fillStyle = color;
  ctx.textAlign = align;
  ctx.textBaseline = "middle";
  if (maxW) ctx.fillText(String(txt ?? ""), x, y, maxW);
  else ctx.fillText(String(txt ?? ""), x, y);
}

function drawBackdrop(p, timeSec) {
  const g = ctx.createLinearGradient(0, 0, 1920, 1080);
  g.addColorStop(0, "#060a13");
  g.addColorStop(0.55, "#0b1426");
  g.addColorStop(1, "#060a13");
  ctx.fillStyle = g;
  ctx.fillRect(0, 0, 1920, 1080);

  // Subtle breathing ambient glows
  const glowX = 480 + Math.sin(timeSec * 0.6) * 55;
  const rg = ctx.createRadialGradient(glowX, 340, 20, glowX, 340, 680);
  rg.addColorStop(0, "rgba(56,189,248,0.13)");
  rg.addColorStop(1, "rgba(56,189,248,0)");
  ctx.fillStyle = rg;
  ctx.fillRect(0, 0, 1920, 1080);

  const rg2 = ctx.createRadialGradient(1180, 680, 20, 1180, 680, 520);
  rg2.addColorStop(0, "rgba(52,211,153,0.08)");
  rg2.addColorStop(1, "rgba(52,211,153,0)");
  ctx.fillStyle = rg2;
  ctx.fillRect(0, 0, 1920, 1080);

  // Drifting subtle grid
  ctx.save();
  ctx.strokeStyle = "rgba(148,163,184,0.045)";
  ctx.lineWidth = 1;
  const off = (timeSec * 14) % 64;
  for (let x = -64 + off; x < 1920; x += 64) {
    ctx.beginPath(); ctx.moveTo(x, 0); ctx.lineTo(x, 1080); ctx.stroke();
  }
  for (let y = 0; y < 1080; y += 64) {
    ctx.beginPath(); ctx.moveTo(0, y); ctx.lineTo(1920, y); ctx.stroke();
  }
  ctx.restore();

  // Header bar
  drawText(SPEC.title || "Investor Academy", 96, 68, 25, 600, "#e2e8f0", "left", 1100);
  ctx.beginPath();
  ctx.arc(74, 68, 7, 0, Math.PI * 2);
  ctx.fillStyle = ACCENT;
  ctx.shadowColor = ACCENT;
  ctx.shadowBlur = 16;
  ctx.fill();
  ctx.shadowBlur = 0;

  // Chapter pill
  const pillText = (BEAT.chapter_pill || "").toUpperCase();
  ctx.font = \`600 18px \${FONT}\`;
  const pw = Math.min(460, ctx.measureText(pillText).width + 44);
  roundRect(1920 - 72 - pw, 44, pw, 48, 24, "rgba(15,23,42,0.85)", "rgba(148,163,184,0.28)", 1.5);
  drawText(pillText, 1920 - 72 - pw / 2, 68, 17, 600, "#94a3b8", "center", pw - 24);

  // Subtle divider + live progress bar
  ctx.fillStyle = "rgba(148,163,184,0.16)";
  ctx.fillRect(72, 106, 1776, 1.5);
  const overall = (BEAT.index - 1 + p) / Math.max(1, BEAT.total);
  ctx.fillStyle = ACCENT;
  ctx.fillRect(72, 105, 1776 * clamp(overall), 3);
}

function drawPipRing(timeSec) {
  const pulse = 0.5 + 0.5 * Math.sin(timeSec * 3.0);
  ctx.save();
  ctx.beginPath();
  ctx.arc(PIP_CX, PIP_CY, PIP_D / 2 + 4, 0, Math.PI * 2);
  ctx.fillStyle = "#0f172a";
  ctx.shadowColor = ACCENT;
  ctx.shadowBlur = 24 + pulse * 14;
  ctx.fill();
  ctx.lineWidth = 6;
  ctx.strokeStyle = ACCENT;
  ctx.stroke();
  ctx.restore();
}

function drawBakery(cx, cy, s, alpha = 1, shopName = null) {
  ctx.save();
  ctx.globalAlpha = alpha;
  ctx.translate(cx, cy);
  ctx.scale(s, s);
  // Shadow
  ctx.fillStyle = "rgba(0,0,0,0.4)";
  ctx.beginPath(); ctx.ellipse(0, 130, 175, 18, 0, 0, Math.PI * 2); ctx.fill();
  // Building body
  roundRect(-150, -60, 300, 185, 18, "#1e293b", "rgba(148,163,184,0.35)", 3);
  // Striped awning
  const stripes = 6;
  const sw = 328 / stripes;
  for (let i = 0; i < stripes; i++) {
    roundRect(-164 + i * sw, -95, sw + 1, 52, i === 0 ? [18, 0, 0, 12] : i === stripes - 1 ? [0, 18, 12, 0] : 0, i % 2 === 0 ? AMBER : "#f8fafc", null);
  }
  // Signboard
  roundRect(-115, -148, 230, 44, 12, "#0f172a", AMBER, 2.5);
  const signLabel = shopName || CARD.shop_name || "OAK ST. BAKERY";
  drawText(signLabel, 0, -126, 20, 800, AMBER, "center", 210);
  // Warm window + bread loaves
  roundRect(-118, -14, 138, 92, 12, "rgba(251,191,36,0.18)", "rgba(251,191,36,0.65)", 2.5);
  for (let i = 0; i < 3; i++) {
    ctx.fillStyle = "#f59e0b";
    ctx.beginPath(); ctx.ellipse(-86 + i * 37, 54, 14, 10, 0, 0, Math.PI * 2); ctx.fill();
    ctx.fillStyle = "#fde68a";
    ctx.beginPath(); ctx.ellipse(-86 + i * 37, 51, 9, 5, 0, 0, Math.PI * 2); ctx.fill();
  }
  // Door
  roundRect(44, 12, 74, 113, [12, 12, 0, 0], "#0f172a", ACCENT, 2.5);
  ctx.fillStyle = AMBER;
  ctx.beginPath(); ctx.arc(102, 72, 5, 0, Math.PI * 2); ctx.fill();
  // Chimney smoke puffs
  ctx.fillStyle = "rgba(248,250,252,0.28)";
  ctx.beginPath(); ctx.arc(105, -125, 11, 0, Math.PI * 2); ctx.fill();
  ctx.restore();
}

function drawCoin(x, y, r, label = "$") {
  ctx.save();
  ctx.fillStyle = AMBER;
  ctx.shadowColor = "rgba(251,191,36,0.5)";
  ctx.shadowBlur = 14;
  ctx.beginPath(); ctx.arc(x, y, r, 0, Math.PI * 2); ctx.fill();
  ctx.shadowBlur = 0;
  ctx.lineWidth = 3;
  ctx.strokeStyle = "#fef3c7";
  ctx.stroke();
  drawText(label, x, y + 1, Math.round(r * 1.05), 800, "#78350f", "center");
  ctx.restore();
}

function sceneAcademyWelcome(p, t) {
  const e1 = easeOutCubic(seg(p, 0.0, 0.35));
  const e2 = easeOutCubic(seg(p, 0.25, 0.75));
  drawText(CARD.kicker || "INVESTOR ACADEMY", 88, 186, 22, 700, ACCENT, "left");
  drawText(CARD.headline || "Price vs. Intrinsic Value", 88, 250, 62, 800, "#f8fafc", "left", STAGE_W);
  drawText(CARD.subtitle || "Calm, visual, jargon-free investing lessons", 88, 312, 28, 400, "#cbd5e1", "left", STAGE_W);

  // Animated balance scale comparing Price Tag vs Golden Value Vault
  const cx = 88 + STAGE_W * 0.48;
  const cy = 590;
  const tilt = Math.sin(t * 1.6) * 0.07 * (1 - seg(p, 0.5, 0.9)) - 0.14 * e2;
  ctx.save();
  ctx.globalAlpha = e1;
  // Base + pillar
  roundRect(cx - 120, cy + 165, 240, 26, 13, "#1e293b", "rgba(148,163,184,0.35)", 2);
  roundRect(cx - 16, cy - 60, 32, 228, 10, "#334155", "rgba(148,163,184,0.4)", 2);
  // Tilted beam
  ctx.translate(cx, cy - 46);
  ctx.rotate(tilt);
  roundRect(-340, -10, 680, 20, 10, "#475569", ACCENT, 2);

  // Left pan: Price Tag
  ctx.save();
  ctx.translate(-290, 10);
  ctx.rotate(-tilt);
  ctx.strokeStyle = "#94a3b8"; ctx.lineWidth = 3;
  ctx.beginPath(); ctx.moveTo(0, 0); ctx.lineTo(-90, 96); ctx.moveTo(0, 0); ctx.lineTo(90, 96); ctx.stroke();
  roundRect(-135, 96, 270, 132, 20, "rgba(15,23,42,0.95)", ACCENT, 3);
  drawText("PRICE TAG", 0, 132, 18, 700, ACCENT, "center");
  drawText("Screen Quote", 0, 180, 34, 800, "#f8fafc", "center");
  ctx.restore();

  // Right pan: True Value
  ctx.save();
  ctx.translate(290, 10);
  ctx.rotate(-tilt);
  ctx.strokeStyle = "#94a3b8"; ctx.lineWidth = 3;
  ctx.beginPath(); ctx.moveTo(0, 0); ctx.lineTo(-90, 96); ctx.moveTo(0, 0); ctx.lineTo(90, 96); ctx.stroke();
  roundRect(-135, 96, 270, 132, 20, "rgba(15,23,42,0.95)", EMERALD, 3);
  drawText("TRUE VALUE", 0, 132, 18, 700, EMERALD, "center");
  drawText("Real Cash", 0, 180, 34, 800, "#f8fafc", "center");
  drawCoin(-75, 76, 18); drawCoin(0, 66, 20); drawCoin(75, 76, 18);
  ctx.restore();

  // Fulcrum dot
  ctx.beginPath(); ctx.arc(0, 0, 18, 0, Math.PI * 2); ctx.fillStyle = ACCENT; ctx.fill();
  ctx.restore();
}

function sceneBakeryStorefront(p, t) {
  const e = easeOutBack(seg(p, 0.0, 0.35));
  drawText((CARD.kicker || "90-SECOND VISUAL EXAMPLE").toUpperCase(), 88, 188, 22, 700, AMBER, "left");
  drawText(CARD.headline || "One Simple Neighborhood Bakery", 88, 250, 58, 800, "#f8fafc", "left", STAGE_W);
  drawText(CARD.subtitle || "Easy to picture. Zero Wall Street jargon.", 88, 312, 28, 400, "#cbd5e1", "left", STAGE_W);

  // Bakery/shop illustration left-center
  drawBakery(480, 600, 1.38 * e, clamp(e));

  // Rising steam wisps
  for (let i = 0; i < 3; i++) {
    const prog = (t * 0.65 + i * 0.33) % 1;
    const sx = 625 + Math.sin(prog * 6 + i) * 14;
    const sy = 415 - prog * 95;
    ctx.fillStyle = \`rgba(248,250,252,\${(1 - prog) * 0.35})\`;
    ctx.beginPath(); ctx.arc(sx, sy, 12 + prog * 18, 0, Math.PI * 2); ctx.fill();
  }

  // Animated dial right of shop
  const rx = 1090, ry = 595, rr = 148;
  ctx.save();
  ctx.beginPath(); ctx.arc(rx, ry, rr, 0, Math.PI * 2);
  ctx.fillStyle = "rgba(15,23,42,0.9)"; ctx.fill();
  ctx.lineWidth = 14; ctx.strokeStyle = "rgba(148,163,184,0.18)"; ctx.stroke();
  ctx.beginPath();
  ctx.arc(rx, ry, rr, -Math.PI / 2, -Math.PI / 2 + Math.PI * 2 * easeOutCubic(seg(p, 0.15, 0.9)));
  ctx.lineWidth = 14; ctx.lineCap = "round"; ctx.strokeStyle = ACCENT; ctx.stroke();
  drawText(CARD.dial_value || "90s", rx, ry - 14, 72, 800, "#f8fafc", "center", 240);
  drawText(CARD.dial_label || "PLAIN ENGLISH", rx, ry + 50, 20, 700, ACCENT, "center", 240);
  ctx.restore();
}

function scenePhoneTicker(p, t) {
  drawText("STOCK PRICE = PRICE TAG", 88, 188, 22, 700, ACCENT, "left");
  drawText(CARD.headline || "Flashing Every Second on Your Phone", 88, 250, 56, 800, "#f8fafc", "left", STAGE_W);

  // Smartphone illustration
  const px = 210, py = 345, pw = 360, ph = 510;
  const pop = easeOutBack(seg(p, 0.0, 0.3));
  ctx.save();
  ctx.translate(px + pw / 2, py + ph / 2);
  ctx.scale(pop, pop);
  ctx.translate(-(px + pw / 2), -(py + ph / 2));
  roundRect(px, py, pw, ph, 44, "#0f172a", "rgba(148,163,184,0.45)", 4);
  roundRect(px + 18, py + 24, pw - 36, ph - 48, 30, "#070b14", null);
  roundRect(px + pw / 2 - 48, py + 34, 96, 12, 6, "#1e293b", null);
  const priceFluct = 40 + Math.sin(t * 7.5) * 0.65;
  const isUp = Math.sin(t * 7.5) >= 0;
  drawText("OAKB · LIVE", px + pw / 2, py + 110, 22, 700, "#94a3b8", "center");
  drawText("$" + priceFluct.toFixed(2), px + pw / 2, py + 190, 70, 800, isUp ? EMERALD : ROSE, "center");
  roundRect(px + 110, py + 236, 140, 38, 19, isUp ? "rgba(52,211,153,0.16)" : "rgba(251,113,133,0.16)", isUp ? EMERALD : ROSE, 2);
  drawText(isUp ? "▲ +1.4%" : "▼ -1.2%", px + pw / 2, py + 255, 20, 700, isUp ? EMERALD : ROSE, "center");

  // Animated sparkline
  ctx.beginPath();
  for (let i = 0; i <= 24; i++) {
    const sx = px + 46 + (i / 24) * (pw - 92);
    const sy = py + 365 + Math.sin(i * 0.7 + t * 5) * 32 + Math.cos(i * 0.35 - t * 2) * 14;
    if (i === 0) ctx.moveTo(sx, sy); else ctx.lineTo(sx, sy);
  }
  ctx.strokeStyle = isUp ? EMERALD : ROSE;
  ctx.lineWidth = 5;
  ctx.lineJoin = "round";
  ctx.stroke();
  ctx.restore();

  // Swinging hanging price tag on the right
  ctx.save();
  ctx.translate(980, 360);
  ctx.rotate(Math.sin(t * 2.4) * 0.08);
  ctx.strokeStyle = "#cbd5e1"; ctx.lineWidth = 4;
  ctx.beginPath(); ctx.moveTo(0, -40); ctx.lineTo(0, 60); ctx.stroke();
  ctx.beginPath();
  ctx.moveTo(-190, 120); ctx.lineTo(0, 40); ctx.lineTo(190, 120);
  ctx.lineTo(190, 380); ctx.lineTo(-190, 380); ctx.closePath();
  ctx.fillStyle = "rgba(15,23,42,0.95)"; ctx.fill();
  ctx.lineWidth = 4; ctx.strokeStyle = ACCENT; ctx.stroke();
  ctx.beginPath(); ctx.arc(0, 88, 12, 0, Math.PI * 2); ctx.fillStyle = "#070b14"; ctx.fill(); ctx.stroke();
  drawText("PRICE TAG", 0, 170, 22, 700, ACCENT, "center");
  drawText("$40.00", 0, 245, 76, 800, "#f8fafc", "center");
  drawText("Changes with headlines", 0, 322, 22, 500, "#94a3b8", "center");
  ctx.restore();
}

function sceneCashEngine(p, t) {
  drawText((CARD.kicker || "INTRINSIC VALUE = TRUE WORTH").toUpperCase(), 88, 188, 22, 700, EMERALD, "left");
  drawText(CARD.headline || "Real Cash Flowing to Its Owners", 88, 250, 56, 800, "#f8fafc", "left", STAGE_W);

  // Shop on left -> streaming coins -> Emerald vault on right
  drawBakery(310, 600, 1.05, easeOutCubic(seg(p, 0, 0.25)));

  // Animated flowing dashed pipe
  ctx.save();
  ctx.strokeStyle = "rgba(52,211,153,0.35)";
  ctx.lineWidth = 10;
  ctx.setLineDash([18, 16]);
  ctx.lineDashOffset = -t * 90;
  ctx.beginPath(); ctx.moveTo(490, 610); ctx.lineTo(890, 610); ctx.stroke();
  ctx.restore();

  // Flowing golden coins
  for (let i = 0; i < 4; i++) {
    const prog = (t * 0.65 + i * 0.25) % 1;
    const cx = 505 + prog * 370;
    const cy = 610 - Math.sin(prog * Math.PI) * 75;
    drawCoin(cx, cy, 24);
  }

  // Emerald owner vault/wallet
  const vx = 900, vy = 455, vw = 390, vh = 300;
  roundRect(vx, vy, vw, vh, 30, "rgba(15,23,42,0.96)", EMERALD, 4);
  drawText(CARD.vault_tag || "OWNER'S POCKET", vx + vw / 2, vy + 72, 22, 700, EMERALD, "center", vw - 40);
  drawText(CARD.vault_value || "Real Cash", vx + vw / 2, vy + 150, 58, 800, "#f8fafc", "center", vw - 40);
  drawText(CARD.vault_note || "Earned year after year", vx + vw / 2, vy + 216, 26, 400, "#cbd5e1", "center", vw - 40);
}

function sceneBakerySharesGrid(p, t) {
  drawText("OAK STREET BAKERY · SETUP", 88, 188, 22, 700, ACCENT, "left");
  drawText("1 Bakery Split Into 1,000 Equal Shares", 88, 250, 56, 800, "#f8fafc", "left", STAGE_W);

  // 10 x 10 visual grid representing 1,000 shares
  const gx = 100, gy = 345, cell = 44, gap = 8;
  const cols = 10, rows = 10;
  const reveal = easeOutCubic(seg(p, 0.05, 0.65));
  for (let r = 0; r < rows; r++) {
    for (let c = 0; c < cols; c++) {
      const idx = r * cols + c;
      if (idx / 100 > reveal) continue;
      const isHighlight = r === 4 && c === 5;
      roundRect(
        gx + c * (cell + gap),
        gy + r * (cell + gap),
        cell,
        cell,
        9,
        isHighlight ? ACCENT : "rgba(56,189,248,0.18)",
        isHighlight ? "#f8fafc" : "rgba(56,189,248,0.45)",
        isHighlight ? 3 : 1.5
      );
    }
  }
  drawText("100 blocks × 10 shares each = 1,000 Shares", gx + 256, gy + 545, 22, 600, "#94a3b8", "center");

  // Zoomed single share card on right
  const zx = 760, zy = 415, zw = 520, zh = 340;
  const ze = easeOutBack(seg(p, 0.35, 0.72));
  ctx.save();
  ctx.globalAlpha = clamp(ze);
  ctx.strokeStyle = ACCENT; ctx.lineWidth = 4; ctx.setLineDash([10, 8]);
  ctx.beginPath(); ctx.moveTo(gx + 5 * (cell + gap) + cell, gy + 4 * (cell + gap) + cell / 2); ctx.lineTo(zx, zy + 170); ctx.stroke();
  ctx.setLineDash([]);
  roundRect(zx, zy, zw, zh, 32, "rgba(15,23,42,0.96)", ACCENT, 4);
  drawText("1 EQUAL SHARE", zx + zw / 2, zy + 72, 22, 700, ACCENT, "center");
  drawText("$40", zx + zw / 2, zy + 175, 118, 800, "#f8fafc", "center");
  drawText("Current price per share", zx + zw / 2, zy + 272, 28, 400, "#cbd5e1", "center");
  ctx.restore();
}

function scenePriceCalculator(p, t) {
  const kicker = CARD.kicker || "STEP 1 — TOTAL PRICE";
  const headline = CARD.headline || "Buying the Whole Bakery Today";
  const parts = Array.isArray(CARD.parts) ? CARD.parts : ["1,000 shares", "×", "$40"];
  const resultStr = CARD.result || "$40,000";
  const isEmerald = CARD.tone === "emerald";
  const hiCol = isEmerald ? EMERALD : ACCENT;

  drawText(kicker, 88, 196, 22, 700, hiCol, "left");
  drawText(headline, 88, 260, 58, 800, "#f8fafc", "left", STAGE_W);

  const e1 = easeOutBack(seg(p, 0.05, 0.3));
  const e2 = easeOutBack(seg(p, 0.25, 0.5));
  const e3 = easeOutCubic(seg(p, 0.45, 0.85));

  const y = 515;
  ctx.save(); ctx.globalAlpha = clamp(e1);
  roundRect(100, y - 92, 330, 184, 28, "rgba(15,23,42,0.95)", "rgba(148,163,184,0.32)", 3);
  drawText(parts[0] || "", 265, y, 42, 800, "#f8fafc", "center", 290);
  ctx.restore();

  drawText(parts[1] || "×", 475, y, 60, 800, "#94a3b8", "center");

  ctx.save(); ctx.globalAlpha = clamp(e2);
  roundRect(520, y - 92, 240, 184, 28, "rgba(15,23,42,0.95)", "rgba(148,163,184,0.32)", 3);
  drawText(parts[2] || "", 640, y, 46, 800, "#f8fafc", "center", 210);
  ctx.restore();

  drawText("=", 806, y, 60, 800, "#94a3b8", "center");

  // Animated rolling number if result is $40,000-like
  let disp = resultStr;
  const numMatch = String(resultStr).match(/^\$([0-9,]+)$/);
  if (numMatch) {
    const target = Number(numMatch[1].replace(/,/g, ""));
    disp = "$" + Math.round(target * e3).toLocaleString("en-US");
  }
  ctx.save(); ctx.globalAlpha = clamp(seg(p, 0.4, 0.58));
  roundRect(855, y - 110, 440, 220, 32, "rgba(15,23,42,0.98)", hiCol, 4.5);
  ctx.shadowColor = hiCol; ctx.shadowBlur = 24;
  drawText(disp, 1075, y, 76, 800, hiCol, "center", 400);
  ctx.shadowBlur = 0;
  ctx.restore();

  drawText(CARD.subtitle || "", 88, 725, 30, 400, "#cbd5e1", "left", STAGE_W);
}

function sceneCashWaterfall(p, t) {
  drawText("STEP 2 — REAL YEARLY CASH", 88, 186, 22, 700, EMERALD, "left");
  drawText("Behind the Bakery Counter", 88, 248, 58, 800, "#f8fafc", "left", STAGE_W);

  const items = [
    { label: "Sales", val: "$100k", h: 310, y0: 400, col: ACCENT },
    { label: "− Rent", val: "−$34k", h: 105, y0: 400, col: ROSE },
    { label: "− Flour", val: "−$26k", h: 80, y0: 505, col: ROSE },
    { label: "− Staff", val: "−$34k", h: 90, y0: 585, col: ROSE },
    { label: "Kept!", val: "$6,000", h: 72, y0: 638, col: EMERALD },
  ];
  const bx0 = 135, bw = 175, gap = 58;
  items.forEach((it, i) => {
    const e = easeOutCubic(seg(p, i * 0.14, i * 0.14 + 0.3));
    const x = bx0 + i * (bw + gap);
    const ch = it.h * e;
    const cy = it.y0 + (it.h - ch);
    roundRect(x, cy, bw, ch, 16, it.col + "33", it.col, 3.5);
    if (e > 0.4) {
      drawText(it.val, x + bw / 2, it.y0 - 28, 30, 800, it.col, "center");
      drawText(it.label, x + bw / 2, 754, 24, 600, "#e2e8f0", "center");
    }
  });
  drawText("Baseline", 92, 710, 14, 500, "#64748b", "left");
  ctx.fillStyle = "rgba(148,163,184,0.28)";
  ctx.fillRect(110, 712, 1180, 2);

  // Highlight badge
  const be = easeOutBack(seg(p, 0.58, 0.85));
  ctx.save(); ctx.globalAlpha = clamp(be);
  roundRect(88, 800, 620, 76, 20, "rgba(52,211,153,0.14)", EMERALD, 2.5);
  drawText("Free Cash Kept Every Year:  $6,000 / year", 398, 838, 28, 700, EMERALD, "center");
  ctx.restore();
}

function sceneTenXStack(p, t) {
  const unit = CARD.unit || "$6,000";
  const total = CARD.total || "$60,000";
  drawText("STEP 3 — SIMPLE 10× RULE", 88, 186, 22, 700, EMERALD, "left");
  drawText(CARD.headline || "Stack 10 Years of Cash", 88, 248, 58, 800, "#f8fafc", "left", STAGE_W);

  // 10 animated emerald blocks stacking upwards
  const sx = 175, bw = 460, bh = 38, gap = 9, base = 820;
  for (let i = 0; i < 10; i++) {
    const e = easeOutBack(seg(p, i * 0.065, i * 0.065 + 0.22));
    if (e <= 0.01) continue;
    const y = base - (i + 1) * (bh + gap) - (1 - e) * 40;
    ctx.save(); ctx.globalAlpha = clamp(e);
    roundRect(sx, y, bw, bh, 10, i === 9 ? EMERALD : "rgba(52,211,153,0.28)", EMERALD, 2);
    drawText(\`Year \${i + 1}   ·   \${unit}\`, sx + bw / 2, y + bh / 2, 20, 700, i === 9 ? "#06281e" : "#d1fae5", "center");
    ctx.restore();
  }

  // Right total card
  const count = Math.min(10, Math.floor(seg(p, 0.02, 0.78) * 10 + 0.99));
  const unitNum = Number(String(unit).replace(/[^0-9]/g, "")) || 6000;
  const rx = 740, ry = 420, rw = 520, rh = 310;
  roundRect(rx, ry, rw, rh, 34, "rgba(15,23,42,0.97)", EMERALD, 4.5);
  drawText(\`\${count} × \${unit}\`, rx + rw / 2, ry + 84, 34, 700, "#94a3b8", "center");
  drawText("$" + (count * unitNum).toLocaleString("en-US"), rx + rw / 2, ry + 185, 88, 800, EMERALD, "center");
  drawText("Estimated Whole-Bakery Value", rx + rw / 2, ry + 262, 24, 500, "#cbd5e1", "center");
}

function scenePriceVsValueBars(p, t) {
  const priceNum = Number(CARD.price_num ?? 40);
  const valueNum = Number(CARD.value_num ?? 60);
  const gapLabel = CARD.gap_label || (valueNum > priceNum ? \`+$\${valueNum - priceNum} / \${Math.round(((valueNum - priceNum) / valueNum) * 100)}% Cushion\` : "Price Above Value");
  const isSafe = valueNum >= priceNum;
  const maxVal = Math.max(priceNum, valueNum, 60) * 1.15;
  const maxH = 390;
  const baseY = 790;
  const leftTag = (CARD.left && CARD.left.tag) || "TODAY'S PRICE";
  const rightTag = (CARD.right && CARD.right.tag) || "TRUE VALUE";
  const valUnit = CARD.val_unit || "";
  const kickerTxt = CARD.kicker || (isSafe ? "SIDE-BY-SIDE COMPARISON" : "WAIT & WATCH");
  const lCol = (CARD.left && CARD.left.tone === "rose") ? ROSE : ACCENT;
  const vCol = (CARD.right && CARD.right.tone === "emerald") ? EMERALD : (isSafe ? EMERALD : ROSE);

  drawText(kickerTxt.toUpperCase(), 88, 186, 22, 700, (CARD.left && CARD.left.tone === "rose") ? ROSE : (isSafe ? EMERALD : AMBER), "left");
  drawText(CARD.headline || "$60,000 ÷ 1,000 Bakery Shares", 88, 248, 56, 800, "#f8fafc", "left", STAGE_W);

  const e1 = easeOutCubic(seg(p, 0.05, 0.45));
  const e2 = easeOutCubic(seg(p, 0.25, 0.68));
  const ph = (priceNum / maxVal) * maxH * e1;
  const vh = (valueNum / maxVal) * maxH * e2;

  // Baseline
  ctx.fillStyle = "rgba(148,163,184,0.28)";
  ctx.fillRect(140, baseY, 1080, 3);

  // Left bar
  roundRect(240, baseY - ph, 260, ph, [22, 22, 0, 0], lCol + "33", lCol, 4);
  drawText("$" + Math.round(priceNum * e1) + valUnit, 370, baseY - ph - 46, 62, 800, lCol, "center");
  drawText(leftTag, 370, baseY + 36, 22, 700, "#cbd5e1", "center", 280);

  // Right bar
  roundRect(700, baseY - vh, 260, vh, [22, 22, 0, 0], vCol + "33", vCol, 4);
  drawText("$" + Math.round(valueNum * e2) + valUnit, 830, baseY - vh - 46, 62, 800, vCol, "center");
  drawText(rightTag, 830, baseY + 36, 22, 700, "#cbd5e1", "center", 280);

  // Pulsing gap bracket
  const ge = easeOutBack(seg(p, 0.58, 0.85));
  if (ge > 0.05) {
    ctx.save(); ctx.globalAlpha = clamp(ge);
    const pulse = 0.5 + 0.5 * Math.sin(t * 4);
    const topY = baseY - Math.max(ph, vh);
    const lowY = baseY - Math.min(ph, vh);
    ctx.strokeStyle = isSafe ? EMERALD : AMBER;
    ctx.lineWidth = 4;
    ctx.beginPath();
    ctx.moveTo(525, topY); ctx.lineTo(675, topY);
    ctx.moveTo(525, lowY); ctx.lineTo(675, lowY);
    ctx.moveTo(600, topY); ctx.lineTo(600, lowY);
    ctx.stroke();
    roundRect(450, (topY + lowY) / 2 - 30, 300, 60, 30, "#0f172a", isSafe ? EMERALD : AMBER, 2.5 + pulse * 1.5);
    drawText(gapLabel, 600, (topY + lowY) / 2, 22, 800, isSafe ? EMERALD : AMBER, "center");
    ctx.restore();
  }
}

function sceneBridgeAnalogy(p, t) {
  drawText("MARGIN OF SAFETY · ANALOGY", 88, 186, 22, 700, EMERALD, "left");
  drawText(CARD.headline || "2-Ton Car on a 10-Ton Bridge", 88, 248, 56, 800, "#f8fafc", "left", STAGE_W);

  const deckY = 640;
  // River below
  ctx.fillStyle = "rgba(56,189,248,0.16)";
  ctx.fillRect(100, 770, 1180, 90);
  // Concrete piers
  roundRect(140, deckY, 64, 150, 8, "#334155", "#64748b", 2);
  roundRect(1176, deckY, 64, 150, 8, "#334155", "#64748b", 2);
  // Arch
  ctx.strokeStyle = EMERALD; ctx.lineWidth = 10;
  ctx.beginPath(); ctx.arc(690, 910, 480, Math.PI * 1.18, Math.PI * 1.82); ctx.stroke();
  // Road deck
  roundRect(96, deckY - 18, 1188, 26, 8, "#1e293b", EMERALD, 3);
  // 10-ton capacity sign
  roundRect(530, 360, 320, 78, 20, "rgba(15,23,42,0.96)", EMERALD, 3.5);
  drawText("BRIDGE LIMIT: 10 TONS", 690, 399, 24, 800, EMERALD, "center");

  // Animated 2-ton car gliding across bridge
  const carX = 160 + easeOutCubic(seg(p, 0.05, 0.92)) * 860;
  roundRect(carX, deckY - 70, 160, 44, 14, ACCENT, "#e0f2fe", 2.5);
  roundRect(carX + 28, deckY - 102, 100, 38, [16, 16, 0, 0], "#38bdf8", "#e0f2fe", 2);
  ctx.fillStyle = "#0f172a";
  ctx.beginPath(); ctx.arc(carX + 36, deckY - 24, 16, 0, Math.PI * 2); ctx.arc(carX + 124, deckY - 24, 16, 0, Math.PI * 2); ctx.fill();
  drawText("2 TONS", carX + 80, deckY - 48, 18, 800, "#070b14", "center");

  roundRect(88, 790, 560, 62, 18, "rgba(52,211,153,0.14)", EMERALD, 2);
  drawText("8 Tons of Extra Room = Built-In Safety Cushion", 368, 821, 22, 700, EMERALD, "center");
}

function sceneSlowYearStress(p, t) {
  drawText("STRESS TEST · A SLOW YEAR", 88, 186, 22, 700, AMBER, "left");
  drawText("What If Bakery Cash Drops?", 88, 248, 56, 800, "#f8fafc", "left", STAGE_W);

  const drop = easeOutCubic(seg(p, 0.2, 0.72));
  const curCash = Math.round(6000 - 1000 * drop);
  roundRect(140, 415, 420, 290, 30, "rgba(15,23,42,0.95)", "rgba(148,163,184,0.3)", 3);
  drawText("NORMAL YEAR", 350, 480, 22, 700, "#94a3b8", "center");
  drawText("$6,000", 350, 575, 82, 800, "#e2e8f0", "center");
  drawText("Yearly cash", 350, 650, 24, 400, "#94a3b8", "center");

  drawText("→", 620, 560, 68, 800, AMBER, "center");

  roundRect(680, 415, 460, 290, 30, "rgba(15,23,42,0.97)", AMBER, 4);
  drawText("SLOW YEAR", 910, 480, 22, 700, AMBER, "center");
  drawText("$" + curCash.toLocaleString("en-US"), 910, 575, 82, 800, AMBER, "center");
  drawText("Still profitable · just slower", 910, 650, 24, 400, "#cbd5e1", "center");
}

function sceneStockMarketBenchDemo(p, t) {
  const ticker = CARD.ticker || "OAKB";
  const price = CARD.price || "$40";
  const value = CARD.value || "$60";
  const gap = CARD.gap || "33% Margin";
  const mode = CARD.mode || "full";

  drawText("LIVE DEMO · STOCKMARKETBENCH.COM", 88, 178, 22, 700, ACCENT, "left");
  drawText(CARD.headline || "Compare Price vs. Value in Seconds", 88, 232, 46, 800, "#f8fafc", "left", STAGE_W);

  // Browser mockup frame
  const bx = 92, by = 290, bw = 1190, bh = 568;
  roundRect(bx, by, bw, bh, 26, "#0b1222", "rgba(148,163,184,0.32)", 3);
  // Chrome bar
  roundRect(bx, by, bw, 58, [26, 26, 0, 0], "#111b31", null);
  [ROSE, AMBER, EMERALD].forEach((c, i) => {
    ctx.fillStyle = c; ctx.beginPath(); ctx.arc(bx + 34 + i * 24, by + 29, 7, 0, Math.PI * 2); ctx.fill();
  });
  roundRect(bx + 150, by + 13, 620, 32, 16, "#070b14", "rgba(148,163,184,0.22)", 1.5);
  drawText("https://stockmarketbench.com/stocks/" + ticker.toLowerCase(), bx + 178, by + 29, 17, 500, "#cbd5e1", "left");

  // Search bar + typing animation
  const sbX = bx + 48, sbY = by + 84, sbW = 460, sbH = 54;
  roundRect(sbX, sbY, sbW, sbH, 16, "#0f172a", ACCENT, 2.5);
  const typeProg = seg(p, 0.05, 0.35);
  const typed = ticker.slice(0, Math.ceil(typeProg * ticker.length));
  drawText("Search:  " + typed + (Math.sin(t * 9) > 0 && typeProg < 1 ? "|" : ""), sbX + 26, sbY + 27, 23, 600, "#f8fafc", "left");

  // Live company cards reveal
  const cardShow = easeOutCubic(seg(p, 0.28, 0.62));
  ctx.save(); ctx.globalAlpha = mode === "search" ? 0.35 : clamp(cardShow);
  // Step 1: Market Price (or custom card1)
  const pSize = String(price).length > 6 ? 54 : 72;
  roundRect(bx + 48, by + 168, 340, 220, 22, "#0f172a", mode === "step1" || mode === "full" || mode === "step3" ? ACCENT : "rgba(148,163,184,0.2)", mode === "step1" ? 4 : 2.5);
  drawText(CARD.card1_tag || "1 · MARKET PRICE", bx + 218, by + 214, 18, 700, ACCENT, "center", 310);
  drawText(price, bx + 218, by + 294, pSize, 800, "#f8fafc", "center", 296);
  drawText(CARD.card1_sub || "Current quote", bx + 218, by + 354, 20, 500, "#94a3b8", "center", 310);

  // Step 2: Value Estimate (or custom card2)
  const vSize = String(value).length > 6 ? 54 : 72;
  roundRect(bx + 422, by + 168, 340, 220, 22, "#0f172a", mode === "step2" || mode === "full" || mode === "step3" ? EMERALD : "rgba(148,163,184,0.2)", mode === "step2" ? 4 : 2.5);
  drawText(CARD.card2_tag || "2 · VALUE ESTIMATE", bx + 592, by + 214, 18, 700, EMERALD, "center", 310);
  drawText(value, bx + 592, by + 294, vSize, 800, EMERALD, "center", 296);
  drawText(CARD.card2_sub || "Modeled cash worth", bx + 592, by + 354, 20, 500, "#cbd5e1", "center", 310);

  // Step 3: Margin badge (or custom card3)
  roundRect(bx + 796, by + 168, 346, 220, 22, "rgba(52,211,153,0.12)", EMERALD, mode === "step3" ? 4.5 : 3);
  drawText(CARD.card3_tag || "3 · COMPARE GAP", bx + 969, by + 214, 18, 700, EMERALD, "center", 316);
  drawText(gap, bx + 969, by + 294, 42, 800, EMERALD, "center", 300);
  drawText(CARD.card3_sub || "Calm business check ✓", bx + 969, by + 354, 20, 600, "#d1fae5", "center", 316);
  ctx.restore();

  // Takeaway bar
  roundRect(bx + 48, by + 424, bw - 96, 98, 22, "#0f172a", "rgba(56,189,248,0.35)", 2);
  drawText(CARD.takeaway || (CARD.highlight ? CARD.headline : "Price is what you pay  ·  Value is what you get"), bx + bw / 2, by + 473, 30, 700, "#f8fafc", "center", bw - 140);

  // Animated mouse cursor gliding across the demo
  const curPts = [
    [bx + 900, by + 480],
    [sbX + 260, sbY + 27],
    [bx + 218, by + 294],
    [bx + 592, by + 294],
    [bx + 969, by + 294],
  ];
  const ci = Math.min(curPts.length - 2, Math.floor(p * (curPts.length - 1)));
  const cf = easeOutCubic(p * (curPts.length - 1) - ci);
  const mx = curPts[ci][0] + (curPts[ci + 1][0] - curPts[ci][0]) * cf;
  const my = curPts[ci][1] + (curPts[ci + 1][1] - curPts[ci][1]) * cf;
  ctx.save();
  ctx.translate(mx, my);
  ctx.fillStyle = "#f8fafc"; ctx.strokeStyle = "#070b14"; ctx.lineWidth = 3;
  ctx.beginPath(); ctx.moveTo(0, 0); ctx.lineTo(0, 32); ctx.lineTo(10, 24); ctx.lineTo(22, 34); ctx.lineTo(26, 28); ctx.lineTo(14, 18); ctx.lineTo(26, 14); ctx.closePath();
  ctx.fill(); ctx.stroke();
  ctx.restore();
}

function sceneCastleMoat(p, t) {
  drawText((CARD.kicker || "ECONOMIC MOAT ANALOGY").toUpperCase(), 88, 178, 22, 700, ACCENT, "left");
  drawText(CARD.headline || "The Castle & Water Moat", 88, 232, 48, 800, "#f8fafc", "left", STAGE_W);

  const cx = 700, cy = 560;
  const moatAlpha = easeOutCubic(seg(p, 0.05, 0.45));

  // Rippling translucent water moat
  ctx.save();
  ctx.globalAlpha = moatAlpha;
  const moatRx = 430 + Math.sin(t * 1.4) * 8;
  const moatRy = 185 + Math.cos(t * 1.2) * 5;
  const mg = ctx.createRadialGradient(cx, cy + 40, 120, cx, cy + 40, moatRx);
  mg.addColorStop(0, "rgba(14,116,144,0.08)");
  mg.addColorStop(0.55, "rgba(56,189,248,0.28)");
  mg.addColorStop(0.85, "rgba(56,189,248,0.42)");
  mg.addColorStop(1, "rgba(56,189,248,0)");
  ctx.fillStyle = mg;
  ctx.beginPath();
  ctx.ellipse(cx, cy + 40, moatRx, moatRy, 0, 0, Math.PI * 2);
  ctx.fill();

  // Animated water ripple rings
  for (let i = 0; i < 3; i++) {
    const ph = ((t * 0.45 + i * 0.33) % 1);
    ctx.strokeStyle = \`rgba(125,211,252,\${(1 - ph) * 0.42})\`;
    ctx.lineWidth = 2.5;
    ctx.beginPath();
    ctx.ellipse(cx, cy + 40, 260 + ph * 165, 110 + ph * 72, 0, 0, Math.PI * 2);
    ctx.stroke();
  }
  ctx.restore();

  // Inner island platform
  ctx.save();
  ctx.fillStyle = "#111c33";
  ctx.strokeStyle = "rgba(52,211,153,0.45)";
  ctx.lineWidth = 3;
  ctx.beginPath();
  ctx.ellipse(cx, cy + 40, 225, 92, 0, 0, Math.PI * 2);
  ctx.fill();
  ctx.stroke();
  ctx.restore();

  // Stone castle rising smoothly
  const rise = easeOutBack(seg(p, 0.08, 0.42));
  ctx.save();
  ctx.translate(cx, cy + 30);
  ctx.scale(1, clamp(rise, 0.1, 1.12));
  // Left & right towers
  roundRect(-142, -162, 66, 172, 10, "#1e293b", "#64748b", 2.5);
  roundRect(76, -162, 66, 172, 10, "#1e293b", "#64748b", 2.5);
  // Central keep
  roundRect(-92, -196, 184, 206, 12, "#0f172a", ACCENT, 3);
  // Battlements
  for (let x = -142; x <= -92; x += 22) roundRect(x, -182, 16, 22, 4, "#334155", "#64748b", 1.5);
  for (let x = 76; x <= 126; x += 22) roundRect(x, -182, 16, 22, 4, "#334155", "#64748b", 1.5);
  for (let x = -84; x <= 68; x += 30) roundRect(x, -218, 20, 26, 4, "#1e293b", ACCENT, 1.8);
  // Gate arch
  roundRect(-30, -70, 60, 80, [30, 30, 4, 4], "#070b14", EMERALD, 2.5);
  // Glowing golden value shield inside keep
  const pulse = 0.85 + Math.sin(t * 3.2) * 0.15;
  ctx.save();
  ctx.translate(0, -128);
  ctx.shadowColor = AMBER;
  ctx.shadowBlur = 24 * pulse;
  ctx.fillStyle = AMBER;
  ctx.beginPath();
  ctx.moveTo(0, -34);
  ctx.lineTo(30, -20);
  ctx.lineTo(24, 14);
  ctx.lineTo(0, 34);
  ctx.lineTo(-24, 14);
  ctx.lineTo(-30, -20);
  ctx.closePath();
  ctx.fill();
  ctx.shadowBlur = 0;
  drawText("$", 0, 2, 32, 900, "#070b14", "center");
  ctx.restore();
  ctx.restore();

  // Two small rival rose boats approaching & bouncing back at the moat edge
  const bounceWave = Math.sin(clamp((p - 0.15) / 0.85) * Math.PI * 2.5);
  const offset = 35 * Math.abs(bounceWave);
  const drawBoat = (bx, by, dir) => {
    ctx.save();
    ctx.translate(bx, by + Math.sin(t * 3 + dir) * 5);
    ctx.scale(dir, 1);
    ctx.fillStyle = "#3f1d2e";
    ctx.strokeStyle = ROSE;
    ctx.lineWidth = 2.5;
    ctx.beginPath();
    ctx.moveTo(-42, 0); ctx.lineTo(42, 0); ctx.lineTo(28, 22); ctx.lineTo(-28, 22); ctx.closePath();
    ctx.fill(); ctx.stroke();
    ctx.fillStyle = ROSE;
    ctx.beginPath();
    ctx.moveTo(-4, -2); ctx.lineTo(-4, -36); ctx.lineTo(22, -10); ctx.closePath();
    ctx.fill();
    ctx.restore();
    drawText("RIVAL", bx, by + 44, 16, 700, ROSE, "center");
  };
  drawBoat(cx - 430 - offset, cy + 48, 1);
  drawBoat(cx + 430 + offset, cy + 48, -1);

  // Subtle subtitle pill
  roundRect(cx - 340, 796, 680, 62, 18, "rgba(15,23,42,0.88)", "rgba(56,189,248,0.35)", 2);
  drawText(CARD.subtitle || "Wide moat keeps copycat rivals away", cx, 827, 25, 600, "#e2e8f0", "center", 640);
}

function sceneMoatPillars(p, t) {
  drawText((CARD.kicker || "DURABLE ADVANTAGES").toUpperCase(), 88, 178, 22, 700, ACCENT, "left");
  drawText(CARD.headline || "3 Everyday Moat Clues", 88, 232, 48, 800, "#f8fafc", "left", STAGE_W);

  const labels = Array.isArray(CARD.pillars) && CARD.pillars.length >= 3
    ? CARD.pillars
    : ["Brand Habit", "Switching Cost", "Lower Cost"];
  const notes = [
    "Customers choose first",
    "Painful to leave behind",
    "Beats rivals on price",
  ];
  const colors = [ACCENT, EMERALD, AMBER];
  const xs = [290, 680, 1070];
  const archTop = 312;
  const baseY = 796;

  // Protected profits arch resting on the 3 pillars
  const archAlpha = easeOutCubic(seg(p, 0.35, 0.72));
  ctx.save();
  ctx.globalAlpha = archAlpha;
  roundRect(140, archTop, 1080, 92, 24, "#0f172a", EMERALD, 3.5);
  drawText("PROTECTED PROFITS", 680, archTop + 46, 36, 800, EMERALD, "center");
  ctx.restore();

  // Rising glowing pillars
  const activeIdx = Math.floor(t * 0.9) % 3;
  labels.slice(0, 3).forEach((lbl, i) => {
    const k = easeOutBack(seg(p, 0.08 + i * 0.14, 0.48 + i * 0.14));
    const h = Math.round(350 * clamp(k, 0.05, 1.06));
    const px = xs[i];
    const py = baseY - h;
    const col = colors[i];
    const isActive = i === activeIdx;

    ctx.save();
    if (isActive) { ctx.shadowColor = col; ctx.shadowBlur = 28; }
    roundRect(px - 132, py, 264, h, 20, "#0f172a", col, isActive ? 4 : 2.5);
    ctx.shadowBlur = 0;

    // Pillar cap
    roundRect(px - 148, py - 14, 296, 26, 8, "#1e293b", col, 2);
    if (h > 140) {
      drawText(\`PILLAR \${i + 1}\`, px, py + 62, 18, 700, col, "center");
      drawText(lbl, px, py + 150, 32, 800, "#f8fafc", "center", 232);
      drawText(notes[i], px, py + 224, 19, 500, "#94a3b8", "center", 228);
    }
    ctx.restore();
  });

  // Ground foundation bar
  roundRect(120, baseY, 1120, 42, 14, "#1e293b", "rgba(148,163,184,0.35)", 2);
  drawText(CARD.subtitle || "Built to endure tough seasons", 680, baseY + 21, 18, 600, "#cbd5e1", "center");
}

function sceneLemonadeCashFunnel(p, t) {
  drawText((CARD.kicker || "FOLLOW THE REAL CASH").toUpperCase(), 88, 178, 22, 700, ACCENT, "left");
  drawText(CARD.headline || "Weekend Lemonade Stand Cash Flow", 88, 232, 46, 800, "#f8fafc", "left", STAGE_W);

  const stage = Number(CARD.stage || 4);
  const steps = Array.isArray(CARD.steps) && CARD.steps.length >= 4
    ? CARD.steps
    : [
        { tag: "REVENUE", val: "$100", note: "Cash at table", color: ACCENT },
        { tag: "COSTS", val: "-$60", note: "Lemons & cups", color: ROSE },
        { tag: "EQUIPMENT", val: "-$15", note: "New cooler", color: AMBER },
        { tag: "FREE CASH", val: "$25", note: "Owner's pocket", color: EMERALD },
      ];

  const cardW = 248, cardH = 260, gap = 46;
  const startX = 96;
  const yBase = 360;

  // Flowing golden coins along connecting pipe
  steps.forEach((st, i) => {
    const x = startX + i * (cardW + gap);
    const active = (i + 1) <= stage;
    const appear = easeOutCubic(seg(p, i * 0.14, i * 0.14 + 0.35));
    ctx.save();
    ctx.globalAlpha = active ? Math.max(0.15, appear) : 0.22;
    const col = st.color || (i === 0 ? ACCENT : i === 3 ? EMERALD : i === 1 ? ROSE : AMBER);
    const yOff = i * 24;
    const isFinal = i === 3;
    roundRect(
      x, yBase + yOff, cardW, cardH - yOff * 0.25, 22,
      isFinal && active ? "rgba(52,211,153,0.12)" : "#0f172a",
      col,
      isFinal && active ? 4 : 2.5
    );
    drawText(st.tag, x + cardW / 2, yBase + yOff + 48, 19, 700, col, "center");
    drawText(st.val, x + cardW / 2, yBase + yOff + 126, 56, 800, isFinal ? EMERALD : "#f8fafc", "center");
    drawText(st.note, x + cardW / 2, yBase + yOff + 196, 20, 500, "#cbd5e1", "center", cardW - 28);

    // Connector pipe + streaming coin
    if (i < steps.length - 1) {
      const px1 = x + cardW + 4;
      const px2 = x + cardW + gap - 4;
      const py = yBase + yOff + 115;
      ctx.strokeStyle = active ? "rgba(251,191,36,0.55)" : "rgba(148,163,184,0.2)";
      ctx.lineWidth = 4;
      ctx.beginPath();
      ctx.moveTo(px1, py);
      ctx.lineTo(px2, py + 12);
      ctx.stroke();
      if (active) {
        const cf = (t * 1.4 + i * 0.3) % 1;
        const coinX = px1 + (px2 - px1) * cf;
        const coinY = py + 12 * cf;
        ctx.fillStyle = AMBER;
        ctx.beginPath();
        ctx.arc(coinX, coinY, 7, 0, Math.PI * 2);
        ctx.fill();
      }
    }
    ctx.restore();
  });

  // Owner's Pocket vault bar at bottom
  const vaultX = 160, vaultY = 730, vaultW = 1040, vaultH = 112;
  roundRect(vaultX, vaultY, vaultW, vaultH, 24, "#0b1324", EMERALD, 3);
  const fillRatio = stage >= 4 ? easeOutCubic(seg(p, 0.2, 0.85)) * 0.25 : stage === 3 ? 0.40 : stage === 2 ? 0.40 : 1.0;
  roundRect(vaultX + 18, vaultY + 18, Math.max(280, (vaultW - 36) * clamp(fillRatio, 0.25, 1.0)), vaultH - 36, 16, "rgba(52,211,153,0.18)", "rgba(52,211,153,0.6)", 2);
  drawText(
    stage >= 4 ? "OWNER'S POCKET  ·  $25 REAL FREE CASH FLOW" : stage === 3 ? "UPGRADING EQUIPMENT  ·  -$15 FOR NEW COOLER" : stage === 2 ? "OPERATING PROFIT  ·  $40 AFTER DAY-TO-DAY COSTS" : "TOP-LINE SALES  ·  $100 COLLECTED AT THE STAND",
    vaultX + vaultW / 2,
    vaultY + vaultH / 2,
    26, 800, EMERALD, "center", vaultW - 80
  );
}

function sceneRainyDayShops(p, t) {
  const storm = Boolean(CARD.storm);
  drawText(storm ? "RAINY-DAY STRESS TEST" : "SUNNY SPRING COMPARISON", 88, 178, 22, 700, storm ? AMBER : ACCENT, "left");
  drawText(CARD.headline || "Two Twin Flower Shops", 88, 232, 48, 800, "#f8fafc", "left", STAGE_W);

  const drawShop = (cx, title, cashTxt, debtTxt, isSafe) => {
    const col = isSafe ? EMERALD : ROSE;
    const pulse = !isSafe && storm ? 0.6 + 0.4 * Math.sin(t * 7) : 1;
    ctx.save();
    // Shop building card
    roundRect(cx - 250, 360, 500, 410, 26, "#0f172a", col, storm ? (isSafe ? 4 : 4 * pulse) : 3);
    // Awning stripes
    roundRect(cx - 230, 384, 460, 56, 14, isSafe ? "rgba(52,211,153,0.16)" : "rgba(251,113,133,0.16)", col, 2);
    drawText(title, cx, 412, 24, 800, col, "center");

    // Umbrella / shield above Shop A
    if (isSafe) {
      ctx.save();
      ctx.strokeStyle = EMERALD;
      ctx.fillStyle = "rgba(52,211,153,0.22)";
      ctx.lineWidth = 4;
      ctx.beginPath();
      ctx.arc(cx, 336, 96, Math.PI, 0, false);
      ctx.closePath();
      ctx.fill(); ctx.stroke();
      ctx.restore();
    }

    // Cash vs debt pills
    roundRect(cx - 205, 476, 410, 96, 18, "rgba(15,23,42,0.9)", "rgba(52,211,153,0.45)", 2);
    drawText("CASH IN BANK", cx - 180, 506, 16, 700, "#94a3b8", "left");
    drawText(cashTxt, cx + 180, 528, 38, 800, isSafe ? EMERALD : "#cbd5e1", "right");

    roundRect(cx - 205, 594, 410, 96, 18, "rgba(15,23,42,0.9)", isSafe ? "rgba(148,163,184,0.28)" : "rgba(251,113,133,0.65)", 2);
    drawText("TOTAL DEBT", cx - 180, 624, 16, 700, "#94a3b8", "left");
    drawText(debtTxt, cx + 180, 646, 38, 800, isSafe ? "#e2e8f0" : ROSE, "right");

    const statusTxt = storm
      ? (isSafe ? "Covers bills calmly ✓" : "Scrambles for cash!")
      : (isSafe ? "Sleeps peacefully" : "Heavy monthly payments");
    drawText(statusTxt, cx, 732, 23, 700, col, "center");
    ctx.restore();
  };

  drawShop(385, "SHOP A · SAFE CUSHION", "$50K Cash", "$10K Debt", true);
  drawShop(975, "SHOP B · HEAVY DEBT", "$5K Cash", "$90K Debt", false);

  // Weather overlay: falling rain streaks or sunny rays
  ctx.save();
  if (storm) {
    ctx.strokeStyle = "rgba(125,211,252,0.34)";
    ctx.lineWidth = 2;
    for (let i = 0; i < 42; i++) {
      const rx = 100 + ((i * 73 + t * 140) % 1180);
      const ry = 270 + ((i * 97 + t * 520) % 520);
      ctx.beginPath();
      ctx.moveTo(rx, ry);
      ctx.lineTo(rx - 10, ry + 26);
      ctx.stroke();
    }
  } else {
    const sx = 680, sy = 300;
    const sg = ctx.createRadialGradient(sx, sy, 8, sx, sy, 90);
    sg.addColorStop(0, "rgba(251,191,36,0.45)");
    sg.addColorStop(1, "rgba(251,191,36,0)");
    ctx.fillStyle = sg;
    ctx.beginPath(); ctx.arc(sx, sy, 90, 0, Math.PI * 2); ctx.fill();
  }
  ctx.restore();

  roundRect(220, 804, 920, 56, 16, "rgba(15,23,42,0.88)", storm ? "rgba(251,191,36,0.35)" : "rgba(56,189,248,0.3)", 2);
  drawText(
    storm ? "Slow months expose fragile balance sheets fast" : "Identical sales look very different behind the scenes",
    680, 832, 23, 600, "#e2e8f0", "center", 880
  );
}

function sceneCashVsDebtScale(p, t) {
  drawText((CARD.kicker || "BALANCE SHEET HEALTH").toUpperCase(), 88, 178, 22, 700, ACCENT, "left");
  drawText(CARD.headline || "Cash Cushion vs. Total Debt", 88, 232, 48, 800, "#f8fafc", "left", STAGE_W);

  const cashLbl = CARD.cash_label || "Cash Cushion";
  const debtLbl = CARD.debt_label || "Total Debt";
  const verdict = CARD.verdict || "SAFE · Passes Rainy-Day Test ✓";

  // Balance scale fulcrum
  const cx = 680, topY = 470;
  ctx.fillStyle = "#334155";
  ctx.beginPath(); ctx.moveTo(cx, topY); ctx.lineTo(cx - 56, topY + 120); ctx.lineTo(cx + 56, topY + 120); ctx.closePath(); ctx.fill();
  roundRect(cx - 120, topY + 116, 240, 20, 8, "#475569", null);

  // Tilting beam weighted gently toward Cash Cushion (safe side)
  const tilt = -0.10 * easeOutCubic(seg(p, 0.1, 0.65)) + Math.sin(t * 1.6) * 0.012;
  ctx.save();
  ctx.translate(cx, topY);
  ctx.rotate(tilt);
  roundRect(-390, -10, 780, 20, 10, "#94a3b8", null);

  // Left pan: Cash Cushion (Emerald)
  roundRect(-420, -124, 300, 108, 20, "rgba(52,211,153,0.16)", EMERALD, 3.5);
  drawText("CASH CUSHION", -270, -90, 16, 700, EMERALD, "center");
  drawText(cashLbl, -270, -48, 30, 800, "#f8fafc", "center", 264);

  // Right pan: Total Debt (Rose/Amber)
  roundRect(120, -124, 300, 108, 20, "rgba(251,113,133,0.14)", ROSE, 3);
  drawText("TOTAL DEBT", 270, -90, 16, 700, ROSE, "center");
  drawText(debtLbl, 270, -48, 30, 800, "#f8fafc", "center", 264);
  ctx.restore();

  // Horizontal health gauge + animated needle
  const gx = 200, gy = 674, gw = 960, gh = 34;
  const gg = ctx.createLinearGradient(gx, 0, gx + gw, 0);
  gg.addColorStop(0, ROSE);
  gg.addColorStop(0.5, AMBER);
  gg.addColorStop(1, EMERALD);
  roundRect(gx, gy, gw, gh, 17, gg, "rgba(255,255,255,0.22)", 2);
  drawText("FRAGILE", gx + 24, gy + 60, 18, 700, ROSE, "left");
  drawText("BALANCED", gx + gw / 2, gy + 60, 18, 700, AMBER, "center");
  drawText("SAFE CUSHION", gx + gw - 24, gy + 60, 18, 700, EMERALD, "right");

  const needleProg = 0.25 + 0.60 * easeOutBack(seg(p, 0.2, 0.78));
  const nx = gx + gw * clamp(needleProg, 0.1, 0.92);
  ctx.fillStyle = "#f8fafc";
  ctx.beginPath(); ctx.moveTo(nx, gy - 8); ctx.lineTo(nx - 14, gy - 28); ctx.lineTo(nx + 14, gy - 28); ctx.closePath(); ctx.fill();

  // Verdict pill
  roundRect(280, 774, 800, 72, 22, "rgba(52,211,153,0.14)", EMERALD, 3);
  drawText(verdict, 680, 810, 30, 800, EMERALD, "center", 760);
}

function sceneMarginHistory(p, t) {
  drawText((CARD.kicker || "MOAT FOOTPRINTS").toUpperCase(), 88, 178, 22, 700, EMERALD, "left");
  drawText(CARD.headline || "Steady 5-Year Profit Margins", 88, 232, 48, 800, "#f8fafc", "left", STAGE_W);

  const vals = Array.isArray(CARD.values) && CARD.values.length >= 5
    ? CARD.values.slice(0, 5).map(Number)
    : [22, 23, 24, 25, 26];
  const maxVal = Math.max(30, ...vals) * 1.15;
  const baseY = 718;
  const chartH = 340;
  const barW = 148;
  const gap = 64;
  const startX = 186;

  // Baseline axis + subtle dashed guides
  ctx.save();
  ctx.strokeStyle = "rgba(148,163,184,0.22)";
  ctx.lineWidth = 2;
  ctx.setLineDash([8, 10]);
  for (let i = 1; i <= 3; i++) {
    const gy = baseY - (chartH * i) / 3;
    ctx.beginPath(); ctx.moveTo(140, gy); ctx.lineTo(1220, gy); ctx.stroke();
  }
  ctx.setLineDash([]);
  ctx.strokeStyle = "rgba(148,163,184,0.5)";
  ctx.lineWidth = 3;
  ctx.beginPath(); ctx.moveTo(140, baseY); ctx.lineTo(1220, baseY); ctx.stroke();
  ctx.restore();

  const pts = [];
  vals.forEach((v, i) => {
    const k = easeOutCubic(seg(p, 0.06 + i * 0.11, 0.45 + i * 0.11));
    const h = Math.round((v / maxVal) * chartH * k);
    const x = startX + i * (barW + gap);
    const y = baseY - h;
    const isLatest = i === vals.length - 1;
    pts.push([x + barW / 2, y - 14, k]);

    ctx.save();
    if (isLatest) { ctx.shadowColor = EMERALD; ctx.shadowBlur = 24; }
    const bg = ctx.createLinearGradient(0, y, 0, baseY);
    bg.addColorStop(0, "rgba(52,211,153,0.92)");
    bg.addColorStop(1, "rgba(16,185,129,0.28)");
    roundRect(x, y, barW, Math.max(4, h), [18, 18, 4, 4], bg, EMERALD, isLatest ? 3.5 : 2);
    ctx.shadowBlur = 0;
    ctx.restore();

    if (k > 0.25) {
      drawText(\`\${Math.round(v)}%\`, x + barW / 2, y - 34, 30, 800, EMERALD, "center");
    }
    drawText(\`Year \${i + 1}\`, x + barW / 2, baseY + 34, 22, 600, "#cbd5e1", "center");
  });

  // Glowing cyan/emerald trendline connecting bar tops
  const lineAlpha = easeOutCubic(seg(p, 0.45, 0.85));
  ctx.save();
  ctx.globalAlpha = lineAlpha;
  ctx.strokeStyle = ACCENT;
  ctx.shadowColor = ACCENT;
  ctx.shadowBlur = 14;
  ctx.lineWidth = 4.5;
  ctx.lineJoin = "round";
  ctx.beginPath();
  pts.forEach(([px, py], i) => {
    if (i === 0) ctx.moveTo(px, py); else ctx.lineTo(px, py);
  });
  ctx.stroke();
  ctx.shadowBlur = 0;
  pts.forEach(([px, py]) => {
    ctx.fillStyle = "#f8fafc";
    ctx.beginPath(); ctx.arc(px, py, 7, 0, Math.PI * 2); ctx.fill();
  });
  ctx.restore();

  // Bottom summary pill
  roundRect(220, 796, 920, 62, 18, "rgba(15,23,42,0.88)", "rgba(52,211,153,0.45)", 2.5);
  drawText(CARD.subtitle || "Holding firm through tough seasons", 680, 827, 25, 600, "#e2e8f0", "center", 880);
}

function sceneSnowballHill(p, t) {
  drawText((CARD.kicker || "THE SNOWBALL ANALOGY").toUpperCase(), 88, 178, 22, 700, ACCENT, "left");
  drawText(CARD.headline || "Rolling Down a Long Snowy Hill", 88, 232, 48, 800, "#f8fafc", "left", STAGE_W);

  const x0 = 130, y0 = 370;
  const x1 = 1230, y1 = 760;

  // Snowy dark-mode hill slope
  const sg = ctx.createLinearGradient(x0, y0, x1, y1 + 100);
  sg.addColorStop(0, "rgba(56,189,248,0.22)");
  sg.addColorStop(1, "rgba(15,23,42,0.92)");
  ctx.fillStyle = sg;
  ctx.beginPath();
  ctx.moveTo(x0 - 40, y0);
  ctx.quadraticCurveTo(560, 490, x1 + 40, y1);
  ctx.lineTo(x1 + 40, 820);
  ctx.lineTo(x0 - 40, 820);
  ctx.closePath();
  ctx.fill();

  // Glowing ridge line
  ctx.save();
  ctx.strokeStyle = "rgba(125,211,252,0.7)";
  ctx.shadowColor = ACCENT;
  ctx.shadowBlur = 16;
  ctx.lineWidth = 4;
  ctx.beginPath();
  ctx.moveTo(x0 - 40, y0);
  ctx.quadraticCurveTo(560, 490, x1 + 40, y1);
  ctx.stroke();
  ctx.restore();

  // Helper to evaluate point on slope curve
  const slopePt = (u) => {
    const iu = 1 - u;
    const x = iu * iu * (x0 - 40) + 2 * iu * u * 560 + u * u * (x1 + 40);
    const y = iu * iu * y0 + 2 * iu * u * 490 + u * u * y1;
    return [x, y];
  };

  // Milestone markers
  const milestones = [
    { u: 0.14, lbl: "Yr 1" },
    { u: 0.42, lbl: "Yr 10" },
    { u: 0.70, lbl: "Yr 20" },
    { u: 0.90, lbl: "Yr 30" },
  ];
  milestones.forEach((m) => {
    const [mx, my] = slopePt(m.u);
    const lit = p >= m.u - 0.08;
    ctx.strokeStyle = lit ? EMERALD : "rgba(148,163,184,0.35)";
    ctx.lineWidth = 2.5;
    ctx.beginPath(); ctx.moveTo(mx, my); ctx.lineTo(mx, my + 34); ctx.stroke();
    ctx.fillStyle = lit ? EMERALD : "#475569";
    ctx.beginPath(); ctx.arc(mx, my, 6, 0, Math.PI * 2); ctx.fill();
    drawText(m.lbl, mx, my + 56, 20, 700, lit ? EMERALD : "#94a3b8", "center");
  });

  // Growing rolling snowball
  const u = clamp(0.10 + easeOutCubic(seg(p, 0.05, 0.95)) * 0.80, 0.1, 0.92);
  const r = 22 + ((u - 0.10) / 0.80) * 54;
  const [bx, by] = slopePt(u);
  const cy = by - r + 4;

  // Sparkle trail
  for (let i = 0; i < 8; i++) {
    const tu = Math.max(0.06, u - i * 0.06);
    const [sx, sy] = slopePt(tu);
    const twinkle = 0.25 + 0.35 * Math.sin(t * 5 + i * 1.4);
    ctx.fillStyle = \`rgba(224,242,254,\${twinkle * (1 - i / 10)})\`;
    ctx.beginPath(); ctx.arc(sx, sy - 8 - (i % 3) * 10, 4 + (i % 2) * 2, 0, Math.PI * 2); ctx.fill();
  }

  ctx.save();
  ctx.translate(bx, cy);
  ctx.rotate(u * Math.PI * 5);
  const bg = ctx.createRadialGradient(-r * 0.25, -r * 0.25, r * 0.1, 0, 0, r);
  bg.addColorStop(0, "#f8fafc");
  bg.addColorStop(0.65, "#bae6fd");
  bg.addColorStop(1, "#38bdf8");
  ctx.shadowColor = ACCENT;
  ctx.shadowBlur = 28;
  ctx.fillStyle = bg;
  ctx.beginPath(); ctx.arc(0, 0, r, 0, Math.PI * 2); ctx.fill();
  ctx.shadowBlur = 0;
  // Subtle rotating spiral lines
  ctx.strokeStyle = "rgba(15,23,42,0.22)";
  ctx.lineWidth = 3;
  ctx.beginPath(); ctx.arc(0, 0, r * 0.62, 0, Math.PI * 1.3); ctx.stroke();
  ctx.beginPath(); ctx.arc(0, 0, r * 0.34, Math.PI, Math.PI * 2.2); ctx.stroke();
  ctx.restore();

  roundRect(180, 808, 1000, 56, 16, "rgba(15,23,42,0.88)", "rgba(56,189,248,0.35)", 2);
  drawText(CARD.subtitle || "Each turn adds a fresh layer around the snowball", 680, 836, 24, 600, "#e2e8f0", "center", 960);
}

function sceneCompoundingCurve(p, t) {
  const targetYears = Number(CARD.target_years || 30);
  drawText((CARD.kicker || "10% STEADY PACE").toUpperCase(), 88, 178, 22, 700, EMERALD, "left");
  drawText(CARD.headline || "$1,000 → $17,449 in 30 Years", 88, 232, 48, 800, "#f8fafc", "left", STAGE_W);

  const gx = 150, gy = 316, gw = 1070, gh = 406;
  const maxVal = targetYears <= 10 ? 3200 : 20000;
  const toX = (yr) => gx + (yr / targetYears) * gw;
  const toY = (val) => gy + gh - (val / maxVal) * gh;

  // Grid guides
  ctx.save();
  ctx.strokeStyle = "rgba(148,163,184,0.18)";
  ctx.lineWidth = 1.5;
  ctx.setLineDash([6, 8]);
  for (let i = 1; i <= 4; i++) {
    const yy = gy + (gh * i) / 4;
    ctx.beginPath(); ctx.moveTo(gx, yy); ctx.lineTo(gx + gw, yy); ctx.stroke();
  }
  ctx.setLineDash([]);
  ctx.strokeStyle = "rgba(148,163,184,0.5)";
  ctx.lineWidth = 3;
  ctx.beginPath(); ctx.moveTo(gx, gy); ctx.lineTo(gx, gy + gh); ctx.lineTo(gx + gw, gy + gh); ctx.stroke();
  ctx.restore();

  const drawProg = easeOutCubic(seg(p, 0.06, 0.88));
  const curYear = Math.max(0.1, targetYears * drawProg);

  // Flat/linear muted dashed comparison line ($100/yr simple interest)
  ctx.save();
  ctx.strokeStyle = "rgba(148,163,184,0.48)";
  ctx.lineWidth = 3;
  ctx.setLineDash([10, 10]);
  ctx.beginPath();
  ctx.moveTo(toX(0), toY(1000));
  ctx.lineTo(toX(curYear), toY(1000 + curYear * 100));
  ctx.stroke();
  ctx.setLineDash([]);
  ctx.restore();

  // Glowing emerald compounding curve (10% annual)
  const pts = [];
  const steps = 60;
  for (let i = 0; i <= steps; i++) {
    const yr = (i / steps) * curYear;
    const val = 1000 * Math.pow(1.10, yr);
    pts.push([toX(yr), toY(val), val]);
  }
  ctx.save();
  const ag = ctx.createLinearGradient(0, gy, 0, gy + gh);
  ag.addColorStop(0, "rgba(52,211,153,0.34)");
  ag.addColorStop(1, "rgba(52,211,153,0.02)");
  ctx.fillStyle = ag;
  ctx.beginPath();
  ctx.moveTo(pts[0][0], gy + gh);
  pts.forEach(([x, y]) => ctx.lineTo(x, y));
  ctx.lineTo(pts[pts.length - 1][0], gy + gh);
  ctx.closePath();
  ctx.fill();

  ctx.strokeStyle = EMERALD;
  ctx.shadowColor = EMERALD;
  ctx.shadowBlur = 18;
  ctx.lineWidth = 5;
  ctx.lineJoin = "round";
  ctx.beginPath();
  pts.forEach(([x, y], i) => { if (i === 0) ctx.moveTo(x, y); else ctx.lineTo(x, y); });
  ctx.stroke();
  ctx.shadowBlur = 0;

  const last = pts[pts.length - 1];
  ctx.fillStyle = "#f8fafc";
  ctx.beginPath(); ctx.arc(last[0], last[1], 9 + Math.sin(t * 5) * 1.5, 0, Math.PI * 2); ctx.fill();
  ctx.restore();

  // Live counter badge
  const liveVal = Math.round(1000 * Math.pow(1.10, curYear));
  roundRect(gx + 34, gy + 18, 360, 96, 20, "rgba(15,23,42,0.92)", EMERALD, 3);
  drawText(\`YEAR \${Math.round(curYear)} VALUE\`, gx + 60, gy + 48, 17, 700, EMERALD, "left");
  drawText("$" + liveVal.toLocaleString("en-US"), gx + 60, gy + 86, 42, 800, "#f8fafc", "left");

  // Axis labels
  const tickYears = targetYears <= 10 ? [0, 2, 5, 8, 10] : [0, 10, 20, 30];
  tickYears.forEach((yr) => drawText(\`Yr \${yr}\`, toX(yr), gy + gh + 32, 20, 600, "#cbd5e1", "center"));
  drawText("Dashed: Simple line  ·  Green: Compounding", gx + gw - 16, gy + 32, 18, 600, "#94a3b8", "right");

  roundRect(220, 804, 920, 56, 16, "rgba(15,23,42,0.88)", "rgba(52,211,153,0.4)", 2);
  drawText(CARD.subtitle || "Same steady pace · time does the heavy lifting", 680, 832, 24, 600, "#e2e8f0", "center", 880);
}

function sceneMrMarketMoods(p, t) {
  const mood = CARD.mood || "both";
  drawText((CARD.kicker || "DAILY MOOD SWINGS").toUpperCase(), 88, 178, 22, 700, mood === "excited" ? AMBER : mood === "panic" ? ROSE : EMERALD, "left");
  drawText(CARD.headline || "Wild Daily Quotes Around Steady Value", 88, 232, 46, 800, "#f8fafc", "left", STAGE_W);

  const gx = 140, gw = 1080, valY = 540;
  // Steady $60 intrinsic value baseline
  ctx.save();
  ctx.strokeStyle = EMERALD;
  ctx.shadowColor = EMERALD;
  ctx.shadowBlur = 16;
  ctx.lineWidth = 4.5;
  ctx.setLineDash([16, 10]);
  ctx.beginPath(); ctx.moveTo(gx, valY); ctx.lineTo(gx + gw, valY); ctx.stroke();
  ctx.setLineDash([]);
  ctx.shadowBlur = 0;
  roundRect(gx + gw - 270, valY - 24, 270, 48, 24, "rgba(15,23,42,0.95)", EMERALD, 2.5);
  drawText("TRUE VALUE · $60", gx + gw - 135, valY, 19, 800, EMERALD, "center");
  ctx.restore();

  // Oscillating Mr. Market price wave
  const drawProg = easeOutCubic(seg(p, 0.05, 0.85));
  const amp = mood === "calm" ? 45 : 155;
  const centerBias = mood === "excited" ? -68 : mood === "panic" ? 72 : 0;
  ctx.save();
  ctx.strokeStyle = mood === "excited" ? AMBER : mood === "panic" ? ROSE : ACCENT;
  ctx.lineWidth = 5;
  ctx.lineJoin = "round";
  ctx.beginPath();
  const maxI = Math.floor(80 * drawProg);
  let lastX = gx, lastY = valY;
  for (let i = 0; i <= maxI; i++) {
    const f = i / 80;
    const x = gx + f * (gw - 290);
    const y = valY + centerBias - Math.sin(f * Math.PI * 3.5 + t * 0.9) * amp;
    if (i === 0) ctx.moveTo(x, y); else ctx.lineTo(x, y);
    lastX = x; lastY = y;
  }
  ctx.stroke();
  ctx.fillStyle = "#f8fafc";
  ctx.beginPath(); ctx.arc(lastX, lastY, 10, 0, Math.PI * 2); ctx.fill();
  ctx.restore();

  // Top / Bottom quote pills
  if (mood === "both" || mood === "excited") {
    roundRect(170, 326, 360, 72, 20, "rgba(251,191,36,0.14)", AMBER, 3);
    drawText("EXCITED MONDAY · $80", 350, 362, 23, 800, AMBER, "center");
  }
  if (mood === "both" || mood === "panic") {
    roundRect(170, 682, 360, 72, 20, "rgba(251,113,133,0.14)", ROSE, 3);
    drawText("GLOOMY FRIDAY · $35", 350, 718, 23, 800, ROSE, "center");
  }
  if (mood === "calm") {
    roundRect(220, 326, 480, 72, 20, "rgba(52,211,153,0.16)", EMERALD, 3);
    drawText("IGNORE NOISE · BUY CALM DISCOUNTS", 460, 362, 22, 800, EMERALD, "center");
  }

  roundRect(200, 804, 960, 56, 16, "rgba(15,23,42,0.88)", "rgba(56,189,248,0.35)", 2);
  drawText(CARD.subtitle || "Wild daily quotes around a steady $60 business", 680, 832, 24, 600, "#e2e8f0", "center", 920);
}

function sceneFivePointChecklist(p, t) {
  drawText((CARD.kicker || "COURSE FINALE · EP 109").toUpperCase(), 88, 174, 22, 700, ACCENT, "left");
  drawText(CARD.headline || "Your 5-Point Calm Checklist", 88, 226, 46, 800, "#f8fafc", "left", STAGE_W);

  const items = [
    { num: "1", title: "Simple Business", sub: "Explain how it makes money in plain words" },
    { num: "2", title: "Durable Moat", sub: "Loyal habits & steady 5-year profit margins" },
    { num: "3", title: "Real Free Cash Flow", sub: "Sales convert into spendable cash" },
    { num: "4", title: "Rainy-Day Cash", sub: "Healthy balance sheet outlasts slow seasons" },
    { num: "5", title: "Margin of Safety", sub: "Buy comfortably below estimated true value" },
  ];
  const activeStep = Number(CARD.active_step || 0);
  const startY = 294, rowH = 84, gap = 14;

  items.forEach((it, i) => {
    const idx = i + 1;
    const isLit = activeStep === 0 ? p >= i * 0.14 : idx <= activeStep;
    const isFocus = activeStep === idx;
    const y = startY + i * (rowH + gap);
    const slide = easeOutCubic(seg(p, i * 0.08, i * 0.08 + 0.35));

    ctx.save();
    ctx.globalAlpha = isLit ? Math.max(0.25, slide) : 0.36;
    if (isFocus) { ctx.shadowColor = EMERALD; ctx.shadowBlur = 24; }
    roundRect(
      110 + (1 - slide) * 28,
      y,
      1120,
      rowH,
      20,
      isFocus ? "rgba(52,211,153,0.16)" : "#0f172a",
      isLit ? EMERALD : "rgba(148,163,184,0.28)",
      isFocus ? 4 : 2.5
    );
    ctx.shadowBlur = 0;

    // Check circle
    ctx.fillStyle = isLit ? EMERALD : "rgba(148,163,184,0.25)";
    ctx.beginPath(); ctx.arc(166 + (1 - slide) * 28, y + rowH / 2, 24, 0, Math.PI * 2); ctx.fill();
    drawText(isLit ? "✓" : it.num, 166 + (1 - slide) * 28, y + rowH / 2 + 1, 26, 900, isLit ? "#070b14" : "#f8fafc", "center");

    drawText(\`\${it.num}. \${it.title}\`, 214 + (1 - slide) * 28, y + rowH / 2 - 10, 27, 800, "#f8fafc", "left");
    drawText(it.sub, 214 + (1 - slide) * 28, y + rowH / 2 + 20, 19, 500, "#cbd5e1", "left", 960);
    ctx.restore();
  });

  roundRect(180, 806, 1000, 54, 16, "rgba(15,23,42,0.88)", "rgba(52,211,153,0.4)", 2);
  drawText(CARD.subtitle || "Every Investor Academy lesson on one simple page", 680, 833, 23, 600, "#e2e8f0", "center", 960);
}

function sceneGraduationBadge(p, t) {
  const cx = 680, cy = 485;
  const pop = easeOutBack(seg(p, 0.05, 0.45));

  // Gentle orbital sparkles
  const starColors = [ACCENT, EMERALD, AMBER];
  for (let i = 0; i < 12; i++) {
    const ang = t * 0.45 + (i / 12) * Math.PI * 2;
    const rad = 290 + Math.sin(t * 2 + i) * 18;
    const sx = cx + Math.cos(ang) * rad;
    const sy = cy + Math.sin(ang) * rad * 0.58;
    ctx.fillStyle = starColors[i % 3];
    ctx.globalAlpha = 0.55 + 0.35 * Math.sin(t * 3 + i);
    ctx.beginPath(); ctx.arc(sx, sy, 5 + (i % 3) * 2, 0, Math.PI * 2); ctx.fill();
  }
  ctx.globalAlpha = 1;

  // Obsidian-and-gold completion crest
  ctx.save();
  ctx.translate(cx, cy);
  ctx.scale(clamp(pop, 0.2, 1.08), clamp(pop, 0.2, 1.08));
  ctx.shadowColor = AMBER;
  ctx.shadowBlur = 42;
  ctx.fillStyle = "#0f172a";
  ctx.strokeStyle = AMBER;
  ctx.lineWidth = 6;
  ctx.beginPath(); ctx.arc(0, 0, 178, 0, Math.PI * 2); ctx.fill(); ctx.stroke();
  ctx.shadowBlur = 0;

  ctx.strokeStyle = "rgba(52,211,153,0.7)";
  ctx.lineWidth = 3;
  ctx.beginPath(); ctx.arc(0, 0, 152, 0, Math.PI * 2); ctx.stroke();

  drawText("★", 0, -76, 62, 900, AMBER, "center");
  drawText("COURSE COMPLETE", 0, -4, 24, 800, EMERALD, "center");
  drawText("10 EPISODES", 0, 38, 42, 900, "#f8fafc", "center");
  drawText("INVESTOR ACADEMY", 0, 88, 19, 700, ACCENT, "center");
  ctx.restore();

  drawText(CARD.headline || "Congratulations, Calm Investor!", cx, 738, 48, 800, "#f8fafc", "center", 1120);
  roundRect(210, 792, 940, 62, 18, "rgba(15,23,42,0.9)", "rgba(251,191,36,0.5)", 2.5);
  drawText(CARD.subtitle || "Think like a calm long-term business owner", cx, 823, 25, 600, AMBER, "center", 900);
}

const SCENES = {
  academy_welcome: sceneAcademyWelcome,
  bakery_storefront: sceneBakeryStorefront,
  phone_ticker: scenePhoneTicker,
  cash_engine: sceneCashEngine,
  bakery_shares_grid: sceneBakerySharesGrid,
  price_calculator: scenePriceCalculator,
  cash_waterfall: sceneCashWaterfall,
  ten_x_stack: sceneTenXStack,
  price_vs_value_bars: scenePriceVsValueBars,
  bridge_analogy: sceneBridgeAnalogy,
  slow_year_stress: sceneSlowYearStress,
  stockmarketbench_demo: sceneStockMarketBenchDemo,
  castle_moat: sceneCastleMoat,
  moat_pillars: sceneMoatPillars,
  lemonade_cash_funnel: sceneLemonadeCashFunnel,
  rainy_day_shops: sceneRainyDayShops,
  cash_vs_debt_scale: sceneCashVsDebtScale,
  margin_history: sceneMarginHistory,
  snowball_hill: sceneSnowballHill,
  compounding_curve: sceneCompoundingCurve,
  mr_market_moods: sceneMrMarketMoods,
  five_point_checklist: sceneFivePointChecklist,
  graduation_badge: sceneGraduationBadge,
};

window.__renderFrame = function(frameIdx, totalFrames, fps) {
  const p = totalFrames <= 1 ? 1 : frameIdx / (totalFrames - 1);
  const timeSec = frameIdx / Math.max(1, fps);
  drawBackdrop(p, timeSec);
  const fn = SCENES[CARD.scene || "academy_welcome"] || sceneAcademyWelcome;
  fn(p, timeSec);
  drawPipRing(timeSec);
};
window.__renderFrame(0, 30, 30);
</script>
</body>
</html>`;
}

function encodeFramesToMp4(outMp4, fps) {
  const proc = spawn("ffmpeg", [
    "-hide_banner", "-loglevel", "error", "-y",
    "-f", "image2pipe", "-vcodec", "mjpeg", "-framerate", String(fps),
    "-i", "pipe:0",
    "-r", String(fps), "-fps_mode", "cfr",
    "-c:v", "libx264", "-preset", "veryfast", "-crf", "18",
    "-pix_fmt", "yuv420p",
    "-color_primaries", "bt709", "-color_trc", "bt709", "-colorspace", "bt709", "-color_range", "tv",
    outMp4,
  ], { stdio: ["pipe", "ignore", "pipe"] });
  let stderr = "";
  proc.stderr.on("data", (d) => { stderr += d.toString(); });
  const done = new Promise((resolve, reject) => {
    proc.on("error", reject);
    proc.on("close", (code) => {
      if (code === 0) resolve();
      else reject(new Error(`ffmpeg exited ${code}: ${stderr.slice(-800)}`));
    });
  });
  return { stdin: proc.stdin, done };
}

async function renderOneBeat(browser, beat, spec, outDir, fps) {
  const outMp4 = path.join(outDir, `${beat.beat_id}_bg.mp4`);
  const durSec = Math.max(1.0, Number(beat.duration_sec || 8.0));
  const totalFrames = Math.max(1, Math.round(durSec * fps));
  const page = await browser.newPage({ viewport: { width: 1920, height: 1080 }, deviceScaleFactor: 1 });
  let useCustom = false;
  try {
    if (beat.custom_html_path && fs.existsSync(beat.custom_html_path)) {
      const customHtml = fs.readFileSync(beat.custom_html_path, "utf-8");
      await page.setContent(customHtml, { waitUntil: "load", timeout: 15000 });
      const ok = await page.evaluate(() => {
        if (typeof window.__renderFrame !== "function") return false;
        window.__renderFrame(0.5, 4.0);
        return true;
      }).catch(() => false);
      if (ok) {
        useCustom = true;
        console.error(`[motion] ${beat.beat_id}: using custom Neon HTML scene (${path.basename(beat.custom_html_path)})`);
      } else {
        console.error(`[motion] ${beat.beat_id}: custom HTML failed check; falling back to built-in pictorial scene`);
      }
    }
    if (!useCustom) {
      await page.setContent(buildSceneHostHtml(beat, spec), { waitUntil: "load" });
    }

    const { stdin, done } = encodeFramesToMp4(outMp4, fps);
    for (let f = 0; f < totalFrames; f++) {
      const progress = totalFrames <= 1 ? 1 : f / (totalFrames - 1);
      const timeSec = f / fps;
      if (useCustom) {
        await page.evaluate(([p, t, fi, tf, r]) => window.__renderFrame(p, t, fi, tf, r), [progress, timeSec, f, totalFrames, fps]);
      } else {
        await page.evaluate(([fi, tf, r]) => window.__renderFrame(fi, tf, r), [f, totalFrames, fps]);
      }
      const jpg = await page.screenshot({ type: "jpeg", quality: 92 });
      if (!stdin.write(jpg)) {
        await new Promise((res) => stdin.once("drain", res));
      }
    }
    stdin.end();
    await done;
    return outMp4;
  } finally {
    await page.close();
  }
}

async function main() {
  const args = parseArgs(process.argv.slice(2));
  const spec = JSON.parse(fs.readFileSync(args.spec, "utf-8"));
  const fps = Number(spec.fps || 30);
  fs.mkdirSync(args.outDir, { recursive: true });

  const diameter = Number(spec.pip?.diameter_px || 264);
  const browser = await chromium.launch({ channel: "chrome", headless: true });
  try {
    const maskPage = await browser.newPage({ viewport: { width: diameter, height: diameter }, deviceScaleFactor: 1 });
    await maskPage.setContent(buildMaskHtml(diameter), { waitUntil: "load" });
    const maskPath = path.join(args.outDir, "pip_mask.png");
    await maskPage.screenshot({ path: maskPath });
    await maskPage.close();

    const beats = Array.isArray(spec.beats) ? spec.beats : [];
    const beatVideos = {};
    for (let i = 0; i < beats.length; i += args.concurrency) {
      const batch = beats.slice(i, i + args.concurrency);
      const results = await Promise.all(batch.map((b) => renderOneBeat(browser, b, spec, args.outDir, fps)));
      batch.forEach((b, j) => { beatVideos[b.beat_id] = results[j]; });
    }
    console.log(JSON.stringify({ pip_mask_png: maskPath, beat_videos: beatVideos }));
  } finally {
    await browser.close();
  }
}

main().catch((err) => {
  console.error("[render_pictorial_video ERROR]", err);
  process.exit(1);
});
