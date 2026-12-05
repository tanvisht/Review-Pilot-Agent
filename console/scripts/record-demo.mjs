#!/usr/bin/env node
// Records the console demo video with Playwright: landing -> review the sample diff live -> findings -> connect.
//
// Prerequisites (not installed by default to keep the console's deps small):
//   npm i --no-save playwright && npx playwright install chromium
// and a running stack:
//   review-pilot serve --port 8000          (any provider; LLM_PROVIDER=heuristic works offline)
//   npm run dev  (or npm run build && npm start) in console/
//
// Usage: npm run record-demo   [CONSOLE_URL=http://localhost:3000] [ENGINE_URL=http://localhost:8000]
// Output: public/demo/review-pilot-demo.webm (picked up by the landing page's demo section)

import { mkdtemp, rename, rm, mkdir } from "node:fs/promises";
import { tmpdir } from "node:os";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const CONSOLE_URL = (process.env.CONSOLE_URL || "http://localhost:3000").replace(/\/+$/, "");
const ENGINE_URL = (process.env.ENGINE_URL || process.env.NEXT_PUBLIC_ENGINE_URL || "http://localhost:8000").replace(/\/+$/, "");
const OUT = join(dirname(fileURLToPath(import.meta.url)), "..", "public", "demo", "review-pilot-demo.webm");
const SIZE = { width: 1440, height: 900 };

async function reachable(url) {
  try {
    const res = await fetch(url, { signal: AbortSignal.timeout(4000) });
    return res.ok;
  } catch {
    return false;
  }
}

async function main() {
  let chromium;
  try {
    ({ chromium } = await import("playwright"));
  } catch {
    console.error("playwright is not installed. Run:\n  npm i --no-save playwright && npx playwright install chromium");
    return 2;
  }
  if (!(await reachable(`${ENGINE_URL}/health`))) {
    console.error(`engine not reachable at ${ENGINE_URL}/health; start it with: review-pilot serve --port 8000`);
    return 3;
  }
  if (!(await reachable(CONSOLE_URL))) {
    console.error(`console not reachable at ${CONSOLE_URL}; start it with: npm run dev`);
    return 3;
  }

  const videoDir = await mkdtemp(join(tmpdir(), "rp-demo-"));
  const browser = await chromium.launch();
  const context = await browser.newContext({ viewport: SIZE, recordVideo: { dir: videoDir, size: SIZE }, colorScheme: "dark" });
  const page = await context.newPage();
  const pause = (ms) => page.waitForTimeout(ms);
  const glide = async (px, steps = 12) => {
    for (let i = 0; i < steps; i++) {
      await page.mouse.wheel(0, px / steps);
      await pause(60);
    }
  };

  try {
    // 1. landing
    await page.goto(CONSOLE_URL, { waitUntil: "networkidle" });
    await pause(1800);
    await glide(900);
    await pause(1500);
    await page.locator("#architecture").scrollIntoViewIfNeeded();
    await pause(2500);

    // 2. start a review of the bundled sample diff
    await page.goto(`${CONSOLE_URL}/review`, { waitUntil: "networkidle" });
    await pause(1000);
    await page.getByRole("tab", { name: "Paste diff" }).click();
    await pause(600);
    await page.getByRole("button", { name: "Load sample" }).click();
    await pause(1200);
    await page.getByRole("button", { name: /Start review/ }).click();

    // 3. watch the graph, then read findings
    await page.locator(".pill", { hasText: /^(done|failed)$/ }).waitFor({ timeout: 180_000 });
    await pause(1500);
    await glide(700, 16);
    await pause(2500);
    const firstFilter = page.getByRole("button", { name: /nit/ });
    if (await firstFilter.count()) {
      await firstFilter.click();
      await pause(1000);
      await firstFilter.click();
    }
    await pause(1500);

    // 4. connect page
    await page.goto(`${CONSOLE_URL}/connect`, { waitUntil: "networkidle" });
    await pause(1200);
    await page.getByLabel("Repository").fill("octo-org/payments-api");
    await pause(2000);
  } finally {
    await context.close(); // flushes the video
    await browser.close();
  }

  const video = page.video();
  const src = video ? await video.path() : null;
  if (!src) {
    console.error("no video was recorded");
    return 1;
  }
  await mkdir(dirname(OUT), { recursive: true });
  await rename(src, OUT).catch(async () => {
    const { copyFile } = await import("node:fs/promises");
    await copyFile(src, OUT);
  });
  await rm(videoDir, { recursive: true, force: true });
  console.log(`wrote ${OUT}`);
  return 0;
}

main().then(
  (code) => process.exit(code),
  (err) => {
    console.error(err);
    process.exit(1);
  },
);
