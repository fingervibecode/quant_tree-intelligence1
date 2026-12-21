"use client";

import clsx from "clsx";
import Link from "next/link";
import { useState } from "react";
import { Button, Empty, ErrorBox, LoadingBlock, Panel, Pill, SimTag } from "@/components/ui";
import { fmtCompact, fmtFrac, fmtNum, fmtPrice } from "@/lib/format";
import { useApi } from "@/lib/useApi";
import { HorizonBadge } from "@/components/researchUi";

interface Comp { key: string; label: string; weight: number; score: number; explanation: string }
interface Pick {
  symbol: string; name: string | null; sector: string | null; price: number; as_of: string; daily_change: number | null; volume: number | null; rvol: number | null;
  score: number; completeness: number; components: Comp[]; missing: string[]; trend: string | null; rsi14: number | null; patterns: string[];
  key_levels: { entry_zone: string | null; stop: number | null; target_1: number | null; target_2: number | null; risk_reward: number | null };
  news: { headline: string; source: string; url?: string; published_at?: string }[]; catalyst: { kind: string; text: string; date?: string } | null;
  bull_case: string[]; risks: string[]; prevent: string[]; opportunity_class: string | null; opportunity_score: number | null;
  short_term: { verdict: string; score: number | null } | null; long_term: { verdict: string; score: number | null } | null;
}
interface HotResp {
  id: number; generated_at: string; picks: Pick[]; considered: { symbol: string; name: string | null; score: number; qualifies: boolean; completeness: number }[];
  candidates: number; qualified: number; added_to_watchlist: string[]; not_added: { symbol: string; reason: string }[]; message: string | null;
  methodology: { weights: { key: string; label: string; weight: number }[]; steps: string[]; not_used: string }; disclaimer: string;
}

function PickCard({ p, rank }: { p: Pick; rank: number }) {
  return (
    <article className="rounded-md border border-line bg-panel p-3" data-testid="hot-pick">
      <header className="flex items-start justify-between gap-2">
        <div>
          <div className="flex items-center gap-2"><span className="num text-xs text-muted">#{rank}</span>
            <Link href={`/opportunities?symbol=${p.symbol}`} className="text-base font-semibold hover:underline">{p.symbol}</Link>
            <HorizonBadge h="swing" /></div>
          <div className="text-xs text-muted">{p.name} · {p.sector ?? "sector n/a"}</div>
        </div>
        <div className="text-right"><div className="num text-lg font-semibold">{p.score.toFixed(0)}<span className="text-xs text-muted">/100</span></div>
          <div className="text-[10px] text-muted">{Math.round(p.completeness * 100)}% of inputs</div></div>
      </header>
      <div className="mt-2 grid grid-cols-3 gap-2 text-xs">
        <div><span className="text-muted">Price</span><div className="num">{fmtPrice(p.price)}</div></div>
        <div><span className="text-muted">Day</span><div className={clsx("num", (p.daily_change ?? 0) >= 0 ? "text-up" : "text-down")}>{fmtFrac(p.daily_change, 2)}</div></div>
        <div><span className="text-muted">Volume</span><div className="num">{fmtCompact(p.volume)} <span className="text-muted">({fmtNum(p.rvol, 2)}x)</span></div></div>
        <div><span className="text-muted">Trend</span><div>{p.trend}</div></div>
        <div><span className="text-muted">RSI14</span><div className="num">{fmtNum(p.rsi14, 0)}</div></div>
        <div><span className="text-muted">AI class</span><div>{p.opportunity_class}</div></div>
      </div>
      {p.patterns.length > 0 && <p className="mt-1 text-[11px]"><span className="text-muted">Patterns:</span> {p.patterns.join(", ")}</p>}
      <div className="mt-2">
        <h4 className="text-[10px] font-semibold uppercase tracking-wider text-up">Why could this stock experience a bull run?</h4>
        <ul className="list-disc pl-4 text-xs">{p.bull_case.map((b, i) => <li key={i}>{b}</li>)}</ul>
      </div>
      <div className="mt-2">
        <h4 className="text-[10px] font-semibold uppercase tracking-wider text-down">What could prevent it</h4>
        <ul className="list-disc pl-4 text-xs">{Array.from(new Set([...p.risks, ...p.prevent].filter(Boolean))).slice(0, 6).map((b, i) => <li key={i}>{b}</li>)}</ul>
      </div>
      <div className="mt-2 text-xs"><span className="text-muted">Key levels:</span> entry {p.key_levels.entry_zone ?? "—"} · stop <span className="num text-down">{fmtPrice(p.key_levels.stop)}</span> · T1 <span className="num text-up">{fmtPrice(p.key_levels.target_1)}</span>
        {p.key_levels.risk_reward ? <> · {p.key_levels.risk_reward.toFixed(1)}R</> : null}</div>
      {p.catalyst && <p className="mt-1 text-[11px] text-muted">Catalyst: {p.catalyst.text}</p>}
      {p.news.length > 0 && <ul className="mt-1 text-[11px] text-muted">{p.news.slice(0, 3).map((n, i) => <li key={i}>• {n.headline} — {n.source}</li>)}</ul>}
      <details className="mt-2 text-xs"><summary className="cursor-pointer text-muted">Score breakdown</summary>
        <table className="mt-1 w-full"><tbody>{p.components.map((c) => (
          <tr key={c.key} className="border-t border-line/40"><td className="py-0.5 pr-2">{c.label} <span className="text-muted">({Math.round(c.weight * 100)}%)</span></td>
            <td className="w-24"><div className="h-1.5 rounded bg-line"><div className={clsx("h-1.5 rounded", c.score >= 65 ? "bg-up" : c.score < 40 ? "bg-down" : "bg-accent")} style={{ width: `${c.score}%` }} /></div></td>
            <td className="num w-8 text-right">{c.score.toFixed(0)}</td><td className="pl-2 text-muted">{c.explanation}</td></tr>))}</tbody></table>
        {p.missing.length > 0 && <p className="mt-1 text-[11px] text-warn">Missing inputs (excluded from the score): {p.missing.join(", ")}</p>}
      </details>
      <p className="mt-2 text-[10px] text-muted">Data as of {p.as_of?.slice(0, 10)} (daily bars, delayed). Short term: {p.short_term?.verdict ?? "—"} · long term: {p.long_term?.verdict ?? "—"}.</p>
    </article>
  );
}

