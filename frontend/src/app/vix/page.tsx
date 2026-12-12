"use client";

import clsx from "clsx";
import { useMemo } from "react";
import { LinesChart } from "@/components/charts";
import { ExplainButton, KV } from "@/components/trading";
import { VixRiskMeter } from "@/components/vixRisk";
import { Empty, ErrorBox, Freshness, LoadingBlock, Panel, Pill, QualityBadge, SimTag, Stat } from "@/components/ui";
import { fmtFrac, fmtNum, fmtUsd, signClass } from "@/lib/format";
import { useApi } from "@/lib/useApi";

interface VixResp {
  current: number; previous_close: number | null; change_pct: number | null;
  quote: { source: string; quality: string; as_of: string | null } | null; daily_as_of: string;
  regime: { name: string; sizing_multiplier: number; description: string }; trend: string; phase: string;
  moving_averages: Record<string, number | null>; change_5d: number | null; change_20d: number | null;
  percentile_1y: number | null; percentile_5y: number | null;
  high_52w: { value: number; date: string }; low_52w: { value: number; date: string }; all_sample_high: { value: number; date: string };
  vix_historical_vol_20d: number | null; daily_change_zscore: number | null; errors: Record<string, string>; disclaimer: string;
  term_structure?: { vix3m: number; ratio_vix_to_vix3m: number; state: string; explanation: string };
  vvix?: { value: number; explanation: string };
  spx?: { last: number; change_1d: number | null; change_20d: number | null; realized_vol_20d_pct: number | null; implied_minus_realized: number | null; corr_daily_changes_60d: number | null; explanation: string };
  base_rates?: { available: boolean; reason?: string; regime?: string; horizon_trading_days?: number; n_days?: number; sample?: { start: string; end: string };
    spx_forward_return?: { median: number; p10: number; p90: number; share_positive: number };
    spx_forward_return_all_days?: { median: number; p10: number; p90: number; share_positive: number };
    vix_forward_change?: { median: number; p10: number; p90: number }; caveat?: string };
  history: { t: number; vix: number; spx?: number; sma20?: number | null; sma50?: number | null }[];
  history_long: { t: number; vix: number }[];
  intraday: { t: number; vix: number }[];
  unusual: { flag: string; detail: string }[];
  assessment: { facts: string[]; interpretation: string[]; risk_environment: string; scenarios: { name: string; condition: string; implication: string }[]; uncertainty: string[] };
  key_levels?: { level: number; meaning: string; pct_days_below: number | null; last_close_above: string | null }[];
  buy_environment?: BuyEnv;
}
interface BuyEnv {
  assessment: string; assessment_text: string; score: number; outlook: string; why: string[]; principles: string[]; method: string;
  signals: { signal: string; points: number; effect: string; text: string; topic: string }[];
  strategy: { key: string; name: string; explanation: string };
  spx: { last: number; sma50: number | null; sma200: number | null; drawdown_from_52w_high: number | null; worst_5d_return_last_month: number | null } | null;
  breadth: { equal_weight_vs_cap_weight_20d?: number | null; pct_above_sma50?: number | null; pct_above_sma200?: number | null; sample?: number; sample_note?: string; equal_weight_note?: string } | null;
  sentiment: { average_tone: number; n: number; hours: number; note: string } | null;
}
const ENV_TONE: Record<string, string> = { attractive: "border-up/60 bg-up/10 text-up", improving: "border-accent/60 bg-accent/10 text-accent", neutral: "border-line bg-panel2 text-fg", elevated_risk: "border-warn/60 bg-warn/10 text-warn", unfavorable: "border-down/60 bg-down/10 text-down" };

