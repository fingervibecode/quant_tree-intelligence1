"use client";

import clsx from "clsx";
import { useEffect, useState } from "react";
import type { ApiError } from "@/lib/api";
import { fmtAgo } from "@/lib/format";

export type Quality = "live" | "delayed" | "historical" | "cached" | "simulated" | "unavailable" | "hypothetical" | string;

const QUALITY_STYLE: Record<string, string> = {
  live: "border-up/40 text-up",
  delayed: "border-warn/40 text-warn",
  historical: "border-accent/40 text-accent",
  cached: "border-warn/60 text-warn",
  simulated: "border-sim/50 text-sim",
  hypothetical: "border-sim/50 text-sim",
  unavailable: "border-down/50 text-down",
};
const QUALITY_TIP: Record<string, string> = {
  live: "Real-time data from the provider",
  delayed: "Provider-delayed quotes (not real-time)",
  historical: "Stored historical data",
  cached: "Last good value; the latest refresh failed or is overdue. Not current.",
  simulated: "Produced by this app's simulators. Not market data.",
  hypothetical: "Hypothetical research calculation, not real results",
  unavailable: "No data available from any configured provider",
};

export function QualityBadge({ q, className }: { q: Quality | undefined; className?: string }) {
  const k = (q ?? "unavailable").toLowerCase();
  return (
    <span
      title={QUALITY_TIP[k] ?? k}
      data-testid="quality-badge"
      className={clsx(
        "inline-flex items-center gap-1 rounded border px-1.5 py-px text-[10px] font-semibold uppercase tracking-wider",
        QUALITY_STYLE[k] ?? "border-line text-muted",
        className,
      )}
    >
      {k === "live" && <span className="live-dot h-1.5 w-1.5 rounded-full bg-up" />}
      {k}
    </span>
  );
}

export function SimTag({ text = "Simulated" }: { text?: string }) {
  return (
    <span
      title="All balances, positions and P&L here are simulated. No real money, no real orders."
      className="rounded border border-sim/50 bg-sim/10 px-1.5 py-px text-[10px] font-semibold uppercase tracking-wider text-sim"
    >
      {text}
    </span>
  );
}

/** Re-renders every few seconds so "x s ago" stays honest. */
export function useNow(ms = 5000): number {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    const t = setInterval(() => setNow(Date.now()), ms);
    return () => clearInterval(t);
  }, [ms]);
  return now;
}

export function Freshness({ at, stale, budgetS = 120, label = "updated" }: { at?: number | string; stale?: boolean; budgetS?: number; label?: string }) {
  const now = useNow();
  if (!at) return <span className="text-[10px] text-muted">no data yet</span>;
  const t = typeof at === "number" ? at : new Date(at).getTime();
  const old = stale || (now - t) / 1000 > budgetS;
  return (
    <span
      data-testid="freshness"
      title={old ? "Data is older than its freshness budget or the last refresh failed" : "Data within freshness budget"}
      className={clsx("num text-[10px]", old ? "text-warn" : "text-muted")}
    >
      {old ? "STALE · " : ""}
      {label} {fmtAgo(t, now)}
    </span>
  );
}

export function Panel({
  title, right, children, className, bodyClass, tip, id,
}: {
  title: React.ReactNode; right?: React.ReactNode; children: React.ReactNode; className?: string; bodyClass?: string; tip?: string; id?: string;
}) {
  return (
    <section id={id} className={clsx("flex min-w-0 flex-col rounded-md border border-line bg-panel", className)}>
      <header className="flex min-h-9 flex-wrap items-center justify-between gap-2 border-b border-line px-3 py-1.5">
        <h2 className="flex items-center gap-2 text-[11px] font-semibold uppercase tracking-[0.12em] text-muted" title={tip}>
          {title}
          {tip && <span className="cursor-help text-muted/70" aria-label={tip}>ⓘ</span>}
        </h2>
        <div className="flex flex-wrap items-center gap-2">{right}</div>
      </header>
      <div className={clsx("min-w-0 flex-1 p-3", bodyClass)}>{children}</div>
    </section>
  );
}

export function Stat({ label, value, sub, className, tip }: { label: string; value: React.ReactNode; sub?: React.ReactNode; className?: string; tip?: string }) {
  return (
    <div className={clsx("min-w-0", className)} title={tip}>
      <div className="truncate text-[10px] uppercase tracking-wider text-muted">{label}</div>
      <div className="num truncate text-lg font-semibold leading-tight">{value}</div>
      {sub !== undefined && <div className="num truncate text-[11px] text-muted">{sub}</div>}
    </div>
  );
}

export function Skeleton({ h = 16, className }: { h?: number; className?: string }) {
  return <div className={clsx("skeleton rounded", className)} style={{ height: h }} />;
}

