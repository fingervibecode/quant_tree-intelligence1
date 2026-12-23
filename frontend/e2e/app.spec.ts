import { expect, test, type Page } from "@playwright/test";

const PRIMARY = [
  ["/", "Dashboard"], ["/11skill", "11SKILL Intelligence Center"], ["/agent", "AI Trading Agent"], ["/vix", "VIX Intelligence"], ["/opportunities", "AI Buy Opportunities"],
  ["/tactics", "Tactics"], ["/hot-stocks", "Top 3 Hot Stocks"], ["/solana", "Solana Intelligence"], ["/gold", "Gold Intelligence"],
  ["/scanner", "Market Scanner"], ["/chart", "Advanced Chart Analysis"], ["/portfolio", "Portfolio"], ["/trades", "Trade History"],
  ["/learned", "What the AI Has Learned"],
  ["/news", "Global News"], ["/watchlist", "Watchlist"], ["/assistant", "AI Assistant"], ["/settings", "Settings"],
] as const;
const MORE = [
  ["/markets", "Markets"], ["/stocks", "Stock Intelligence"], ["/models", "AI Models"], ["/quant", "Quant Engine"],
  ["/calendar", "Economic Calendar"], ["/paper", "Paper Trading"], ["/backtest", "Backtesting"], ["/analytics", "Analytics"],
  ["/system", "System"],
] as const;
const RESEARCH = [
  ["/conviction", "High-Conviction Opportunities"], ["/day-trading", "Day Trading"], ["/long-term", "Long-Term Investing"],
  ["/research", "Company Research"], ["/reversals", "Historical Lows & Reversals"], ["/regime", "Market Regime"],
  ["/events", "Earnings & Event Calendar"], ["/alerts", "Opportunity Alerts"], ["/performance", "Performance & Benchmarks"],
  ["/accuracy", "Prediction Accuracy"],
] as const;
const ROUTES = [...PRIMARY, ...MORE, ...RESEARCH];
const MORE_PATHS = new Set<string>(MORE.map(([p]) => p));
const RESEARCH_PATHS = new Set<string>(RESEARCH.map(([p]) => p));

function trackPageErrors(page: Page): string[] {
  const errors: string[] = [];
  page.on("pageerror", (e) => errors.push(e.message));
  return errors;
}

