"use client";

import clsx from "clsx";
import Link from "next/link";
import { LinesChart } from "@/components/charts";
import { Empty, ErrorBox, LoadingBlock, Panel, Pill, SimTag, Stat } from "@/components/ui";
import { fmtFrac, fmtUsd } from "@/lib/format";
import { useApi } from "@/lib/useApi";

interface StratRow { strategy: string; name: string; mean_expectancy: number; trades: number; tests: number }
interface CondAgg { condition: string; expectancy: number; trades: number }
interface Learned {
  agent: { closed_trades: number; reviews: number; wins: number; losses: number; curve: { t: string; pnl: number; cumulative: number; symbol: string }[]; note: string };
  most_common_mistake: { tag: string; text: string; count: number; all: { tag: string; text: string; count: number }[] } | null;
  best_strategy: StratRow | null; weakest_strategy: StratRow | null; strategy_ranking: StratRow[];
  best_condition: CondAgg | null; worst_condition: CondAgg | null; conditions: CondAgg[];
  deteriorating: { strategy: string; previous: number; now: number }[];
  fold_deterioration: { strategy: string; asset: string; timeframe: string; side: string; earlier_expectancy: number; latest_block_expectancy: number; latest_block_trades: number }[];
  forward: { resolved: number; by_strategy: { strategy: string; n: number; win_rate: number; expectancy: number }[]; by_condition: { condition: string; n: number; expectancy: number }[]; curve: { t: string; cumulative_return: number }[]; note: string };
  suggestions: string[];
  proposals: { strategy: string; version: string; status: string; reason: string; evaluation: { validation?: { original: Record<string, number>; modified: Record<string, number> } }; created_at: string }[];
  evolution: { run_id: number; date: string; tests: number; share_positive: number | null; mean_expectancy: number | null }[];
  principles: string[];
}

const pct = (v?: number | null) => fmtFrac(v, 2);

