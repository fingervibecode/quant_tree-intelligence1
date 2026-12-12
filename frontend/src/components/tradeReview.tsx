"use client";

import clsx from "clsx";
import { useMemo, useState } from "react";
import CandleChart, { type MarkerDef, type Overlay, type PriceLineDef } from "@/components/CandleChart";
import { Empty, ErrorBox, LoadingBlock, Panel, Pill, SimTag } from "@/components/ui";
import type { Position } from "@/lib/agentTypes";
import { fmtFrac, fmtNum, fmtPrice, fmtTime, fmtUsd } from "@/lib/format";
import type { Bar } from "@/lib/types";
import { useApi } from "@/lib/useApi";

interface StateSnap {
  date: string; close: number; rsi14: number; rvol: number | null; sma20: number; sma50: number; sma200: number | null; atr: number; adx: number; trend: string;
  ext_atr: number | null; chart: { label: string; summary: string; bullish: string[]; bearish: string[] } | null;
}
export interface ReviewAnalysis {
  headline: string; outcome: string; r_multiple: number; gross_pnl: number; costs: number; net_pnl: number; mfe_r: number; mae_r: number; holding_days: number;
  entry_reason: string; exit_reason: string; signals_worked: string[]; signals_weak: string[]; at_entry: StateSnap; at_exit: StateSnap;
  market_entry: { spy_above_sma50?: boolean; spy_ret_20d?: number; vix?: number; vix_regime?: string }; market_exit: { spy_above_sma50?: boolean; spy_ret_20d?: number; vix?: number; vix_regime?: string };
  strategy_behaved_as_expected: string; risk_management: string; volume_confirmation: boolean; regime_changed: boolean; entry_premature: boolean; pattern_failed: boolean;
  lessons: string[]; mistakes: string[]; method: string;
}
interface Review { outcome: string; tags: string[]; analysis: ReviewAnalysis; created_at?: string }
interface TradeResp { position: Record<string, unknown>; review: Review | null; bars: { t: number; open: number; high: number; low: number; close: number; volume: number }[]; entry_t: number; exit_t: number | null; note: string }

function sma(v: number[], n: number): (number | null)[] {
  let s = 0;
  return v.map((x, i) => { s += x; if (i >= n) s -= v[i - n]; return i >= n - 1 ? s / n : null; });
}

export function TradeCard({ p, review, onOpen }: { p: Position; review?: Review; onOpen: () => void }) {
  const closed = p.status === "closed";
  const costs = (p.entry_fee ?? 0) + (p.exit_fee ?? 0);
  const net = closed ? p.realized_pnl : p.unrealized_pnl;
  const gross = closed && net !== null ? net + costs : null;
  const win = closed && (net ?? 0) > 0;
  return (
    <article className="rounded-md border border-line bg-panel p-3" data-testid="trade-card">
      <header className="flex items-start justify-between gap-2">
        <div>
          <div className="flex items-center gap-2"><span className="font-semibold">{p.symbol}</span><span className="text-xs text-muted">{p.name}</span></div>
          <div className="text-[11px] text-muted">{p.side} · {fmtNum(p.quantity, 0)} shares · simulated</div>
        </div>
        {closed ? <Pill tone={win ? "up" : "down"}>{win ? "WIN" : "LOSS"}</Pill> : <Pill tone="accent">OPEN</Pill>}
      </header>
      <div className="mt-2 grid grid-cols-2 gap-x-4 gap-y-0.5 text-xs">
        <div className="flex justify-between"><span className="text-muted">Entry</span><span className="num">{fmtPrice(p.entry_price)}</span></div>
        <div className="flex justify-between"><span className="text-muted">Exit</span><span className="num">{closed ? fmtPrice(p.exit_price) : "—"}</span></div>
        <div className="flex justify-between"><span className="text-muted">Opened</span><span>{fmtTime(p.opened_at)}</span></div>
        <div className="flex justify-between"><span className="text-muted">Closed</span><span>{closed ? fmtTime(p.closed_at) : "—"}</span></div>
        <div className="flex justify-between"><span className="text-muted">Stop-loss</span><span className="num text-down">{fmtPrice(p.initial_stop)}</span></div>
        <div className="flex justify-between"><span className="text-muted">Take-profit</span><span className="num text-up">{fmtPrice(p.take_profit)}</span></div>
        <div className="flex justify-between"><span className="text-muted">Gross P&amp;L</span><span className={clsx("num", (gross ?? 0) >= 0 ? "text-up" : "text-down")}>{gross === null ? "—" : fmtUsd(gross)}</span></div>
        <div className="flex justify-between"><span className="text-muted">Costs</span><span className="num">{fmtUsd(costs)}</span></div>
        <div className="flex justify-between"><span className="text-muted">{closed ? "Net P&L" : "Unrealized (net of entry fee)"}</span><span className={clsx("num font-semibold", (net ?? 0) >= 0 ? "text-up" : "text-down")}>{fmtUsd(net)}</span></div>
        <div className="flex justify-between"><span className="text-muted">Strategy</span><span>AI agent multi-factor v1</span></div>
      </div>
      <p className="mt-2 line-clamp-2 text-[11px] text-muted" title={p.entry_reason}><b>Why entered:</b> {p.entry_reason}</p>
      {closed && p.exit_reason && <p className="line-clamp-2 text-[11px] text-muted" title={p.exit_reason}><b>Why exited:</b> {p.exit_reason}</p>}
      {review && <p className={clsx("mt-1 text-xs", review.outcome === "win" ? "text-up" : "text-down")}>AI review: {review.analysis.headline}</p>}
      <button type="button" onClick={onOpen} className="mt-2 text-[11px] text-accent hover:underline">{closed ? "Replay & post-trade analysis →" : "Chart since entry →"}</button>
    </article>
  );
}