/** Simulate a dead backend so tests are deterministic and never depend on live market data. */
async function backendOffline(page: Page) {
  await page.route(/\/api\//, (route) => route.abort("connectionrefused"));
}

test.describe("every section renders without crashing", () => {
  for (const [path, label] of ROUTES) {
    test(`${label} (${path}) with the backend offline`, async ({ page }) => {
      const errors = trackPageErrors(page);
      await backendOffline(page);
      await page.goto(path);
      await expect(page.getByTestId("backend-status")).toHaveText("API OFFLINE", { timeout: 15_000 });
      await expect(page.getByRole("alert").filter({ hasText: "Backend offline" }).first()).toBeVisible();
      // Never presents anything as LIVE when the backend is unreachable.
      await expect(page.getByTestId("quality-badge").filter({ hasText: /^live$/ })).toHaveCount(0);
      expect(errors, errors.join("\n")).toEqual([]);
    });
  }
});

test("navigation reaches every section", async ({ page, isMobile }) => {
  await backendOffline(page);
  await page.goto("/");
  for (const [path, label] of ROUTES.slice(1)) {
    await test.step(`go to ${label}`, async () => {
      if (isMobile) {
        const toggle = page.getByRole("button", { name: "Open navigation menu" });
        const menu = page.getByRole("navigation", { name: "Mobile" });
        // On slow runners a tap can land before React has hydrated (or before the previous route change has
        // closed the menu): open it idempotently and retry until it is really open.
        await expect(async () => {
          if ((await toggle.getAttribute("aria-expanded")) !== "true") await toggle.click({ timeout: 5_000 });
          await expect(menu).toBeVisible({ timeout: 2_000 });
        }).toPass({ timeout: 30_000 });
        await menu.getByRole("link", { name: label, exact: true }).click({ timeout: 10_000 });
      } else if (RESEARCH_PATHS.has(path)) {
        const btn = page.getByRole("navigation", { name: "Main" }).getByRole("button", { name: /Research/ });
        const menu = page.getByRole("navigation", { name: "Research sections" });
        await expect(async () => {
          if ((await btn.getAttribute("aria-expanded")) !== "true") await btn.click({ timeout: 5_000 });
          await expect(menu).toBeVisible({ timeout: 2_000 });
        }).toPass({ timeout: 30_000 });
        await menu.getByRole("link", { name: label, exact: true }).click({ timeout: 10_000 });
      } else if (MORE_PATHS.has(path)) {
        const more = page.getByRole("navigation", { name: "Main" }).getByRole("button", { name: /More/ });
        const menu = page.getByRole("navigation", { name: "More sections" });
        await expect(async () => {
          if ((await more.getAttribute("aria-expanded")) !== "true") await more.click({ timeout: 5_000 });
          await expect(menu).toBeVisible({ timeout: 2_000 });
        }).toPass({ timeout: 30_000 });
        await menu.getByRole("link", { name: label, exact: true }).click({ timeout: 10_000 });
      } else {
        await page.getByRole("navigation", { name: "Main" }).getByRole("link", { name: label, exact: true }).click({ timeout: 10_000 });
      }
      await expect(page).toHaveURL(new RegExp(`${path}(\\?.*)?$`));
    });
  }
});

test("theme toggle switches and persists", async ({ page }) => {
  await backendOffline(page);
  await page.goto("/settings");
  const html = page.locator("html");
  await expect(html).toHaveAttribute("data-theme", "dark");
  await page.getByRole("button", { name: /Switch to light theme/ }).click();
  await expect(html).toHaveAttribute("data-theme", "light");
  await page.reload();
  await expect(html).toHaveAttribute("data-theme", "light");
  await expect(page.getByRole("status").filter({ hasText: /locally|browser only/ }).first()).toBeVisible();
});

test("no horizontal overflow on small screens", async ({ page, isMobile }) => {
  test.skip(!isMobile, "mobile only");
  await backendOffline(page);
  // Compare with the device width: under mobile emulation window.innerWidth grows with wide content.
  const deviceWidth = page.viewportSize()!.width;
  for (const [path] of ROUTES) {
    await page.goto(path);
    await page.waitForLoadState("networkidle");
    await expect(page.getByTestId("backend-status")).toHaveText("API OFFLINE");
    const overflow = await page.evaluate(() => document.documentElement.scrollWidth) - deviceWidth;
    expect(overflow, `${path} overflows by ${overflow}px`).toBeLessThanOrEqual(1);
    const toggle = await page.getByRole("button", { name: "Open navigation menu" }).boundingBox();
    expect(toggle && toggle.x + toggle.width, `${path}: menu button off-screen`).toBeLessThanOrEqual(deviceWidth);
  }
});

/** Same shape as the backend's paper.portfolio() response (fixture values, not market data). */
const PAPER_FIXTURE = {
  label: "SIMULATED PAPER TRADING - no real money, no real orders",
  account: { id: 1, name: "default", starting_balance: 100000, cash: 100000, fee_bps: 10, slippage_bps: 5, simulated: true },
  equity: 100000, cash: 100000, open_value: 0, unrealized_pnl: 0, realized_pnl: 0, total_pnl: 0, return_pct: 0,
  win_rate: null, closed_trades: 0, open_positions: 0, max_drawdown: 0,
  positions: [], equity_curve: [], pricing_errors: [],
};

test("simulated balances are labeled on the paper-trading page", async ({ page }) => {
  const errors = trackPageErrors(page);
  await page.route(/\/api\/paper(\?.*)?$/, (route) => route.fulfill({ json: PAPER_FIXTURE }));
  await page.route(/\/api\/(?!paper(\?.*)?$)/, (route) => route.abort("connectionrefused"));
  await page.goto("/paper");
  await expect(page.getByText("Simulated paper trading")).toBeVisible();
  await expect(page.getByText("Virtual equity")).toBeVisible();
  expect(errors, errors.join("\n")).toEqual([]);
});

const SKILL = { key: "scanner", name: "Chart Scanner", origin: "trader-scanner", file: "trader-scanner/scan.py", analyzes: "Chart setups.",
  beginner: "A filter.", data: "Daily closes.", method: "Fixed rules.", strengths: "Transparent.", limitations: "Not a prediction.",
  qti_adaptation: "Daily bars.", family: "price_action", weight: { day: 0.7, long: 0.4 }, gate: false };
const EMPTY_RANK = { title: "Best day-trading research candidates", items: [], message: "NO SUFFICIENTLY STRONG OPPORTUNITIES IDENTIFIED." };
const OVERVIEW_FIXTURE = {
  skills: [SKILL], status: [], generated_at: "2026-12-23T15:00:00+00:00", counts: { day: 0, stocks: 0, etfs: 0, funds: 0 },
  regime: null, top: { day: [], long: [] }, top_message: "NO SUFFICIENTLY STRONG OPPORTUNITIES IDENTIFIED.",
  rankings: Object.fromEntries(["day_trading", "long_term_stocks", "etfs", "funds", "undervalued", "reversal", "emerging_catalysts"].map((k) => [k, EMPTY_RANK])),
  data_labels: { simulated: "SIMULATED" }, disclaimer: "Research only.", refreshing: false, excluded: [],
  source: { repo: "https://github.com/Jakeschincariol/day-trader-skill", commit: "3d0f4ef6986f", licence: "MIT" }, pdf_parsing: true,
};

test("11SKILL shows skills, explanations and an honest empty ranking", async ({ page }) => {
  const errors = trackPageErrors(page);
  await page.route(/\/api\/skills11\/overview/, (route) => route.fulfill({ json: OVERVIEW_FIXTURE }));
  await page.route(/\/api\/skills11\/assets/, (route) => route.fulfill({ json: { assets: [], categories: [], note: "" } }));
  await page.route(/\/api\/(?!skills11\/(overview|assets))/, (route) => route.abort("connectionrefused"));
  await page.goto("/11skill");
  const card = page.getByTestId("skill-scanner");
  await expect(card).toBeVisible();
  await card.getByRole("button", { name: /How does it work/ }).click();
  await expect(card.getByText("Not a prediction.")).toBeVisible();
  await page.getByRole("radio", { name: "Day trading" }).first().click();
  await expect(page.getByTestId("no-opportunities").first()).toHaveText("NO SUFFICIENTLY STRONG OPPORTUNITIES IDENTIFIED.");
  await expect(page.getByText("PAPER TRADING ONLY", { exact: true }).first()).toBeVisible();
  expect(errors, errors.join("\n")).toEqual([]);
});
