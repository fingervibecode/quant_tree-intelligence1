"use client";

import clsx from "clsx";
import Link from "next/link";
import { useState } from "react";
import { ActionBadge, ExplainButton, KV, MarketStateBadge, OrderStatus } from "@/components/trading";
import { Button, Empty, ErrorBox, Freshness, LoadingBlock, Panel, Segmented, SimTag, Stat } from "@/components/ui";
import { post } from "@/lib/api";
import type { AgentRun, AgentStatus, Decision, Notice, Order, Portfolio } from "@/lib/agentTypes";
import { fmtAgo, fmtFrac, fmtNum, fmtPrice, fmtTime, fmtUsd, signClass } from "@/lib/format";
import { useApi } from "@/lib/useApi";

const ACTIONS = ["ALL", "BUY", "SELL", "HOLD", "SKIP"] as const;

function DecisionRow({ d, order }: { d: Decision; order?: Order }) {
  const [open, setOpen] = useState(false);
  const shown = d.outcome === "order_rejected" ? "REJECTED" : d.action;
  return (
    <>
      <tr className="cursor-pointer border-b border-line hover:bg-panel2" onClick={() => setOpen((o) => !o)}>
        <td className="py-1 pr-2 text-[11px] text-muted" title={d.ts}>{fmtTime(d.ts)}</td>
        <td className="pr-2"><ActionBadge action={shown} /></td>
        <td className="pr-2 font-semibold">{d.symbol}</td>
        <td className="num pr-2 text-right">{fmtPrice(d.price)}</td>
        <td className="num pr-2 text-right">{d.score === null ? "—" : d.score.toFixed(2)}</td>
        <td className="num pr-2 text-right">{d.confidence === null ? "—" : fmtFrac(d.confidence, 0, false)}</td>
        <td className="num pr-2 text-right">{fmtPrice(d.stop_loss)}</td>
        <td className="num pr-2 text-right">{fmtPrice(d.take_profit)}</td>
        <td className="num pr-2 text-right">{d.risk_reward ? `${d.risk_reward.toFixed(1)}R` : "—"}</td>
        <td className="pr-2">{order ? <OrderStatus status={order.status} /> : <span className="text-[10px] text-muted">no order</span>}</td>
        <td className="max-w-[420px] truncate text-[11px] text-muted" title={d.summary}>{d.summary}</td>
      </tr>
      {open && (
        <tr className="border-b border-line bg-bg2">
          <td colSpan={11} className="p-3 text-[12px]">
            <p className="mb-2 leading-relaxed">{d.summary}</p>
            {d.blockers.length > 0 && (
              <p className="mb-2 text-warn">Blocked by: {d.blockers.map((b) => b.replaceAll("_", " ")).join(", ")}</p>
            )}
            {order && (
              <p className="mb-2 text-muted">
                Order #{order.id} ({order.client_order_id}) · {order.side} {order.quantity} · status <b>{order.status}</b>
                {order.fill_price ? ` · fill ${fmtPrice(order.fill_price)} · fee ${fmtUsd(order.fee)}` : ""}
                {order.reject_reason ? ` · reason: ${order.reject_reason}` : ""}
              </p>
            )}
            {d.factors.score && (
              <div className="grid grid-cols-1 gap-1 md:grid-cols-2">
                {d.factors.score.factors.map((f) => (
                  <div key={f.name} className="flex items-start gap-2">
                    <span className="num w-10 shrink-0 text-right text-muted">{f.sub_score === null ? "n/a" : f.sub_score.toFixed(2)}</span>
                    <span><b>{f.name.replaceAll("_", " ")}</b> <span className="text-muted">(w {f.weight})</span>: {f.explanation}</span>
                  </div>
                ))}
              </div>
            )}
            {d.sizing.explanation && <p className="mt-2 text-muted">Sizing: {d.sizing.explanation}</p>}
          </td>
        </tr>
      )}
    </>
  );
}

