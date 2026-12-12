"use client";

import clsx from "clsx";
import Link from "next/link";
import { useMemo, useState } from "react";
import CandleChart from "@/components/CandleChart";
import { Gauge } from "@/components/intel";
import { TacticAction } from "@/components/tactics";
import { Empty, Panel, Pill, Segmented } from "@/components/ui";
import { fmtFrac, fmtNum, fmtPrice } from "@/lib/format";
import type { Bar } from "@/lib/types";

export interface VerdictPoint { factor: string; score: number; explanation: string; direction: string }
export interface Verdict {
  label: string; text: string; score: number; points: VerdictPoint[]; for: string[]; against: string[]; disclaimer: string;
  question: string; key_levels?: string[]; what_would_change?: string[]; caveat?: string;
}
export interface Zone { low: number; high: number; mid: number; touches?: number; type: string }
export interface Tech {
  price: number | null; as_of: string; timeframe: string; rsi14: number | null;
  macd: { line: number | null; signal: number | null; hist: number | null; hist_prev: number | null };
  sma: Record<string, number | null>; ema: Record<string, number | null>; atr14: number | null; rvol: number | null;
  change: Record<string, number | null>; trend: string; structure?: { trend?: string; explanation?: string };
  support?: Zone[]; resistance?: Zone[]; patterns?: { name: string; bias: string; status: string; confidence: number; explanation: string }[];
  candles?: { name: string; bias: string; explanation: string; bars_ago: number }[];
  interpretation?: { label?: string; summary?: string; net?: number; bullish?: string[]; bearish?: string[]; conflict?: string | null };
  liquidity?: { targets?: { above?: { price: number; label?: string }[]; below?: { price: number; label?: string }[] } | null; note: string };
  volume_profile?: { poc?: number; value_area_high?: number; value_area_low?: number; explanation?: string };
}
export interface NewsLite { headline: string; source: string; url: string; published_at: string; tone: string | null }
export interface OhlcPoint { t: number; o: number; h: number; l: number; c: number; v: number }
export interface TacticsMini { items: { strategy: string; timeframe: string; side: string; status: string; action: string; quality: number; evidence_quality: string }[] }

const LABEL_TONE: Record<string, "up" | "down" | "warn" | "accent" | "muted"> = {
  attractive: "up", attractive_high_risk: "warn", moderate: "accent", neutral_wait: "muted", unattractive: "down",
};

export function VerdictPanel({ v }: { v: Verdict }) {
  return (
    <Panel title={v.question} tip="A transparent, rules-based reading of measured data: each factor scores -2..+2. Not a forecast.">
      <div className="flex flex-wrap items-start gap-4">
        <Gauge value={v.score} label="Evidence score" sub="0 = all negative · 100 = all positive" size={130} />
        <div className="min-w-[260px] flex-1 space-y-2">
          <div className="flex items-center gap-2"><Pill tone={LABEL_TONE[v.label] ?? "muted"}>{v.text}</Pill></div>
          <div className="grid gap-2 sm:grid-cols-2">
            <div><h4 className="text-[10px] font-semibold uppercase tracking-wider text-up">Supporting</h4>
              <ul className="space-y-0.5 text-xs">{v.for.length ? v.for.map((x, i) => <li key={i}>+ {x}</li>) : <li className="text-muted">None</li>}</ul></div>
            <div><h4 className="text-[10px] font-semibold uppercase tracking-wider text-down">Against</h4>
              <ul className="space-y-0.5 text-xs">{v.against.length ? v.against.map((x, i) => <li key={i}>− {x}</li>) : <li className="text-muted">None</li>}</ul></div>
          </div>
          {v.key_levels && v.key_levels.length > 0 && <p className="text-xs">Key levels: {v.key_levels.join(" · ")}</p>}
          {v.what_would_change && <p className="text-xs text-muted">What would change the view: {v.what_would_change.join(" ")}</p>}
          {v.caveat && <p className="text-xs text-warn">{v.caveat}</p>}
          <p className="text-[10px] text-muted">{v.disclaimer}</p>
        </div>
      </div>
      <details className="mt-2 text-xs"><summary className="cursor-pointer text-muted">All factors</summary>
        <table className="mt-1 w-full"><tbody>{v.points.map((p) => (
          <tr key={p.factor} className="border-t border-line/40"><td className="py-0.5 pr-2">{p.factor}</td>
            <td className={clsx("num w-10 text-center", p.score > 0 ? "text-up" : p.score < 0 ? "text-down" : "text-muted")}>{p.score > 0 ? `+${p.score}` : p.score}</td>
            <td className="text-muted">{p.explanation}</td></tr>))}</tbody></table>
      </details>
    </Panel>
  );
}

