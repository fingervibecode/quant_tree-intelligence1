"use client";

import clsx from "clsx";
import { SnapshotNote, Src } from "@/components/researchUi";
import { ExplainButton, KV } from "@/components/trading";
import { Empty, ErrorBox, LoadingBlock, Panel, Pill, SimTag } from "@/components/ui";
import { fmtFrac, fmtNum, fmtUsd } from "@/lib/format";
import { useApi } from "@/lib/useApi";

interface St { n: number; win_rate: number | null; expectancy_r: number | null; expectancy_se?: number | null; profit_factor: number | null; max_drawdown: number | null; sharpe_monthly?: number | null; reliability?: string }
interface Cfg { label: string; description: string; all: St; design: St; holdout: St }
interface Verdict { rule: string; accepted: string[]; per_config: Record<string, { accepted: boolean; reason: string; significant: boolean }> }
interface BT { configs: Record<string, Cfg>; split: string; symbols: number; verdict: Verdict; method: string | string[]; gates?: Record<string, string> }
interface Diag { key: string; title: string; count: number; of: number; symbols: string[]; detail: string; verdict: string }
interface Forensics {
  summary: { closed_trades: number; wins: number; losses: number; net_pnl: number; expectancy_r: number | null; fees: number; sample_warning: string; strategy: string };
  by_exit: { exit: string; count: number; pnl: number }[]; diagnoses: Diag[];
  tactics: { available: boolean; worst_strategies?: { strategy: string; expectancy_r: number; trades: number }[]; best_strategies?: { strategy: string; expectancy_r: number; trades: number }[]; timeframes?: { timeframe: string; expectancy_r: number; trades: number }[]; cost_flips?: number | { count: number } };
  _snapshot?: { created_at: string };
}
interface Lesson { position_id: number; symbol: string; category: string; category_label: string; strategy_version: string; result_r: number | null; record: { why: string; gates_at_entry?: { failed?: string[] }; mfe_r?: number | null; opened_at?: string; closed_at?: string } }
interface Lessons { lessons: Lesson[]; categories: Record<string, { label: string; count: number }>; recurring_weaknesses: { weakness: string; key: string; occurrences: number; status: string }[]; rules: string[] }
interface Bench {
  vs_buy_and_hold: { summary: string; beat: number; total: number; smaller_drawdown: number; note: string };
  agent_vs_spy: { available: boolean; agent_return?: number; spy_return?: number | null; days?: number; note?: string; reason?: string };
  public_research: { key: string; name: string; source: string; url: string | null; method: string; worked_when: string; weaknesses: string; qti_tests: { strategy: string; expectancy_r: number; trades: number; reliability: string }[]; reported_results: string }[];
  where_underperforming: string[]; testable_improvements: string[]; caveat: string;
}

const PERIODS = ["design", "holdout"] as const;

function BacktestTable({ bt }: { bt: BT }) {
  return (
    <div className="overflow-x-auto">
      <table className="w-full min-w-[760px] text-[12px]">
        <thead className="text-left text-[10px] uppercase tracking-wider text-muted">
          <tr><th className="py-1">Configuration</th><th>Period</th><th className="text-right">Trades</th><th className="text-right">Win rate</th>
            <th className="text-right">Expectancy <ExplainButton topic="expectancy" label="ⓘ" /></th><th className="text-right">Profit factor <ExplainButton topic="profit_factor" label="ⓘ" /></th>
            <th className="text-right">Max DD <ExplainButton topic="drawdown" label="ⓘ" /></th><th>Verdict</th></tr>
        </thead>
        <tbody>
          {Object.entries(bt.configs).flatMap(([k, c]) => PERIODS.map((p) => {
            const s = c[p];
            const v = bt.verdict.per_config[k];
            return (
              <tr key={k + p} className={clsx("border-t border-line/60", p === "holdout" && "bg-panel2/40")}>
                <td className="py-0.5">{p === "design" ? <><b>{c.label}</b><div className="text-[10px] text-muted">{c.description}</div></> : ""}</td>
                <td className="text-[11px]">{p === "holdout" ? <b>hold-out (unseen)</b> : "design"}</td>
                <td className="num text-right">{s?.n ?? 0}</td><td className="num text-right">{fmtFrac(s?.win_rate, 1, false)}</td>
                <td className={clsx("num text-right", (s?.expectancy_r ?? 0) > 0 ? "text-up" : "text-down")}>{fmtNum(s?.expectancy_r, 3)}R{s?.expectancy_se != null && <span className="text-muted"> ±{fmtNum(s.expectancy_se, 3)}</span>}</td>
                <td className="num text-right">{fmtNum(s?.profit_factor, 2)}</td><td className="num text-right">{fmtFrac(s?.max_drawdown, 0)}</td>
                <td className="text-[11px]">{p === "holdout" && k !== "v1" && v ? <Pill tone={v.accepted ? "up" : "down"}>{v.accepted ? "accepted" : "rejected"}</Pill> : ""}</td>
              </tr>
            );
          }))}
        </tbody>
      </table>
    </div>
  );
}

