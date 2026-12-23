import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import type { Consensus, SkillInfo } from "@/lib/skills11Types";
import { ConsensusBox, conclusionTone, RankingList, SkillCard } from "./skills11";

const C: Consensus = {
  horizon: "long", score: 30, score_note: "0-100 opportunity QUALITY score - not a probability.", classification: "avoid",
  classification_label: "Avoid / high risk", conclusion: "wait", conclusion_label: "WAIT", conclusion_meaning: "More confirmation is required.",
  coverage: 0.9, families: { fundamentals: 0.5, risk: -0.8 }, supporting_families: ["fundamentals"], against_families: ["risk"],
  supporting: [{ skill: "Earnings Analyst", key: "analyst", family: "fundamentals", summary: "Revenue up" }],
  contradicting: [], neutral: [], context_only: [], critical: [{ skill: "Risk Manager", reason: "Financial distress" }],
  timing_block: false, missing: ["expense ratio"], why: ["Critical risk: Risk Manager - Financial distress"],
  held_in_paper: false, prior_thesis: false, disclaimer: "Educational research conclusion.",
};

describe("11SKILL UI", () => {
  it("shows a critical veto and never presents the score as a probability", () => {
    render(<ConsensusBox c={C} />);
    expect(screen.getByRole("alert")).toHaveTextContent("Financial distress");
    expect(screen.getByText(/not a probability/)).toBeInTheDocument();
    expect(screen.getByText("Avoid / high risk")).toBeInTheDocument();
  });

  it("shows the honest empty-ranking message", () => {
    render(<RankingList r={{ title: "Best ETF candidates", items: [], message: "NO SUFFICIENTLY STRONG OPPORTUNITIES IDENTIFIED." }} onPick={vi.fn()} />);
    expect(screen.getByTestId("no-opportunities")).toHaveTextContent("NO SUFFICIENTLY STRONG OPPORTUNITIES IDENTIFIED.");
  });

  it("expands the beginner explanation of a skill", () => {
    const info: SkillInfo = { key: "broker", name: "Order Executor", origin: "trader-broker", file: "f", analyzes: "Tickets.", beginner: "Shows a ticket.",
      data: "d", method: "m", strengths: "s", limitations: "Never sends an order.", qti_adaptation: "Preview only.", family: "execution",
      weight: { day: 0, long: 0 }, gate: false };
    render(<SkillCard info={info} />);
    expect(screen.getByText("does not vote")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /How does it work/ }));
    expect(screen.getByText("Never sends an order.")).toBeInTheDocument();
  });

  it("colours conclusions", () => {
    expect(conclusionTone("BUY CANDIDATE")).toBe("up");
    expect(conclusionTone("SELL / REDUCE RESEARCH ALERT")).toBe("down");
    expect(conclusionTone("WAIT")).toBe("warn");
  });
});