export function TechPanel({ t, title }: { t: Tech; title: string }) {
  const above = (k: string) => t.price !== null && t.sma[k] ? t.price > (t.sma[k] as number) : null;
  return (
    <Panel title={title} right={<span className="text-[10px] text-muted">last bar {t.as_of.slice(0, 16).replace("T", " ")}</span>}>
      <div className="grid grid-cols-2 gap-x-4 gap-y-1 text-xs sm:grid-cols-4">
        <div><span className="text-muted">Trend</span><div className={t.trend === "uptrend" ? "text-up" : t.trend === "downtrend" ? "text-down" : ""}>{t.trend}</div></div>
        <div><span className="text-muted">RSI14</span><div className="num">{fmtNum(t.rsi14, 1)}</div></div>
        <div><span className="text-muted">MACD hist</span><div className={clsx("num", (t.macd.hist ?? 0) > 0 ? "text-up" : "text-down")}>{fmtNum(t.macd.hist, 3)}</div></div>
        <div><span className="text-muted">Rel. volume</span><div className="num">{t.rvol ? `${t.rvol.toFixed(2)}x` : "—"}</div></div>
        {["20", "50", "200"].map((k) => (
          <div key={k}><span className="text-muted">SMA{k}</span><div className="num">{fmtPrice(t.sma[k])} <span className={above(k) ? "text-up" : "text-down"}>{above(k) === null ? "" : above(k) ? "▲" : "▼"}</span></div></div>
        ))}
        <div><span className="text-muted">ATR14</span><div className="num">{fmtPrice(t.atr14)}</div></div>
        {Object.entries(t.change).map(([k, v]) => <div key={k}><span className="text-muted">{k}-bar change</span><div className={clsx("num", (v ?? 0) >= 0 ? "text-up" : "text-down")}>{fmtFrac(v, 1)}</div></div>)}
      </div>
      {t.structure?.explanation && <p className="mt-2 text-xs"><span className="text-muted">Market structure:</span> {t.structure.explanation}</p>}
      {t.interpretation?.label && <p className="mt-1 text-xs"><span className="text-muted">Chart reading:</span> {t.interpretation.label}. {t.interpretation.summary}</p>}
      <div className="mt-2 grid gap-2 sm:grid-cols-2 text-xs">
        <div><span className="text-muted">Support</span>{t.support?.length ? <ul>{t.support.map((z, i) => <li key={i} className="num text-up">{fmtPrice(z.low)} – {fmtPrice(z.high)} {z.touches ? <span className="text-muted">({z.touches} touches)</span> : null}</li>)}</ul> : <div className="text-muted">none nearby</div>}</div>
        <div><span className="text-muted">Resistance</span>{t.resistance?.length ? <ul>{t.resistance.map((z, i) => <li key={i} className="num text-down">{fmtPrice(z.low)} – {fmtPrice(z.high)} {z.touches ? <span className="text-muted">({z.touches} touches)</span> : null}</li>)}</ul> : <div className="text-muted">none nearby</div>}</div>
      </div>
      {t.patterns && t.patterns.length > 0 && (
        <div className="mt-2 text-xs"><span className="text-muted">Patterns:</span>{" "}
          {t.patterns.slice(0, 6).map((p) => <Pill key={p.name} tone={p.bias === "bullish" ? "up" : p.bias === "bearish" ? "down" : "muted"} title={p.explanation}>{p.name} · {p.status}</Pill>)}
        </div>
      )}
      {t.candles && t.candles.length > 0 && <p className="mt-1 text-xs"><span className="text-muted">Recent candles:</span> {t.candles.map((c) => `${c.name} (${c.bars_ago} bars ago)`).join(", ")}</p>}
      {t.volume_profile?.poc && <p className="mt-1 text-xs"><span className="text-muted">Volume profile:</span> point of control {fmtPrice(t.volume_profile.poc)}, value area {fmtPrice(t.volume_profile.value_area_low)} – {fmtPrice(t.volume_profile.value_area_high)}</p>}
      {t.liquidity && <p className="mt-1 text-[11px] text-muted">{t.liquidity.note}</p>}
    </Panel>
  );
}