export default function LearnedPage() {
  const l = useApi<Learned>("/learning/summary", 300000, 30000);
  if (l.error && !l.data) return <ErrorBox error={l.error} onRetry={l.reload} />;
  if (!l.data) return <LoadingBlock rows={8} />;
  const d = l.data;
  const ag = d.agent;
  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-end justify-between gap-2">
        <div>
          <h1 className="text-lg font-semibold">What the AI has learned</h1>
          <p className="text-xs text-muted">Lessons from closed simulated trades, out-of-sample strategy research and forward-tracked setups. Rules change only through validated, versioned proposals.</p>
        </div>
        <SimTag text="Simulated trades" />
      </div>
      <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
        <Stat label="Closed agent trades" value={ag.closed_trades} sub={`${ag.wins} wins · ${ag.losses} losses`} />
        <Stat label="Post-trade reviews" value={ag.reviews} />
        <Stat label="Forward-tested setups resolved" value={d.forward.resolved} />
        <Stat label="Research runs" value={d.evolution.length} />
      </div>
      {ag.note && <p className="text-[11px] text-warn">{ag.note}</p>}
      <div className="grid gap-3 lg:grid-cols-3">
        <Panel title="Most common mistake">
          {d.most_common_mistake ? (
            <div className="text-xs"><p className="font-semibold">{d.most_common_mistake.text}</p><p className="text-muted">in {d.most_common_mistake.count} of {ag.losses} losing trades</p>
              <ul className="mt-2 space-y-0.5">{d.most_common_mistake.all.map((m) => <li key={m.tag} className="flex justify-between gap-2"><span>{m.text}</span><span className="num text-muted">{m.count}</span></li>)}</ul></div>
          ) : <Empty>No losing trades reviewed yet.</Empty>}
        </Panel>
        <Panel title="Best and weakest strategy" tip="Trade-weighted out-of-sample expectancy across all markets with ≥ 30 trades, latest research run.">
          <div className="space-y-2 text-xs">
            {d.best_strategy && <div><span className="text-muted">Best:</span> <Link className="text-accent hover:underline" href={`/tactics?s=${d.best_strategy.strategy}`}>{d.best_strategy.name}</Link> <span className="num text-up">{pct(d.best_strategy.mean_expectancy)}</span> <span className="text-muted">/ trade · {d.best_strategy.trades} trades in {d.best_strategy.tests} tests</span></div>}
            {d.weakest_strategy && <div><span className="text-muted">Weakest:</span> <Link className="text-accent hover:underline" href={`/tactics?s=${d.weakest_strategy.strategy}`}>{d.weakest_strategy.name}</Link> <span className="num text-down">{pct(d.weakest_strategy.mean_expectancy)}</span> <span className="text-muted">/ trade · {d.weakest_strategy.trades} trades</span></div>}
          </div>
        </Panel>
        <Panel title="Best and worst market condition" tip="Condition at entry across all strategy tests (≥ 100 trades).">
          <div className="space-y-2 text-xs">
            {d.best_condition && <div><span className="text-muted">Best:</span> {d.best_condition.condition} <span className="num text-up">{pct(d.best_condition.expectancy)}</span> <span className="text-muted">n={d.best_condition.trades}</span></div>}
            {d.worst_condition && <div><span className="text-muted">Worst:</span> {d.worst_condition.condition} <span className="num text-down">{pct(d.worst_condition.expectancy)}</span> <span className="text-muted">n={d.worst_condition.trades}</span></div>}
          </div>
        </Panel>
      </div>
      <Panel title="Suggested improvements" tip="Suggestions are hypotheses. A rule change is only proposed as a new version after validation on unseen data, and is never applied automatically.">
        {d.suggestions.length ? <ul className="list-disc space-y-1 pl-4 text-xs">{d.suggestions.map((s, i) => <li key={i}>{s}</li>)}</ul> : <Empty>No suggestions yet.</Empty>}
      </Panel>
      <div className="grid gap-3 lg:grid-cols-2">
        <Panel title="Strategy ranking (latest research)">
          <div className="max-h-[360px] overflow-auto">
            <table className="w-full text-xs"><tbody>{d.strategy_ranking.map((s) => (
              <tr key={s.strategy} className="border-t border-line/40"><td className="py-0.5"><Link className="hover:underline" href={`/tactics?s=${s.strategy}`}>{s.name}</Link></td>
                <td className={clsx("num", s.mean_expectancy > 0 ? "text-up" : "text-down")}>{pct(s.mean_expectancy)}</td><td className="num text-muted">{s.trades} trades</td></tr>))}</tbody></table>
          </div>
        </Panel>
        <Panel title="Conditions across all tests">
          <div className="max-h-[360px] overflow-auto">
            <table className="w-full text-xs"><tbody>{d.conditions.map((c) => (
              <tr key={c.condition} className="border-t border-line/40"><td className="py-0.5">{c.condition}</td>
                <td className={clsx("num", c.expectancy > 0 ? "text-up" : "text-down")}>{pct(c.expectancy)}</td><td className="num text-muted">n={c.trades}</td></tr>))}</tbody></table>
          </div>
        </Panel>
      </div>
      <Panel title="Proposed rule changes (versioned, validated on unseen data)">
        {d.proposals.length === 0 ? <Empty>No proposals yet.</Empty> : (
          <table className="w-full text-xs"><thead className="text-muted"><tr className="text-left"><th className="font-normal">Strategy</th><th className="font-normal">Version</th><th className="font-normal">Status</th><th className="font-normal">Original (unseen half)</th><th className="font-normal">Modified</th><th className="font-normal">Reason</th></tr></thead>
            <tbody>{d.proposals.map((p) => {
              const v = p.evaluation.validation;
              return (
                <tr key={p.strategy + p.version} className="border-t border-line/40 align-top"><td className="py-1">{p.strategy}</td><td>{p.version}</td>
                  <td><Pill tone={p.status === "candidate" ? "accent" : "muted"}>{p.status}</Pill></td>
                  <td className="num">{v ? `n=${v.original.n} exp ${pct(v.original.expectancy)} PF ${v.original.profit_factor?.toFixed(2)}` : "—"}</td>
                  <td className="num">{v ? `n=${v.modified.n} exp ${pct(v.modified.expectancy)} PF ${v.modified.profit_factor?.toFixed(2)}` : "—"}</td>
                  <td className="text-muted">{p.reason}</td></tr>
              );
            })}</tbody></table>
        )}
      </Panel>
      <div className="grid gap-3 lg:grid-cols-2">
        <Panel title="Agent performance over time (simulated)">
          {ag.curve.length > 1 ? (
            <LinesChart data={ag.curve.map((c) => ({ t: Date.parse(c.t) / 1000, cum: c.cumulative }))} x="t" series={[{ key: "cum", color: "var(--accent)", name: "cumulative P&L" }]}
              xFmt={(v) => new Date(Number(v) * 1000).toISOString().slice(0, 10)} yFmt={(v) => fmtUsd(v, 0)} refY={[0]} />
          ) : <p className="text-xs text-muted">{ag.curve.length ? `One closed trade so far: ${fmtUsd(ag.curve[0].pnl)}.` : "No closed trades yet."} A curve appears after more trades.</p>}
        </Panel>
        <Panel title="Evolution of research results" tip="Share of sufficiently sampled tests that are profitable after costs, per research run.">
          {d.evolution.length ? (
            <table className="w-full text-xs"><tbody>{d.evolution.map((e) => (
              <tr key={e.run_id} className="border-t border-line/40"><td className="py-0.5">Run #{e.run_id}</td><td className="text-muted">{e.date.slice(0, 16).replace("T", " ")}</td>
                <td className="num">{e.tests} tests</td><td className="num">{fmtFrac(e.share_positive, 0, false)} positive</td><td className={clsx("num", (e.mean_expectancy ?? 0) > 0 ? "text-up" : "text-down")}>{pct(e.mean_expectancy)}</td></tr>))}</tbody></table>
          ) : <Empty>No research runs yet.</Empty>}
        </Panel>
      </div>
      {(d.deteriorating.length > 0 || d.fold_deterioration.length > 0) && (
        <Panel title="Deteriorating strategies" tip="Strategies whose expectancy fell versus the previous run, or which were profitable in earlier walk-forward blocks but lost in the latest one.">
          <ul className="space-y-0.5 text-xs">
            {d.deteriorating.map((x) => <li key={x.strategy}>{x.strategy}: {pct(x.previous)} → <span className="text-down">{pct(x.now)}</span> per trade (vs previous run)</li>)}
            {d.fold_deterioration.map((x) => <li key={`${x.strategy}${x.asset}${x.timeframe}${x.side}`}>{x.strategy} on {x.asset} {x.timeframe} {x.side}: earlier blocks {pct(x.earlier_expectancy)}, latest block <span className="text-down">{pct(x.latest_block_expectancy)}</span> (n={x.latest_block_trades})</li>)}
          </ul>
        </Panel>
      )}
      <Panel title="Forward-tested setups by strategy">
        {d.forward.by_strategy.length ? (
          <table className="w-full text-xs"><tbody>{d.forward.by_strategy.map((s) => (
            <tr key={s.strategy} className="border-t border-line/40"><td className="py-0.5">{s.strategy}</td><td className="num">n={s.n}</td><td className="num">{fmtFrac(s.win_rate, 0, false)} wins</td><td className={clsx("num", s.expectancy > 0 ? "text-up" : "text-down")}>{pct(s.expectancy)}</td></tr>))}</tbody></table>
        ) : <p className="text-xs text-muted">No forward-tested setup has resolved yet. {d.forward.note}</p>}
      </Panel>
      <Panel title="Principles"><ul className="list-disc space-y-0.5 pl-4 text-xs">{d.principles.map((p, i) => <li key={i}>{p}</li>)}</ul></Panel>
    </div>
  );
}
