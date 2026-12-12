import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { Evaluation, Interpretation, PatternItem, Valuation } from "@/lib/intelTypes";
import { ExplainButton } from "./trading";
import { ClassBadge, Gauge, InterpretationBox, PatternTable, ScoreBreakdown, ValuationPanel } from "./intel";

vi.mock("recharts", async (orig) => {
  const m = await orig<typeof import("recharts")>();
  return { ...m, ResponsiveContainer: ({ children }: { children: React.ReactNode }) => <div style={{ width: 400, height: 200 }}>{children}</div> };
});
afterEach(() => vi.restoreAllMocks());

const ev: Evaluation = {
  score: 54, raw_score: 70, class: "neutral", class_text: "Neutral", class_reason: "r",
  components: [{ key: "technical", label: "Technical setup", value: 72, weight: 18, contribution: 15.1, detail: "uptrend", topic: "score_technical" }],
  missing_components: ["Relative valuation"], completeness: 0.85, extension_flags: ["RSI 82 > 75", "+35% in 20 days"], risk_flags: [],
  disclaimer: "not a probability",
};

describe("Gauge", () => {
  it("renders the value and marks unavailable data", () => {
    const { rerender } = render(<Gauge value={63.4} label="AI Opportunity Score" />);
    expect(screen.getByRole("img")).toHaveAttribute("aria-label", "AI Opportunity Score: 63 of 100");
    rerender(<Gauge value={null} label="Valuation" />);
    expect(screen.getByRole("img")).toHaveAttribute("aria-label", "Valuation: unavailable of 100");
  });
});

describe("ScoreBreakdown", () => {
  it("shows contributions, the extension penalty and missing inputs", () => {
    render(<ScoreBreakdown ev={ev} symbol="TEST" />);
    expect(screen.getByText("Technical setup")).toBeInTheDocument();
    expect(screen.getByText(/w18 · \+15.1/)).toBeInTheDocument();
    expect(screen.getByText(/Extension penalty \(−16\)/)).toHaveTextContent("a rising price alone is not a reason to buy");
    expect(screen.getByText(/Not available/)).toHaveTextContent("Relative valuation");
  });
});

describe("ClassBadge", () => {
  it("labels classes", () => {
    render(<><ClassBadge cls="strong" text="Strong opportunity" /><ClassBadge cls={null} /></>);
    expect(screen.getByText("Strong opportunity")).toBeInTheDocument();
    expect(screen.getByText("not assessed")).toBeInTheDocument();
  });
});

describe("InterpretationBox", () => {
  it("states conflicts explicitly", () => {
    const it_: Interpretation = { label: "neutral", net: 0, bullish_weight: 1.2, bearish_weight: 1.1, summary: "Mixed.", conflict: "Conflicting signals: A vs B",
      bullish: ["A"], bearish: ["B"], method: "weights" };
    render(<InterpretationBox it={it_} />);
    expect(screen.getByText("Neutral")).toBeInTheDocument();
    expect(screen.getByText(/Conflicting signals: A vs B/)).toBeInTheDocument();
  });
});

describe("PatternTable", () => {
  const p: PatternItem = { id: "dt-1", type: "double_top", name: "Double Top", category: "chart", bias: "bearish", status: "awaiting_confirmation",
    timeframe: "1d", t: 1, detected_at: "2026-12-10T14:30:00+00:00", t_start: 0, bars_ago: 2, confidence: 66, price: 100,
    levels: [{ label: "neckline", price: 95.5 }], invalidation: 104, explanation: "two peaks", confirmation: "Needs a close below 95.50", basis: "observed", topic: "double_top" };
  it("shows all pattern fields and selects rows", async () => {
    const onSelect = vi.fn();
    render(<PatternTable items={[p]} onSelect={onSelect} />);
    expect(screen.getByText("Double Top")).toBeInTheDocument();
    expect(screen.getByText("awaiting confirmation")).toBeInTheDocument();
    expect(screen.getByText(/neckline: 95.5/)).toBeInTheDocument();
    expect(screen.getByText("Needs a close below 95.50")).toBeInTheDocument();
    await userEvent.click(screen.getByText("bearish"));
    expect(onSelect).toHaveBeenCalledWith(p);
  });
  it("treats no patterns as a valid result", () => {
    render(<PatternTable items={[]} />);
    expect(screen.getByText(/No patterns detected/)).toBeInTheDocument();
  });
});

describe("ValuationPanel", () => {
  it("does not invent a valuation when data is missing", () => {
    render(<ValuationPanel v={{ available: false, reason: "no SEC data" } as Valuation} />);
    expect(screen.getByText(/Relative valuation unavailable: no SEC data/)).toBeInTheDocument();
  });
  it("shows metrics versus history and sector", () => {
    const v: Valuation = { available: true, symbol: "TEST", score: 85, label: "relatively_expensive", label_text: "Relatively expensive",
      metrics: { pe: { label: "P/E (TTM)", current: 30, history_points: 100, status: "ok", percentile: 90, expensiveness: 90, median: 22, p20: 18, p80: 27, since: "2017-01-31", sector_median: 20, sector_n: 5, vs_sector: 0.5, topic: "valuation_pe" },
        pb: { label: "P/B", current: null, history_points: 0, status: "unavailable", reason: "no equity data", topic: "valuation_pb" } },
      explanation: ["TEST scores 85/100"], justification: [], fundamental_risks: [], forward_pe: { available: false, reason: "no estimates" }, chart: [], method: "m", sources: {} };
    render(<ValuationPanel v={v} />);
    expect(screen.getByText("Relatively expensive")).toBeInTheDocument();
    expect(screen.getByText("30.0")).toBeInTheDocument();
    expect(screen.getByText("20.0 (n=5)")).toBeInTheDocument();
    expect(screen.getByText("no equity data")).toBeInTheDocument();
    expect(screen.getByText(/never makes a stock “cheap”/)).toBeInTheDocument();
  });
});

describe("ExplainButton sections", () => {
  it("shows why, stock context and limitations; calculation in advanced mode", async () => {
    vi.spyOn(globalThis, "fetch").mockResolvedValue(new Response(JSON.stringify({ title: "Double Top", simple: "s", professional: "p", how: "how text", why: "why text", limits: "limit text" }), { status: 200 }));
    render(<ExplainButton topic="double_top" context="AAPL neckline at 95" />);
    await userEvent.click(screen.getByRole("button", { name: "Explain double_top" }));
    expect(await screen.findByText("why text")).toBeInTheDocument();
    expect(screen.getByText("AAPL neckline at 95")).toBeInTheDocument();
    expect(screen.getByText("limit text")).toBeInTheDocument();
    expect(screen.queryByText("how text")).toBeNull();
    await userEvent.click(screen.getByText(/Professional detail/));
    expect(screen.getByText("how text")).toBeInTheDocument();
  });
});
