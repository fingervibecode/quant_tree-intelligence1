"use client";

import { useState } from "react";
import { LinesChart } from "@/components/charts";
import { Button, Empty, ErrorBox, Field, inputCls, LoadingBlock, Panel, Pill, Segmented, SimTag, Stat } from "@/components/ui";
import { api, ApiError } from "@/lib/api";
import { fmtNum, fmtPct, fmtProb, fmtTime, fmtUsd, signClass } from "@/lib/format";
import { useSettings } from "@/lib/settings";

interface Trade { t: string; side: string; price: number; p_model: number; p_baseline: number; edge: number; contracts: number; fee: number; win: boolean; pnl: number; regime: string }
interface BacktestResult {
  label: string; version: string; trades: number; note?: string;
  params?: { threshold: number; half_spread: number; stake: number; min_tau: number };
  win_rate?: number; total_pnl?: number; mean_pnl_per_trade?: number; mean_pnl_ci95?: [number, number];
  max_drawdown?: number; total_fees?: number; equity_curve?: { t: string; pnl: number }[];
  by_regime?: { regime: string; trades: number; pnl: number; win_rate: number }[]; recent_trades?: Trade[];
}

export default function Backtest() {
  const { settings } = useSettings();
  const [asset, setAsset] = useState<"BTC" | "ETH" | "SOL">((["BTC", "ETH", "SOL"].includes(settings.default_asset) ? settings.default_asset : "BTC") as "BTC");
  const [p, setP] = useState({ threshold: 0.03, half_spread: 0.01, stake: 100, min_tau: 10 });
  const [res, setRes] = useState<BacktestResult | null>(null);
  const [err, setErr] = useState<ApiError | Error | undefined>();
  const [busy, setBusy] = useState(false);

  const run = async () => {
    setBusy(true);
    setErr(undefined);
    try {
      const qs = new URLSearchParams(Object.fromEntries(Object.entries(p).map(([k, v]) => [k, String(v)])));
      setRes(await api<BacktestResult>(`/backtest/${asset}?${qs}`, { timeoutMs: 120000 }));
    } catch (e) {
      setErr(e as Error);
      setRes(null);
    } finally {
      setBusy(false);
    }
  };
  const num = (k: keyof typeof p, label: string, step: number, hint: string) => (
    <Field label={label} hint={hint}>
      <input className={inputCls} type="number" step={step} value={p[k]} onChange={(e) => setP({ ...p, [k]: Number(e.target.value) })} aria-label={label} />
    </Field>
  );

  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center gap-2">
        <h1 className="text-sm font-semibold uppercase tracking-[0.2em] text-muted">Backtesting</h1>
        <SimTag text="Hypothetical" />
      </div>
      <p className="max-w-4xl text-[11px] text-muted">
        Replays the active model&apos;s <b>out-of-sample walk-forward predictions</b> against hourly up/down research contracts. No historical quotes
        exist for these contracts, so the market price is <b>modeled</b> as the random-walk fair value plus a half-spread, and Kalshi-style fees are charged.
        At most one position per settlement window. This measures whether the model adds information beyond the baseline after costs. It is not achievable profit.
      </p>
      <div className="grid grid-cols-1 gap-3 lg:grid-cols-[300px_minmax(0,1fr)]">
        <Panel title="Parameters" bodyClass="space-y-2">
          <Segmented value={asset} options={["BTC", "ETH", "SOL"] as const} onChange={setAsset} label="Asset" />
          {num("threshold", "Edge threshold (prob.)", 0.005, "Minimum model edge over modeled price after fees")}
          {num("half_spread", "Half-spread (prob.)", 0.005, "Added to fair value to model the ask")}
          {num("stake", "Stake per trade ($)", 10, "Hypothetical dollars per position")}
          {num("min_tau", "Min. minutes to settlement", 1, "Skip decisions too close to settlement")}
          <Button variant="primary" onClick={run} disabled={busy} className="w-full">{busy ? "Running…" : "Run backtest"}</Button>
        </Panel>
        <div className="space-y-3">
          {err && <ErrorBox error={err} onRetry={run} />}
          {busy && <LoadingBlock rows={6} />}
          {!res && !err && !busy && <Empty>Choose parameters and run. Results come from stored out-of-sample predictions of the active model version.</Empty>}
          {res && !busy && (
            res.trades === 0 ? (
              <Empty>{res.note ?? "No trades."} (model {res.version})</Empty>
            ) : (
              <>
                <Panel title="Summary" right={<><SimTag text="Hypothetical" /><Pill>{res.version}</Pill></>}>
                  <div className="mb-2 text-[11px] text-sim">{res.label}</div>
                  <div className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-6">
                    <Stat label="Trades" value={res.trades} />
                    <Stat label="Win rate" value={fmtProb(res.win_rate)} />
                    <Stat label="Total P&L" value={<span className={signClass(res.total_pnl)}>{fmtUsd(res.total_pnl)}</span>} />
                    <Stat label="Mean / trade" value={fmtUsd(res.mean_pnl_per_trade)}
                      sub={res.mean_pnl_ci95 ? `95% CI ${fmtUsd(res.mean_pnl_ci95[0])} … ${fmtUsd(res.mean_pnl_ci95[1])}` : undefined}
                      tip="Bootstrap confidence interval over trades" />
                    <Stat label="Max drawdown" value={fmtUsd(res.max_drawdown)} />
                    <Stat label="Fees" value={fmtUsd(res.total_fees)} />
                  </div>
                  {res.mean_pnl_ci95 && res.mean_pnl_ci95[0] <= 0 && res.mean_pnl_ci95[1] >= 0 && (
                    <div className="mt-2 text-[11px] text-warn">The 95% interval includes zero: no statistically reliable edge in this sample.</div>
                  )}
                </Panel>
                <Panel title="Cumulative hypothetical P&L">
                  <LinesChart
                    data={(res.equity_curve ?? []).map((r) => ({ t: new Date(r.t).getTime(), pnl: r.pnl }))}
                    x="t" xFmt={(v) => fmtTime(v as number, settings.timezone)} series={[{ key: "pnl", color: "var(--sim)", name: "P&L" }]} refY={[0]}
                    yFmt={(v) => fmtUsd(v, 0)} height={220}
                  />
                </Panel>
                <div className="grid grid-cols-1 gap-3 xl:grid-cols-2">
                  <Panel title="By regime">
                    <table className="w-full text-xs">
                      <thead className="text-left text-[10px] uppercase text-muted"><tr><th>Regime</th><th className="text-right">Trades</th><th className="text-right">Win rate</th><th className="text-right">P&L</th></tr></thead>
                      <tbody className="num">
                        {res.by_regime?.map((r) => (
                          <tr key={r.regime} className="border-t border-line/50">
                            <td className="py-1">{r.regime?.replaceAll("_", " ") ?? "unknown"}</td><td className="text-right">{r.trades}</td>
                            <td className="text-right">{fmtProb(r.win_rate)}</td><td className={`text-right ${signClass(r.pnl)}`}>{fmtUsd(r.pnl)}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </Panel>
                  <Panel title="Recent hypothetical trades">
                    <div className="max-h-72 overflow-auto">
                      <table className="w-full text-xs">
                        <thead className="sticky top-0 bg-panel text-left text-[10px] uppercase text-muted">
                          <tr><th>Time</th><th>Side</th><th className="text-right">Price</th><th className="text-right">Model</th><th className="text-right">Edge</th><th className="text-right">P&L</th></tr>
                        </thead>
                        <tbody className="num">
                          {res.recent_trades?.slice().reverse().map((t, i) => (
                            <tr key={i} className="border-t border-line/50">
                              <td className="py-1">{fmtTime(t.t, settings.timezone)}</td><td className="uppercase">{t.side}</td>
                              <td className="text-right">{fmtNum(t.price, 2)}</td><td className="text-right">{fmtProb(t.p_model)}</td>
                              <td className="text-right">{fmtPct(t.edge * 100, 1)}</td><td className={`text-right ${signClass(t.pnl)}`}>{fmtUsd(t.pnl)}</td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  </Panel>
                </div>
              </>
            )
          )}
        </div>
      </div>
    </div>
  );
}
