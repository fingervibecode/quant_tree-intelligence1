"use client";

import clsx from "clsx";
import Link from "next/link";
import { useState } from "react";
import { Pill } from "@/components/ui";
import { fmtFrac, fmtNum, fmtPrice } from "@/lib/format";
import type { CondRow, Metrics, TacticCard } from "@/lib/tacticsTypes";

export const ACTION_TONE: Record<string, "up" | "down" | "warn" | "accent" | "muted"> = {
  "PAPER TRADE OPPORTUNITY": "up", "CONFIRMATION REQUIRED": "accent", WATCH: "warn", WAIT: "warn", INVALIDATED: "down", "NO TRADE": "muted",
};

export function TacticAction({ action }: { action: string }) {
  return <Pill tone={ACTION_TONE[action] ?? "muted"} title="What should I do?">{action}</Pill>;
}

export function Reliability({ r, n }: { r?: string | null; n?: number }) {
  const tone = r === "adequate" ? "up" : r === "limited" ? "warn" : "down";
  const txt = r === "adequate" ? "adequate sample" : r === "limited" ? "limited sample" : "insufficient sample";
  return (
    <Pill tone={tone} title="Out-of-sample trades: < 30 insufficient (never ranked), 30-99 limited, 100+ adequate. Even adequate samples are not guarantees.">
      {txt}{n !== undefined ? ` · n=${n}` : ""}
    </Pill>
  );
}

const pf = (v?: number | null) => (v === undefined || v === null ? "—" : v >= 99 ? "∞" : v.toFixed(2));

export function MetricsGrid({ m, compact = false }: { m: Metrics; compact?: boolean }) {
  const rows: [string, string, string?][] = [
    ["Trades (n)", String(m.n)],
    ["Win rate", fmtFrac(m.win_rate, 1, false)],
    ["Profit factor", pf(m.profit_factor)],
    ["Expectancy / trade", fmtFrac(m.expectancy, 2), signCls(m.expectancy)],
    ["Expectancy (R)", m.expectancy_r === undefined ? "—" : `${m.expectancy_r >= 0 ? "+" : ""}${m.expectancy_r.toFixed(2)}R`, signCls(m.expectancy_r)],
    ["Avg win", fmtFrac(m.avg_win, 2), "text-up"],
    ["Avg loss", fmtFrac(m.avg_loss, 2), "text-down"],
    ["Max drawdown", fmtFrac(m.max_drawdown, 1), "text-down"],
  ];
  if (!compact) {
    rows.push(
      ["Sharpe (annualised)", m.sharpe === null || m.sharpe === undefined ? "—" : m.sharpe.toFixed(2)],
      ["Reward / risk", m.reward_risk ? m.reward_risk.toFixed(2) : "—"],
      ["Avg holding (bars)", fmtNum(m.avg_bars, 1)],
      ["Max consecutive wins", String(m.max_consec_wins ?? "—")],
      ["Max consecutive losses", String(m.max_consec_losses ?? "—")],
      ["Trades / year", fmtNum(m.trades_per_year, 1)],
      ["Cost drag / trade", fmtFrac(m.cost_drag, 3)],
      ["Total return (compounded)", fmtFrac(m.total_return, 1), signCls(m.total_return)],
    );
  }
  return (
    <dl className={clsx("grid gap-x-4 gap-y-1 text-xs", compact ? "grid-cols-2" : "grid-cols-2 sm:grid-cols-4")}>
      {rows.map(([k, v, c]) => (
        <div key={k} className="flex justify-between gap-2 border-b border-line/50 py-0.5">
          <dt className="text-muted">{k}</dt><dd className={clsx("num", c)}>{v}</dd>
        </div>
      ))}
    </dl>
  );
}

function signCls(v?: number | null) {
  return v === undefined || v === null ? "" : v > 0 ? "text-up" : v < 0 ? "text-down" : "";
}

/** Expectancy heat cell: green positive, red negative, faded when the sample is small. */
export function HeatCell({ exp, n, title }: { exp?: number | null; n?: number; title?: string }) {
  if (exp === undefined || exp === null || !n) return <td className="px-1 py-0.5 text-center text-muted/50">—</td>;
  const a = Math.min(1, Math.abs(exp) / 0.01);
  const small = n < 30;
  const bg = exp > 0 ? `rgba(34,197,94,${0.12 + 0.5 * a})` : `rgba(239,68,68,${0.12 + 0.5 * a})`;
  return (
    <td className={clsx("num px-1 py-0.5 text-center text-[11px]", small && "opacity-40")} style={{ background: bg }}
      title={title ?? `expectancy ${fmtFrac(exp, 2)} per trade, n=${n}${small ? " (insufficient sample)" : ""}`}>
      {fmtFrac(exp, 2)}<span className="block text-[9px] text-muted">n={n}</span>
    </td>
  );
}

