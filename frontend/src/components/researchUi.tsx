"use client";

import clsx from "clsx";
import Link from "next/link";
import { ExplainButton } from "@/components/trading";
import { Pill } from "@/components/ui";
import { fmtFrac } from "@/lib/format";
import type { Check, Prob, Regime, RegimeResp } from "@/lib/researchTypes";
import { useApi } from "@/lib/useApi";

/** Every stock is labelled with the horizon it is analysed for. */
export const HORIZONS = {
  day_trading: { label: "DAY TRADING", cls: "border-warn/60 bg-warn/10 text-warn" },
  swing: { label: "SHORT-TERM SWING", cls: "border-accent/60 bg-accent/10 text-accent" },
  long_term: { label: "LONG-TERM", cls: "border-up/60 bg-up/10 text-up" },
} as const;
export type Horizon = keyof typeof HORIZONS;

export function HorizonBadge({ h }: { h: Horizon | string | null | undefined }) {
  const v = HORIZONS[(h ?? "swing") as Horizon] ?? HORIZONS.swing;
  return (
    <span data-testid="horizon-badge" title="Analysis horizon"
      className={clsx("inline-block whitespace-nowrap rounded border px-1.5 py-px text-[9px] font-bold tracking-wider", v.cls)}>
      {v.label}
    </span>
  );
}

const STATUS_TONE: Record<string, "up" | "accent" | "warn" | "muted" | "down"> = {
  confirmed: "up", potential: "accent", watch: "warn", watchlist: "warn", closed: "muted", no_trade: "muted", avoid: "down",
  expired: "muted",
};

export function StatusPill({ status, label }: { status: string; label: string }) {
  return <Pill tone={STATUS_TONE[status] ?? "muted"}>{label}</Pill>;
}

const REGIME_TONE: Record<string, string> = {
  bull: "border-up/50 bg-up/10 text-up", bear: "border-down/50 bg-down/10 text-down",
  high_vol: "border-warn/60 bg-warn/10 text-warn", transition: "border-warn/40 bg-warn/5 text-warn",
  sideways: "border-line bg-panel2 text-fg", low_vol: "border-accent/50 bg-accent/10 text-accent",
};

export function regimeTone(key?: string) {
  return REGIME_TONE[key ?? ""] ?? "border-line bg-panel2 text-fg";
}

/** Prominent market-regime banner (dashboard, day-trading and conviction pages). */
export function RegimeBanner({ compact }: { compact?: boolean }) {
  const r = useApi<RegimeResp>("/research/regime", 300000, 60000);
  const g: Regime | undefined = r.data?.regime;
  if (r.error) return <div className="rounded border border-line px-3 py-2 text-xs text-muted">Market regime unavailable ({r.error.message}).</div>;
  if (!g) return <div className="skeleton h-14 rounded" />;
  const fav = (r.data?.strategy_suitability ?? []).filter((s) => s.verdict === "favourable").map((s) => s.family);
  const unfav = (r.data?.strategy_suitability ?? []).filter((s) => s.verdict === "unfavourable").map((s) => s.family);
  return (
    <section data-testid="regime-banner" aria-label="Market regime" className={clsx("rounded-md border px-3 py-2", regimeTone(g.key))}>
      <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
        <span className="text-[10px] font-semibold uppercase tracking-[0.14em] opacity-80">Market regime</span>
        <span className="text-sm font-bold tracking-wide">{g.label}</span>
        <ExplainButton topic="market_regime" label="ⓘ" context={g.reasons.join(" ")} />
        <span className="text-[11px] opacity-90">{g.description}</span>
        <Link href="/regime" className="ml-auto text-[11px] underline opacity-90">details →</Link>
      </div>
      {!compact && (
        <div className="mt-1 grid gap-1 text-[11px] text-fg md:grid-cols-3">
          <div><span className="text-muted">Why: </span>{g.reasons.slice(0, 2).join(" · ")}</div>
          <div><span className="text-muted">Adaptation: </span>{g.adaptation}</div>
          <div>
            <span className="text-muted">Daily long strategies — </span>
            {fav.length ? <span className="text-up">suited: {fav.join(", ")}</span> : <span className="text-muted">none clearly suited</span>}
            {unfav.length > 0 && <span className="text-down"> · avoid: {unfav.join(", ")}</span>}
          </div>
        </div>
      )}
    </section>
  );
}