export function TradeReplay({ id, onClose }: { id: number; onClose: () => void }) {
  const t = useApi<TradeResp>(`/learning/trade/${id}`, undefined, 60000);
  const view = useMemo(() => {
    if (!t.data) return null;
    const bars: Bar[] = t.data.bars.map((b) => ({ t: b.t, o: b.open, h: b.high, l: b.low, c: b.close, v: b.volume }));
    const closes = bars.map((b) => b.c);
    const overlays: Overlay[] = [{ name: "SMA20", values: sma(closes, 20), color: "#60a5fa" }, { name: "SMA50", values: sma(closes, 50), color: "#f59e0b" }];
    const p = t.data.position as Record<string, number | string | null>;
    const snap = (ts: number) => { let best = bars[0]?.t ?? ts; for (const b of bars) { if (b.t <= ts) best = b.t; else break; } return best; };
    const markers: MarkerDef[] = [{ t: snap(t.data.entry_t), position: "belowBar", color: "#22c55e", shape: "arrowUp", text: `entry ${fmtPrice(p.entry_price as number)}` }];
    if (t.data.exit_t) markers.push({ t: snap(t.data.exit_t), position: "aboveBar", color: "#ef4444", shape: "arrowDown", text: `exit ${fmtPrice(p.exit_price as number)}` });
    const lines: PriceLineDef[] = [
      { price: p.initial_stop as number, color: "#ef4444", title: "initial stop", dashed: true },
      { price: p.take_profit as number, color: "#22c55e", title: "target", dashed: true },
    ];
    return { bars, overlays, markers, lines };
  }, [t.data]);
  return (
    <Panel title={`Trade replay #${id}`} right={<><SimTag /><button type="button" onClick={onClose} className="text-xs text-accent hover:underline">close ✕</button></>}>
      {t.error && <ErrorBox error={t.error} onRetry={t.reload} />}
      {!t.data && !t.error && <LoadingBlock rows={6} />}
      {t.data && view && (
        <div className="space-y-3">
          <CandleChart bars={view.bars} overlays={view.overlays} markers={view.markers} priceLines={view.lines} height={340} />
          {t.data.review ? <ReviewView a={t.data.review.analysis} /> : <Empty>The post-trade analysis is created when the trade closes.</Empty>}
          <p className="text-[10px] text-muted">{t.data.note}</p>
        </div>
      )}
    </Panel>
  );
}

