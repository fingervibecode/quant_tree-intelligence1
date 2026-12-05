"use client";

import clsx from "clsx";
import { useState } from "react";
import { LinesChart } from "@/components/charts";
import { Button, Empty, ErrorBox, Field, Freshness, inputCls, LoadingBlock, Panel, Pill, SimTag, Stat } from "@/components/ui";
import { post, put } from "@/lib/api";
import { fmtNum, fmtPct, fmtPrice, fmtProb, fmtTime, fmtUsd, nextUtcHour, signClass } from "@/lib/format";
import { useSettings } from "@/lib/settings";
import { useApi } from "@/lib/useApi";

interface Position {
  id: number; kind: string; symbol: string; side: string; quantity: number; entry_price: number; entry_fee: number; opened_at: string;
  strike: number | null; settle_at: string | null; status: string; exit_price: number | null; realized_pnl: number | null; note: string;
  mark_price?: number | null; unrealized_pnl?: number | null;
}
interface Portfolio {
  label: string; account: { starting_balance: number; fee_bps: number; slippage_bps: number }; equity: number; cash: number; unrealized_pnl: number;
  realized_pnl: number; total_pnl: number; return_pct: number; win_rate: number | null; closed_trades: number; open_positions: number;
  max_drawdown: number; positions: Position[]; equity_curve: { ts: string; equity: number }[]; pricing_errors: string[];
}

const nextBoundary = () => nextUtcHour();

