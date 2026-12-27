#!/usr/bin/env node
/**
 * Standalone Gemini Web App (https://gemini.google.com/app) Playwright worker.
 *
 * Uses your saved Desktop Chrome profile (`~/.video-factory/chrome-profiles/gemini-web`)
 * created via `./scripts/login_gemini_profile.sh` (or `python3 -m entrypoints.cli gemini-login`).
 * Zero API keys and zero Google Flow credits.
 *
 * Usage:
 *   node scripts/gemini_web_worker.mjs inspect [--cdp-port 9223] [--profile-dir <dir>]
 *   node scripts/gemini_web_worker.mjs generate --out <file.mp4> --prompt "<text>" [--duration 14] [--ref-image <img.png>] [--dry-run]
 *   node scripts/gemini_web_worker.mjs run-manifest --manifest jobs/ep-101/beat_manifest.json [--beat ep-101_001] [--limit 3] [--ref-image <img.png>]
 */

import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { execFileSync } from "node:child_process";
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

function ensureDir(dirPath) {
  fs.mkdirSync(dirPath, { recursive: true });
}

function parseArgs(argv) {
  const first = argv[0] || "help";
  const args = {
    command: first === "--help" || first === "-h" ? "help" : first,
    out: "",
    prompt: "",
    duration: 14,
    aspectRatio: "16:9",
    refImage: "",
    refVideo: "",
    manifest: "",
    beat: "",
    limit: 0,
    profileDir: expandHome(process.env.VIDEO_AUTO_GEMINI_PROFILE_DIR || DEFAULT_PROFILE_DIR),
    cdpPort: Number(process.env.VIDEO_AUTO_GEMINI_CDP_PORT || 0),
    timeoutSec: Number(process.env.VIDEO_AUTO_GEMINI_TIMEOUT_SEC || 360),
    headless: false,
    dryRun: false,
  };

  for (let i = 1; i < argv.length; i++) {
    const a = argv[i];
    const next = () => {
      if (i + 1 >= argv.length) {
        throw new Error(`Missing value for flag: ${a}`);
      }
      return argv[++i];
    };
    switch (a) {
      case "--out": args.out = path.resolve(next()); break;
      case "--prompt": args.prompt = next(); break;
      case "--duration": args.duration = Number(next()); break;
      case "--aspect-ratio": args.aspectRatio = next(); break;
      case "--ref-image": args.refImage = path.resolve(expandHome(next())); break;
      case "--ref-video": args.refVideo = path.resolve(expandHome(next())); break;
      case "--manifest": args.manifest = path.resolve(expandHome(next())); break;
      case "--beat": args.beat = next(); break;
      case "--limit": args.limit = Number(next()); break;
      case "--profile-dir": args.profileDir = path.resolve(expandHome(next())); break;
      case "--cdp-port": args.cdpPort = Number(next()); break;
      case "--timeout-sec": args.timeoutSec = Number(next()); break;
      case "--headless": args.headless = true; break;
      case "--dry-run": args.dryRun = true; break;
      case "--help":
      case "-h":
        args.command = "help";
        break;
      default:
        throw new Error(`Unknown argument: ${a}`);
    }
  }
  return args;
}

function printHelp() {
  console.log(
    [
      "Usage:",
      "  node scripts/gemini_web_worker.mjs inspect [--cdp-port 9223] [--profile-dir <dir>]",
      "  node scripts/gemini_web_worker.mjs generate --out <clip.mp4> --prompt \"<text>\" [--duration 14] [--aspect-ratio 16:9] [--ref-image <img.png>] [--ref-video <ref.mp4>] [--dry-run]",
      "  node scripts/gemini_web_worker.mjs run-manifest --manifest <beat_manifest.json> [--beat <beat_id>] [--limit <N>] [--ref-image <img.png>] [--dry-run]",
      "",
      "Options:",
      "  --profile-dir <dir>   Persistent Chrome profile dir (default: ~/.video-factory/chrome-profiles/gemini-web)",
      "  --cdp-port <port>     Attach to already-running Chrome launched with --remote-debugging-port=<port>",
      "  --timeout-sec <sec>   Max wait per generated video (default: 360)",
      "  --headless            Run Chrome headless (fails immediately if signed out)",
      "  --dry-run             Attach references and fill prompt without clicking Send",
    ].join("\n")
  );
}