function BuyEnvironment({ b }: { b: BuyEnv }) {
  return (
    <div className="space-y-3 text-[12px]" data-testid="buy-environment">
      <div className="grid grid-cols-1 gap-3 md:grid-cols-3">
        <div className={clsx("rounded border p-2", ENV_TONE[b.assessment] ?? "border-line")}>
          <div className="text-[10px] uppercase tracking-wider opacity-80">Assessment <ExplainButton topic="vix_buy_environment" context={b.why.join(" ")} /></div>
          <div className="text-base font-semibold">{b.assessment_text}</div>
          <div className="num text-[11px] opacity-80">net score {b.score > 0 ? "+" : ""}{b.score.toFixed(2)}</div>
        </div>
        <div className="rounded border border-line p-2">
          <div className="text-[10px] uppercase tracking-wider text-muted">AI market outlook</div>
          <div className={clsx("text-base font-semibold", b.outlook === "bullish" ? "text-up" : b.outlook === "bearish" ? "text-down" : "")}>{b.outlook}</div>
          <div className="text-[10px] text-muted">rules-based reading, not a forecast</div>
        </div>
        <div className="rounded border border-line p-2">
          <div className="text-[10px] uppercase tracking-wider text-muted">Buying strategy</div>
          <div className="font-semibold">{b.strategy.name}</div>
          <div className="text-[11px] text-muted">{b.strategy.explanation}</div>
        </div>
      </div>
      <div className="grid grid-cols-1 gap-3 lg:grid-cols-3">
        <div className="lg:col-span-2">
          <div className="mb-1 text-[10px] uppercase tracking-wider text-muted">Why — every signal and its weight</div>
          <table className="w-full text-[11px]">
            <tbody>
              {b.signals.map((sg) => (
                <tr key={sg.signal} className="border-t border-line align-top">
                  <td className="w-40 py-1 font-semibold">{sg.signal} <ExplainButton topic={sg.topic} context={sg.text} /></td>
                  <td className={clsx("num w-12 text-right", sg.points > 0 ? "text-up" : sg.points < 0 ? "text-down" : "text-muted")}>{sg.points > 0 ? "+" : ""}{sg.points.toFixed(2)}</td>
                  <td className="pl-2">{sg.text}</td>
                </tr>
              ))}
            </tbody>
          </table>
          <ul className="mt-1 list-disc pl-4 text-[11px]">{b.why.map((w) => <li key={w}>{w}</li>)}</ul>
        </div>
        <div className="space-y-0.5">
          <div className="mb-1 text-[10px] uppercase tracking-wider text-muted">Context</div>
          {b.spx && <>
            <KV k="S&P 500 vs SMA50 / SMA200" v={`${b.spx.sma50 ? fmtFrac(b.spx.last / b.spx.sma50 - 1, 1) : "—"} / ${b.spx.sma200 ? fmtFrac(b.spx.last / b.spx.sma200 - 1, 1) : "—"}`} />
            <KV k="Drawdown from 52w high" v={fmtFrac(b.spx.drawdown_from_52w_high, 1)} />
            <KV k="Worst 5-day return (1 mo)" v={fmtFrac(b.spx.worst_5d_return_last_month, 1)} />
          </>}
          <KV k={<>RSP vs SPY 20d <ExplainButton topic="breadth" context={b.breadth?.equal_weight_note} /></>} v={fmtFrac(b.breadth?.equal_weight_vs_cap_weight_20d ?? null, 1)} />
          <KV k="Above SMA50 / SMA200" v={b.breadth?.pct_above_sma50 != null ? `${fmtFrac(b.breadth.pct_above_sma50, 0, false)} / ${fmtFrac(b.breadth.pct_above_sma200 ?? null, 0, false)}` : "—"} />
          {b.breadth?.sample_note && <p className="text-[10px] text-muted">{b.breadth.sample_note}</p>}
          <KV k={<>Headline tone <ExplainButton topic="sentiment" context={b.sentiment?.note} /></>} v={b.sentiment ? `${b.sentiment.average_tone.toFixed(2)} (n=${b.sentiment.n}, ${b.sentiment.hours}h)` : "insufficient headlines"} />
        </div>
      </div>
      <ul className="list-disc pl-4 text-[10px] text-muted">{b.principles.map((p) => <li key={p}>{p}</li>)}</ul>
      <p className="text-[10px] text-muted">{b.method}</p>
    </div>
  );
}
interface Impact {
  regime: VixResp["regime"]; vix: number; exposure_pct: number; cash_pct: number | null; portfolio_beta_estimate: number | null;
  implied_1sd_daily_spx_move_pct: number | null; implied_1sd_daily_portfolio_move: number | null;
  positions: { symbol: string; weight: number | null; beta_120d: number | null; stop_distance_pct: number | null }[];
  agent_policy: { sizing_multiplier: number; new_entries_allowed: boolean; explanation: string }; notes: string[];
}

