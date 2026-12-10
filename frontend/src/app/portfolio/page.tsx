"use client";

import clsx from "clsx";
import { useMemo } from "react";
import { BarsChart, LinesChart } from "@/components/charts";
import { ActionBadge } from "@/components/trading";
import { Empty, ErrorBox, Freshness, LoadingBlock, Panel, SimTag, Stat } from "@/components/ui";
import type { Portfolio, Position } from "@/lib/agentTypes";
import { fmtFrac, fmtNum, fmtPrice, fmtTime, fmtUsd, signClass } from "@/lib/format";
import { useApi } from "@/lib/useApi";

/** Times of day when the whole curve fits in two days, dates otherwise. */
function curveFmt(t: number, curve: { t: number }[]) {
  const span = curve.length ? curve[curve.length - 1].t - curve[0].t : 0;
  const d = new Date(t);
  return span < 2 * 86400000
    ? d.toLocaleTimeString("en-US", { hour: "2-digit", minute: "2-digit", hour12: false })
    : d.toLocaleDateString("en-US", { month: "short", day: "numeric" });
}

export default function PortfolioPage() {
  const pf = useApi<Portfolio>("/agent/portfolio", 30000, 60000);
  const eq = useApi<{ items: { ts: string; equity: number; cash: number }[] }>("/agent/equity?limit=5000", 120000);
  const closed = useApi<{ items: Position[] }>("/agent/positions?status=closed&limit=1000", 120000);
  const p = pf.data;

  const curve = useMemo(() => (eq.data?.items ?? []).map((r) => ({ t: new Date(r.ts).getTime(), equity: r.equity, invested: r.equity - r.cash })), [eq.data]);
  const perStock = useMemo(() => {
    const m = new Map<string, { symbol: string; realized: number; trades: number; wins: number }>();
    for (const c of closed.data?.items ?? []) {
      const x = m.get(c.symbol) ?? { symbol: c.symbol, realized: 0, trades: 0, wins: 0 };
      x.realized += c.realized_pnl ?? 0; x.trades += 1; x.wins += (c.realized_pnl ?? 0) > 0 ? 1 : 0;
      m.set(c.symbol, x);
    }
    for (const o of p?.positions ?? []) {
      const x = m.get(o.symbol) ?? { symbol: o.symbol, realized: 0, trades: 0, wins: 0 };
      m.set(o.symbol, x);
    }
    return [...m.values()].map((x) => ({ ...x, unrealized: p?.positions.filter((o) => o.symbol === x.symbol).reduce((a, o) => a + (o.unrealized_pnl ?? 0), 0) ?? 0 }))
      .sort((a, b) => b.realized + b.unrealized - (a.realized + a.unrealized));
  }, [closed.data, p]);

  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h1 className="flex items-center gap-2 text-sm font-semibold uppercase tracking-[0.2em] text-muted">Portfolio <SimTag text="Simulated · agent paper account" /></h1>
        <Freshness at={pf.updatedAt} stale={pf.stale} budgetS={120} />
      </div>
      {pf.error && !p && <ErrorBox error={pf.error} onRetry={pf.reload} />}
      {!p && !pf.error && <LoadingBlock rows={4} />}
      {p && (
        <>
          <div className="grid grid-cols-2 gap-3 md:grid-cols-3 xl:grid-cols-6">
            <Stat label="Total value" value={fmtUsd(p.equity, 0)} sub={`start ${fmtUsd(p.starting_balance, 0)}`} />
            <Stat label="Cash" value={fmtUsd(p.cash, 0)} sub={`${fmtUsd(p.reserved_cash, 0)} reserved`} />
            <Stat label="Invested" value={fmtUsd(p.invested, 0)} sub={`exposure ${fmtFrac(p.exposure_pct, 1, false)}`} />
            <Stat label="Total return" value={<span className={signClass(p.total_return)}>{fmtUsd(p.total_return, 0)}</span>} sub={<span className={signClass(p.total_return_pct)}>{fmtFrac(p.total_return_pct)}</span>} />
            <Stat label="Realized P&L" value={<span className={signClass(p.realized_pnl)}>{fmtUsd(p.realized_pnl, 0)}</span>} sub={`${p.closed_count} closed · win ${fmtFrac(p.win_rate, 0, false)}`} />
            <Stat label="Unrealized P&L" value={<span className={signClass(p.unrealized_pnl)}>{fmtUsd(p.unrealized_pnl, 0)}</span>} sub={`${p.open_count} open`} />

          </div>
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
            {(["daily", "weekly", "monthly"] as const).map((k) => (
              <Stat key={k} label={`${k} performance`} value={<span className={signClass(p.performance[k]?.change)}>{p.performance[k] ? fmtFrac(p.performance[k]!.pct) : "—"}</span>}
                sub={p.performance[k] ? `${fmtUsd(p.performance[k]!.change, 0)} since ${fmtTime(p.performance[k]!.since)}` : "not enough history yet"} />
            ))}
          </div>

          <div className="grid grid-cols-1 gap-3 lg:grid-cols-3">
            <Panel title="Equity curve" className="lg:col-span-2">
              {curve.length > 1 ? <LinesChart data={curve} x="t" height={240} xFmt={(t) => curveFmt(t as number, curve)}
                series={[{ key: "equity", color: "var(--accent)", name: "Total value" }, { key: "invested", color: "var(--sim)", name: "Invested", dashed: true }]} yFmt={(n) => `$${(n / 1000).toFixed(1)}k`} />
                : <Empty>The curve starts after the agent has recorded a few cycles.</Empty>}
            </Panel>
            <Panel title="Allocation">
              <BarsChart data={p.allocation.map((a) => ({ s: a.symbol, pct: a.pct * 100 }))} x="s" y="pct" height={150} yFmt={(n) => `${n.toFixed(0)}%`} />
              <div className="mt-2 space-y-0.5 text-[11px]">
                {p.sector_allocation.map((s) => <div key={s.sector} className="flex justify-between"><span>{s.sector}</span><span className="num">{fmtFrac(s.pct, 1, false)}</span></div>)}
              </div>
            </Panel>
          </div>

          <Panel title="Open positions">
            {p.positions.length ? (
              <div className="overflow-x-auto">
                <table className="w-full min-w-[820px] text-[12px]">
                  <thead className="text-left text-[10px] uppercase tracking-wider text-muted"><tr><th className="py-1">Ticker</th><th>Sector</th><th className="text-right">Qty</th><th className="text-right">Entry</th><th className="text-right">Current</th><th className="text-right">Value</th><th className="text-right">Weight</th><th className="text-right">Unrealized</th><th className="text-right">Stop</th><th className="text-right">Target</th><th>Opened</th></tr></thead>
                  <tbody>{p.positions.map((o) => (
                    <tr key={o.id} className="border-t border-line">
                      <td className="py-1 font-semibold" title={o.name}>{o.symbol}</td><td className="text-muted">{o.sector ?? "—"}</td>
                      <td className="num text-right">{fmtNum(o.quantity, 0)}</td><td className="num text-right">{fmtPrice(o.entry_price)}</td><td className="num text-right">{fmtPrice(o.current_price)}</td>
                      <td className="num text-right">{fmtUsd(o.market_value, 0)}</td><td className="num text-right">{fmtFrac(o.market_value / p.equity, 1, false)}</td>
                      <td className={clsx("num text-right", signClass(o.unrealized_pnl))}>{fmtUsd(o.unrealized_pnl)} ({fmtFrac(o.unrealized_pct)})</td>
                      <td className="num text-right text-down">{fmtPrice(o.stop_loss)}</td><td className="num text-right text-up">{fmtPrice(o.take_profit)}</td>
                      <td className="text-[11px] text-muted">{fmtTime(o.opened_at)}</td>
                    </tr>
                  ))}</tbody>
                </table>
              </div>
            ) : <Empty>No open positions.</Empty>}
          </Panel>

          <div className="grid grid-cols-1 gap-3 lg:grid-cols-3">
            <Panel title="Performance by stock">
              {perStock.length ? (
                <table className="w-full text-[12px]">
                  <thead className="text-left text-[10px] uppercase text-muted"><tr><th>Ticker</th><th className="text-right">Trades</th><th className="text-right">Realized</th><th className="text-right">Unrealized</th></tr></thead>
                  <tbody>{perStock.map((s) => (
                    <tr key={s.symbol} className="border-t border-line"><td className="py-0.5">{s.symbol}</td><td className="num text-right">{s.trades} ({s.wins}W)</td>
                      <td className={clsx("num text-right", signClass(s.realized))}>{fmtUsd(s.realized, 0)}</td><td className={clsx("num text-right", signClass(s.unrealized))}>{fmtUsd(s.unrealized, 0)}</td></tr>
                  ))}</tbody>
                </table>
              ) : <Empty>No trades yet.</Empty>}
            </Panel>
            <Panel title="Closed positions" className="lg:col-span-2">
              {closed.error && <ErrorBox error={closed.error} compact />}
              {closed.data && (closed.data.items.length ? (
                <div className="max-h-[360px] overflow-auto">
                  <table className="w-full min-w-[700px] text-[12px]">
                    <thead className="text-left text-[10px] uppercase text-muted"><tr><th className="py-1">Closed</th><th /><th>Ticker</th><th className="text-right">Entry</th><th className="text-right">Exit</th><th className="text-right">P&L</th><th>Exit reason</th></tr></thead>
                    <tbody>{closed.data.items.map((c) => (
                      <tr key={c.id} className="border-t border-line"><td className="py-0.5 text-[11px] text-muted">{fmtTime(c.closed_at)}</td><td><ActionBadge action="CLOSED" /></td><td>{c.symbol}</td>
                        <td className="num text-right">{fmtPrice(c.entry_price)}</td><td className="num text-right">{fmtPrice(c.exit_price)}</td>
                        <td className={clsx("num text-right", signClass(c.realized_pnl))}>{fmtUsd(c.realized_pnl)} ({fmtFrac(c.realized_pct)})</td>
                        <td className="max-w-[260px] truncate text-[11px] text-muted" title={c.exit_reason ?? ""}>{c.exit_reason}</td></tr>
                    ))}</tbody>
                  </table>
                </div>
              ) : <Empty>No closed positions yet.</Empty>)}
            </Panel>
          </div>
        </>
      )}
    </div>
  );
}