function probeMedia(filePath) {
  try {
    const out = execFileSync(
      "ffprobe",
      [
        "-v", "error",
        "-show_entries", "format=duration,size:stream=codec_type,codec_name,width,height",
        "-of", "json",
        filePath,
      ],
      { encoding: "utf-8", stdio: ["ignore", "pipe", "pipe"] }
    );
    return JSON.parse(out);
  } catch {
    return null;
  }
}

function extractAnchorFrame(videoPath, anchorPngPath) {
  try {
    ensureDir(path.dirname(anchorPngPath));
    execFileSync(
      "ffmpeg",
      ["-y", "-ss", "1.0", "-i", videoPath, "-frames:v", "1", "-update", "1", anchorPngPath],
      { stdio: ["ignore", "pipe", "pipe"] }
    );
    if (fs.existsSync(anchorPngPath) && fs.statSync(anchorPngPath).size > 0) {
      log(`Extracted master intro anchor -> ${anchorPngPath}`);
      return true;
    }
  } catch (err) {
    log(`Warning: could not extract intro anchor via ffmpeg (${err.message})`);
  }
  return false;
}

async function openBrowserContext(args) {
  if (args.cdpPort > 0) {
    const endpoint = `http://127.0.0.1:${args.cdpPort}`;
    log(`Connecting to existing Chrome via CDP: ${endpoint}`);
    const browser = await chromium.connectOverCDP(endpoint);
    const context = browser.contexts()[0] || (await browser.newContext({ acceptDownloads: true }));
    return {
      context,
      close: async () => {
        await browser.close().catch(() => {});
      },
    };
  }

  if (!fs.existsSync(args.profileDir)) {
    throw new Error(
      `Chrome profile directory not found: ${args.profileDir}\n` +
      `Run: python3 -m entrypoints.cli gemini-login`
    );
  }

  log(`Launching Desktop Chrome with saved profile: ${args.profileDir}`);
  const context = await chromium.launchPersistentContext(args.profileDir, {
    channel: "chrome",
    headless: args.headless,
    chromiumSandbox: true,
    acceptDownloads: true,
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
  return {
    context,
    close: async () => {
      await context.close().catch(() => {});
    },
  };
}

async function snap(page, debugDir, label) {
  if (!debugDir) return;
  try {
    const out = path.join(debugDir, `${label}.png`);
    await page.screenshot({ path: out, fullPage: false });
    log(`Saved screenshot: ${out}`);
  } catch (err) {
    log(`Screenshot '${label}' skipped: ${err.message}`);
  }
}

async function isGeminiSignedOut(page) {
  if (page.url().includes("accounts.google.com")) return true;
  const signInBtn = page.locator("a:has-text('Sign in'), button:has-text('Sign in')").first();
  return (await signInBtn.count()) > 0 && (await signInBtn.isVisible().catch(() => false));
}

async function assertSignedIn(page, debugDir, headless = false) {
  if (!(await isGeminiSignedOut(page))) return;

  await snap(page, debugDir, "auth_required");
  if (headless) {
    throw new Error(
      `Not signed in to Gemini Web (${page.url()}). Run: python3 -m entrypoints.cli gemini-login`
    );
  }

  log("Google Sign-In required for Gemini Web. Sign in in the open Chrome window (waiting up to 180s)...");
  const deadline = Date.now() + 180_000;
  while (Date.now() < deadline) {
    await page.waitForTimeout(2000);
    const cur = page.url();
    const onGemini = cur.includes("gemini.google.com") && !cur.includes("accounts.google.com");
    if (onGemini && !(await isGeminiSignedOut(page))) {
      log(`Sign-in detected! Resuming on ${cur}`);
      await page.waitForTimeout(3000);
      return;
    }
  }
  throw new Error("Timed out waiting for manual Google Sign-In on Gemini Web.");
}

async function inspectGemini(page, debugDir, headless) {
  log(`Navigating to ${GEMINI_APP_URL}`);
  await page.goto(GEMINI_APP_URL, { waitUntil: "domcontentloaded", timeout: 60000 });
  await page.waitForTimeout(4000);
  await assertSignedIn(page, debugDir, headless);
  await snap(page, debugDir, "inspect_gemini_web");

  const domSummary = await page.evaluate(() => {
    const visible = (el) => {
      const r = el.getBoundingClientRect();
      return r.width > 0 && r.height > 0;
    };
    const pick = (sel, limit = 30) =>
      Array.from(document.querySelectorAll(sel))
        .filter(visible)
        .slice(0, limit)
        .map((el) => ({
          tag: el.tagName.toLowerCase(),
          role: el.getAttribute("role") || "",
          ariaLabel: el.getAttribute("aria-label") || "",
          placeholder: el.getAttribute("placeholder") || "",
          type: el.getAttribute("type") || "",
          href: el.getAttribute("href") || "",
          disabled: Boolean(el.disabled) || el.getAttribute("aria-disabled") === "true",
          text: (el.innerText || "").trim().slice(0, 80),
        }));

    return {
      url: location.href,
      title: document.title,
      textareas: pick("textarea, [contenteditable='true']"),
      inputs: pick("input"),
      fileInputs: Array.from(document.querySelectorAll("input[type='file']")).map((el) => ({
        accept: el.getAttribute("accept") || "",
        multiple: el.hasAttribute("multiple"),
      })),
      navLinks: pick("a, nav button", 30),
      buttons: pick("button", 45),
      comboboxes: pick("select, [role='combobox'], mat-select", 20),
    };
  });

  const outJson = path.join(debugDir, "inspect_gemini_web.json");
  fs.writeFileSync(outJson, JSON.stringify(domSummary, null, 2) + "\n", "utf-8");
  log(`DOM summary written to ${outJson}`);
  console.log(
    JSON.stringify(
      {
        url: domSummary.url,
        title: domSummary.title,
        textareas: domSummary.textareas.length,
        fileInputs: domSummary.fileInputs.length,
        buttons: domSummary.buttons.length,
        navLinks: domSummary.navLinks.length,
        inspect_json: outJson,
      },
      null,
      2
    )
  );
}

async function selectGeminiVideoMode(page, debugDir) {
  // 1) Check if composer video chip is already active
  const activeChip = page
    .locator(
      "button:has-text('Create videos'), button:has-text('Create video'), button:has-text('Video'):not(:has-text('YouTube'))"
    )
    .first();
  if ((await activeChip.count()) > 0 && (await activeChip.isVisible().catch(() => false))) {
    const pressed = await activeChip.getAttribute("aria-pressed").catch(() => null);
    const checked = await activeChip.getAttribute("aria-checked").catch(() => null);
    if (pressed === "true" || checked === "true") {
      log("Gemini Web Video tool already active.");
      return;
    }
  }

  // 2) Try Composer Tools -> Create videos / Create video / Video menu
  const toolsBtn = page
    .locator(
      "button:has-text('Tools'), button[aria-label*='Tools' i], button[aria-label*='Toolbox' i]"
    )
    .first();
  if ((await toolsBtn.count()) > 0 && (await toolsBtn.isVisible().catch(() => false))) {
    await toolsBtn.click();
    await page.waitForTimeout(700);
    const videoOption = page
      .locator(
        "[role='menuitemcheckbox']:has-text('Create video'), [role='menuitem']:has-text('Create video'), [role='menuitemcheckbox']:has-text('Video'), [role='menuitem']:has-text('Video'), button:has-text('Create videos'), button:has-text('Create video')"
      )
      .first();
    if ((await videoOption.count()) > 0 && (await videoOption.isVisible().catch(() => false))) {
      const isDisabled =
        (await videoOption.isDisabled().catch(() => false)) ||
        (await videoOption.getAttribute("aria-disabled").catch(() => "")) === "true";
      if (isDisabled) {
        await snap(page, debugDir, "01b_video_tool_disabled");
        await page.keyboard.press("Escape").catch(() => {});
        throw new Error(
          "Gemini Web 'Create videos' tool is disabled on this account/session. Verify Google AI plan access in the gemini-web profile."
        );
      }
      await videoOption.click();
      log("Selected Tools -> Create videos in Gemini Web.");
      await page.waitForTimeout(700);
      return;
    }
    await page.keyboard.press("Escape").catch(() => {});
  }

  // 3) Try left sidebar "Videos" navigation link/button if unlocked
  const sidebarVideos = page
    .locator(
      "nav a:has-text('Videos'), nav button:has-text('Videos'), aside a:has-text('Videos'), aside button:has-text('Videos'), a:has-text('Videos'), button:has-text('Videos')"
    )
    .first();
  if ((await sidebarVideos.count()) > 0 && (await sidebarVideos.isVisible().catch(() => false))) {
    const lockedOrDisabled = await sidebarVideos.evaluate((el) => {
      const disabled = Boolean(el.disabled) || el.getAttribute("aria-disabled") === "true";
      const iconText = Array.from(el.querySelectorAll("mat-icon, svg, [aria-label]"))
        .map((n) => `${n.textContent || ""} ${n.getAttribute("aria-label") || ""}`)
        .join(" ");
      const hasLock = /\block\b/i.test(iconText);
      return disabled || hasLock;
    });
    if (!lockedOrDisabled) {
      await sidebarVideos.click();
      log("Opened Gemini Web sidebar 'Videos' view.");
      await page.waitForTimeout(1500);
      return;
    }
    log("Note: sidebar 'Videos' appears locked/disabled; continuing to fallback check.");
  }

  // 4) Fallback: continue with video prompt + reference and capture screenshot
  log("Note: no explicit Video mode toggle found; relying on video prompt + attached reference.");
  await snap(page, debugDir, "01b_tools_check");
}

async function attachFiles(page, files, debugDir) {
  const existingFiles = files.filter((f) => f && fs.existsSync(f));
  if (existingFiles.length === 0) return;

  log(
    `Attaching ${existingFiles.length} reference file(s): ${existingFiles
      .map((f) => path.basename(f))
      .join(", ")}`
  );

  for (const filePath of existingFiles) {
    const directInput = page.locator("input[type='file']").first();
    if ((await directInput.count()) > 0) {
      try {
        await directInput.setInputFiles(filePath);
        log(`Attached via <input type="file">: ${path.basename(filePath)}`);
        await page.waitForTimeout(2500);
        continue;
      } catch (err) {
        log(`Direct file input failed (${err.message}); trying '+' upload menu...`);
      }
    }

    const uploadBtn = page
      .locator(
        "button[aria-label*='Open upload' i], button[aria-label*='Upload' i], button[aria-label*='Add files' i], button[aria-label*='Add' i], button:has(mat-icon:text-is('add'))"
      )
      .first();
    if ((await uploadBtn.count()) === 0) {
      await snap(page, debugDir, "gemini_upload_btn_missing");
      throw new Error("Could not locate '+' / Upload button in Gemini Web composer.");
    }

    let attached = false;
    try {
      const chooserPromise = page.waitForEvent("filechooser", { timeout: 3500 });
      await uploadBtn.click();
      const chooser = await chooserPromise;
      await chooser.setFiles(filePath);
      attached = true;
    } catch {
      const uploadItem = page
        .locator(
          "[role='menuitem']:has-text('Upload files'), [role='menuitem']:has-text('Upload'), button:has-text('Upload files'), button:has-text('Upload'), span:has-text('Upload files')"
        )
        .first();
      if ((await uploadItem.count()) > 0) {
        const chooserPromise = page.waitForEvent("filechooser", { timeout: 10000 });
        await uploadItem.click();
        const chooser = await chooserPromise;
        await chooser.setFiles(filePath);
        attached = true;
      } else {
        const injected = page.locator("input[type='file']").last();
        if ((await injected.count()) > 0) {
          await injected.setInputFiles(filePath);
          attached = true;
        }
      }
    }

    if (!attached) {
      await snap(page, debugDir, `gemini_attach_failed_${path.basename(filePath)}`);
      throw new Error(`Failed to attach reference file: ${filePath}`);
    }

    log(`Uploaded ${path.basename(filePath)}; waiting for preview...`);
    await page.waitForTimeout(3000);
  }
}

async function fillPromptAndSend(page, promptText, debugDir, dryRun) {
  const promptBox = page
    .locator(
      "rich-textarea [contenteditable='true'], div.ql-editor[contenteditable='true'], [role='textbox'][contenteditable='true'], textarea"
    )
    .last();

  await promptBox.waitFor({ state: "visible", timeout: 20000 });
  await promptBox.click();
  try {
    await promptBox.fill(promptText);
  } catch {
    await page.keyboard.insertText(promptText);
  }
  await page.waitForTimeout(800);
  await snap(page, debugDir, "02_prompt_ready");

  if (dryRun) {
    log("[DRY-RUN] Prompt and references populated; skipping Send click.");
    return;
  }

  const sendSelectors = [
    "button[aria-label*='Send message' i]:not([disabled])",
    "button[aria-label='Send' i]:not([disabled])",
    "button.send-button:not([disabled])",
    "button:has(mat-icon:text-is('send')):not([disabled])",
    "button[aria-label*='Submit' i]:not([disabled])",
  ];

  for (const sel of sendSelectors) {
    const btn = page.locator(sel).last();
    if ((await btn.count()) > 0 && (await btn.isVisible().catch(() => false))) {
      await btn.scrollIntoViewIfNeeded().catch(() => {});
      await btn.click({ timeout: 5000 });
      log(`Clicked Send via selector: ${sel}`);
      await page.waitForTimeout(2000);
      return;
    }
  }

  log("Send button not matched directly; pressing Enter...");
  await promptBox.press("Enter");
  await page.waitForTimeout(2000);
}

async function waitAndDownloadVideo(page, context, targetPath, timeoutSec, debugDir) {
  const startMs = Date.now();
  const deadlineMs = startMs + timeoutSec * 1000;
  const isZeroStateSample = (src) => /zero-state/i.test(src || "");

  const collectVideos = async () =>
    page.evaluate(() => {
      const results = [];
      const visit = (root) => {
        for (const v of root.querySelectorAll("video")) {
          const src = v.currentSrc || v.src || v.querySelector("source")?.src || "";
          const rect = v.getBoundingClientRect();
          results.push({
            src,
            readyState: v.readyState,
            duration: Number.isFinite(v.duration) ? v.duration : 0,
            visible: rect.width > 120 && rect.height > 80,
            inZeroState: Boolean(v.closest("[class*='zero-state' i], [class*='starter' i]")),
          });
        }
        for (const el of root.querySelectorAll("*")) {
          if (el.shadowRoot) visit(el.shadowRoot);
        }
      };
      visit(document);
      return results;
    });

  const downloadBtnLocator = page.locator(
    "button[aria-label*='Download' i], a[download], a[aria-label*='Download' i], button:has(mat-icon:text-is('download')), button:has(span:text-is('download'))"
  );

  const initialVideoSrcs = new Set((await collectVideos()).map((v) => v.src).filter(Boolean));
  const initialDlCount = await downloadBtnLocator.count();
  log(
    `Waiting for generated video (timeout ${timeoutSec}s; ignoring ${initialVideoSrcs.size} existing video(s))...`
  );

  let generatedSrc = "";
  let readyViaDownloadBtn = false;
  let lastLogSec = -15;

  while (Date.now() < deadlineMs) {
    const elapsedSec = Math.floor((Date.now() - startMs) / 1000);
    if (elapsedSec - lastLogSec >= 15) {
      log(`  ...generating (${elapsedSec}s elapsed)`);
      lastLogSec = elapsedSec;
    }

    const foundVideos = await collectVideos();
    const newVideo = foundVideos.find(
      (v) => v.src && !v.inZeroState && !initialVideoSrcs.has(v.src) && !isZeroStateSample(v.src)
    );
    if (newVideo) {
      generatedSrc = newVideo.src;
      log(`Detected new generated <video> after ${elapsedSec}s.`);
      await page.waitForTimeout(2000);
      break;
    }

    const curDlCount = await downloadBtnLocator.count();
    if (curDlCount > initialDlCount) {
      const lastBtn = downloadBtnLocator.last();
      if (await lastBtn.isVisible().catch(() => false)) {
        readyViaDownloadBtn = true;
        log(`Detected new Download button after ${elapsedSec}s.`);
        await page.waitForTimeout(1500);
        break;
      }
    }

    const errText = await page.evaluate(() => {
      const alerts = Array.from(
        document.querySelectorAll("[role='alert'], .error-message, mat-snack-bar-container")
      );
      return alerts.map((a) => (a.innerText || "").trim()).filter(Boolean).join(" | ");
    });
    if (errText && /quota|limit|blocked|failed|error/i.test(errText)) {
      await snap(page, debugDir, "generation_error");
      throw new Error(`Gemini Web reported error: ${errText}`);
    }

    await page.waitForTimeout(3000);
  }

  if (!generatedSrc && !readyViaDownloadBtn) {
    await snap(page, debugDir, "generation_timeout");
    throw new Error(`Timed out after ${timeoutSec}s waiting for generated video.`);
  }

  await snap(page, debugDir, "03_video_ready");
  ensureDir(path.dirname(targetPath));

  const videoEl = page.locator("video").last();
  if ((await videoEl.count()) > 0) {
    await videoEl.scrollIntoViewIfNeeded().catch(() => {});
    await videoEl.hover().catch(() => {});
    await page.waitForTimeout(500);
  }

  // Fallback 1: Download button
  const dlBtn = downloadBtnLocator.last();
  if ((await dlBtn.count()) > 0) {
    try {
      await dlBtn.scrollIntoViewIfNeeded().catch(() => {});
      const dlPromise = page.waitForEvent("download", { timeout: 25000 });
      await dlBtn.click({ force: true });
      const download = await dlPromise;
      await download.saveAs(targetPath);
      log(`Saved video via Download button -> ${targetPath}`);
      return;
    } catch (err) {
      log(`Download button fallback (${err.message}); trying HTTP fetch...`);
    }
  }

  // Fallback 2: Authenticated HTTP fetch
  if (/^https?:/i.test(generatedSrc)) {
    const resp = await context.request.get(generatedSrc);
    if (resp.ok()) {
      const buf = await resp.body();
      fs.writeFileSync(targetPath, buf);
      log(`Saved video via HTTP fetch (${buf.length} bytes) -> ${targetPath}`);
      return;
    }
  }

  // Fallback 3: In-page blob/data fetch
  if (generatedSrc) {
    const base64Data = await page.evaluate(async (url) => {
      const r = await fetch(url);
      const blob = await r.blob();
      return new Promise((resolve, reject) => {
        const reader = new FileReader();
        reader.onloadend = () => {
          const res = String(reader.result || "");
          resolve(res.split(",")[1] || "");
        };
        reader.onerror = reject;
        reader.readAsDataURL(blob);
      });
    }, generatedSrc);
    if (base64Data) {
      const buf = Buffer.from(base64Data, "base64");
      fs.writeFileSync(targetPath, buf);
      log(`Saved video via in-page blob fetch (${buf.length} bytes) -> ${targetPath}`);
      return;
    }
  }

  throw new Error(`Could not download generated video to ${targetPath}`);
}

function buildBeatPrompt(beat) {
  const dur = Math.max(5, Math.min(15, Math.round(beat.estimated_sec || 14)));
  const speakEnd = Math.max(3.5, +(dur - 0.8).toFixed(1));
  const spoken = String(beat.text || "").replace(/["`]/g, "").replace(/\s+/g, " ").trim();
  const anchorClause = beat.anchor_ref
    ? "Keep the exact same studio background, lighting, framing, presenter likeness, and wardrobe as the attached reference anchor image."
    : "Establish a clean master studio background, soft neutral lighting, and consistent presenter wardrobe.";
  const framingClause =
    beat.layout === "pip"
      ? " Hands rest calmly below frame with relaxed, still shoulders."
      : "";
  return (
    `Generate a ${dur}-second 16:9 video. Animate this studio scene with a static locked-off ` +
    `eye-level camera, zero camera movement, zero cuts, and zero on-screen text or subtitles. ` +
    `${anchorClause}${framingClause} ` +
    `0.0-${speakEnd} s: The presenter speaks verbatim to the camera in a calm, clear institutional mentor tone: "${spoken}" ` +
    `${speakEnd}-${dur.toFixed(1)} s: Holds relaxed eye contact during a quiet closing pause. ` +
    `Clean studio speech only, zero background music, zero sound effects.`
  );
}

async function generateOneClip(page, context, opts, debugDir) {
  log(`Opening Gemini Web: ${GEMINI_APP_URL}`);
  await page.goto(GEMINI_APP_URL, { waitUntil: "domcontentloaded", timeout: 60000 });
  await page.waitForTimeout(4000);
  await assertSignedIn(page, debugDir, opts.headless);
  await snap(page, debugDir, "01_loaded");

  await selectGeminiVideoMode(page, debugDir);

  const refs = [];
  if (opts.refImage && fs.existsSync(opts.refImage)) refs.push(opts.refImage);
  if (opts.refVideo && fs.existsSync(opts.refVideo)) refs.push(opts.refVideo);
  await attachFiles(page, refs, debugDir);

  const dur = Math.max(5, Math.min(15, Math.round(opts.duration || 14)));
  const rawPrompt = String(opts.prompt || "").trim();
  const finalPrompt = /^generate a \d+-second/i.test(rawPrompt)
    ? rawPrompt
    : `Generate a ${dur}-second ${opts.aspectRatio || "16:9"} video. ${rawPrompt}`;

  log(`Sending prompt (${finalPrompt.length} chars) -> ${opts.out}`);
  await fillPromptAndSend(page, finalPrompt, debugDir, opts.dryRun);

  if (opts.dryRun) return;

  await waitAndDownloadVideo(page, context, opts.out, opts.timeoutSec, debugDir);

  const stat = fs.statSync(opts.out);
  if (stat.size < 10_000) {
    throw new Error(`Downloaded file is too small (${stat.size} bytes): ${opts.out}`);
  }
  const probe = probeMedia(opts.out);
  const durInfo = probe?.format?.duration ? `, ${Number(probe.format.duration).toFixed(2)}s` : "";
  log(`Verified output: ${opts.out} (${(stat.size / 1024 / 1024).toFixed(2)} MB${durInfo})`);
}

async function main() {
  const args = parseArgs(process.argv.slice(2));
  if (args.command === "help") {
    printHelp();
    return;
  }

  const runId = `${args.command}_${Date.now()}`;
  const debugDir = path.join("/tmp", "video_automation_gemini", runId);
  ensureDir(debugDir);
  log(`Debug artifacts dir: ${debugDir}`);

  if (args.command === "generate") {
    if (!args.out || !args.prompt) {
      throw new Error("generate requires --out <path.mp4> and --prompt <text>");
    }
  } else if (args.command === "run-manifest") {
    if (!args.manifest || !fs.existsSync(args.manifest)) {
      throw new Error(`run-manifest requires an existing --manifest file (got: ${args.manifest})`);
    }
  } else if (args.command !== "inspect") {
    throw new Error(`Unknown command: ${args.command}. Use inspect, generate, or run-manifest.`);
  }

  const { context, close } = await openBrowserContext(args);
  try {
    const page = context.pages()[0] || (await context.newPage());

    if (args.command === "inspect") {
      await inspectGemini(page, debugDir, args.headless);
      return;
    }

    if (args.command === "generate") {
      await generateOneClip(page, context, args, debugDir);
      return;
    }

    // run-manifest
    const manifest = JSON.parse(fs.readFileSync(args.manifest, "utf-8"));
    const manifestDir = path.dirname(args.manifest);
    const clipsDir = path.join(manifestDir, "clips");
    const anchorPng = path.join(manifestDir, "intro_anchor.png");
    ensureDir(clipsDir);

    let beats = Array.isArray(manifest.beats) ? manifest.beats : [];
    if (args.beat) {
      beats = beats.filter((b) => b.beat_id === args.beat);
    }
    const pending = beats.filter((b) => !fs.existsSync(path.join(clipsDir, `${b.beat_id}.mp4`)));
    const selected = args.limit > 0 ? pending.slice(0, args.limit) : pending;
    log(`Manifest ${args.manifest}: ${selected.length} pending beat(s) to generate.`);

    const succeeded = [];
    const failed = [];
    for (let i = 0; i < selected.length; i++) {
      const beat = selected[i];
      const outPath = path.join(clipsDir, `${beat.beat_id}.mp4`);
      const taskDebug = path.join(debugDir, beat.beat_id);
      ensureDir(taskDebug);

      const refImage =
        args.refImage && fs.existsSync(args.refImage)
          ? args.refImage
          : fs.existsSync(anchorPng)
            ? anchorPng
            : "";

      log(`\n=== [${i + 1}/${selected.length}] ${beat.beat_id} (${beat.layout}, ~${beat.estimated_sec}s) ===`);
      try {
        await generateOneClip(
          page,
          context,
          {
            out: outPath,
            prompt: buildBeatPrompt(beat),
            duration: beat.estimated_sec || 14,
            aspectRatio: args.aspectRatio,
            refImage,
            refVideo: args.refVideo,
            timeoutSec: args.timeoutSec,
            headless: args.headless,
            dryRun: args.dryRun,
          },
          taskDebug
        );
        succeeded.push(beat.beat_id);
        if (!args.dryRun && i === 0 && beat.role === "intro" && !fs.existsSync(anchorPng)) {
          extractAnchorFrame(outPath, anchorPng);
        }
      } catch (err) {
        log(`[ERROR] ${beat.beat_id} failed: ${err.message}`);
        failed.push({ beat_id: beat.beat_id, error: err.message });
        if (/quota|limit|disabled|not signed in|target page, context or browser has been closed/i.test(err.message || "")) {
          log("[ABORT] Stopping manifest run due to quota, session, or tool-access limit.");
          break;
        }
      }
    }

    log(`\nRun summary: ${succeeded.length} succeeded, ${failed.length} failed.`);
    if (failed.length > 0) {
      log(`Failed beats: ${JSON.stringify(failed, null, 2)}`);
      process.exitCode = 1;
    }
  } finally {
    await close();
  }
}

main().catch((err) => {
  console.error(`\n[ERROR] ${err.stack || err.message}`);
  process.exit(1);
});
