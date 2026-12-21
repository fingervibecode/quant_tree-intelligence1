import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import type { ConvItem } from "@/lib/researchTypes";
import { ConvictionCard } from "./conviction";
import { Checklist, HorizonBadge, NoTrade, ProbabilityBox, ScoreBar } from "./researchUi";

describe("research UI", () => {
  it("labels every horizon", () => {
    const { rerender } = render(<HorizonBadge h="day_trading" />);
    expect(screen.getByTestId("horizon-badge")).toHaveTextContent("DAY TRADING");
    rerender(<HorizonBadge h="long_term" />);
    expect(screen.getByTestId("horizon-badge")).toHaveTextContent("LONG-TERM");
    rerender(<HorizonBadge h="swing" />);
    expect(screen.getByTestId("horizon-badge")).toHaveTextContent("SHORT-TERM SWING");
  });

  it("never shows a percentage without enough data", () => {
    render(<ProbabilityBox p={{ available: false, text: "INSUFFICIENT HISTORICAL DATA TO ESTIMATE PROBABILITY.", reason: "Only 12 observations" }} />);
    const box = screen.getByTestId("probability-box");
    expect(box).toHaveTextContent("INSUFFICIENT HISTORICAL DATA TO ESTIMATE PROBABILITY.");
    expect(box.textContent).not.toMatch(/\d+(\.\d+)?%/);
  });

  it("shows probability with confidence interval and sample size", () => {
    render(<ProbabilityBox p={{ available: true, probability: 0.413, ci95: [0.389, 0.437], observations: 1619, source: "v2 hold-out" }} />);
    const box = screen.getByTestId("probability-box");
    expect(box).toHaveTextContent("41.3%");
    expect(box).toHaveTextContent("n = 1619");
    expect(box).toHaveTextContent("95% CI");
  });

  it("renders checklist states", () => {
    render(<Checklist checks={[{ key: "a", label: "Trend", passed: true }, { key: "b", label: "Volume", passed: false }, { key: "c", label: "Spread", passed: null }]} />);
    expect(screen.getByLabelText("passed")).toBeInTheDocument();
    expect(screen.getByLabelText("failed")).toBeInTheDocument();
    expect(screen.getByLabelText("unknown")).toBeInTheDocument();
  });

  it("no-trade banner and score bar", () => {
    render(<><NoTrade text="NO HIGH-CONVICTION OPPORTUNITY CURRENTLY IDENTIFIED." /><ScoreBar score={null} label="health" /></>);
    expect(screen.getByTestId("no-trade")).toHaveTextContent("NO HIGH-CONVICTION OPPORTUNITY CURRENTLY IDENTIFIED.");
    expect(screen.getByLabelText("health n/a of 100")).toBeInTheDocument();
  });

  it("conviction card says the score is not a probability", () => {
    const x: ConvItem = {
      symbol: "ABC", company: "ABC Corp", horizon: "swing", price: 10,
      components: { technical: { label: "Technical setup", group: "technical", score: 70, why: "w" } },
      total: { score: 64, raw_score: 70, caps: ["Unfavourable market"], coverage: 0.9, supportive_groups: [], red_flags: [], high_conviction: false, label: "Interesting - needs confirmation", note: "Setup quality, not a probability of profit." },
      narrative: { why_interesting: ["a"], why_now: [], not_yet: ["market"], catalysts: [], risks: [], invalidation: [] },
      risk_reward: { price: 10, stop: 9, target: 12, rr: 2, basis: "" }, generated_at: "2026-12-18T00:00:00Z",
    };
    render(<ConvictionCard x={x} />);
    expect(screen.getByTestId("conviction-card")).toHaveTextContent("not a probability");
    expect(screen.getByText(/Score capped/)).toBeInTheDocument();
  });
});
