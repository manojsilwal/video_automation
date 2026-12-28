#!/usr/bin/env node
/**
 * Generate a custom 1920x1080 animated HTML5/Canvas/SVG pictorial explainer scene
 * using Gemini Web `Neon High` text/code chat (ZERO Veo video quota!).
 *
 * Usage:
 *   node scripts/gemini_neon_scene_gen.mjs \
 *     --manifest jobs/ep-101/beat_manifest.json \
 *     --beat ep-101_010 \
 *     --out jobs/ep-101/neon_scenes/ep-101_010.html \
 *     [--model 'Neon High'] [--profile-dir ~/.video-factory/chrome-profiles/gemini-web-2]
 */

import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { chromium } from "playwright";

const GEMINI_APP_URL = "https://gemini.google.com/app";
const DEFAULT_PROFILE_DIR = "~/.video-factory/chrome-profiles/gemini-web";

function expandHome(p) {
  if (!p) return p;
  if (p === "~") return os.homedir();
  if (p.startsWith("~/")) return path.join(os.homedir(), p.slice(2));
  return p;
}

function log(msg) {
  const ts = new Date().toISOString().replace("T", " ").slice(11, 19);
  console.log(`[${ts}] ${msg}`);
}

function parseArgs(argv) {
  const args = {
    manifest: "",
    beat: "",
    out: "",
    model: "Neon High",
    profileDir: expandHome(process.env.VIDEO_AUTO_GEMINI_PROFILE_DIR || DEFAULT_PROFILE_DIR),
    timeoutSec: 120,
  };
  for (let i = 0; i < argv.length; i++) {
    const a = argv[i];
    if (a === "--manifest") args.manifest = path.resolve(expandHome(argv[++i]));
    else if (a === "--beat") args.beat = argv[++i];
    else if (a === "--out") args.out = path.resolve(expandHome(argv[++i]));
    else if (a === "--model") args.model = argv[++i];
    else if (a === "--profile-dir") args.profileDir = path.resolve(expandHome(argv[++i]));
    else if (a === "--timeout-sec") args.timeoutSec = Number(argv[++i]);
  }
  if (!args.manifest || !args.beat || !args.out) {
    throw new Error("gemini_neon_scene_gen.mjs requires --manifest, --beat, and --out");
  }
  return args;
}

async function openSignedInContext(profileDir) {
  return chromium.launchPersistentContext(profileDir, {
    channel: "chrome",
    headless: false,
    chromiumSandbox: true,
    viewport: null,
    ignoreDefaultArgs: [
      "--use-mock-keychain",
      "--password-store=basic",
      "--enable-automation",
      "--no-sandbox",
    ],
    args: [
      "--disable-blink-features=AutomationControlled",
      "--no-first-run",
      "--no-default-browser-check",
    ],
  });
}

async function selectModel(page, modelSpec) {
  const wanted = modelSpec.trim().toLowerCase();
  const family = wanted.includes("neon") ? "neon" : wanted.includes("helium") ? "helium" : wanted.split(/\s+/)[0];
  const level = wanted.includes("high") ? "high" : wanted.includes("medium") ? "medium" : "";
  const picker = page.locator("button[aria-label*='mode picker' i], button[aria-label*='model' i]").first();
  if ((await picker.count()) === 0) return;
  const openMenu = async () => {
    await picker.click({ timeout: 5000 }).catch(() => {});
    await page.waitForTimeout(450);
  };
  await openMenu();
  const familyItem = page.locator(`[role='menuitem'], [role='option'], button`).filter({ hasText: new RegExp(`\\b${family}\\b`, "i") }).first();
  if ((await familyItem.count()) > 0 && (await familyItem.isVisible().catch(() => false))) {
    await familyItem.click({ timeout: 4000 }).catch(() => {});
    await page.waitForTimeout(400);
  }
  if (level) {
    await openMenu();
    const think = page.locator("[role='menuitem'], button").filter({ hasText: /thinking level/i }).first();
    if ((await think.count()) > 0 && (await think.isVisible().catch(() => false))) {
      await think.hover().catch(() => {});
      await think.click().catch(() => {});
      await page.waitForTimeout(450);
      const lvlItem = page.locator("[role='menuitem'], [role='option'], button").filter({ hasText: new RegExp(`\\b${level}\\b`, "i") }).first();
      if ((await lvlItem.count()) > 0 && (await lvlItem.isVisible().catch(() => false))) {
        await lvlItem.click({ timeout: 4000 }).catch(() => {});
        await page.waitForTimeout(300);
      }
    }
  }
  await page.keyboard.press("Escape").catch(() => {});
}