export function ConditionTable({ conds }: { conds: Record<string, CondRow[]> }) {
  const cats = Object.keys(conds);
  if (!cats.length) return <p className="text-xs text-muted">No condition breakdown available.</p>;
  return (
    <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
      {cats.map((c) => (
        <div key={c}>
          <h4 className="mb-1 text-[10px] font-semibold uppercase tracking-wider text-muted">{c}</h4>
          <table className="w-full text-xs">
            <thead><tr className="text-muted"><th className="text-left font-normal">Condition</th><th className="font-normal">n</th><th className="font-normal">Win</th><th className="font-normal">Exp.</th></tr></thead>
            <tbody>
              {conds[c].map((r) => (
                <tr key={r.value} className={clsx(r.n < 15 && "opacity-50")} title={r.n < 15 ? "Fewer than 15 trades: not meaningful" : undefined}>
                  <td className="py-0.5">{r.value}</td><td className="num text-center">{r.n}</td>
                  <td className="num text-center">{fmtFrac(r.win_rate, 0, false)}</td>
                  <td className={clsx("num text-center", signCls(r.expectancy))}>{fmtFrac(r.expectancy, 2)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ))}
    </div>
  );
}

export function WhatShouldIDo({ c }: { c: TacticCard }) {
  return (
    <div className="rounded border border-line bg-bg/40 p-2" data-testid="what-should-i-do">
      <div className="mb-1 flex items-center gap-2">
        <span className="text-[10px] font-semibold uppercase tracking-wider text-muted">What should I do?</span>
        <TacticAction action={c.action} />
      </div>
      <ol className="list-decimal space-y-0.5 pl-4 text-xs leading-snug">
        {c.steps.map((s, i) => <li key={i}>{s}</li>)}
      </ol>
      {c.caution.length > 0 && <ul className="mt-1 space-y-0.5 text-[11px] text-warn">{c.caution.map((s, i) => <li key={i}>⚠ {s}</li>)}</ul>}
    </div>
  );
}

export function TacticCardView({ c }: { c: TacticCard }) {
  const [open, setOpen] = useState(false);
  const ev = c.evidence;
  return (
    <article className="rounded-md border border-line bg-panel p-3" data-testid="tactic-card">
      <header className="flex flex-wrap items-start justify-between gap-2">
        <div>
          <div className="flex flex-wrap items-center gap-2">
            <span className="text-sm font-semibold">{c.asset}</span>
            <span className="text-xs text-muted">{c.asset_name}</span>
            <Pill tone={c.side === "long" ? "up" : "down"}>{c.bias}</Pill>
            <Pill>{c.timeframe}</Pill>
          </div>
          <Link href={`/tactics?s=${c.strategy}`} className="text-xs text-accent hover:underline">{c.strategy_name}</Link>
          <span className="ml-2 text-[10px] text-muted">{c.category} · v{c.version}</span>
        </div>
        <div className="text-right">
          <div className="num text-sm">{fmtPrice(c.price)}</div>
          <TacticAction action={c.action} />
        </div>
      </header>
      <div className="mt-2 grid grid-cols-3 gap-2 text-[11px]">
        <div><span className="text-muted">Setup quality</span><div className="num font-semibold">{c.quality.toFixed(0)}/100</div></div>
        <div><span className="text-muted">RSI14</span><div className="num">{fmtNum(c.rsi14, 0)}</div></div>
        <div><span className="text-muted">Rel. volume</span><div className={clsx("num", c.volume_confirmation && "text-up")}>{c.rvol ? `${c.rvol.toFixed(2)}x` : "—"}</div></div>
        <div><span className="text-muted">Session</span><div>{c.session}</div></div>
        <div><span className="text-muted">Trend</span><div>{c.market_condition.direction ?? "—"} / {c.market_condition.trend ?? "—"}</div></div>
        <div><span className="text-muted">Volatility</span><div>{c.market_condition.volatility ?? "—"}</div></div>
      </div>
      <ul className="mt-2 space-y-0.5 text-xs" aria-label="Strategy conditions">
        {c.conditions.map((x) => (
          <li key={x.name} className="flex gap-1.5">
            <span className={x.met ? "text-up" : "text-muted"} aria-label={x.met ? "present" : "missing"}>{x.met ? "✓" : "○"}</span>
            <span className={clsx(!x.met && "text-muted")}>{x.name}</span>
            <span className="ml-auto text-[10px] text-muted">{x.kind}</span>
          </li>
        ))}
      </ul>
      <div className="mt-2 flex flex-wrap items-center gap-2 text-[11px]">
        <span className="text-muted">Historical evidence:</span>
        {ev ? (
          <>
            <span>{ev.basis}</span>
            <span className="num">WR {fmtFrac(ev.win_rate, 0, false)} · PF {pf(ev.profit_factor)} · exp {fmtFrac(ev.expectancy, 2)}</span>
            <Reliability r={ev.reliability} n={ev.n} />
          </>
        ) : <Pill tone="down">untested here</Pill>}
      </div>
      <div className="mt-1 text-[11px] text-muted">
        Invalidation <span className="num text-down">{fmtPrice(c.levels.invalidation)}</span>
        {c.levels.target && <> · target <span className="num text-up">{fmtPrice(c.levels.target)}</span></>}
        {c.levels.risk_reward && <> · R:R {c.levels.risk_reward.toFixed(1)}</>}
        {c.vix_environment && <> · VIX: {c.vix_environment}</>}
      </div>
      <button type="button" onClick={() => setOpen((o) => !o)} className="mt-2 text-[11px] text-accent hover:underline" aria-expanded={open}>
        {open ? "Hide plan" : "What should I do? →"}
      </button>
      {open && (
        <div className="mt-2 space-y-2">
          <WhatShouldIDo c={c} />
          {c.suitable.length > 0 && <p className="text-[11px] text-up">Historically supportive now: {c.suitable.join("; ")}</p>}
          {c.unsuitable.length > 0 && <p className="text-[11px] text-down">Historically unfavourable now: {c.unsuitable.join("; ")}</p>}
          <p className="text-[10px] text-muted">Data: {c.data_source} · last closed bar {new Date(c.as_of).toLocaleString()} · simulated research, no order is placed.</p>
        </div>
      )}
    </article>
  );
}