export default function AgentPage() {
  const st = useApi<AgentStatus>("/agent/status", 15000);
  const pf = useApi<Portfolio>("/agent/portfolio", 30000, 60000);
  const [action, setAction] = useState<(typeof ACTIONS)[number]>("ALL");
  const dec = useApi<{ items: Decision[] }>(`/agent/decisions?limit=300${action !== "ALL" ? `&action=${action}` : ""}`, 20000);
  const orders = useApi<{ items: Order[] }>("/orders?limit=500", 20000);
  const runs = useApi<{ items: AgentRun[] }>("/agent/runs?limit=20", 30000);
  const notes = useApi<{ unread: number; items: Notice[] }>("/notifications?limit=20", 30000);
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<string>();
  const byId = new Map((orders.data?.items ?? []).map((o) => [o.id, o]));

  const act = async (fn: () => Promise<unknown>, done: string) => {
    setBusy(true);
    setMsg(undefined);
    try {
      await fn();
      setMsg(done);
    } catch (e) {
      setMsg(`Failed: ${(e as Error).message}`);
    } finally {
      setBusy(false);
      st.reload(); dec.reload(); orders.reload(); runs.reload(); pf.reload(); notes.reload();
    }
  };
  const s = st.data;

  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h1 className="flex items-center gap-2 text-sm font-semibold uppercase tracking-[0.2em] text-muted">
          AI Trading Agent <SimTag text="Paper mode · simulated" />
        </h1>
        {s && <MarketStateBadge state={s.market.state} reason={s.market.reason} />}
      </div>

      {st.error && !s && <ErrorBox error={st.error} onRetry={st.reload} />}
      {!s && !st.error && <LoadingBlock rows={3} />}
      {s && (
        <div className="grid grid-cols-1 gap-3 lg:grid-cols-3">
          <Panel title="Agent status" right={<Freshness at={st.updatedAt} stale={st.stale} budgetS={60} />}>
            <div className="mb-2 flex flex-wrap items-center gap-2">
              <span className={clsx("rounded border px-2 py-0.5 text-[11px] font-semibold", s.trading_active ? "border-up/50 text-up" : "border-warn/50 text-warn")}>
                {s.trading_active ? "ACTIVE · trading" : s.paused ? "PAUSED" : !s.enabled ? "DISABLED" : "MONITORING · no new orders"}
              </span>
              <Button variant={s.paused ? "primary" : "default"} disabled={busy}
                onClick={() => act(() => post("/agent/pause", { paused: !s.paused }), s.paused ? "Agent resumed." : "Agent paused.")}>
                {s.paused ? "Resume" : "Pause"}
              </Button>
              <Button disabled={busy} title="Run one cycle now. Orders are only sent while the regular session is open."
                onClick={() => act(() => post("/agent/run", undefined, 300000), "Cycle finished.")}>
                {busy ? "Running…" : "Run cycle now"}
              </Button>
            </div>
            {msg && <p className="mb-2 text-[11px] text-muted" role="status">{msg}</p>}
            <KV k="Mode" v={<span className="text-sim">PAPER (simulated broker)</span>} />
            <KV k="Live trading" v={<span className="text-muted" title={s.live_trading_note}>disabled</span>} />
            <KV k="Exchange" v={`${s.market.name} (${s.market.timezone})`} />
            <KV k="Session" v={s.market.state + (s.market.early_close_today ? ` · early close (${s.market.early_close_today})` : "")} />
            <KV k="Next open" v={fmtTime(s.market.next_open)} />
            <KV k="Cycle interval" v={`${Math.round(s.interval_seconds / 60)} min`} />
            <KV k="Last cycle" v={s.last_run ? `${fmtAgo(s.last_run.ts)} · ${s.last_run.actions} fill(s)` : "never"} />
            {s.market.upcoming_closures.length > 0 && (
              <p className="mt-2 text-[10px] text-muted">
                Upcoming: {s.market.upcoming_closures.slice(0, 3).map((c) => `${c.date} ${c.name}${c.type === "early_close" ? " (early close)" : ""}`).join(" · ")}
              </p>
            )}
            <p className="mt-2 text-[10px] leading-relaxed text-muted">{s.live_trading_note}</p>
          </Panel>

          <Panel title={<>Capital & risk limits <ExplainButton topic="position_sizing" /></>}>
            {pf.data ? (
              <>
                <div className="mb-2 grid grid-cols-2 gap-2">
                  <Stat label="Total value" value={fmtUsd(pf.data.equity, 0)} sub={<span className={signClass(pf.data.total_return)}>{fmtFrac(pf.data.total_return_pct)}</span>} />
                  <Stat label="Cash" value={fmtUsd(pf.data.cash, 0)} sub={`reserved ${fmtUsd(pf.data.reserved_cash, 0)}`} />
                  <Stat label="Invested" value={fmtUsd(pf.data.invested, 0)} sub={`exposure ${fmtFrac(pf.data.exposure_pct, 1, false)}`} />
                  <Stat label="P&L" value={<span className={signClass(pf.data.realized_pnl + pf.data.unrealized_pnl)}>{fmtUsd(pf.data.realized_pnl + pf.data.unrealized_pnl, 0)}</span>}
                    sub={`realized ${fmtUsd(pf.data.realized_pnl, 0)} · unreal. ${fmtUsd(pf.data.unrealized_pnl, 0)}`} />
                </div>
                <KV k="Cash reserve (never invested)" v={fmtFrac(s.limits.cash_reserve_pct, 0, false)} />
                <KV k="Max per position" v={fmtFrac(s.limits.max_position_pct, 0, false)} />
                <KV k="Max total exposure" v={fmtFrac(s.limits.max_exposure_pct, 0, false)} />
                <KV k="Max positions / per sector" v={`${s.limits.max_positions} / ${s.limits.max_positions_per_sector}`} />
                <KV k="Risk per trade (to stop)" v={fmtFrac(s.limits.risk_per_trade_pct, 2, false)} />
                <KV k={<>Stop / target <ExplainButton topic="stop_loss" /></>} v={`${s.limits.stop_atr_multiple} ATR / ${s.limits.target_r_multiple}R`} />
                <KV k="Daily loss halt" v={fmtFrac(-s.limits.daily_loss_limit_pct, 1)} />
                <KV k="Fees + slippage" v={`${s.limits.fee_bps} + ${s.limits.slippage_bps} bps`} />
                <KV k={<>Min score <ExplainButton topic="score" /></>} v={s.limits.min_score.toFixed(2)} />
                {s.limits.engine_version && <KV k="Decision engine" v={<Link href="/performance" className="text-accent hover:underline">{s.limits.engine_version}</Link>} />}
                {s.limits.exit_rules && (
                  <KV k="Exit rules" v={<span className="text-[11px]">trail after +{s.limits.exit_rules.trail_trigger_atr} ATR · {s.limits.exit_rules.trend_exit ? "trend exit on" : "no single-close trend exit"}{s.limits.exit_rules.time_stop ? ` · time stop ${s.limits.exit_rules.time_stop} sessions` : ""}</span>} />
                )}
                {s.limits.earnings_blackout_days != null && <KV k="No entries before earnings" v={`${s.limits.earnings_blackout_days} days`} />}
                {(s.limits.quality_gates?.length ?? 0) > 0 && (
                  <div className="mt-2">
                    <div className="text-[10px] font-semibold uppercase tracking-wider text-muted">Quality gates — all must pass before any simulated entry</div>
                    <ul className="mt-0.5 space-y-0.5 text-[11px]">{s.limits.quality_gates!.map((g) => <li key={g.key} title={g.why}>• {g.label}</li>)}</ul>
                    <p className="text-[10px] text-muted">If they do not all pass, the agent WAITS. Adopted after the loss investigation and a hold-out test.</p>
                  </div>
                )}
              </>
            ) : pf.error ? <ErrorBox error={pf.error} onRetry={pf.reload} /> : <LoadingBlock />}
          </Panel>

          <Panel title="Notifications" right={notes.data?.unread ? <Button variant="ghost" onClick={() => act(() => post("/notifications/read"), "Marked as read.")}>Mark read</Button> : undefined}>
            {notes.error && <ErrorBox error={notes.error} compact />}
            {notes.data && (notes.data.items.length ? (
              <ul className="max-h-[330px] space-y-1.5 overflow-y-auto pr-1">
                {notes.data.items.map((n) => (
                  <li key={n.id} className={clsx("rounded border px-2 py-1 text-[11px]", n.read ? "border-line" : "border-accent/40 bg-accent/5")}>
                    <div className="flex justify-between gap-2"><b className="truncate">{n.title}</b><span className="shrink-0 text-muted">{fmtAgo(n.ts)}</span></div>
                    {n.body && <div className="text-muted">{n.body}</div>}
                  </li>
                ))}
              </ul>
            ) : <Empty>No notifications yet.</Empty>)}
          </Panel>
        </div>
      )}

      <Panel title="Open positions" right={<Link href="/portfolio" className="text-[11px] text-accent">Portfolio →</Link>}>
        {pf.data && (pf.data.positions.length ? (
          <div className="overflow-x-auto">
            <table className="w-full min-w-[820px] text-[12px]">
              <thead className="text-left text-[10px] uppercase tracking-wider text-muted">
                <tr><th className="py-1">Ticker</th><th>Qty</th><th className="text-right">Entry</th><th className="text-right">Current</th><th className="text-right">Stop</th><th className="text-right">Target</th><th className="text-right">R</th><th className="text-right">Unrealized</th><th className="text-right">Conf.</th><th>Opened</th><th>Reason</th></tr>
              </thead>
              <tbody>
                {pf.data.positions.map((p) => (
                  <tr key={p.id} className="border-t border-line">
                    <td className="py-1 font-semibold" title={p.name}>{p.symbol}</td>
                    <td className="num">{fmtNum(p.quantity, 0)}</td>
                    <td className="num text-right">{fmtPrice(p.entry_price)}</td>
                    <td className="num text-right">{fmtPrice(p.current_price)}</td>
                    <td className="num text-right text-down">{fmtPrice(p.stop_loss)}</td>
                    <td className="num text-right text-up">{fmtPrice(p.take_profit)}</td>
                    <td className={clsx("num text-right", signClass(p.r_multiple))}>{p.r_multiple === null ? "—" : p.r_multiple.toFixed(2)}</td>
                    <td className={clsx("num text-right", signClass(p.unrealized_pnl))}>{fmtUsd(p.unrealized_pnl)} <span className="text-[10px]">({fmtFrac(p.unrealized_pct)})</span></td>
                    <td className="num text-right">{fmtFrac(p.confidence, 0, false)}</td>
                    <td className="text-[11px] text-muted">{fmtTime(p.opened_at)}</td>
                    <td className="max-w-[300px] truncate text-[11px] text-muted" title={p.entry_reason}>{p.entry_reason}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : <Empty>No open positions. The agent may stay in cash when nothing passes its rules.</Empty>)}
      </Panel>

      <Panel title="Decision log" tip="Every decision with its reasons; click a row for factors, sizing and the order"
        right={<><Segmented value={action} options={ACTIONS} onChange={setAction} label="Action filter" /><Freshness at={dec.updatedAt} stale={dec.stale} budgetS={60} /></>}>
        {dec.error && !dec.data && <ErrorBox error={dec.error} onRetry={dec.reload} />}
        {!dec.data && !dec.error && <LoadingBlock rows={6} />}
        {dec.data && (dec.data.items.length ? (
          <div className="overflow-x-auto">
            <table className="w-full min-w-[1000px] text-[12px]">
              <thead className="text-left text-[10px] uppercase tracking-wider text-muted">
                <tr><th className="py-1">Time</th><th>Action</th><th>Ticker</th><th className="text-right">Price</th><th className="text-right">Score</th><th className="text-right">Conf.</th><th className="text-right">Stop</th><th className="text-right">Target</th><th className="text-right">R/R</th><th>Execution</th><th>Reason</th></tr>
              </thead>
              <tbody>{dec.data.items.map((d) => <DecisionRow key={d.id} d={d} order={d.order_id ? byId.get(d.order_id) : undefined} />)}</tbody>
            </table>
          </div>
        ) : <Empty>No decisions recorded yet. The first cycle runs shortly after the backend starts.</Empty>)}
      </Panel>

      <Panel title="Recent cycles">
        {runs.data && (runs.data.items.length ? (
          <ul className="space-y-1 text-[12px]">
            {runs.data.items.map((r) => (
              <li key={r.id} className="flex flex-wrap gap-x-3 border-b border-line py-1 last:border-0">
                <span className="text-muted">{fmtTime(r.ts)}</span>
                <span className={r.analysis_only ? "text-warn" : "text-up"}>{r.analysis_only ? "analysis only" : "trading"}</span>
                <span>{r.summary}</span>
                {r.errors.length > 0 && <span className="text-down" title={r.errors.join("\n")}>{r.errors.length} error(s)</span>}
              </li>
            ))}
          </ul>
        ) : <Empty>No cycles yet.</Empty>)}
      </Panel>
    </div>
  );
}