export default function Paper() {
  const { settings } = useSettings();
  const pf = useApi<Portfolio>("/paper", 15000);
  const [spot, setSpot] = useState({ symbol: "BTC", asset_class: "crypto" as "crypto" | "equity", side: "long" as "long" | "short", notional: 1000 });
  const [bin, setBin] = useState({ asset: "BTC", strike: 0, settle_at: nextBoundary(), side: "yes" as "yes" | "no", price: 0.5, contracts: 100, slippage: 0.0 });
  const [cfg, setCfg] = useState<{ fee_bps: number; slippage_bps: number } | null>(null);
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null);
  const [busy, setBusy] = useState(false);
  const act = async (fn: () => Promise<unknown>, ok: string) => {
    setBusy(true);
    setMsg(null);
    try {
      await fn();
      setMsg({ ok: true, text: ok });
      pf.reload();
    } catch (e) {
      setMsg({ ok: false, text: (e as Error).message });
    } finally {
      setBusy(false);
    }
  };
  const p = pf.data;
  const open = p?.positions.filter((x) => x.status === "open") ?? [];
  const closed = p?.positions.filter((x) => x.status !== "open") ?? [];

  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center justify-between gap-2 rounded border border-sim/40 bg-sim/5 px-3 py-2">
        <div className="flex items-center gap-2 text-xs"><SimTag text="Simulated paper trading" /> <span className="text-muted">No real money. No connection to any exchange or broker. Orders are only recorded in this app&apos;s database.</span></div>
        <Freshness at={pf.updatedAt} stale={pf.stale} budgetS={60} />
      </div>
      {pf.error && <ErrorBox error={pf.error} onRetry={pf.reload} />}
      {!p && !pf.error && <LoadingBlock rows={4} />}
      {p && (
        <Panel title={<>Simulated account <SimTag /></>}>
          <div className="grid grid-cols-2 gap-3 sm:grid-cols-4 lg:grid-cols-8">
            <Stat label="Virtual equity" value={fmtUsd(p.equity)} sub={`start ${fmtUsd(p.account.starting_balance, 0)}`} />
            <Stat label="Virtual cash" value={fmtUsd(p.cash)} />
            <Stat label="Sim. total P&L" value={<span className={signClass(p.total_pnl)}>{fmtUsd(p.total_pnl)}</span>} sub={fmtPct(p.return_pct)} />
            <Stat label="Sim. realized" value={<span className={signClass(p.realized_pnl)}>{fmtUsd(p.realized_pnl)}</span>} />
            <Stat label="Sim. unrealized" value={<span className={signClass(p.unrealized_pnl)}>{fmtUsd(p.unrealized_pnl)}</span>} />
            <Stat label="Win rate" value={fmtProb(p.win_rate)} sub={`${p.closed_trades} closed`} />
            <Stat label="Open positions" value={p.open_positions} />
            <Stat label="Max drawdown" value={fmtProb(p.max_drawdown)} />
          </div>
          {p.pricing_errors.length > 0 && <div className="mt-2 text-[11px] text-warn">Some positions could not be marked (carried at cost): {p.pricing_errors.join("; ")}</div>}
          {p.equity_curve.length > 1 ? (
            <div className="mt-3"><LinesChart data={p.equity_curve.map((e) => ({ t: new Date(e.ts).getTime(), equity: e.equity }))} x="t" xFmt={(v) => fmtTime(v as number, settings.timezone)} series={[{ key: "equity", color: "var(--sim)", name: "simulated equity" }]} yFmt={(v) => fmtUsd(v, 0)} height={180} /></div>
          ) : <div className="mt-3"><Empty>Equity curve builds up as the background job snapshots the simulated account (every 5 min).</Empty></div>}
        </Panel>
      )}

      {msg && <div role="status" className={clsx("rounded border p-2 text-xs", msg.ok ? "border-up/40 text-up" : "border-down/40 text-down")}>{msg.text}</div>}

      <div className="grid grid-cols-1 gap-3 lg:grid-cols-3">
        <Panel title="Simulated spot position" tip="Fills at the current live/delayed quote ± configured slippage, with a percentage fee. Refuses stale data.">
          <div className="grid grid-cols-2 gap-2">
            <Field label="Asset class">
              <select className={inputCls} value={spot.asset_class} onChange={(e) => setSpot({ ...spot, asset_class: e.target.value as "crypto" | "equity", symbol: e.target.value === "crypto" ? "BTC" : "NVDA" })} aria-label="Asset class">
                <option value="crypto">crypto</option><option value="equity">equity</option>
              </select>
            </Field>
            <Field label="Symbol"><input className={inputCls} value={spot.symbol} onChange={(e) => setSpot({ ...spot, symbol: e.target.value.toUpperCase() })} aria-label="Symbol" /></Field>
            <Field label="Side">
              <select className={inputCls} value={spot.side} onChange={(e) => setSpot({ ...spot, side: e.target.value as "long" | "short" })} aria-label="Side"><option>long</option><option>short</option></select>
            </Field>
            <Field label="Notional (virtual $)"><input className={inputCls} type="number" value={spot.notional} onChange={(e) => setSpot({ ...spot, notional: Number(e.target.value) })} aria-label="Notional" /></Field>
          </div>
          <Button variant="primary" className="mt-2" disabled={busy} onClick={() => act(() => post("/paper/spot", spot), "Simulated position opened.")}>Open simulated position</Button>
        </Panel>

        <Panel title="Simulated binary contract" tip="$1-payout research contract: YES pays if the stored 5m close at settlement time is above the strike. Kalshi fee formula applied.">
          <div className="grid grid-cols-2 gap-2">
            <Field label="Asset">
              <select className={inputCls} value={bin.asset} onChange={(e) => setBin({ ...bin, asset: e.target.value })} aria-label="Binary asset"><option>BTC</option><option>ETH</option><option>SOL</option></select>
            </Field>
            <Field label="Strike"><input className={inputCls} type="number" value={bin.strike || ""} placeholder="price level" onChange={(e) => setBin({ ...bin, strike: Number(e.target.value) })} aria-label="Strike" /></Field>
            <Field label="Settle (UTC)" hint="5-minute aligned, within 7 days"><input className={inputCls} type="datetime-local" step={300} value={bin.settle_at} onChange={(e) => setBin({ ...bin, settle_at: e.target.value })} aria-label="Settlement time UTC" /></Field>
            <Field label="Side"><select className={inputCls} value={bin.side} onChange={(e) => setBin({ ...bin, side: e.target.value as "yes" | "no" })} aria-label="Binary side"><option>yes</option><option>no</option></select></Field>
            <Field label="Price (0-1)"><input className={inputCls} type="number" step="0.01" value={bin.price} onChange={(e) => setBin({ ...bin, price: Number(e.target.value) })} aria-label="Contract price" /></Field>
            <Field label="Contracts"><input className={inputCls} type="number" value={bin.contracts} onChange={(e) => setBin({ ...bin, contracts: Number(e.target.value) })} aria-label="Contracts" /></Field>
          </div>
          <Button variant="primary" className="mt-2" disabled={busy || !bin.strike} onClick={() => act(() => post("/paper/binary", { ...bin, settle_at: `${bin.settle_at}:00Z` }), "Simulated contract opened.")}>Open simulated contract</Button>
        </Panel>

        <Panel title="Simulation parameters">
          <div className="grid grid-cols-2 gap-2">
            <Field label="Fee (bps)"><input className={inputCls} type="number" value={cfg?.fee_bps ?? p?.account.fee_bps ?? 10} onChange={(e) => setCfg({ fee_bps: Number(e.target.value), slippage_bps: cfg?.slippage_bps ?? p?.account.slippage_bps ?? 5 })} aria-label="Fee bps" /></Field>
            <Field label="Slippage (bps)"><input className={inputCls} type="number" value={cfg?.slippage_bps ?? p?.account.slippage_bps ?? 5} onChange={(e) => setCfg({ fee_bps: cfg?.fee_bps ?? p?.account.fee_bps ?? 10, slippage_bps: Number(e.target.value) })} aria-label="Slippage bps" /></Field>
          </div>
          <div className="mt-2 flex flex-wrap gap-2">
            <Button disabled={busy || !cfg} onClick={() => cfg && act(() => put("/paper/config", cfg), "Parameters saved.")}>Save parameters</Button>
            <Button variant="danger" disabled={busy} onClick={() => { if (window.confirm("Reset the simulated account? All simulated positions and history will be deleted.")) act(() => post("/paper/reset", { starting_balance: 100000 }), "Simulated account reset to $100,000 virtual."); }}>Reset account</Button>
          </div>
        </Panel>
      </div>

      <Panel title={`Open simulated positions (${open.length})`}>
        {open.length === 0 ? <Empty>No open simulated positions.</Empty> : (
          <div className="overflow-x-auto">
            <table className="w-full min-w-[760px] text-[12px]">
              <thead className="text-[10px] uppercase tracking-wider text-muted"><tr className="border-b border-line text-left"><th className="py-1">Type</th><th>Symbol</th><th>Side</th><th>Qty</th><th>Entry</th><th>Mark</th><th>Unreal. P&L</th><th>Settles</th><th /></tr></thead>
              <tbody className="num">
                {open.map((x) => (
                  <tr key={x.id} className="border-b border-line">
                    <td className="py-1"><Pill tone="sim">SIM {x.kind}</Pill></td><td>{x.symbol}{x.strike ? ` > ${fmtPrice(x.strike)}` : ""}</td><td>{x.side}</td>
                    <td>{fmtNum(x.quantity, 4)}</td><td>{fmtPrice(x.entry_price)}</td><td>{x.mark_price ? fmtPrice(x.mark_price) : <span className="text-muted" title="Binary contracts are carried at cost until settlement">at cost</span>}</td>
                    <td className={signClass(x.unrealized_pnl)}>{x.unrealized_pnl === null || x.unrealized_pnl === undefined ? "—" : fmtUsd(x.unrealized_pnl)}</td>
                    <td>{x.settle_at ? fmtTime(x.settle_at, settings.timezone) : "—"}</td>
                    <td>{x.kind === "spot" && <Button disabled={busy} onClick={() => act(() => post(`/paper/close/${x.id}`), "Simulated position closed.")}>Close</Button>}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Panel>

      <Panel title={`Simulated position history (${closed.length})`}>
        {closed.length === 0 ? <Empty>No closed simulated positions yet.</Empty> : (
          <div className="overflow-x-auto">
            <table className="w-full min-w-[760px] text-[12px]">
              <thead className="text-[10px] uppercase tracking-wider text-muted"><tr className="border-b border-line text-left"><th className="py-1">Opened</th><th>Type</th><th>Symbol</th><th>Side</th><th>Entry</th><th>Exit / settle</th><th>Status</th><th>Realized (sim)</th></tr></thead>
              <tbody className="num">
                {closed.map((x) => (
                  <tr key={x.id} className="border-b border-line" title={x.note}>
                    <td className="py-1">{fmtTime(x.opened_at, settings.timezone)}</td><td>SIM {x.kind}</td><td>{x.symbol}</td><td>{x.side}</td>
                    <td>{fmtPrice(x.entry_price)}</td><td>{fmtPrice(x.exit_price)}</td><td>{x.status}</td>
                    <td className={signClass(x.realized_pnl)}>{fmtUsd(x.realized_pnl)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Panel>
    </div>
  );
}
