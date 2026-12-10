import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { fmtFrac } from "@/lib/format";
import { ActionBadge, ExplainButton, KindTag, MarketStateBadge, OrderStatus } from "./trading";

afterEach(() => vi.restoreAllMocks());

describe("ActionBadge", () => {
  it.each(["BUY", "SELL", "HOLD", "SKIP", "CLOSED", "REJECTED"])("shows %s", (a) => {
    render(<ActionBadge action={a.toLowerCase()} />);
    expect(screen.getByTestId("action-badge")).toHaveTextContent(a);
  });
});

describe("OrderStatus", () => {
  it("marks only filled orders as filled", () => {
    const { rerender } = render(<OrderStatus status="submitted" />);
    expect(screen.getByText("submitted")).toBeInTheDocument();
    expect(screen.queryByText(/filled/)).toBeNull();
    rerender(<OrderStatus status="filled" />);
    expect(screen.getByText(/✓ filled/)).toHaveAttribute("title", expect.stringContaining("confirmed"));
  });
});

describe("MarketStateBadge / KindTag", () => {
  it("labels sessions", () => {
    render(<><MarketStateBadge state="closed" /><MarketStateBadge state="pre" /><KindTag kind="estimate" /></>);
    expect(screen.getByText("Market closed")).toBeInTheDocument();
    expect(screen.getByText("Pre-market")).toBeInTheDocument();
    expect(screen.getByText("estimate")).toBeInTheDocument();
  });
});

describe("ExplainButton", () => {
  it("loads the explanation and toggles to the professional version", async () => {
    vi.spyOn(globalThis, "fetch").mockResolvedValue(new Response(JSON.stringify({ title: "RSI", simple: "simple text", professional: "pro text" }), { status: 200 }));
    render(<ExplainButton topic="rsi" />);
    await userEvent.click(screen.getByRole("button", { name: "Explain rsi" }));
    expect(await screen.findByText("simple text")).toBeInTheDocument();
    await userEvent.click(screen.getByText(/Professional detail/));
    expect(screen.getByText("pro text")).toBeInTheDocument();
  });
  it("shows an error instead of inventing text", async () => {
    vi.spyOn(globalThis, "fetch").mockResolvedValue(new Response(JSON.stringify({ detail: "no explanation" }), { status: 404 }));
    render(<ExplainButton topic="zzz" />);
    await userEvent.click(screen.getByRole("button", { name: "Explain zzz" }));
    expect(await screen.findByText("no explanation")).toBeInTheDocument();
  });
});

describe("fmtFrac", () => {
  it("formats fractions as signed percentages", () => {
    expect(fmtFrac(0.0123)).toBe("+1.23%");
    expect(fmtFrac(-0.5, 0)).toBe("-50%");
    expect(fmtFrac(0.2, 0, false)).toBe("20%");
    expect(fmtFrac(null)).toBe("—");
  });
});