export function LoadingBlock({ rows = 4 }: { rows?: number }) {
  return (
    <div className="space-y-2" role="status" aria-label="Loading">
      {Array.from({ length: rows }).map((_, i) => (
        <Skeleton key={i} h={14} className={i % 2 ? "w-3/4" : "w-full"} />
      ))}
    </div>
  );
}

export function ErrorBox({ error, onRetry, compact }: { error: ApiError | Error | undefined; onRetry?: () => void; compact?: boolean }) {
  if (!error) return null;
  const status = "status" in error ? (error as ApiError).status : undefined;
  const kind = status === 0 ? "Backend offline" : status === 503 ? "Data unavailable" : status === 409 ? "Not ready" : "Error";
  return (
    <div role="alert" className={clsx("rounded border border-down/40 bg-down/5 text-sm", compact ? "px-2 py-1" : "p-3")}>
      <div className="font-semibold text-down">{kind}</div>
      <div className="break-words text-xs text-muted">{error.message}</div>
      {onRetry && (
        <button onClick={onRetry} className="mt-2 rounded border border-line px-2 py-0.5 text-xs hover:border-accent hover:text-accent">
          Retry
        </button>
      )}
    </div>
  );
}

export function Empty({ children }: { children: React.ReactNode }) {
  return <div className="rounded border border-dashed border-line p-4 text-center text-xs text-muted">{children}</div>;
}

export function Button({
  children, onClick, variant = "default", disabled, type = "button", className, title,
}: {
  children: React.ReactNode; onClick?: () => void; variant?: "default" | "primary" | "danger" | "ghost"; disabled?: boolean;
  type?: "button" | "submit"; className?: string; title?: string;
}) {
  return (
    <button
      type={type}
      title={title}
      disabled={disabled}
      onClick={onClick}
      className={clsx(
        "inline-flex items-center justify-center gap-1 rounded border px-2.5 py-1 text-xs font-medium transition-colors disabled:cursor-not-allowed disabled:opacity-40",
        variant === "primary" && "border-accent bg-accent/15 text-accent hover:bg-accent/25",
        variant === "danger" && "border-down/60 text-down hover:bg-down/10",
        variant === "ghost" && "border-transparent text-muted hover:text-fg",
        variant === "default" && "border-line text-fg hover:border-accent hover:text-accent",
        className,
      )}
    >
      {children}
    </button>
  );
}

export function Segmented<T extends string>({ value, options, onChange, label }: { value: T; options: readonly T[] | { v: T; l: string }[]; onChange: (v: T) => void; label?: string }) {
  const opts = (options as (T | { v: T; l: string })[]).map((o) => (typeof o === "string" ? { v: o, l: o } : o));
  return (
    <div role="radiogroup" aria-label={label} className="inline-flex overflow-hidden rounded border border-line">
      {opts.map((o) => (
        <button
          key={o.v}
          role="radio"
          aria-checked={value === o.v}
          onClick={() => onChange(o.v)}
          className={clsx(
            "px-2 py-0.5 text-[11px] font-medium",
            value === o.v ? "bg-accent/15 text-accent" : "text-muted hover:text-fg",
          )}
        >
          {o.l}
        </button>
      ))}
    </div>
  );
}

export function Field({ label, children, hint }: { label: string; children: React.ReactNode; hint?: string }) {
  return (
    <label className="flex flex-col gap-1 text-[11px] text-muted" title={hint}>
      <span className="uppercase tracking-wider">{label}</span>
      {children}
    </label>
  );
}

export const inputCls =
  "num w-full rounded border border-line bg-bg2 px-2 py-1 text-sm text-fg outline-none focus:border-accent";

export function Pill({ children, tone = "muted", title }: { children: React.ReactNode; tone?: "muted" | "up" | "down" | "warn" | "accent" | "sim"; title?: string }) {
  const map = {
    muted: "border-line text-muted", up: "border-up/40 text-up", down: "border-down/40 text-down",
    warn: "border-warn/40 text-warn", accent: "border-accent/40 text-accent", sim: "border-sim/40 text-sim",
  };
  return <span title={title} className={clsx("inline-block rounded border px-1.5 py-px text-[10px] font-medium", map[tone])}>{children}</span>;
}

export function ProbBar({ p, label }: { p: number; label?: string }) {
  const pct = Math.max(0, Math.min(1, p)) * 100;
  return (
    <div className="w-full" aria-label={label ?? `probability ${pct.toFixed(1)}%`}>
      <div className="flex h-2 overflow-hidden rounded bg-down/30">
        <div className="bg-up/80" style={{ width: `${pct}%` }} />
      </div>
    </div>
  );
}