const REGIME_COLOR: Record<string, string> = { very_low: "text-up", low: "text-up", normal: "text-accent", elevated: "text-warn", high: "text-down", extreme: "text-down" };
const d = (t: unknown) => new Date((t as number) * 1000).toLocaleDateString("en-US", { month: "short", day: "numeric", year: "2-digit" });
const hm = (t: unknown) => new Date((t as number) * 1000).toLocaleString("en-US", { weekday: "short", hour: "2-digit", minute: "2-digit", hour12: false });

export default function VixPage() {
  const v = useApi<VixResp>("/vix", 120000, 90000);
  const imp = useApi<Impact>("/vix/portfolio", 300000, 90000);
  const x = v.data;
  const spxRel = useMemo(() => {
    if (!x?.history.length || x.history[0].spx === undefined) return [];
    const base = x.history.find((h) => h.spx)?.spx ?? 1;
    const vb = x.history[0].vix || 1;
    return x.history.map((h) => ({ t: h.t, vix: (h.vix / vb) * 100, spx: h.spx ? (h.spx / base) * 100 : null }));
  }, [x]);

  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h1 className="flex items-center gap-2 text-sm font-semibold uppercase tracking-[0.2em] text-muted">VIX Market Intelligence <ExplainButton topic="vix" /></h1>
        <div className="flex items-center gap-2">
          {x?.quote && <QualityBadge q={x.quote.quality} />}
          <Freshness at={v.updatedAt} stale={v.stale} budgetS={300} />
        </div>
      </div>
      {v.error && !x && <ErrorBox error={v.error} onRetry={v.reload} />}
      {!x && !v.error && <LoadingBlock rows={6} />}
      {x && (
        <>
          <div role="note" className="rounded border border-warn/40 bg-warn/5 px-3 py-1.5 text-[11px] text-warn">{x.disclaimer}</div>
          <div className="grid grid-cols-2 gap-3 md:grid-cols-4 xl:grid-cols-8">
            <Stat label="VIX" value={fmtNum(x.current)} sub={<span className={signClass(x.change_pct)}>{fmtFrac(x.change_pct)} vs prev close</span>} />
            <Stat label="Regime" value={<span className={REGIME_COLOR[x.regime.name]}>{x.regime.name.replace("_", " ")}</span>} sub={`risk: ${x.assessment.risk_environment}`} />
            <Stat label="Trend / phase" value={x.trend} sub={x.phase} />
            <Stat label="5d / 20d" value={<span className={signClass(x.change_5d)}>{fmtFrac(x.change_5d, 1)}</span>} sub={<span className={signClass(x.change_20d)}>{fmtFrac(x.change_20d, 1)}</span>} />
            <Stat label="Percentile 1y / 5y" value={fmtFrac(x.percentile_1y, 0, false)} sub={fmtFrac(x.percentile_5y, 0, false)} />
            <Stat label="52w high / low" value={fmtNum(x.high_52w.value)} sub={`${fmtNum(x.low_52w.value)} (${x.low_52w.date})`} />
            <Stat label="VIX vol (20d)" value={fmtFrac(x.vix_historical_vol_20d, 0, false)} tip="Annualized volatility of daily VIX changes" />
            <Stat label="Term structure" value={x.term_structure ? x.term_structure.state : "n/a"} sub={x.term_structure ? `VIX/VIX3M ${x.term_structure.ratio_vix_to_vix3m.toFixed(2)}` : ""} />
          </div>

          <VixRiskMeter />

          {x.buy_environment && (
            <Panel title="Is this a good time to buy?" id="buy-environment">
              <BuyEnvironment b={x.buy_environment} />
            </Panel>
          )}

          <div className="grid grid-cols-1 gap-3 lg:grid-cols-3">
            <Panel title="VIX · 1 year with moving averages" className="lg:col-span-2" right={<span className="text-[10px] text-muted">daily, as of {x.daily_as_of.slice(0, 10)}</span>}>
              <LinesChart data={x.history} x="t" xFmt={d} height={260}
                series={[{ key: "vix", color: "var(--warn)", name: "VIX" }, { key: "sma20", color: "var(--accent)", name: "SMA20", dashed: true }, { key: "sma50", color: "var(--sim)", name: "SMA50", dashed: true }]}
                refY={[12, 20, 30]} yFmt={(n) => n.toFixed(1)} />
              <p className="text-[10px] text-muted">Reference lines at 12 / 20 / 30. Regime bands: &lt;12 very low · 12-16 low · 16-20 normal · 20-25 elevated · 25-35 high · &gt;35 extreme.</p>
            </Panel>
            <Panel title="Intraday (5-minute, last 5 sessions)">
              {x.intraday.length ? <LinesChart data={x.intraday} x="t" xFmt={hm} height={260} series={[{ key: "vix", color: "var(--warn)", name: "VIX" }]} yFmt={(n) => n.toFixed(2)} />
                : <Empty>Intraday data unavailable{x.errors.intraday ? `: ${x.errors.intraday}` : "."}</Empty>}
            </Panel>
          </div>

          <div className="grid grid-cols-1 gap-3 lg:grid-cols-3">
            <Panel title="VIX vs S&P 500 (rebased to 100)" className="lg:col-span-2" tip={x.spx?.explanation}>
              {spxRel.length ? <LinesChart data={spxRel} x="t" xFmt={d} height={220} series={[{ key: "vix", color: "var(--warn)", name: "VIX" }, { key: "spx", color: "var(--up)", name: "S&P 500" }]} yFmt={(n) => n.toFixed(0)} />
                : <Empty>S&P 500 data unavailable{x.errors.spx ? `: ${x.errors.spx}` : "."}</Empty>}
            </Panel>
            <Panel title="Comparison & structure">
              {x.spx && (
                <>
                  <KV k="S&P 500" v={`${fmtNum(x.spx.last)} (${fmtFrac(x.spx.change_1d)})`} />
                  <KV k="S&P 500 20d" v={fmtFrac(x.spx.change_20d)} />
                  <KV k="Realized vol 20d (S&P)" v={`${fmtNum(x.spx.realized_vol_20d_pct, 1)}`} />
                  <KV k="Implied − realized" v={fmtNum(x.spx.implied_minus_realized, 1)} />
                  <KV k="Corr. daily changes 60d" v={fmtNum(x.spx.corr_daily_changes_60d, 2)} />
                </>
              )}
              {x.term_structure && <KV k={<>VIX3M <ExplainButton topic="term_structure" /></>} v={fmtNum(x.term_structure.vix3m)} />}
              {x.vvix && <KV k="VVIX" v={fmtNum(x.vvix.value)} />}
              {Object.entries(x.moving_averages).map(([k, val]) => <KV key={k} k={`SMA ${k}`} v={fmtNum(val)} />)}
              <KV k="Sample high" v={`${fmtNum(x.all_sample_high.value)} (${x.all_sample_high.date})`} />
            </Panel>
          </div>

          <div className="grid grid-cols-1 gap-3 lg:grid-cols-3">
            <Panel title="VIX · long-term history with key levels" className="lg:col-span-2" right={<span className="text-[10px] text-muted">historical daily closes</span>}>
              {x.history_long.length ? <LinesChart data={x.history_long} x="t" xFmt={d} height={220} series={[{ key: "vix", color: "var(--warn)", name: "VIX" }]}
                refY={(x.key_levels ?? []).map((k) => k.level)} yFmt={(n) => n.toFixed(0)} /> : <Empty>Long-term history unavailable.</Empty>}
            </Panel>
            <Panel title="Important historical levels">
              {(x.key_levels ?? []).length ? (
                <table className="w-full text-[11px]" data-testid="vix-key-levels">
                  <thead className="text-left text-[10px] uppercase text-muted"><tr><th>Level</th><th className="text-right" title="Share of days in the sample that closed below this level">Days below</th><th>Last close above</th></tr></thead>
                  <tbody>{x.key_levels!.map((k) => (
                    <tr key={k.level} className="border-t border-line align-top" title={k.meaning}>
                      <td className={clsx("num py-0.5 font-semibold", x.current >= k.level ? "text-warn" : "")}>{k.level}</td>
                      <td className="num text-right">{fmtFrac(k.pct_days_below, 0, false)}</td>
                      <td className="num">{k.last_close_above ?? "never in sample"}<div className="text-[10px] text-muted">{k.meaning}</div></td>
                    </tr>
                  ))}</tbody>
                </table>
              ) : <Empty>Key levels unavailable.</Empty>}
              <p className="mt-1 text-[10px] text-muted">Expansion / contraction phase now: <b>{x.phase}</b>. Percentages are measured from the stored sample, not assumed.</p>
            </Panel>
          </div>

          <div className="grid grid-cols-1 gap-3 lg:grid-cols-3">
            <Panel title="AI assessment (rules)" className="lg:col-span-2">
              <div className="grid grid-cols-1 gap-3 md:grid-cols-3 text-[12px]">
                <div><div className="mb-1 text-[10px] uppercase tracking-wider text-accent">Facts</div><ul className="list-disc space-y-1 pl-4">{x.assessment.facts.map((f) => <li key={f}>{f}</li>)}</ul></div>
                <div><div className="mb-1 text-[10px] uppercase tracking-wider text-sim">Interpretation</div><ul className="list-disc space-y-1 pl-4">{x.assessment.interpretation.map((f) => <li key={f}>{f}</li>)}</ul></div>
                <div><div className="mb-1 text-[10px] uppercase tracking-wider text-warn">Uncertainty</div><ul className="list-disc space-y-1 pl-4">{x.assessment.uncertainty.map((f) => <li key={f}>{f}</li>)}</ul></div>
              </div>
              <div className="mt-3 grid grid-cols-1 gap-2 md:grid-cols-3">
                {x.assessment.scenarios.map((s) => (
                  <div key={s.name} className="rounded border border-line p-2 text-[11px]">
                    <div className="font-semibold">{s.name}</div>
                    <div className="text-muted">If: {s.condition}</div>
                    <div>{s.implication}</div>
                  </div>
                ))}
              </div>
              <p className="mt-2 text-[10px] text-muted">Scenarios are conditional descriptions, not probabilities or forecasts.</p>
            </Panel>
            <Panel title="Unusual conditions & base rates">
              {x.unusual.length ? (
                <ul className="mb-3 space-y-1 text-[12px]">{x.unusual.map((u) => <li key={u.flag}><Pill tone="warn">{u.flag.replaceAll("_", " ")}</Pill> {u.detail}</li>)}</ul>
              ) : <p className="mb-3 text-[12px] text-muted">No unusual conditions flagged.</p>}
              {x.base_rates?.available ? (
                <div className="text-[12px]">
                  <div className="mb-1 text-[10px] uppercase tracking-wider text-muted">Historical base rate · {x.base_rates.horizon_trading_days} trading days</div>
                  <p className="mb-1">On {x.base_rates.n_days} days in the &quot;{x.base_rates.regime}&quot; regime ({x.base_rates.sample?.start} – {x.base_rates.sample?.end}):</p>
                  <KV k="S&P 500 median fwd return" v={`${fmtFrac(x.base_rates.spx_forward_return?.median)} (all days ${fmtFrac(x.base_rates.spx_forward_return_all_days?.median)})`} />
                  <KV k="10th / 90th percentile" v={`${fmtFrac(x.base_rates.spx_forward_return?.p10)} / ${fmtFrac(x.base_rates.spx_forward_return?.p90)}`} />
                  <KV k="Share positive" v={fmtFrac(x.base_rates.spx_forward_return?.share_positive, 0, false)} />
                  <KV k="VIX median change" v={fmtNum(x.base_rates.vix_forward_change?.median)} />
                  <p className="mt-1 text-[10px] text-muted">{x.base_rates.caveat}</p>
                </div>
              ) : <p className="text-[11px] text-muted">Base rates unavailable: {x.base_rates?.reason ?? "no data"}</p>}
            </Panel>
          </div>
        </>
      )}

      <Panel title={<>What does this mean for my portfolio? <SimTag /></>} id="portfolio-impact">
        {imp.error && !imp.data && <ErrorBox error={imp.error} onRetry={imp.reload} />}
        {!imp.data && !imp.error && <LoadingBlock />}
        {imp.data && (
          <div className="grid grid-cols-1 gap-3 md:grid-cols-3 text-[12px]">
            <div>
              <p className={clsx("mb-2 font-semibold", REGIME_COLOR[imp.data.regime.name])}>{imp.data.agent_policy.explanation}</p>
              <p className="mb-2">{imp.data.regime.description}</p>
              <KV k="New entries allowed" v={imp.data.agent_policy.new_entries_allowed ? "yes" : "no"} />
              <KV k="Sizing multiplier" v={imp.data.agent_policy.sizing_multiplier.toFixed(2)} />
            </div>
            <div>
              <KV k="Exposure" v={fmtFrac(imp.data.exposure_pct, 1, false)} />
              <KV k="Cash" v={fmtFrac(imp.data.cash_pct, 1, false)} />
              <KV k="Portfolio beta (est.)" v={fmtNum(imp.data.portfolio_beta_estimate, 2)} />
              <KV k="Implied 1σ daily S&P move" v={fmtFrac(imp.data.implied_1sd_daily_spx_move_pct, 2, false)} />
              <KV k="≈ 1σ daily portfolio move" v={fmtUsd(imp.data.implied_1sd_daily_portfolio_move, 0)} />
            </div>
            <div>
              {imp.data.positions.length ? (
                <table className="w-full text-[11px]">
                  <thead className="text-left text-[10px] uppercase text-muted"><tr><th>Ticker</th><th className="text-right">Weight</th><th className="text-right">Beta</th><th className="text-right">To stop</th></tr></thead>
                  <tbody>{imp.data.positions.map((p) => (
                    <tr key={p.symbol} className="border-t border-line"><td>{p.symbol}</td><td className="num text-right">{fmtFrac(p.weight, 1, false)}</td><td className="num text-right">{fmtNum(p.beta_120d, 2)}</td><td className="num text-right">{fmtFrac(p.stop_distance_pct, 1, false)}</td></tr>
                  ))}</tbody>
                </table>
              ) : <Empty>No open simulated positions.</Empty>}
              <ul className="mt-2 list-disc pl-4 text-[10px] text-muted">{imp.data.notes.map((n) => <li key={n}>{n}</li>)}</ul>
            </div>
          </div>
        )}
      </Panel>
    </div>
  );
}
