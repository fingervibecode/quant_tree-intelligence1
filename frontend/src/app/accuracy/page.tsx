"use client";

import { ProbabilityBox, SnapshotNote } from "@/components/researchUi";
import { ExplainButton, KV } from "@/components/trading";
import { Empty, ErrorBox, LoadingBlock, Panel, Pill } from "@/components/ui";
import { fmtFrac, fmtNum } from "@/lib/format";
import type { Prob } from "@/lib/researchTypes";
import { useApi } from "@/lib/useApi";

interface Summ { calls: number; correct: number; accuracy: number | null; ci95: [number, number] | null; avg_return: number | null; avg_excess_vs_spy: number | null; reliability: string }
interface Pred { source: string; symbol: string; direction: string; status: string; made_on: string; horizon: number; strategy: string; regime: string; probability: number | null; outcome: { return?: number; correct?: boolean; excess_vs_spy?: number | null; missed_opportunity?: boolean } }
interface Acc {
  overall: Summ; open: number; total: number; false_bullish: number; false_bearish: number; missed_opportunities: Pred[];
  by_regime: Record<string, Summ>; by_timeframe: Record<string, Summ>; by_strategy: Record<string, Summ>;
  calibration: { brier: number | null; bins: { range: [number, number]; n: number; predicted: number; observed: number }[]; n: number; note: string };
  recent: Pred[]; definitions: Record<string, string>;
}

function SummRow({ name, s }: { name: string; s: Summ }) {
  return (
    <tr className="border-t border-line/60">
      <td className="py-0.5">{name}</td><td className="num text-right">{s.calls}</td>
      <td className="num text-right">{s.accuracy == null ? "—" : fmtFrac(s.accuracy, 0, false)}{s.ci95 && <span className="text-muted"> ({fmtFrac(s.ci95[0], 0, false)}–{fmtFrac(s.ci95[1], 0, false)})</span>}</td>
      <td className="num text-right">{fmtFrac(s.avg_return, 2)}</td><td className="num text-right">{fmtFrac(s.avg_excess_vs_spy, 2)}</td>
      <td><Pill tone={s.reliability === "adequate" ? "up" : s.reliability === "limited" ? "warn" : "muted"}>{s.reliability}</Pill></td>
    </tr>
  );
}

function Group({ title, m }: { title: string; m: Record<string, Summ> }) {
  const e = Object.entries(m);
  return (
    <Panel title={title}>
      {e.length ? (
        <table className="w-full text-[12px]">
          <thead className="text-left text-[10px] uppercase text-muted"><tr><th /><th className="text-right">Calls</th><th className="text-right">Correct (95% CI)</th><th className="text-right">Avg return</th><th className="text-right">vs SPY</th><th>Reliability</th></tr></thead>
          <tbody>{e.map(([k, s]) => <SummRow key={k} name={k} s={s} />)}</tbody>
        </table>
      ) : <Empty>No resolved predictions yet.</Empty>}
    </Panel>
  );
}

export default function AccuracyPage() {
  const d = useApi<Acc>("/research/accuracy", 300000, 30000);
  const eng = useApi<Prob>("/research/probability/engine", undefined, 30000);
  const r = d.data;
  return (
    <div className="space-y-3 p-3">
      <h1 className="text-lg font-semibold">Prediction Accuracy</h1>
      <p className="text-[12px] text-muted">Every recorded call (conviction rankings, confirmed day-trading setups) is checked automatically after its horizon. Results are never edited afterwards.</p>
      {d.error && <ErrorBox error={d.error} onRetry={d.reload} />}
      {!r && !d.error && <LoadingBlock rows={6} />}
      {r && (
        <>
          <div className="grid gap-3 md:grid-cols-4">
            <Panel title="Overall">
              <KV k="Recorded / open" v={`${r.total} / ${r.open}`} />
              <KV k="Resolved directional calls" v={r.overall.calls} />
              <KV k="Correct" v={r.overall.accuracy == null ? "—" : fmtFrac(r.overall.accuracy, 0, false)} />
              <KV k="Reliability" v={r.overall.reliability} />
            </Panel>
            <Panel title="Errors">
              <KV k="False bullish" v={r.false_bullish} />
              <KV k="False bearish" v={r.false_bearish} />
              <KV k="Missed opportunities" v={r.missed_opportunities.length} />
            </Panel>
            <Panel title="Calibration">
              <KV k={<>Brier score <ExplainButton topic="confidence_interval" label="ⓘ" /></>} v={fmtNum(r.calibration.brier, 3)} />
              <KV k="Calls with a probability" v={r.calibration.n} />
              <div className="text-[10px] text-muted">{r.calibration.note}</div>
            </Panel>
            <div><ProbabilityBox p={eng.data} title="Decision engine v2 — historical success rate" /></div>
          </div>
          {r.overall.calls < 30 && <div className="rounded border border-warn/40 bg-warn/5 px-3 py-2 text-[12px] text-warn">Too few resolved predictions for reliable accuracy statistics. Figures become meaningful after at least 30 (better 100+) resolved calls.</div>}
          <div className="grid gap-3 lg:grid-cols-3">
            <Group title="By market regime" m={r.by_regime} />
            <Group title="By timeframe" m={r.by_timeframe} />
            <Group title="By strategy" m={r.by_strategy} />
          </div>
          <Panel title="Recent predictions">
            {r.recent.length ? (
              <table className="w-full text-[12px]">
                <thead className="text-left text-[10px] uppercase text-muted"><tr><th>Made</th><th>Symbol</th><th>Source</th><th>Call</th><th className="text-right">Horizon</th><th>Status</th><th className="text-right">Return</th></tr></thead>
                <tbody>{r.recent.map((p, i) => (
                  <tr key={i} className="border-t border-line/60"><td className="num">{p.made_on}</td><td>{p.symbol}</td><td className="text-muted">{p.source}</td><td>{p.direction}</td><td className="num text-right">{p.horizon}d</td>
                    <td>{p.status === "resolved" ? (p.outcome.correct ? <span className="text-up">correct</span> : <span className="text-down">wrong</span>) : <span className="text-muted">{p.status}</span>}</td>
                    <td className="num text-right">{fmtFrac(p.outcome.return, 2)}</td></tr>
                ))}</tbody>
              </table>
            ) : <Empty>No predictions recorded yet.</Empty>}
          </Panel>
          <Panel title="Definitions">{Object.entries(r.definitions).map(([k, v]) => <div key={k} className="text-[12px]"><b>{k}:</b> {v}</div>)}</Panel>
          <SnapshotNote />
        </>
      )}
    </div>
  );
}
