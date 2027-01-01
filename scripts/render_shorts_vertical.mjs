#!/usr/bin/env node
/**
 * Render phone-first 1080x1920 (9:16) Shorts / TikTok / Reels PNG overlay frames
 * plus circular presenter & rounded stage alpha masks via ephemeral headless Chrome.
 * Zero Chrome profile lock. No FFmpeg drawtext/libass required.
 *
 * Usage:
 *   node scripts/render_shorts_vertical.mjs --spec <vertical_spec.json> --out-dir <dir>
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
      console.log("Usage: node scripts/render_shorts_vertical.mjs --spec <vertical_spec.json> --out-dir <dir>");
      process.exit(0);
    }
  }
  if (!args.spec || !args.outDir) {
    throw new Error("render_shorts_vertical.mjs requires --spec <file.json> and --out-dir <dir>");
  }
  return args;
}

function buildCircleMaskHtml(diameter) {
  return `<!doctype html><html><head><meta charset="utf-8"/><style>
    *{margin:0;padding:0}html,body{width:${diameter}px;height:${diameter}px;background:#000;overflow:hidden}
    .c{width:${diameter}px;height:${diameter}px;border-radius:50%;background:#fff}
  </style></head><body><div class="c"></div></body></html>`;
}

function buildRoundRectMaskHtml(width, height, radius) {
  return `<!doctype html><html><head><meta charset="utf-8"/><style>
    *{margin:0;padding:0}html,body{width:${width}px;height:${height}px;background:#000;overflow:hidden}
    .r{width:${width}px;height:${height}px;border-radius:${radius}px;background:#fff}
  </style></head><body><div class="r"></div></body></html>`;
}

function buildOverlayHostHtml() {
  return `<!doctype html>
<html>
<head>
<meta charset="utf-8" />
<style>
  * { box-sizing: border-box; margin: 0; padding: 0; }
  html, body { width: 1080px; height: 1920px; overflow: hidden; background: #060a13; }
  canvas { display: block; width: 1080px; height: 1920px; }
</style>
</head>
<body>
<canvas id="c" width="1080" height="1920"></canvas>
<script>
const W = 1080;
const H = 1920;
const FONT = '-apple-system, BlinkMacSystemFont, "SF Pro Display", "Segoe UI", Roboto, Helvetica, Arial, sans-serif';

const TONES = {
  emerald: { main: "#34d399", soft: "rgba(52,211,153,0.16)", border: "rgba(52,211,153,0.52)" },
  amber:   { main: "#fbbf24", soft: "rgba(251,191,36,0.16)", border: "rgba(251,191,36,0.52)" },
  rose:    { main: "#fb7185", soft: "rgba(251,113,133,0.16)", border: "rgba(251,113,133,0.52)" },
  cyan:    { main: "#38bdf8", soft: "rgba(56,189,248,0.16)", border: "rgba(56,189,248,0.52)" },
};

const canvas = document.getElementById("c");
const ctx = canvas.getContext("2d");

function roundRect(x, y, w, h, r, fill, stroke, lw = 2) {
  ctx.beginPath();
  ctx.roundRect(x, y, w, h, r);
  if (fill) { ctx.fillStyle = fill; ctx.fill(); }
  if (stroke) { ctx.strokeStyle = stroke; ctx.lineWidth = lw; ctx.stroke(); }
}

function wrapLines(text, maxW, maxLines, fontStr) {
  ctx.font = fontStr;
  const words = String(text || "").trim().split(/\\s+/).filter(Boolean);
  if (!words.length) return [];
  const lines = [];
  let cur = "";
  for (let i = 0; i < words.length; i++) {
    const w = words[i];
    const cand = cur ? cur + " " + w : w;
    if (ctx.measureText(cand).width <= maxW || !cur) {
      cur = cand;
    } else {
      lines.push(cur);
      cur = w;
      if (lines.length === maxLines - 1) {
        const rest = [cur, ...words.slice(i + 1)].join(" ");
        lines.push(rest);
        return lines;
      }
    }
  }
  if (cur) lines.push(cur);
  return lines.slice(0, maxLines);
}

function isHighlightToken(token, highlightSet, toneColor) {
  const clean = token.toLowerCase().replace(/^[^a-z0-9$%]+|[^a-z0-9$%]+$/g, "");
  if (!clean) return null;
  if (/^\\$?\\d[\\d,.]*([kmbx%]|x)?$/i.test(clean) || /^\\d+([kmb%]|×|x)$/i.test(clean)) return "#fbbf24";
  if (highlightSet.has(clean)) return toneColor;
  return null;
}

function drawRichLine(line, x, y, maxW, fontSize, weight, baseColor, highlightSet, accentColor, align = "left") {
  const fontStr = \`\${weight} \${fontSize}px \${FONT}\`;
  ctx.font = fontStr;
  ctx.textBaseline = "middle";
  ctx.textAlign = "left";
  const tokens = line.split(/\\s+/).filter(Boolean);
  const spaceW = ctx.measureText(" ").width;
  let totalW = 0;
  const widths = tokens.map((t, i) => {
    const w = ctx.measureText(t).width;
    totalW += w + (i > 0 ? spaceW : 0);
    return w;
  });
  const scale = totalW > maxW ? maxW / totalW : 1;
  ctx.save();
  ctx.translate(x, y);
  if (scale < 1) ctx.scale(scale, scale);
  let cursor = align === "center" ? -(totalW / 2) : 0;
  for (let i = 0; i < tokens.length; i++) {
    const t = tokens[i];
    const hi = isHighlightToken(t, highlightSet, accentColor);
    ctx.fillStyle = hi || baseColor;
    ctx.fillText(t, cursor, 0);
    cursor += widths[i] + spaceW;
  }
  ctx.restore();
}

window.__drawVerticalOverlay = function(frame) {
  const accent = frame.accent || "#38bdf8";
  const hookTone = TONES[frame.hook_tone] || TONES.emerald;
  const statTone = TONES[frame.stat_tone] || TONES.cyan;
  const highlightSet = new Set(
    (frame.highlight_words || []).map((w) => String(w).toLowerCase().replace(/^[^a-z0-9$%]+|[^a-z0-9$%]+$/g, ""))
  );

  // 1. Deep midnight vertical gradient
  const bg = ctx.createLinearGradient(0, 0, W, H);
  bg.addColorStop(0, "#050911");
  bg.addColorStop(0.5, "#0b1426");
  bg.addColorStop(1, "#050911");
  ctx.fillStyle = bg;
  ctx.fillRect(0, 0, W, H);

  // Ambient glows
  const g1 = ctx.createRadialGradient(260, 260, 30, 260, 260, 540);
  g1.addColorStop(0, frame.is_cta ? "rgba(52,211,153,0.18)" : "rgba(56,189,248,0.16)");
  g1.addColorStop(1, "rgba(56,189,248,0)");
  ctx.fillStyle = g1;
  ctx.fillRect(0, 0, W, H);

  const g2 = ctx.createRadialGradient(780, 1280, 20, 780, 1280, 520);
  g2.addColorStop(0, "rgba(52,211,153,0.11)");
  g2.addColorStop(1, "rgba(52,211,153,0)");
  ctx.fillStyle = g2;
  ctx.fillRect(0, 0, W, H);

  // Subtle vertical drafting grid
  ctx.save();
  ctx.strokeStyle = "rgba(148,163,184,0.042)";
  ctx.lineWidth = 1;
  for (let x = 0; x <= W; x += 64) {
    ctx.beginPath(); ctx.moveTo(x, 0); ctx.lineTo(x, H); ctx.stroke();
  }
  for (let y = 0; y <= H; y += 64) {
    ctx.beginPath(); ctx.moveTo(0, y); ctx.lineTo(W, y); ctx.stroke();
  }
  ctx.restore();

  // 2. Top Safe Header (y <= 124)
  ctx.fillStyle = "rgba(255,255,255,0.12)";
  ctx.beginPath();
  ctx.roundRect(52, 108, 976, 6, 3);
  ctx.fill();
  const prog = Math.max(0.03, Math.min(1, Number(frame.progress || 0)));
  ctx.fillStyle = frame.is_cta ? "#34d399" : accent;
  ctx.beginPath();
  ctx.roundRect(52, 108, Math.round(976 * prog), 6, 3);
  ctx.fill();

  ctx.font = \`700 20px \${FONT}\`;
  ctx.fillStyle = "#94a3b8";
  ctx.textBaseline = "middle";
  ctx.textAlign = "left";
  ctx.fillText(String(frame.series_tag || "INVESTOR SHORTS").toUpperCase(), 54, 84);
  ctx.textAlign = "right";
  ctx.fillStyle = "#cbd5e1";
  ctx.fillText(String(frame.step_label || ""), 1026, 84);

  // 3. Frame-0 Viral Hook Banner (or ending CTA banner)
  const bx = 50, by = 132, bw = 980, bh = 212;
  const activeTone = frame.is_cta ? TONES.emerald : hookTone;
  roundRect(bx, by, bw, bh, 26, "rgba(15,23,42,0.88)", activeTone.border, 2.5);

  const eyebrow = String(frame.is_cta ? (frame.cta_eyebrow || "YOUR TURN") : (frame.hook_eyebrow || "KEY LESSON")).toUpperCase();
  ctx.font = \`800 20px \${FONT}\`;
  const ew = Math.min(460, ctx.measureText(eyebrow).width + 40);
  roundRect(W / 2 - ew / 2, by + 20, ew, 38, 19, activeTone.soft, activeTone.border, 1.5);
  ctx.fillStyle = activeTone.main;
  ctx.textAlign = "center";
  ctx.textBaseline = "middle";
  ctx.fillText(eyebrow, W / 2, by + 39, ew - 20);

  const headline = frame.is_cta ? (frame.cta_headline || "Drop a ticker below — I'll test it next") : (frame.hook_headline || "");
  const hasCtaSub = Boolean(frame.is_cta && String(frame.cta_subline || "").trim());
  let hSize = hasCtaSub ? 44 : 50;
  let hLines = wrapLines(headline, bw - 76, 2, \`800 \${hSize}px \${FONT}\`);
  if (hLines.some((l) => { ctx.font = \`800 \${hSize}px \${FONT}\`; return ctx.measureText(l).width > bw - 68; })) {
    hSize = hasCtaSub ? 40 : 44;
    hLines = wrapLines(headline, bw - 76, 2, \`800 \${hSize}px \${FONT}\`);
  }
  const hLH = hSize * 1.15;
  const hStartY = hasCtaSub
    ? (hLines.length === 1 ? by + 114 : by + 92)
    : (hLines.length === 1 ? by + 132 : by + 105);
  hLines.forEach((line, i) => {
    drawRichLine(line, W / 2, hStartY + i * hLH, bw - 64, hSize, 800, "#f8fafc", highlightSet, activeTone.main, "center");
  });
  if (hasCtaSub) {
    ctx.font = \`700 20px \${FONT}\`;
    ctx.fillStyle = "#34d399";
    ctx.textAlign = "center";
    ctx.textBaseline = "middle";
    ctx.fillText(String(frame.cta_subline).trim(), W / 2, by + bh - 24, bw - 64);
  }

  // 4. Center Animated Visual Stage Frame (cutout at x=50, y=368, w=980, h=552)
  ctx.save();
  ctx.shadowColor = "rgba(56,189,248,0.22)";
  ctx.shadowBlur = 28;
  roundRect(46, 364, 988, 560, 28, "#070b14", "rgba(56,189,248,0.42)", 3);
  ctx.restore();

  // 5. Burned-In Phone-Safe Kinetic Captions (x=52..918, y=946..1152)
  // Keeps right 162px completely clear for YouTube Shorts / TikTok / Reels action buttons
  const capX = 52, capY = 946, capW = 866, capH = 204;
  roundRect(capX, capY, capW, capH, 24, "rgba(15,23,42,0.90)", "rgba(148,163,184,0.32)", 2);
  // Crisp left accent bar indicating active spoken line
  ctx.fillStyle = frame.is_cta ? "#34d399" : accent;
  ctx.beginPath();
  ctx.roundRect(capX + 18, capY + 28, 7, capH - 56, 4);
  ctx.fill();

  const capText = String(frame.caption_text || "").trim();
  const cSize = capText.length > 44 ? 38 : (capText.length > 26 ? 42 : 46);
  const cLines = wrapLines(capText, capW - 76, 2, \`800 \${cSize}px \${FONT}\`);
  const cLH = cSize * 1.24;
  const cStartY = cLines.length === 1 ? capY + capH / 2 : capY + capH / 2 - cLH / 2;
  cLines.forEach((line, i) => {
    drawRichLine(line, capX + 46, cStartY + i * cLH, capW - 70, cSize, 800, "#ffffff", highlightSet, "#34d399", "left");
  });

  // 6. Lower Studio Presenter Bezel (circle overlaid at x=64, y=1176, d=350)
  const pipCx = 64 + 175;
  const pipCy = 1176 + 175;
  ctx.save();
  ctx.beginPath();
  ctx.arc(pipCx, pipCy, 180, 0, Math.PI * 2);
  ctx.fillStyle = "#0f172a";
  ctx.shadowColor = accent;
  ctx.shadowBlur = 32;
  ctx.fill();
  ctx.lineWidth = 6;
  ctx.strokeStyle = frame.is_cta ? "#34d399" : accent;
  ctx.stroke();
  ctx.restore();

  // 7. Right-Safe Key Stat Card (x=442..918, y=1192..1510 — clears right buttons & bottom 20%)
  const sx = 442, sy = 1192, sw = 476, sh = 318;
  roundRect(sx, sy, sw, sh, 26, "rgba(15,23,42,0.88)", statTone.border, 2.5);
  // Subtle top accent strip
  ctx.fillStyle = statTone.main;
  ctx.beginPath();
  ctx.roundRect(sx + 28, sy + 24, 68, 6, 3);
  ctx.fill();

  ctx.font = \`800 18px \${FONT}\`;
  ctx.fillStyle = statTone.main;
  ctx.textAlign = "left";
  ctx.textBaseline = "middle";
  ctx.fillText(String(frame.stat_kicker || "KEY NUMBER").toUpperCase(), sx + 28, sy + 64, sw - 56);

  // Hero stat value (auto-scaled to fit cleanly)
  const valStr = String(frame.stat_value || "");
  let vSize = 54;
  ctx.font = \`800 \${vSize}px \${FONT}\`;
  while (vSize > 32 && ctx.measureText(valStr).width > sw - 56) {
    vSize -= 2;
    ctx.font = \`800 \${vSize}px \${FONT}\`;
  }
  ctx.fillStyle = "#f8fafc";
  ctx.fillText(valStr, sx + 28, sy + 132, sw - 56);

  // Divider
  ctx.fillStyle = "rgba(148,163,184,0.20)";
  ctx.fillRect(sx + 28, sy + 186, sw - 56, 1.5);

  const noteLines = wrapLines(frame.stat_note || "", sw - 56, 2, \`600 24px \${FONT}\`);
  noteLines.forEach((line, i) => {
    ctx.font = \`600 24px \${FONT}\`;
    ctx.fillStyle = "#cbd5e1";
    ctx.fillText(line, sx + 28, sy + 228 + i * 34, sw - 56);
  });

  // 8. Bottom 20% UI Safe Zone (y=1540..1920 left cleanly unobstructed)
  ctx.font = \`600 20px \${FONT}\`;
  ctx.fillStyle = "rgba(148,163,184,0.52)";
  ctx.textAlign = "left";
  ctx.textBaseline = "middle";
  ctx.fillText("StockMarketBench.com", 54, 1572);
};
</script>
</body>
</html>`;
}

async function main() {
  const args = parseArgs(process.argv.slice(2));
  const spec = JSON.parse(fs.readFileSync(args.spec, "utf-8"));
  fs.mkdirSync(args.outDir, { recursive: true });
  const chunksDir = path.join(args.outDir, "overlay_chunks");
  fs.mkdirSync(chunksDir, { recursive: true });

  const pipD = Number(spec.pip?.diameter_px || 350);
  const stageW = Number(spec.stage?.width || 980);
  const stageH = Number(spec.stage?.height || 552);
  const stageR = Number(spec.stage?.radius || 24);

  const browser = await chromium.launch({ channel: "chrome", headless: true });
  try {
    // 1. Alpha masks
    const pipMaskPath = path.join(args.outDir, "pip_mask_vertical.png");
    const mPage = await browser.newPage({ viewport: { width: pipD, height: pipD }, deviceScaleFactor: 1 });
    await mPage.setContent(buildCircleMaskHtml(pipD), { waitUntil: "load" });
    await mPage.screenshot({ path: pipMaskPath });
    await mPage.close();

    const stageMaskPath = path.join(args.outDir, "stage_mask_vertical.png");
    const sPage = await browser.newPage({ viewport: { width: stageW, height: stageH }, deviceScaleFactor: 1 });
    await sPage.setContent(buildRoundRectMaskHtml(stageW, stageH, stageR), { waitUntil: "load" });
    await sPage.screenshot({ path: stageMaskPath });
    await sPage.close();

    // 2. Render one PNG per kinetic caption chunk using a single reused page
    const page = await browser.newPage({ viewport: { width: 1080, height: 1920 }, deviceScaleFactor: 1 });
    await page.setContent(buildOverlayHostHtml(), { waitUntil: "load" });

    const beatChunks = {};
    for (const beat of spec.beats || []) {
      const files = [];
      for (let i = 0; i < (beat.chunks || []).length; i++) {
        const chunk = beat.chunks[i];
        const frame = {
          accent: spec.accent || "#38bdf8",
          series_tag: spec.series_tag || "INVESTOR SHORTS",
          hook_eyebrow: spec.hook_eyebrow,
          hook_headline: spec.hook_headline,
          hook_tone: spec.hook_tone || "emerald",
          cta_eyebrow: spec.cta_eyebrow,
          cta_headline: spec.cta_headline,
          cta_subline: spec.cta_subline || "",
          highlight_words: spec.highlight_words || [],
          step_label: beat.step_label,
          stat_kicker: beat.stat_kicker,
          stat_value: beat.stat_value,
          stat_note: beat.stat_note,
          stat_tone: beat.stat_tone || "cyan",
          caption_text: chunk.text,
          progress: chunk.progress,
          is_cta: Boolean(chunk.is_cta),
        };
        await page.evaluate((f) => window.__drawVerticalOverlay(f), frame);
        const pngPath = path.join(chunksDir, `${beat.beat_id}_c${String(i).padStart(2, "0")}.png`);
        await page.screenshot({ path: pngPath });
        files.push({ png_path: pngPath, duration_sec: chunk.duration_sec, text: chunk.text });
      }
      beatChunks[beat.beat_id] = files;
    }
    await page.close();

    console.log(
      JSON.stringify({
        pip_mask_png: pipMaskPath,
        stage_mask_png: stageMaskPath,
        beat_chunks: beatChunks,
      })
    );
  } finally {
    await browser.close();
  }
}

main().catch((err) => {
  console.error("[render_shorts_vertical ERROR]", err);
  process.exit(1);
});
