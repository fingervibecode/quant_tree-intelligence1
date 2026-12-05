// Live smoke sweep against a running frontend (3000) + backend (8000). Not part of CI.
// Usage: node e2e-live/sweep.mjs [baseURL]
import { chromium, devices } from "@playwright/test";

const BASE = process.argv[2] ?? "http://localhost:3000";
const ROUTES = ["/", "/markets", "/stocks", "/stocks?s=AAPL", "/models", "/quant", "/news", "/calendar", "/paper", "/backtest", "/analytics", "/system", "/settings"];

const browser = await chromium.launch();
for (const [name, ctxOpts] of [["desktop", { viewport: { width: 1440, height: 900 } }], ["mobile", devices["Pixel 7"]]]) {
  const ctx = await browser.newContext(ctxOpts);
  for (const route of ROUTES) {
    const page = await ctx.newPage();
    const issues = [];
    page.on("pageerror", (e) => issues.push(`pageerror: ${e.message}`));
    page.on("console", (m) => { if (m.type() === "error" || m.type() === "warning") issues.push(`console.${m.type()}: ${m.text().slice(0, 200)}`); });
    page.on("response", (r) => { if (r.status() >= 400 && r.url().includes("/api/")) issues.push(`HTTP ${r.status()} ${r.request().method()} ${r.url().replace(/^https?:\/\/[^/]+/, "")}`); });
    page.on("requestfailed", (r) => issues.push(`failed ${r.url().replace(/^https?:\/\/[^/]+/, "")}: ${r.failure()?.errorText}`));
    const t0 = Date.now();
    await page.goto(BASE + route, { waitUntil: "load" });
    await page.waitForLoadState("networkidle", { timeout: 45_000 }).catch(() => issues.push("networkidle timeout"));
    await page.waitForTimeout(1500);
    const alerts = await page.locator('[role="alert"]').allInnerTexts();
    // Empty alerts are Next.js's route announcer (shadow DOM), not app errors.
    for (const a of alerts.map((x) => x.replace(/\s+/g, " ").trim()).filter(Boolean)) issues.push(`alert: ${a.slice(0, 200)}`);
    if (process.env.SHOTS) await page.screenshot({ path: `${process.env.SHOTS}/${name}${route.replace(/[/?=]/g, "_")}.png`, fullPage: true });
    const overflow = await page.evaluate(() => document.documentElement.scrollWidth) - (page.viewportSize()?.width ?? 0);
    if (overflow > 1) issues.push(`horizontal overflow ${overflow}px`);
    console.log(`[${name}] ${route} (${Date.now() - t0} ms) ${issues.length ? "" : "OK"}`);
    for (const i of [...new Set(issues)]) console.log(`    - ${i}`);
    await page.close();
  }
  await ctx.close();
}
await browser.close();
