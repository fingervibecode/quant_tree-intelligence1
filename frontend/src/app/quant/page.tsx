"use client";

import clsx from "clsx";
import { useState } from "react";
import { FanChart, Histogram, LinesChart } from "@/components/charts";
import { Button, Empty, ErrorBox, Field, Freshness, inputCls, LoadingBlock, Panel, Pill, QualityBadge, Segmented, SimTag, Stat } from "@/components/ui";
import { post } from "@/lib/api";
import { fmtNum, fmtPct, fmtPrice, fmtProb, fmtTime, fmtUsd } from "@/lib/format";
import { useSettings } from "@/lib/settings";
import { useApi } from "@/lib/useApi";

interface Turnover {
  p: number; p_conservative: number; price: number; fee: number; slippage: number; cost: number; tau_hours: number;
  expected_value: number; expected_value_conservative: number; roi: number; score: number | null; score_conservative: number | null;
  break_even_probability: number; observation: string;
}
interface OppRow {
  ticker: string; subtitle: string; strike: number; close_time: string; yes_ask: number; no_ask: number | null; volume: number; tau_hours: number;
  probability: { p: number; method: string; uncertain: boolean; disagreement: number | null; p_statistical: number }; uncertainty: number;
  yes: Turnover; no: Turnover | null; url: string;
}
interface Opps { asset: string; spot: number; spot_quality: string; spot_source: string; time: string; model_version: string | null; rows: OppRow[]; formula: string; label: string }

interface MCResult {
  label: string; all_in_cost: number; theoretical_ev_per_contract: number; break_even_p: number;
  stats: Record<string, number | number[]>;
  fan: { x: number[]; p5: number[]; p25: number[]; p50: number[]; p75: number[]; p95: number[] };
  return_hist: { counts: number[]; edges: number[] }; drawdown_hist: { counts: number[]; edges: number[] };
}
interface Sens { grids: Record<string, { value: number; median_return?: number; p_loss?: number; max_drawdown_median?: number; error?: string }[]> }

const ASSETS = ["BTC", "ETH", "SOL"] as const;

function ScoreCell({ t }: { t: Turnover | null }) {
  if (!t) return <span className="text-muted">—</span>;
  const tone = t.expected_value_conservative > 0 ? "text-up" : t.expected_value > 0 ? "text-warn" : "text-muted";
  return (
    <span className={clsx("num", tone)} title={`${t.observation}\nEV ${t.expected_value.toFixed(4)} · conservative EV ${t.expected_value_conservative.toFixed(4)}\nall-in cost ${t.cost.toFixed(4)} (fee ${t.fee.toFixed(4)})`}>
      {fmtNum(t.expected_value, 3)} / {t.score_conservative === null ? "—" : fmtNum(t.score_conservative, 3)}
    </span>
  );
}