function ReviewView({ a }: { a: ReviewAnalysis }) {
  const row = (k: string, e: React.ReactNode, x: React.ReactNode) => (
    <tr className="border-t border-line/40"><td className="py-0.5 pr-2 text-muted">{k}</td><td className="num pr-2">{e}</td><td className="num">{x}</td></tr>
  );
  return (
    <div className="grid gap-3 lg:grid-cols-2">
      <div>
        <h3 className={clsx("text-sm font-semibold", a.outcome === "win" ? "text-up" : "text-down")}>{a.headline}</h3>
        <dl className="mt-2 grid grid-cols-2 gap-x-4 gap-y-0.5 text-xs">
          <dt className="text-muted">Result</dt><dd className="num">{a.r_multiple >= 0 ? "+" : ""}{a.r_multiple.toFixed(2)}R · net {fmtUsd(a.net_pnl)} (gross {fmtUsd(a.gross_pnl)}, costs {fmtUsd(a.costs)})</dd>
          <dt className="text-muted">Best open profit (MFE)</dt><dd className="num">{a.mfe_r.toFixed(2)}R</dd>
          <dt className="text-muted">Worst open loss (MAE)</dt><dd className="num">{a.mae_r.toFixed(2)}R</dd>
          <dt className="text-muted">Holding</dt><dd className="num">{a.holding_days} trading days</dd>
          <dt className="text-muted">Behaved as expected?</dt><dd>{a.strategy_behaved_as_expected}</dd>
          <dt className="text-muted">Volume confirmed?</dt><dd>{a.volume_confirmation ? "yes" : "no"}</dd>
          <dt className="text-muted">Regime changed?</dt><dd>{a.regime_changed ? "yes" : "no"}</dd>
          <dt className="text-muted">Entry premature?</dt><dd>{a.entry_premature ? "yes" : "no"}</dd>
          <dt className="text-muted">Pattern failed?</dt><dd>{a.pattern_failed ? "yes" : "no"}</dd>
        </dl>
        <p className="mt-2 text-xs">{a.risk_management}</p>
        {a.mistakes.length > 0 && <><h4 className="mt-2 text-[10px] font-semibold uppercase tracking-wider text-down">Why it lost</h4><ul className="list-disc pl-4 text-xs">{a.mistakes.map((m, i) => <li key={i}>{m}</li>)}</ul></>}
        {a.signals_worked.length > 0 && <><h4 className="mt-2 text-[10px] font-semibold uppercase tracking-wider text-up">{a.outcome === "win" ? "Signals that worked" : "Signals that looked positive at entry"}</h4><ul className="list-disc pl-4 text-xs">{a.signals_worked.map((m, i) => <li key={i}>{m}</li>)}</ul></>}
        {a.lessons.length > 0 && <><h4 className="mt-2 text-[10px] font-semibold uppercase tracking-wider text-muted">Lessons</h4><ul className="list-disc pl-4 text-xs">{a.lessons.map((m, i) => <li key={i}>{m}</li>)}</ul></>}
      </div>
      <div>
        <h4 className="text-[10px] font-semibold uppercase tracking-wider text-muted">Entry conditions vs what happened</h4>
        <table className="mt-1 w-full text-xs">
          <thead className="text-muted"><tr className="text-left"><th className="font-normal" /><th className="font-normal">At entry ({a.at_entry.date})</th><th className="font-normal">At exit ({a.at_exit.date})</th></tr></thead>
          <tbody>
            {row("Close", fmtPrice(a.at_entry.close), fmtPrice(a.at_exit.close))}
            {row("Trend", a.at_entry.trend, a.at_exit.trend)}
            {row("RSI14", fmtNum(a.at_entry.rsi14, 1), fmtNum(a.at_exit.rsi14, 1))}
            {row("ADX", fmtNum(a.at_entry.adx, 1), fmtNum(a.at_exit.adx, 1))}
            {row("Rel. volume", fmtNum(a.at_entry.rvol, 2), fmtNum(a.at_exit.rvol, 2))}
            {row("Distance from SMA20 (ATR)", fmtNum(a.at_entry.ext_atr, 2), fmtNum(a.at_exit.ext_atr, 2))}
            {row("Chart reading", a.at_entry.chart?.label ?? "—", a.at_exit.chart?.label ?? "—")}
            {row("S&P 500 above 50-day", String(a.market_entry.spy_above_sma50 ?? "—"), String(a.market_exit.spy_above_sma50 ?? "—"))}
            {row("S&P 500 20-day", fmtFrac(a.market_entry.spy_ret_20d, 1), fmtFrac(a.market_exit.spy_ret_20d, 1))}
            {row("VIX", `${fmtNum(a.market_entry.vix, 1)} ${a.market_entry.vix_regime ?? ""}`, `${fmtNum(a.market_exit.vix, 1)} ${a.market_exit.vix_regime ?? ""}`)}
          </tbody>
        </table>
        <p className="mt-2 text-[11px] text-muted"><b>Entry reason:</b> {a.entry_reason}</p>
        <p className="text-[11px] text-muted"><b>Exit reason:</b> {a.exit_reason}</p>
        <p className="mt-1 text-[10px] text-muted">{a.method}</p>
      </div>
    </div>
  );
}

export function TradeCards() {
  const pos = useApi<{ items: Position[] }>("/agent/positions?status=all&limit=500", 60000);
  const rev = useApi<{ items: Record<string, Review> }>("/learning/reviews", 120000);
  const [open, setOpen] = useState<number | null>(null);
  const [f, setF] = useState<"all" | "closed" | "open">("all");
  if (pos.error && !pos.data) return <ErrorBox error={pos.error} onRetry={pos.reload} />;
  if (!pos.data) return <LoadingBlock rows={6} />;
  const items = pos.data.items.filter((p) => f === "all" || p.status === f);
  return (
    <div className="space-y-3">
      <div className="flex gap-2 text-xs">
        {(["all", "closed", "open"] as const).map((x) => (
          <button key={x} type="button" onClick={() => setF(x)} className={clsx("rounded border px-2 py-0.5", f === x ? "border-accent text-accent" : "border-line text-muted")}>{x}</button>
        ))}
      </div>
      {open !== null && <TradeReplay id={open} onClose={() => setOpen(null)} />}
      {items.length === 0 ? <Empty>No positions.</Empty> : (
        <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-3">
          {items.map((p) => <TradeCard key={p.id} p={p} review={rev.data?.items[String(p.id)]} onOpen={() => { setOpen(p.id); window.scrollTo({ top: 0, behavior: "smooth" }); }} />)}
        </div>
      )}
    </div>
  );
}
