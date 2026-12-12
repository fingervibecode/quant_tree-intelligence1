"use client";

import clsx from "clsx";
import { Empty, ErrorBox, LoadingBlock, Panel, Pill } from "@/components/ui";
import { fmtFrac, fmtNum } from "@/lib/format";
import { useApi } from "@/lib/useApi";

interface Agg { n: number; mean: number | null; median: number | null; share_positive: number | null; positive: number; negative: number; worst: number | null; best: number | null }
interface Episode { date: string; vix: number; vix_direction: string; spx_prior_20d: number | null; spx_1w: number | null; spx_1m: number | null; spx_3m: number | null; regime_days: number }
interface VixRisk {
  level: string; label: string; index: number; levels: { key: string; label: string }[]; composite: number; vix: number;
  factors: { factor: string; score: number; value: unknown; explanation: string }[];
  analogs: { criteria: string; episodes: Episode[]; aggregate: Record<string, Agg>; unconditional: Record<string, { mean: number | null; share_positive: number | null; n: number }>; observations: number; period: string; reliability: string; note: string };
  what_it_means: { question: string; text: string; caveat: string }; how_ai_adjusts: { question: string; steps: string[]; applied: string }; source: string;
}

const COLORS = ["#22c55e", "#84cc16", "#eab308", "#f97316", "#ef4444", "#b91c1c"];
const H: Record<string, string> = { "1w": "1 week", "1m": "1 month", "3m": "3 months" };

export function VixRiskMeter() {
  const r = useApi<VixRisk>("/intel/vix-risk", 300000, 90000);
  if (r.error && !r.data) return <ErrorBox error={r.error} onRetry={r.reload} compact />;
  if (!r.data) return <LoadingBlock rows={4} />;
  const d = r.data;
  return (
    <div className="space-y-3" data-testid="vix-risk-meter">
      <Panel title="VIX risk meter" tip="Combines VIX level, daily change, percentile, term structure, S&P 500 trend, breadth, realized volatility, volatility expansion and upcoming economic events (each 0-5).">
        <div className="flex flex-wrap items-center gap-1" role="meter" aria-valuenow={d.index} aria-valuemin={0} aria-valuemax={5} aria-label={`Risk level: ${d.label}`}>
          {d.levels.map((l, i) => (
            <div key={l.key} className={clsx("flex-1 rounded px-2 py-1.5 text-center text-[11px] font-semibold", i === d.index ? "text-bg ring-2 ring-fg" : "text-bg/80 opacity-35")}
              style={{ background: COLORS[i], minWidth: 90 }}>{l.label}</div>
          ))}
        </div>
        <p className="mt-2 text-sm"><b>{d.label}</b> <span className="text-muted">(composite {d.composite.toFixed(2)} / 5 · VIX {fmtNum(d.vix, 2)})</span></p>
        <table className="mt-2 w-full text-xs"><tbody>{d.factors.map((f) => (
          <tr key={f.factor} className="border-t border-line/40"><td className="py-0.5 pr-2">{f.factor}</td>
            <td className="w-28"><div className="h-1.5 rounded bg-line"><div className="h-1.5 rounded" style={{ width: `${(f.score / 5) * 100}%`, background: COLORS[Math.min(5, Math.round(f.score))] }} /></div></td>
            <td className="num w-8 text-right">{f.score.toFixed(1)}</td><td className="pl-2 text-muted">{f.explanation}</td></tr>))}</tbody></table>
      </Panel>
      <div className="grid gap-3 lg:grid-cols-2">
        <Panel title={d.what_it_means.question}><p className="text-xs leading-relaxed">{d.what_it_means.text}</p><p className="mt-1 text-[11px] text-warn">{d.what_it_means.caveat}</p></Panel>
        <Panel title={d.how_ai_adjusts.question}><ul className="list-disc space-y-0.5 pl-4 text-xs">{d.how_ai_adjusts.steps.map((s, i) => <li key={i}>{s}</li>)}</ul><p className="mt-1 text-[11px] text-muted">{d.how_ai_adjusts.applied}</p></Panel>
      </div>
      <Panel title="Historical analogs: what followed similar VIX readings" right={<Pill tone={d.analogs.reliability === "adequate" ? "up" : d.analogs.reliability === "limited" ? "warn" : "down"}>{d.analogs.observations} episodes · {d.analogs.reliability}</Pill>}>
        <p className="text-[11px] text-muted">{d.analogs.criteria} Sample {d.analogs.period}.</p>
        <div className="mt-2 overflow-x-auto">
          <table className="w-full text-xs">
            <thead className="text-muted"><tr className="text-left"><th className="font-normal">S&amp;P 500 afterwards</th><th className="font-normal">n</th><th className="font-normal">Average</th><th className="font-normal">Median</th><th className="font-normal">Positive / negative</th><th className="font-normal">Worst</th><th className="font-normal">Best</th><th className="font-normal">All days (base rate)</th></tr></thead>
            <tbody>{Object.entries(d.analogs.aggregate).map(([k, a]) => (
              <tr key={k} className="border-t border-line/40"><td className="py-0.5">{H[k] ?? k}</td><td className="num">{a.n}</td>
                <td className={clsx("num", (a.mean ?? 0) >= 0 ? "text-up" : "text-down")}>{fmtFrac(a.mean, 2)}</td><td className="num">{fmtFrac(a.median, 2)}</td>
                <td className="num">{a.positive} / {a.negative} ({fmtFrac(a.share_positive, 0, false)})</td><td className="num text-down">{fmtFrac(a.worst, 1)}</td><td className="num text-up">{fmtFrac(a.best, 1)}</td>
                <td className="num text-muted">{fmtFrac(d.analogs.unconditional[k]?.mean, 2)} · {fmtFrac(d.analogs.unconditional[k]?.share_positive, 0, false)} up</td></tr>))}</tbody>
          </table>
        </div>
        {d.analogs.episodes.length ? (
          <details className="mt-2 text-xs"><summary className="cursor-pointer text-muted">Episodes ({d.analogs.episodes.length} most recent)</summary>
            <div className="max-h-72 overflow-auto">
              <table className="mt-1 w-full"><thead className="sticky top-0 bg-panel text-muted"><tr className="text-left"><th className="font-normal">Date</th><th className="font-normal">VIX</th><th className="font-normal">Direction</th><th className="font-normal">S&amp;P prior 20d</th><th className="font-normal">+1w</th><th className="font-normal">+1m</th><th className="font-normal">+3m</th><th className="font-normal">Regime lasted</th></tr></thead>
                <tbody>{d.analogs.episodes.map((e) => (
                  <tr key={e.date} className="border-t border-line/40"><td className="py-0.5">{e.date}</td><td className="num">{e.vix.toFixed(1)}</td><td>{e.vix_direction}</td><td className="num">{fmtFrac(e.spx_prior_20d, 1)}</td>
                    {[e.spx_1w, e.spx_1m, e.spx_3m].map((v, i) => <td key={i} className={clsx("num", v === null ? "text-muted" : v >= 0 ? "text-up" : "text-down")}>{v === null ? "—" : fmtFrac(v, 1)}</td>)}
                    <td className="num">{e.regime_days} days</td></tr>))}</tbody></table>
            </div>
          </details>
        ) : <Empty>No similar episodes.</Empty>}
        <p className="mt-2 text-[11px] text-muted">{d.analogs.note} Source: {d.source}</p>
      </Panel>
    </div>
  );
}