export default function HotStocksPage() {
  const [refresh, setRefresh] = useState(0);
  const h = useApi<HotResp>(`/intel/hot-stocks${refresh ? `?refresh=true&n=${refresh}` : ""}`, undefined, 240000);
  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-end justify-between gap-2">
        <div>
          <h1 className="text-lg font-semibold">Top 3 hot stocks</h1>
          <p className="text-xs text-muted">Ranked by a transparent multi-factor method, not by today&apos;s biggest gainers. Qualifying stocks are added to the watchlist; nothing is bought.</p>
        </div>
        <div className="flex items-center gap-2"><SimTag text="Research only" /><Button onClick={() => setRefresh((r) => r + 1)} disabled={h.loading}>{h.loading ? "Ranking (≈30s)…" : "Re-rank now"}</Button></div>
      </div>
      {h.error && !h.data && <ErrorBox error={h.error} onRetry={h.reload} />}
      {!h.data && !h.error && <LoadingBlock rows={8} />}
      {h.data && (
        <>
          <p className="text-xs text-muted">Ranked {new Date(h.data.generated_at).toLocaleString()} · {h.data.candidates} candidates analysed · {h.data.qualified} qualified.</p>
          {h.data.message && <div className="rounded border border-warn/40 bg-warn/10 p-2 text-xs text-warn">{h.data.message}</div>}
          {h.data.picks.length === 0 ? <Empty>No stock met all criteria. No filler picks are shown.</Empty> : (
            <div className="grid gap-3 lg:grid-cols-3">{h.data.picks.map((p, i) => <PickCard key={p.symbol} p={p} rank={i + 1} />)}</div>
          )}
          <Panel title="Watchlist">
            <p className="text-xs">{h.data.added_to_watchlist.length ? `Added: ${h.data.added_to_watchlist.join(", ")} (source: Top 3 Hot Stocks). ` : "No new symbols added. "}
              {h.data.not_added.map((n) => `${n.symbol}: ${n.reason}`).join("; ")}</p>
            <p className="mt-1 text-[11px] text-muted">Being on the watchlist never triggers a purchase.</p>
          </Panel>
          <div className="grid gap-3 lg:grid-cols-2">
            <Panel title="Methodology">
              <ol className="list-decimal space-y-1 pl-4 text-xs">{h.data.methodology.steps.map((s, i) => <li key={i}>{s}</li>)}</ol>
              <p className="mt-2 text-xs text-muted">{h.data.methodology.not_used}</p>
              <table className="mt-2 w-full text-xs"><tbody>{h.data.methodology.weights.map((w) => (
                <tr key={w.key} className="border-t border-line/40"><td className="py-0.5">{w.label}</td><td className="num text-right">{Math.round(w.weight * 100)}%</td></tr>))}</tbody></table>
            </Panel>
            <Panel title="All candidates considered">
              <table className="w-full text-xs"><tbody>{h.data.considered.map((c) => (
                <tr key={c.symbol} className="border-t border-line/40"><td className="py-0.5"><Link href={`/opportunities?symbol=${c.symbol}`} className="hover:underline">{c.symbol}</Link></td>
                  <td className="text-muted">{c.name}</td><td className="num">{c.score.toFixed(1)}</td><td className="num text-muted">{Math.round(c.completeness * 100)}%</td>
                  <td>{c.qualifies ? <Pill tone="up">qualifies</Pill> : <Pill>does not qualify</Pill>}</td></tr>))}</tbody></table>
            </Panel>
          </div>
          <p className="text-[11px] text-muted">{h.data.disclaimer}</p>
        </>
      )}
    </div>
  );
}
