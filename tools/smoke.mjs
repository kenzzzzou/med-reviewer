// Smoke test: node tools/smoke.mjs [baseURL]
// Needs playwright-core (npm i -g playwright-core, or in any folder on NODE_PATH) and Chrome/Chromium
// (set CHROME=/path/to/chrome if it isn't /usr/bin/google-chrome).
// Serve the site first, e.g.:  cd public && python3 -m http.server 8811
// Checks, on a phone and a desktop screen: home loads, a subject opens, an exam starts, an answer
// shows its rationale, the exam can be finished, results show, settings/progress/Anki pages render,
// and nothing throws a JavaScript error.
import { chromium } from "playwright-core";

const base = (process.argv[2] || "http://localhost:8811/").replace(/\/?$/, "/");
const browser = await chromium.launch({ executablePath: process.env.CHROME || "/usr/bin/google-chrome", args: ["--no-sandbox"] });
let failed = 0;
const ok = (cond, what) => { console.log((cond ? "  ✓ " : "  ✗ ") + what); if (!cond) failed++; };
for (const [name, viewport, mobile] of [["phone", { width: 390, height: 844 }, true], ["desktop", { width: 1366, height: 850 }, false]]) {
  console.log(name);
  const ctx = await browser.newContext({ viewport, isMobile: mobile, hasTouch: mobile });
  await ctx.route(/cloudflareinsights|\/api\//, r => r.abort());
  const p = await ctx.newPage();
  const errors = [];
  p.on("pageerror", e => errors.push(String(e)));
  await p.goto(base + "#/");
  await p.waitForSelector(".scard", { timeout: 60000 });
  ok(await p.locator(".scard").count() >= 5, "home lists the subjects");
  await p.goto(base + "#/s/patho"); await p.waitForTimeout(400);
  ok(await p.locator(".subjhead").count() === 1, "a subject page opens");
  await p.goto(base + "#/exam/patho-inflam"); await p.waitForSelector(".opt");
  ok(await p.locator(".opt").count() >= 2, "an exam starts with its choices");
  await p.locator(".opt").first().click(); await p.waitForTimeout(300);
  ok(await p.locator("#explainBox").count() === 1, "answering shows the rationale (tutor mode)");
  await p.locator("#btnNav").click(); await p.waitForTimeout(200);
  ok(!(await p.locator("#navOverlay").isHidden()), "the navigator opens");
  await p.keyboard.press("Escape");
  await p.evaluate(() => doSubmit()); await p.waitForTimeout(500);
  ok(/\/review$/.test(p.url()) || await p.locator(".statgrid").count() === 1, "finishing shows the results");
  ok(await p.locator(".statgrid .stat").count() === 4, "results show the score tiles");
  for (const [hash, sel, what] of [["#/settings", "#syncCard", "settings"], ["#/progress", ".crumbs", "progress"], ["#/anki", ".ahero", "Anki home"]]) {
    await p.goto(base + hash); await p.waitForTimeout(400);
    ok(await p.locator(sel).count() >= 1, what + " renders");
  }
  ok(errors.length === 0, "no JavaScript errors" + (errors.length ? ": " + errors.slice(0, 3).join(" | ") : ""));
  await ctx.close();
}
await browser.close();
console.log(failed ? `${failed} check(s) failed` : "all checks passed");
process.exit(failed ? 1 : 0);