export function HistoryChart({ history, bias }: { history: Record<string, OhlcPoint[]>; bias?: "bullish" | "bearish" | null }) {
  const tfs = Object.keys(history).filter((k) => history[k]?.length);
  const [tf, setTf] = useState(tfs.includes("1d") ? "1d" : tfs[0]);
  const bars: Bar[] = useMemo(() => (history[tf] ?? []).map((b) => ({ t: b.t, o: b.o, h: b.h, l: b.l, c: b.c, v: b.v })), [history, tf]);
  if (!tfs.length) return <Empty>No price history.</Empty>;
  return (
    <Panel title="Price history" right={<Segmented label="Timeframe" value={tf} onChange={setTf} options={tfs} />}>
      <CandleChart bars={bars} height={360} patternBias={bias} />
    </Panel>
  );
}

export function NewsList({ items, title = "News" }: { items: NewsLite[]; title?: string }) {
  return (
    <Panel title={title} tip="Headlines from the app's news feeds with their original source and time. Tone is a lexicon estimate.">
      {items.length === 0 ? <Empty>No recent headlines in the news database.</Empty> : (
        <ul className="space-y-1 text-xs">
          {items.map((n) => (
            <li key={n.url} className="flex gap-2">
              <span className={clsx("w-2 shrink-0", n.tone === "positive" ? "text-up" : n.tone === "negative" ? "text-down" : "text-muted")}>●</span>
              <span><a href={n.url} target="_blank" rel="noopener noreferrer" className="hover:underline">{n.headline}</a>
                <span className="block text-[10px] text-muted">{n.source} · {new Date(n.published_at).toLocaleString()}</span></span>
            </li>
          ))}
        </ul>
      )}
    </Panel>
  );
}

export function TacticsMiniPanel({ t, asset }: { t: TacticsMini; asset: string }) {
  return (
    <Panel title="Tested tactics on this market" right={<Link href="/tactics" className="text-[11px] text-accent hover:underline">All tactics →</Link>}>
      {t.items.length === 0 ? <Empty>No strategy is currently waiting for confirmation or confirmed on {asset}.</Empty> : (
        <table className="w-full text-xs"><tbody>{t.items.map((x, i) => (
          <tr key={i} className="border-t border-line/40"><td className="py-0.5">{x.strategy}</td><td>{x.timeframe}</td><td>{x.side}</td>
            <td><TacticAction action={x.action} /></td><td className="num">{x.quality?.toFixed(0)}</td>
            <td><Pill tone={x.evidence_quality === "positive" ? "up" : x.evidence_quality === "negative" ? "down" : "muted"}>{x.evidence_quality} evidence</Pill></td></tr>
        ))}</tbody></table>
      )}
    </Panel>
  );
}

export const biasOf = (t?: Tech | null): "bullish" | "bearish" | null => {
  const n = t?.interpretation?.net;
  return n === undefined || n === null ? null : n > 0.2 ? "bullish" : n < -0.2 ? "bearish" : null;
};