export function Checklist({ checks }: { checks: Check[] }) {
  return (
    <ul className="space-y-0.5 text-[12px]" data-testid="checklist">
      {checks.map((c) => (
        <li key={c.key} className="flex items-start gap-2">
          <span aria-label={c.passed ? "passed" : c.passed === false ? "failed" : "unknown"}
            className={clsx("mt-0.5 w-4 shrink-0 text-center font-bold", c.passed ? "text-up" : c.passed === false ? "text-down" : "text-muted")}>
            {c.passed ? "✓" : c.passed === false ? "✗" : "?"}
          </span>
          <span className="min-w-0">
            <span className={clsx(c.passed ? "text-fg" : "text-muted")}>{c.label}</span>
            {c.required === false && <span className="text-[10px] text-muted"> (optional)</span>}
            {c.value && <span className="block text-[11px] text-muted">{c.value}</span>}
          </span>
        </li>
      ))}
    </ul>
  );
}

/** Statistical probability is only shown with enough history, with its confidence interval and sample size. */
export function ProbabilityBox({ p, title = "Statistical probability" }: { p: Prob | null | undefined; title?: string }) {
  if (!p) return null;
  return (
    <div className="rounded border border-line bg-bg2 p-2 text-[11px]" data-testid="probability-box">
      <div className="flex items-center gap-1 font-semibold text-muted">{title.toUpperCase()} <ExplainButton topic="confidence_interval" label="ⓘ" /></div>
      {p.available && p.probability != null ? (
        <div className="mt-1">
          <span className="num text-base font-semibold">{fmtFrac(p.probability, 1, false)}</span>
          {p.ci95 && <span className="num text-muted"> (95% CI {fmtFrac(p.ci95[0], 0, false)}–{fmtFrac(p.ci95[1], 0, false)})</span>}
          <span className="text-muted"> · n = {p.observations}</span>
          {(p.source ?? p.basis) && <div className="text-muted">{p.source ?? p.basis}</div>}
        </div>
      ) : (
        <div className="mt-1">
          <div className="font-semibold text-warn">{p.text ?? "INSUFFICIENT HISTORICAL DATA TO ESTIMATE PROBABILITY."}</div>
          {p.reason && <div className="text-muted">{p.reason}</div>}
        </div>
      )}
    </div>
  );
}

export function ScoreBar({ score, label }: { score: number | null | undefined; label?: string }) {
  const v = Math.max(0, Math.min(100, score ?? 0));
  const tone = v >= 70 ? "bg-up/80" : v >= 50 ? "bg-accent/70" : v >= 35 ? "bg-warn/70" : "bg-down/70";
  return (
    <div className="flex items-center gap-2" aria-label={`${label ?? "score"} ${score ?? "n/a"} of 100`}>
      <div className="h-1.5 flex-1 overflow-hidden rounded bg-line/60"><div className={tone} style={{ width: `${v}%`, height: "100%" }} /></div>
      <span className="num w-7 text-right text-[11px]">{score == null ? "—" : Math.round(score)}</span>
    </div>
  );
}

export function Src({ url, children }: { url?: string | null; children: React.ReactNode }) {
  if (!url) return <>{children}</>;
  return <a href={url} target="_blank" rel="noopener noreferrer" className="text-accent hover:underline">{children}</a>;
}

export function Bullets({ items, tone }: { items: string[] | undefined; tone?: "up" | "down" | "warn" }) {
  if (!items?.length) return <div className="text-[11px] text-muted">None.</div>;
  return (
    <ul className="list-disc space-y-0.5 pl-4 text-[12px]">
      {items.map((t, i) => <li key={i} className={clsx(tone === "up" && "marker:text-up", tone === "down" && "marker:text-down", tone === "warn" && "marker:text-warn")}>{t}</li>)}
    </ul>
  );
}

export function NoTrade({ text }: { text: string }) {
  return (
    <div role="status" data-testid="no-trade" className="rounded-md border border-warn/50 bg-warn/5 px-3 py-3 text-center text-sm font-semibold tracking-wide text-warn">
      {text}
    </div>
  );
}

export function SnapshotNote({ at, extra }: { at?: string; extra?: string }) {
  return (
    <div className="text-[10px] text-muted">
      {at && <>Computed {new Date(at).toLocaleString()} · </>}Research only — paper trading, no real orders. {extra}
    </div>
  );
}