export default function Quant() {
  const { settings } = useSettings();
  const [asset, setAsset] = useState<(typeof ASSETS)[number]>("BTC");
  const opps = useApi<Opps>(`/quant/opportunities/${asset}?max_results=40`, 60000, 60000);

  // Manual calculator
  const [calc, setCalc] = useState({ p: 0.55, price: 0.5, tau_hours: 1, slippage: 0.005, uncertainty: 0.03 });
  const [calcRes, setCalcRes] = useState<Turnover | null>(null);
  const [calcErr, setCalcErr] = useState<Error | undefined>();
  const runCalc = async () => {
    setCalcErr(undefined);
    try {
      setCalcRes(await post<Turnover>("/quant/score", calc));
    } catch (e) {
      setCalcErr(e as Error);
    }
  };

  // Monte Carlo
  const [mc, setMc] = useState({ p_est: 0.55, price: 0.5, fee: 0.0175, slippage: 0.005, error_sd: 0.05, bias: 0.0, fraction: 0.02, n_trades: 200, n_paths: 5000, start_equity: 10000 });
  const [mcRes, setMcRes] = useState<MCResult | null>(null);
  const [sens, setSens] = useState<Sens | null>(null);
  const [mcBusy, setMcBusy] = useState(false);
  const [mcErr, setMcErr] = useState<Error | undefined>();
  const runMc = async () => {
    setMcBusy(true);
    setMcErr(undefined);
    try {
      const [r, s] = await Promise.all([post<MCResult>("/montecarlo", mc, 120000), post<Sens>("/montecarlo/sensitivity", mc, 120000)]);
      setMcRes(r);
      setSens(s);
    } catch (e) {
      setMcErr(e as Error);
    } finally {
      setMcBusy(false);
    }
  };
  const num = (k: keyof typeof mc) => (
    <input className={inputCls} type="number" step="any" value={mc[k]} onChange={(e) => setMc({ ...mc, [k]: Number(e.target.value) })} aria-label={k} />
  );
  const fan = mcRes ? mcRes.fan.x.map((x, i) => ({ x, p5: mcRes.fan.p5[i], p25: mcRes.fan.p25[i], p50: mcRes.fan.p50[i], p75: mcRes.fan.p75[i], p95: mcRes.fan.p95[i] })) : [];
  const st = mcRes?.stats as Record<string, number> | undefined;

  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h1 className="text-sm font-semibold uppercase tracking-[0.2em] text-muted">Quant Engine · Capital Turnover Research</h1>
        <Segmented value={asset} options={ASSETS} onChange={setAsset} label="Asset" />
      </div>

      <Panel
        title="Research contracts vs model (Kalshi public quotes, read-only)"
        tip="Score = ($1·p − C) / (C·τ). C = ask + Kalshi fee + slippage; τ in hours. Conservative uses p minus model uncertainty."
        right={<>{opps.data && <span className="text-[11px] text-muted">spot {fmtPrice(opps.data.spot)} <QualityBadge q={opps.data.spot_quality} /></span>}<Freshness at={opps.updatedAt} stale={opps.stale} budgetS={120} /></>}
      >
        <p className="mb-2 text-[11px] text-warn">{opps.data?.label ?? "Research observations only. This application never places orders."}</p>
        {opps.error && <ErrorBox error={opps.error} onRetry={opps.reload} />}
        {!opps.data && !opps.error && <LoadingBlock rows={6} />}
        {opps.data && (opps.data.rows.length === 0 ? <Empty>No open contracts returned.</Empty> : (
          <div className="overflow-x-auto">
            <table className="w-full min-w-[900px] text-[12px]">
              <thead className="text-[10px] uppercase tracking-wider text-muted">
                <tr className="border-b border-line text-left">
                  <th className="py-1">Contract</th><th>Closes</th><th>τ (h)</th><th>Yes ask</th><th>No ask</th><th title="Model probability that price > strike at close">p(YES)</th>
                  <th>Method</th><th title="Probability uncertainty haircut">±unc.</th><th title="EV per $1 contract / conservative turnover score">YES EV / score</th><th>NO EV / score</th>
                </tr>
              </thead>
              <tbody>
                {opps.data.rows.map((r) => (
                  <tr key={r.ticker} className="border-b border-line">
                    <td className="py-1"><a href={r.url} target="_blank" rel="noopener noreferrer" className="hover:text-accent">{r.subtitle}</a></td>
                    <td className="num">{fmtTime(r.close_time, settings.timezone)}</td>
                    <td className="num">{fmtNum(r.tau_hours, 2)}</td>
                    <td className="num">{fmtNum(r.yes_ask, 2)}</td>
                    <td className="num">{fmtNum(r.no_ask, 2)}</td>
                    <td className="num">{fmtProb(r.probability.p)}</td>
                    <td>{r.probability.method === "ensemble" ? <Pill tone="accent">ensemble</Pill> : <Pill tone="warn" title={r.probability.method}>statistical only</Pill>}</td>
                    <td className="num text-muted">{fmtProb(r.uncertainty)}</td>
                    <td><ScoreCell t={r.yes} /></td>
                    <td><ScoreCell t={r.no} /></td>
                  </tr>
                ))}
              </tbody>
            </table>
            <p className="mt-1 text-[10px] text-muted">Rows are ranked by the better of the two conservative scores (highest first), not by strike. Green = positive EV even after the uncertainty haircut; amber = positive only at the point estimate. Contracts beyond the 60-minute model horizon use the driftless baseline only.</p>
          </div>
        ))}
      </Panel>

      <div className="grid grid-cols-1 gap-3 lg:grid-cols-3">
        <Panel title="Capital turnover calculator" tip="Theoretical calculation with a simulated entry cost">
          <div className="grid grid-cols-2 gap-2">
            {(["p", "price", "tau_hours", "slippage", "uncertainty"] as const).map((k) => (
              <Field key={k} label={k.replace("_", " ")}>
                <input className={inputCls} type="number" step="any" value={calc[k]} onChange={(e) => setCalc({ ...calc, [k]: Number(e.target.value) })} aria-label={k} />
              </Field>
            ))}
          </div>
          <Button variant="primary" className="mt-2" onClick={runCalc}>Calculate</Button>
          <ErrorBox error={calcErr} compact />
          {calcRes && (
            <div className="mt-3 grid grid-cols-2 gap-3">
              <Stat label="All-in cost C" value={fmtNum(calcRes.cost, 4)} sub={`fee ${fmtNum(calcRes.fee, 4)}`} />
              <Stat label="Break-even p" value={fmtProb(calcRes.break_even_probability)} />
              <Stat label="Expected value" value={<span className={calcRes.expected_value > 0 ? "text-up" : "text-down"}>{fmtNum(calcRes.expected_value, 4)}</span>} sub={`ROI ${fmtPct(calcRes.roi * 100)}`} />
              <Stat label="Conservative EV" value={<span className={calcRes.expected_value_conservative > 0 ? "text-up" : "text-down"}>{fmtNum(calcRes.expected_value_conservative, 4)}</span>} />
              <Stat label="Score /h" value={fmtNum(calcRes.score, 4)} />
              <Stat label="Conservative score" value={fmtNum(calcRes.score_conservative, 4)} />
              <p className="col-span-2 text-[11px] text-muted">{calcRes.observation}</p>
            </div>
          )}
        </Panel>

        <Panel title={<>Monte Carlo center <SimTag /></>} className="lg:col-span-2" tip="True win probability per trade = p_est − bias + N(0, error_sd): model error is part of the risk.">
          <div className="grid grid-cols-2 gap-2 sm:grid-cols-5">
            <Field label="p estimate">{num("p_est")}</Field>
            <Field label="price">{num("price")}</Field>
            <Field label="fee / contract">{num("fee")}</Field>
            <Field label="slippage">{num("slippage")}</Field>
            <Field label="pred. error sd">{num("error_sd")}</Field>
            <Field label="model bias">{num("bias")}</Field>
            <Field label="stake fraction">{num("fraction")}</Field>
            <Field label="trades">{num("n_trades")}</Field>
            <Field label="paths">{num("n_paths")}</Field>
            <Field label="start equity">{num("start_equity")}</Field>
          </div>
          <Button variant="primary" className="mt-2" disabled={mcBusy} onClick={runMc}>{mcBusy ? "Simulating…" : "Run simulation"}</Button>
          <ErrorBox error={mcErr} compact />
          {mcRes && st && (
            <div className="mt-3 space-y-3">
              <p className="text-[11px] font-semibold text-sim">{mcRes.label}</p>
              <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
                <Stat label="Median return" value={fmtPct(st.median_return * 100)} />
                <Stat label="P(loss)" value={fmtProb(st.p_loss)} />
                <Stat label="Median max DD" value={fmtProb(st.max_drawdown_median)} sub={`p95 ${fmtProb(st.max_drawdown_p95)}`} />
                <Stat label="90% CI return" value={<span className="text-sm">{fmtPct((mcRes.stats.return_ci90 as number[])[0] * 100, 1)} … {fmtPct((mcRes.stats.return_ci90 as number[])[1] * 100, 1)}</span>} />
                <Stat label="Theoretical EV/contract" value={fmtNum(mcRes.theoretical_ev_per_contract, 4)} sub={`cost ${fmtNum(mcRes.all_in_cost, 4)}`} />
                <Stat label="P(DD > 20%)" value={fmtProb(st.p_drawdown_gt_20pct)} />
                <Stat label="P(lose half)" value={fmtProb(st.p_ruin_50pct)} />
                <Stat label="CVaR 95%" value={fmtPct(st.cvar95_return * 100)} />
              </div>
              <div>
                <div className="text-[10px] uppercase tracking-wider text-muted">Equity paths (percentile fan, simulated)</div>
                <FanChart data={fan} yFmt={(v) => fmtUsd(v, 0)} />
              </div>
              <div className="grid grid-cols-1 gap-3 md:grid-cols-2">
                <div><div className="text-[10px] uppercase tracking-wider text-muted">Final return distribution</div><Histogram counts={mcRes.return_hist.counts} edges={mcRes.return_hist.edges} fmt={(v) => `${(v * 100).toFixed(0)}%`} /></div>
                <div><div className="text-[10px] uppercase tracking-wider text-muted">Max drawdown distribution</div><Histogram counts={mcRes.drawdown_hist.counts} edges={mcRes.drawdown_hist.edges} fmt={(v) => `${(v * 100).toFixed(0)}%`} color="var(--down)" /></div>
              </div>
            </div>
          )}
          {sens && (
            <div className="mt-3 grid gap-3 md:grid-cols-2">
              {Object.entries(sens.grids).map(([k, rows]) => (
                <div key={k}>
                  <div className="text-[10px] uppercase tracking-wider text-muted">Sensitivity: {k.replace("_", " ")} → median return & P(loss)</div>
                  <LinesChart data={rows.map((r) => ({ v: r.value, med: r.median_return, ploss: r.p_loss }))} x="v" height={140}
                    series={[{ key: "med", color: "var(--sim)", name: "median return" }, { key: "ploss", color: "var(--down)", name: "P(loss)" }]}
                    yFmt={(v) => `${(v * 100).toFixed(0)}%`} />
                </div>
              ))}
            </div>
          )}
          {!mcRes && !mcBusy && <Empty>Configure parameters and run. Results are hypothetical simulations, never historical performance.</Empty>}
        </Panel>
      </div>
    </div>
  );
}
