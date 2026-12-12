/** RSI (Wilder) and simple, causal readings of it: zone, trend, divergences, agreement with the chart reading. */

export function rsi(closes: number[], period = 14): (number | null)[] {
  const out: (number | null)[] = closes.map(() => null);
  if (closes.length <= period) return out;
  let gain = 0;
  let loss = 0;
  for (let i = 1; i <= period; i++) {
    const d = closes[i] - closes[i - 1];
    if (d >= 0) gain += d;
    else loss -= d;
  }
  gain /= period;
  loss /= period;
  out[period] = loss === 0 ? 100 : 100 - 100 / (1 + gain / loss);
  for (let i = period + 1; i < closes.length; i++) {
    const d = closes[i] - closes[i - 1];
    gain = (gain * (period - 1) + Math.max(d, 0)) / period;
    loss = (loss * (period - 1) + Math.max(-d, 0)) / period;
    out[i] = loss === 0 ? 100 : 100 - 100 / (1 + gain / loss);
  }
  return out;
}

export interface Divergence { kind: "bullish" | "bearish"; t1: number; t2: number; price1: number; price2: number; rsi1: number; rsi2: number }

/** Confirmed pivots (k bars each side) only, so nothing depends on bars after the last confirmed pivot. */
function pivots(vals: number[], k: number, high: boolean): number[] {
  const out: number[] = [];
  for (let i = k; i < vals.length - k; i++) {
    let ok = true;
    for (let j = i - k; j <= i + k && ok; j++) {
      if (j === i) continue;
      if (high ? vals[j] > vals[i] : vals[j] < vals[i]) ok = false;
    }
    if (ok) out.push(i);
  }
  return out;
}

export function divergences(t: number[], highs: number[], lows: number[], r: (number | null)[], k = 3, lookback = 120): Divergence[] {
  const out: Divergence[] = [];
  const start = Math.max(0, t.length - lookback);
  const sliceIdx = (arr: number[]) => arr.filter((i) => i >= start && r[i] !== null);
  const lowP = sliceIdx(pivots(lows, k, false));
  const highP = sliceIdx(pivots(highs, k, true));
  for (let a = 1; a < lowP.length; a++) {
    const i = lowP[a - 1];
    const j = lowP[a];
    if (j - i < 5 || j - i > 60) continue;
    if (lows[j] < lows[i] && (r[j] as number) > (r[i] as number) + 1) {
      out.push({ kind: "bullish", t1: t[i], t2: t[j], price1: lows[i], price2: lows[j], rsi1: r[i] as number, rsi2: r[j] as number });
    }
  }
  for (let a = 1; a < highP.length; a++) {
    const i = highP[a - 1];
    const j = highP[a];
    if (j - i < 5 || j - i > 60) continue;
    if (highs[j] > highs[i] && (r[j] as number) < (r[i] as number) - 1) {
      out.push({ kind: "bearish", t1: t[i], t2: t[j], price1: highs[i], price2: highs[j], rsi1: r[i] as number, rsi2: r[j] as number });
    }
  }
  return out.sort((x, y) => x.t2 - y.t2);
}

export interface RsiReading {
  value: number | null; zone: "overbought" | "oversold" | "neutral" | "unknown"; trend: "rising" | "falling" | "flat" | "unknown";
  divergence: Divergence | null; agreement: string; text: string;
}

export function readRsi(r: (number | null)[], divs: Divergence[], patternBias?: "bullish" | "bearish" | null, lastT?: number, barSec = 86400): RsiReading {
  const vals = r.filter((v): v is number => v !== null);
  const value = vals.length ? vals[vals.length - 1] : null;
  const prev = vals.length > 5 ? vals[vals.length - 6] : null;
  const zone = value === null ? "unknown" : value >= 70 ? "overbought" : value <= 30 ? "oversold" : "neutral";
  const trend = value === null || prev === null ? "unknown" : value - prev > 3 ? "rising" : prev - value > 3 ? "falling" : "flat";
  const recent = divs.filter((d) => lastT === undefined || lastT - d.t2 <= barSec * 15);
  const divergence = recent.length ? recent[recent.length - 1] : null;
  const momentumBias = value === null ? null : value > 55 && trend !== "falling" ? "bullish" : value < 45 && trend !== "rising" ? "bearish" : null;
  let agreement = "No chart pattern reading to compare with.";
  if (patternBias) {
    if (divergence && divergence.kind !== patternBias) agreement = `RSI contradicts the ${patternBias} chart reading: recent ${divergence.kind} divergence.`;
    else if (momentumBias === patternBias) agreement = `RSI confirms the ${patternBias} chart reading (momentum in the same direction).`;
    else if (momentumBias && momentumBias !== patternBias) agreement = `RSI contradicts the ${patternBias} chart reading (momentum is ${momentumBias}).`;
    else agreement = `RSI is neutral relative to the ${patternBias} chart reading.`;
  }
  const zoneText = zone === "overbought" ? "above 70 (overbought zone - in strong trends RSI can stay here for a long time)"
    : zone === "oversold" ? "below 30 (oversold zone - not a buy signal on its own)" : zone === "neutral" ? "between 30 and 70" : "unavailable";
  const text = value === null ? "Not enough bars for RSI." :
    `RSI ${value.toFixed(1)} is ${zoneText}; ${trend === "unknown" ? "" : `trend over 5 bars: ${trend}`}.` +
    (divergence ? ` Recent ${divergence.kind} divergence (price ${divergence.kind === "bullish" ? "lower low" : "higher high"}, RSI ${divergence.kind === "bullish" ? "higher low" : "lower high"}).` : "");
  return { value, zone, trend, divergence, agreement, text };
}
