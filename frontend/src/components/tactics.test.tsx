import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";
import { divergences, readRsi, rsi } from "@/lib/rsi";
import type { TacticCard } from "@/lib/tacticsTypes";
import { HeatCell, MetricsGrid, Reliability, TacticCardView } from "./tactics";

describe("rsi", () => {
  it("matches the Wilder definition on a known series", () => {
    const up = Array.from({ length: 30 }, (_, i) => 100 + i);
    const r = rsi(up, 14);
    expect(r[13]).toBeNull();
    expect(r[14]).toBe(100);
    const mixed = [44.34, 44.09, 44.15, 43.61, 44.33, 44.83, 45.1, 45.42, 45.84, 46.08, 45.89, 46.03, 45.61, 46.28, 46.28, 46.0, 46.03, 46.41, 46.22, 45.64];
    const m = rsi(mixed, 14);
    expect(m[14]).toBeCloseTo(70.46, 0);
  });
  it("detects a bullish divergence and never calls 30/70 a signal", () => {
    const n = 60;
    const t = Array.from({ length: n }, (_, i) => i * 86400);
    // two lows: second lower in price; RSI higher because the second decline is gentler
    const closes = Array.from({ length: n }, (_, i) => {
      if (i < 15) return 100 - i * 2;          // steep drop to 72
      if (i < 25) return 72 + (i - 15) * 1.5;  // bounce to 87
      if (i < 45) return 87 - (i - 25) * 0.8;  // slow drop to 71
      return 71 + (i - 45) * 1.2;
    });
    const r = rsi(closes, 14);
    const divs = divergences(t, closes.map((c) => c + 0.5), closes.map((c) => c - 0.5), r, 3, 200);
    expect(divs.some((d) => d.kind === "bullish")).toBe(true);
    const read = readRsi(r, divs, "bearish", t[n - 1]);
    expect(read.agreement).toMatch(/contradicts/);
    expect(read.text).not.toMatch(/buy signal\b(?! on its own)/);
  });
});

const card: TacticCard = {
  key: "ema_trend|SPY|1d|long", strategy: "ema_trend", strategy_name: "EMA Trend", category: "Trend following", version: "1.0",
  asset: "SPY", asset_name: "S&P 500 ETF", asset_class: "etf", timeframe: "1d", side: "long", bias: "bullish", price: 500, as_of: "2026-12-11T00:00:00Z",
  data_source: "unit", session: "daily bar", status: "waiting", action: "CONFIRMATION REQUIRED", quality: 61,
  conditions: [{ name: "Price above EMA50", kind: "setup", met: true, detail: "" }, { name: "Close crosses above EMA21", kind: "trigger", met: false, detail: "" }],
  present: ["Price above EMA50"], missing: ["Close crosses above EMA21"], bars_since_signal: null, rsi14: 55, rvol: 1.3, volume_confirmation: true, atr: 5,
  levels: { reference: 500, invalidation: 490, target: 515, risk_reward: 1.5 }, market_condition: { direction: "bullish", trend: "trending" },
  suitable: [], unsuitable: [], vix_environment: null,
  evidence: { n: 120, win_rate: 0.55, profit_factor: 1.4, expectancy: 0.004, reliability: "adequate", basis: "SPY 1d out-of-sample" },
  evidence_quality: "positive", steps: ["Current status: CONFIRMATION REQUIRED.", "Still missing: Close crosses above EMA21."], caution: [], what: "x", exit_rule: "y",
};

describe("tactics components", () => {
  it("shows present and missing conditions and the action plan", async () => {
    render(<TacticCardView c={card} />);
    expect(screen.getByLabelText("present")).toBeInTheDocument();
    expect(screen.getByLabelText("missing")).toBeInTheDocument();
    expect(screen.getAllByText("CONFIRMATION REQUIRED").length).toBeGreaterThan(0);
    await userEvent.click(screen.getByText(/What should I do\? →/));
    expect(screen.getByTestId("what-should-i-do")).toHaveTextContent("Still missing");
  });
  it("labels small samples as insufficient", () => {
    render(<Reliability r="insufficient" n={12} />);
    expect(screen.getByText(/insufficient sample · n=12/)).toBeInTheDocument();
  });
  it("renders metrics and fades heat cells with small samples", () => {
    render(<MetricsGrid m={{ n: 40, win_rate: 0.5, profit_factor: 99, expectancy: 0.001, max_drawdown: -0.1 }} compact />);
    expect(screen.getByText("∞")).toBeInTheDocument();
    const { container } = render(<table><tbody><tr><HeatCell exp={0.005} n={10} /></tr></tbody></table>);
    expect(container.querySelector("td")?.className).toMatch(/opacity-40/);
  });
});