function buildNeonPrompt(beat, manifest) {
  return [
    "Return ONLY ONE self-contained HTML document inside a ```html ... ``` code block (no explanation).",
    "Requirements:",
    "- Exact 1920x1080 canvas/viewport, dark obsidian background (#070b14), accent #38bdf8, emerald #34d399, zero external CDN URLs or images.",
    "- Must expose `window.__renderFrame = function(progress, timeSec)` that deterministically draws the frame for progress in [0,1] (NO requestAnimationFrame dependency).",
    "- Draw a clean, crisp, animated pictorial explainer illustration + mock StockMarketBench browser demo (if demo beat) using HTML5 Canvas 2D.",
    "- Keep bottom 152px (14%) completely clear for captions AND reserve a circular 264x264 frame ring centered at x=1740, y=797 (right=48px, bottom=151px) for the presenter avatar PiP.",
    "- Zero overlapping text; keep all main artwork inside x=[80..1540], y=[130..890].",
    `Episode: "${manifest.title}"`,
    `Beat: "${beat.chapter_title}"`,
    `Spoken script: "${beat.text}"`,
    "Render the first frame on load by calling `window.__renderFrame(0.0, 0.0);`.",
  ].join("\n");
}

function extractHtml(raw) {
  const m = raw.match(/```(?:html)?\s*(<!doctype[\s\S]*?<\/html>|<html[\s\S]*?<\/html>)\s*```/i);
  if (m) return m[1].trim();
  const rawMatch = raw.match(/(<!doctype[\s\S]*?<\/html>|<html[\s\S]*?<\/html>)/i);
  return rawMatch ? rawMatch[1].trim() : "";
}

async function verifySceneInHeadlessChrome(htmlPath) {
  const browser = await chromium.launch({ channel: "chrome", headless: true });
  try {
    const page = await browser.newPage({ viewport: { width: 1920, height: 1080 } });
    const errors = [];
    page.on("pageerror", (err) => errors.push(err.message));
    await page.setContent(fs.readFileSync(htmlPath, "utf-8"), { waitUntil: "load", timeout: 15000 });
    const ok = await page.evaluate(() => {
      if (typeof window.__renderFrame !== "function") return false;
      window.__renderFrame(0.0, 0.0);
      window.__renderFrame(0.5, 4.0);
      window.__renderFrame(1.0, 8.0);
      return true;
    });
    if (!ok || errors.length > 0) {
      throw new Error(`Neon scene failed verification (ok=${ok}, errors=${JSON.stringify(errors)})`);
    }
  } finally {
    await browser.close();
  }
}

async function main() {
  const args = parseArgs(process.argv.slice(2));
  const manifest = JSON.parse(fs.readFileSync(args.manifest, "utf-8"));
  const beat = (manifest.beats || []).find((b) => b.beat_id === args.beat);
  if (!beat) throw new Error(`Beat '${args.beat}' not found in ${args.manifest}`);

  log(`Opening Gemini Web (${args.model}) to author JS pictorial scene for ${args.beat}...`);
  const context = await openSignedInContext(args.profileDir);
  let html = "";
  try {
    const page = context.pages()[0] || (await context.newPage());
    await page.goto(GEMINI_APP_URL, { waitUntil: "domcontentloaded", timeout: 60000 });
    await page.waitForTimeout(4500);
    await selectModel(page, args.model);

    const promptBox = page.locator("rich-textarea [contenteditable='true']:not(.ql-clipboard), div[contenteditable='true']:not(.ql-clipboard)").first();
    await promptBox.waitFor({ state: "visible", timeout: 20000 });
    await promptBox.click();
    await promptBox.fill(buildNeonPrompt(beat, manifest));
    await page.waitForTimeout(400);

    const sendBtn = page.locator("button[aria-label*='Send' i]:not([disabled])").first();
    await sendBtn.click();
    log("Prompt sent; waiting for Neon High HTML5 scene...");

    const deadline = Date.now() + args.timeoutSec * 1000;
    let lastLen = 0;
    let stableTicks = 0;
    while (Date.now() < deadline) {
      await page.waitForTimeout(3000);
      const stopVisible = await page.locator("button[aria-label*='Stop' i]").first().isVisible().catch(() => false);
      const text = await page.evaluate(() => {
        const nodes = Array.from(document.querySelectorAll("model-response, message-content"));
        return nodes.map((n) => n.innerText || "").join("\n");
      });
      const candidate = extractHtml(text);
      if (!stopVisible && candidate && candidate.includes("__renderFrame")) {
        if (candidate.length === lastLen) stableTicks++;
        else { lastLen = candidate.length; stableTicks = 0; }
        if (stableTicks >= 1) {
          html = candidate;
          break;
        }
      }
    }
  } finally {
    await context.close().catch(() => {});
  }

  if (!html) {
    throw new Error(`No valid HTML5 __renderFrame scene returned by ${args.model} within ${args.timeoutSec}s`);
  }

  fs.mkdirSync(path.dirname(args.out), { recursive: true });
  fs.writeFileSync(args.out, html + "\n", "utf-8");
  await verifySceneInHeadlessChrome(args.out);
  log(`Verified and saved Neon JS scene -> ${args.out} (${html.length} chars)`);
  console.log(JSON.stringify({ beat_id: args.beat, out: args.out, chars: html.length, model: args.model }));
}

main().catch((err) => {
  console.error("[gemini_neon_scene_gen ERROR]", err.message || err);
  process.exit(1);
});
