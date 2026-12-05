import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { ApiError } from "@/lib/api";
import { corrColor } from "./research";
import { ErrorBox, Freshness, QualityBadge, Segmented, SimTag } from "./ui";

describe("QualityBadge", () => {
  it.each(["live", "delayed", "historical", "cached", "simulated", "unavailable"])("labels %s data explicitly", (q) => {
    render(<QualityBadge q={q} />);
    expect(screen.getByTestId("quality-badge")).toHaveTextContent(q);
  });
  it("treats a missing quality as unavailable, never live", () => {
    render(<QualityBadge q={undefined} />);
    expect(screen.getByTestId("quality-badge")).toHaveTextContent("unavailable");
  });
});

describe("Freshness", () => {
  it("flags old data as STALE", () => {
    render(<Freshness at={Date.now() - 600_000} budgetS={60} />);
    expect(screen.getByTestId("freshness")).toHaveTextContent(/STALE/);
  });
  it("flags data as stale when the last refresh failed even if recent", () => {
    render(<Freshness at={Date.now()} stale budgetS={60} />);
    expect(screen.getByTestId("freshness")).toHaveTextContent(/STALE/);
  });
  it("does not flag fresh data", () => {
    render(<Freshness at={Date.now() - 1000} budgetS={60} />);
    expect(screen.getByTestId("freshness")).not.toHaveTextContent(/STALE/);
  });
});

describe("ErrorBox", () => {
  it("distinguishes offline backend from missing data and supports retry", async () => {
    const retry = vi.fn();
    const { rerender } = render(<ErrorBox error={new ApiError(0, "Backend unreachable")} onRetry={retry} />);
    expect(screen.getByRole("alert")).toHaveTextContent("Backend offline");
    await userEvent.click(screen.getByRole("button", { name: "Retry" }));
    expect(retry).toHaveBeenCalledOnce();
    rerender(<ErrorBox error={new ApiError(503, "no provider")} />);
    expect(screen.getByRole("alert")).toHaveTextContent("Data unavailable");
    rerender(<ErrorBox error={new ApiError(409, "train first")} />);
    expect(screen.getByRole("alert")).toHaveTextContent("Not ready");
  });
  it("renders nothing without an error", () => {
    const { container } = render(<ErrorBox error={undefined} />);
    expect(container).toBeEmptyDOMElement();
  });
});

describe("Segmented", () => {
  it("is an accessible radio group that reports selection", async () => {
    const onChange = vi.fn();
    render(<Segmented value="1h" options={["5m", "1h", "1d"] as const} onChange={onChange} label="Interval" />);
    expect(screen.getByRole("radiogroup", { name: "Interval" })).toBeInTheDocument();
    expect(screen.getByRole("radio", { name: "1h" })).toHaveAttribute("aria-checked", "true");
    await userEvent.click(screen.getByRole("radio", { name: "1d" }));
    expect(onChange).toHaveBeenCalledWith("1d");
  });
});

describe("SimTag", () => {
  it("always marks simulated content", () => {
    render(<SimTag />);
    expect(screen.getByText("Simulated")).toHaveAttribute("title", expect.stringMatching(/No real money/));
  });
});

describe("corrColor", () => {
  it("is transparent for missing values and uses up/down by sign", () => {
    expect(corrColor(null)).toBe("transparent");
    expect(corrColor(0.8)).toContain("var(--up)");
    expect(corrColor(-0.8)).toContain("var(--down)");
  });
});
