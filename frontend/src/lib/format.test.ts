import { describe, expect, it } from "vitest";
import { fmtAgo, fmtCompact, fmtNum, fmtPct, fmtPrice, fmtProb, fmtUsd, nextUtcHour, signClass } from "./format";

describe("formatters", () => {
  it("render missing values as an em dash, never as 0", () => {
    for (const f of [fmtNum, fmtPrice, fmtPct, fmtProb, fmtCompact, fmtUsd]) {
      expect(f(null)).toBe("—");
      expect(f(undefined)).toBe("—");
      expect(f(Number.NaN)).toBe("—");
    }
    expect(fmtAgo(null)).toBe("—");
  });

  it("formats prices with magnitude-appropriate precision", () => {
    expect(fmtPrice(97123.456)).toBe("97,123.46");
    expect(fmtPrice(0.12345)).toBe("0.1235");
    expect(fmtPrice(0.000123456)).toBe("0.000123");
  });

  it("signs percentages and probabilities", () => {
    expect(fmtPct(1.234)).toBe("+1.23%");
    expect(fmtPct(-1.234)).toBe("-1.23%");
    expect(fmtPct(0)).toBe("0.00%");
    expect(fmtProb(0.5734)).toBe("57.3%");
  });

  it("describes age relative to now", () => {
    const now = Date.parse("2026-01-01T12:00:00Z");
    expect(fmtAgo(now - 5_000, now)).toBe("5s ago");
    expect(fmtAgo(now - 5 * 60_000, now)).toBe("5m ago");
    expect(fmtAgo(now - 3 * 3_600_000, now)).toBe("3h ago");
    expect(fmtAgo(now - 2 * 86_400_000, now)).toBe("2d ago");
    expect(fmtAgo(now + 10_000, now)).toBe("0s ago"); // clock skew never shows negative ages
  });

  it("colours by sign", () => {
    expect(signClass(1)).toBe("text-up");
    expect(signClass(-1)).toBe("text-down");
    expect(signClass(0)).toBe("text-muted");
    expect(signClass(null)).toBe("text-muted");
  });

  // Regression: the paper-trading form defaulted to a past/local hour instead of the next UTC hour boundary.
  it("nextUtcHour returns the next full UTC hour", () => {
    expect(nextUtcHour(new Date("2026-03-01T10:15:30Z"))).toBe("2026-03-01T11:00");
    expect(nextUtcHour(new Date("2026-03-01T23:59:59Z"))).toBe("2026-03-02T00:00");
    expect(nextUtcHour(new Date("2026-03-01T10:00:00Z"))).toBe("2026-03-01T11:00");
  });
});