export default function PerformancePage() {
  const f = useApi<Forensics>("/research/forensics", undefined, 120000);
  const bt = useApi<BT>("/research/engine-backtest", undefined, 300000);
  const ls = useApi<Lessons>("/research/lessons", 600000, 60000);
  const bm = useApi<Bench>("/research/benchmark", undefined, 300000);
  return (
    <div className="space-y-3 p-3">
      <div className="flex flex-wrap items-center gap-2"><h1 className="text-lg font-semibold">Performance Investigation & Benchmarks</h1><SimTag text="Simulated trades" /></div>
      <Panel title="Why did the agent lose money?">
        {f.error && <ErrorBox error={f.error} onRetry={f.reload} />}
        {!f.data && !f.error && <LoadingBlock rows={5} />}
        {f.data && (
          <div className="grid gap-3 lg:grid-cols-3">
            <div>
              <KV k="Closed trades" v={`${f.data.summary.closed_trades} (${f.data.summary.wins} won / ${f.data.summary.losses} lost)`} />
              <KV k="Net P&L (simulated)" v={<span className="text-down">{fmtUsd(f.data.summary.net_pnl)}</span>} />
              <KV k="Expectancy" v={`${fmtNum(f.data.summary.expectancy_r, 2)}R`} />
              <KV k="Fees" v={fmtUsd(f.data.summary.fees)} />
              {f.data.by_exit.map((e) => <KV key={e.exit} k={`Exit: ${e.exit.replace(/_/g, " ")}`} v={`${e.count} · ${fmtUsd(e.pnl)}`} />)}
              <p className="mt-1 text-[11px] text-warn">{f.data.summary.sample_warning}</p>
            </div>
            <div className="lg:col-span-2 space-y-1.5">
              {f.data.diagnoses.map((d) => (
                <div key={d.key} className="rounded border border-line p-2 text-[12px]">
                  <div className="flex items-center gap-2"><b>{d.title}</b><Pill tone={d.count ? "down" : "muted"}>{d.count} of {d.of}</Pill><span className="text-[10px] text-muted">{d.symbols.join(", ")}</span></div>
                  <div className="text-[11px] text-muted">{d.detail}</div>
                  <div className="text-[11px]">→ {d.verdict}</div>
                </div>
              ))}
            </div>
          </div>
        )}
      </Panel>
      <Panel title="Decision engine: v1 vs v2 on historical data" tip="Rules fixed before testing. Judged only on the hold-out period the rules were not designed on.">
        {bt.error && <ErrorBox error={bt.error} onRetry={bt.reload} />}
        {!bt.data && !bt.error && <LoadingBlock rows={5} />}
        {bt.data && (
          <>
            <BacktestTable bt={bt.data} />
            <p className="mt-2 text-[11px]"><b>Rule:</b> {bt.data.verdict.rule} <b>Accepted:</b> {bt.data.verdict.accepted.join(", ") || "none"}. {bt.data.symbols} stocks, split at {bt.data.split}.</p>
            <ul className="mt-1 list-disc pl-4 text-[11px] text-muted">{Object.entries(bt.data.verdict.per_config).map(([k, v]) => <li key={k}><b>{k}:</b> {v.reason}</li>)}</ul>
            <p className="mt-1 text-[10px] text-muted">{Array.isArray(bt.data.method) ? bt.data.method.join(" ") : bt.data.method} Max drawdown is measured on the sequence of overlapping trades at full risk, so it overstates a real portfolio&apos;s drawdown — use it to compare configurations.</p>
          </>
        )}
      </Panel>
      <div className="grid gap-3 lg:grid-cols-2">
        <Panel title="Learning from closed trades">
          {ls.error && <ErrorBox error={ls.error} compact />}
          {ls.data && (
            <>
              <div className="flex flex-wrap gap-1">{Object.entries(ls.data.categories).map(([k, c]) => <Pill key={k} tone={c.count ? (k === "worked" ? "up" : "warn") : "muted"}>{c.label}: {c.count}</Pill>)}</div>
              <table className="mt-2 w-full text-[11px]">
                <thead className="text-left text-[10px] uppercase text-muted"><tr><th>Trade</th><th>Category</th><th className="text-right">R</th><th>Why</th></tr></thead>
                <tbody>{ls.data.lessons.map((l) => <tr key={l.position_id} className="border-t border-line/60 align-top"><td>#{l.position_id} {l.symbol}<div className="text-muted">{l.strategy_version}</div></td><td>{l.category_label}</td><td className="num text-right">{fmtNum(l.result_r, 2)}</td><td className="text-muted">{l.record.why}</td></tr>)}</tbody>
              </table>
              <h3 className="mt-2 text-[10px] font-semibold uppercase tracking-wider text-muted">Recurring weaknesses</h3>
              {ls.data.recurring_weaknesses.map((w) => <div key={w.key} className="text-[11px]"><b>{w.weakness}</b> ×{w.occurrences} — <span className="text-muted">{w.status}</span></div>)}
              <ul className="mt-1 list-disc pl-4 text-[10px] text-muted">{ls.data.rules.map((r) => <li key={r}>{r}</li>)}</ul>
            </>
          )}
        </Panel>
        <Panel title="Benchmarks">
          {bm.error && <ErrorBox error={bm.error} compact />}
          {!bm.data && !bm.error && <LoadingBlock rows={4} />}
          {bm.data && (
            <>
              {bm.data.agent_vs_spy.available ? (
                <KV k={`Agent vs S&P 500 (${bm.data.agent_vs_spy.days} days)`} v={`${fmtFrac(bm.data.agent_vs_spy.agent_return, 2)} vs ${fmtFrac(bm.data.agent_vs_spy.spy_return, 2)}`} />
              ) : <div className="text-[11px] text-muted">{bm.data.agent_vs_spy.reason}</div>}
              <p className="text-[10px] text-muted">{bm.data.agent_vs_spy.note}</p>
              <p className="mt-2 text-[12px]">{bm.data.vs_buy_and_hold.summary}</p>
              <h3 className="mt-2 text-[10px] font-semibold uppercase tracking-wider text-muted">Where QTI underperforms</h3>
              <ul className="list-disc pl-4 text-[11px]">{bm.data.where_underperforming.map((t) => <li key={t}>{t}</li>)}</ul>
              <h3 className="mt-2 text-[10px] font-semibold uppercase tracking-wider text-muted">Improvements to test (on unseen data first)</h3>
              <ul className="list-disc pl-4 text-[11px]">{bm.data.testable_improvements.map((t) => <li key={t}>{t}</li>)}</ul>
              <p className="mt-1 text-[10px] text-warn">{bm.data.caveat}</p>
            </>
          )}
        </Panel>
      </div>
      <Panel title="Publicly documented trading approaches" tip="Method summaries with citations. Authors' reported returns are not reproduced; QTI's own out-of-sample tests of related rules are shown separately.">
        {bm.data ? (
          <div className="grid gap-2 md:grid-cols-2">
            {bm.data.public_research.map((p) => (
              <div key={p.key} className="rounded border border-line p-2 text-[11px]">
                <div className="font-semibold">{p.name}</div>
                <div className="text-muted"><Src url={p.url}>{p.source}</Src></div>
                <div className="mt-1"><b>Method:</b> {p.method}</div>
                <div><b>Worked when:</b> {p.worked_when}</div>
                <div><b>Weaknesses:</b> {p.weaknesses}</div>
                <div className="mt-1">{p.qti_tests.length ? <><b>QTI independent test (related concept, daily, after costs):</b> {p.qti_tests.map((t) => `${t.strategy}: ${fmtNum(t.expectancy_r, 2)}R over ${t.trades} trades (${t.reliability})`).join("; ")}</> : <span className="text-muted">No related rule in QTI&apos;s library.</span>}</div>
              </div>
            ))}
          </div>
        ) : <Empty>Loading…</Empty>}
      </Panel>
      <SnapshotNote at={f.data?._snapshot?.created_at} />
    </div>
  );
}
