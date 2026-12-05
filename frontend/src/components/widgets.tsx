"use client";

import clsx from "clsx";
import Link from "next/link";
import { useState } from "react";
import { del, post } from "@/lib/api";
import { fmtAgo, fmtCompact, fmtPct, fmtPrice, fmtProb, fmtTime, signClass } from "@/lib/format";
import { useSettings } from "@/lib/settings";
import type { EconEvent, NewsItem, Prediction, Quote } from "@/lib/types";
import { Pill, ProbBar, QualityBadge, useNow } from "./ui";

export function QuoteTile({ q, href }: { q: Quote; href?: string }) {
  const body = (
    <div
      data-testid={`quote-${q.symbol}`}
      className="min-w-0 rounded border border-line bg-panel2 px-3 py-2 transition-colors hover:border-accent/50"
    >
      <div className="flex items-center justify-between gap-2">
        <span className="truncate text-xs font-semibold tracking-wider">{q.symbol}</span>
        <QualityBadge q={q.quality} />
      </div>
      {q.price !== undefined ? (
        <>
          <div className="num mt-1 truncate text-lg font-semibold">{fmtPrice(q.price)}</div>
          <div className="flex items-center justify-between text-[11px]">
            <span className={clsx("num", signClass(q.change_24h_pct))} title={q.change_basis}>
              {fmtPct(q.change_24h_pct)}
            </span>
            <span className="num truncate text-muted" title={`provider: ${q.source}`}>
              {q.source} · {fmtAgo(q.as_of)}
            </span>
          </div>
        </>
      ) : (
        <div className="mt-1 text-xs text-down" title={q.error}>unavailable</div>
      )}
    </div>
  );
  return href ? <Link href={href}>{body}</Link> : body;
}

export function PredictionSummary({ p }: { p: Prediction }) {
  const now = useNow();
  const minsLeft = (new Date(p.settlement_time).getTime() - now) / 60000;
  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-end gap-6">
        <div>
          <div className="text-[10px] uppercase tracking-wider text-muted">P(UP)</div>
          <div className="num text-3xl font-bold text-up" data-testid="p-up">{fmtProb(p.p_up)}</div>
        </div>
        <div>
          <div className="text-[10px] uppercase tracking-wider text-muted">P(DOWN)</div>
          <div className="num text-3xl font-bold text-down">{fmtProb(p.p_down)}</div>
        </div>
        <div className="flex flex-col gap-1">
          {p.uncertain ? <Pill tone="warn" title="Models disagree or the estimate is near 50%">UNCERTAIN</Pill> : <Pill tone="accent">models agree</Pill>}
          {p.data_status === "stale" && <Pill tone="down">STALE INPUT DATA</Pill>}
          {p.data_status === "window_closed" && <Pill tone="warn" title={p.status_note}>WINDOW CLOSED · awaiting new bar</Pill>}
        </div>
      </div>
      <ProbBar p={p.p_up} />
      <div className="grid grid-cols-2 gap-x-4 gap-y-1 text-[11px] sm:grid-cols-3">
        <span className="text-muted">Disagreement σ <b className="num text-fg">{(p.disagreement_std * 100).toFixed(1)} pp</b></span>
        <span className="text-muted">Regime <b className="text-fg">{p.regime.regime?.replaceAll("_", " ") ?? "—"}</b></span>
        <span className="text-muted">Settles in <b className="num text-fg">{minsLeft > 0 ? `${minsLeft.toFixed(0)} min` : "settling"}</b></span>
        <span className="text-muted">Reference <b className="num text-fg">{fmtPrice(p.reference_price)}</b></span>
        <span className="text-muted">Price at decision <b className="num text-fg">{fmtPrice(p.price_at_decision)}</b></span>
        <span className="text-muted" title="Out-of-sample Brier score of the ensemble in walk-forward validation (lower is better; 0.25 = coin flip)">
          Val. Brier <b className="num text-fg">{p.ensemble_validation.brier.toFixed(4)}</b>
        </span>
      </div>
      <p className="text-[10px] text-muted">{p.contract}. {p.disclaimer}</p>
    </div>
  );
}

export function ContributionBars({ p }: { p: Prediction }) {
  const entries = Object.entries(p.models).sort((a, b) => b[1].weight - a[1].weight);
  return (
    <div className="space-y-1.5" data-testid="model-contributions">
      {entries.map(([k, m]) => (
        <div key={k} className="grid grid-cols-[minmax(0,1fr)_56px_minmax(80px,2fr)_52px] items-center gap-2 text-[11px]">
          <span className="truncate" title={m.label}>{m.label}</span>
          <span className="num text-right text-muted" title="Validation-based ensemble weight">{(m.weight * 100).toFixed(1)}%</span>
          <div className="relative h-2 rounded bg-panel2" title={`P(UP) ${fmtProb(m.p_up)}`}>
            <div className="absolute inset-y-0 left-1/2 w-px bg-line" />
            <div
              className={clsx("absolute inset-y-0 rounded", m.p_up >= 0.5 ? "left-1/2 bg-up/70" : "bg-down/70")}
              style={m.p_up >= 0.5 ? { width: `${(m.p_up - 0.5) * 100}%` } : { left: `${m.p_up * 100}%`, width: `${(0.5 - m.p_up) * 100}%` }}
            />
          </div>
          <span className={clsx("num text-right", m.p_up >= 0.5 ? "text-up" : "text-down")}>{fmtProb(m.p_up)}</span>
        </div>
      ))}
    </div>
  );
}

const STORY_TONE: Record<string, "muted" | "up" | "down" | "warn" | "accent" | "sim"> = {
  confirmed_announcement: "up", report: "accent", analysis: "muted", opinion: "sim", rumor_unverified: "warn", breaking: "down",
};

export function NewsRow({ n, onToggleBookmark, expanded: initial = false }: { n: NewsItem; onToggleBookmark?: (n: NewsItem, b: boolean) => void; expanded?: boolean }) {
  const { settings } = useSettings();
  const [open, setOpen] = useState(initial);
  const [mark, setMark] = useState(n.bookmarked);
  const [err, setErr] = useState<string | null>(null);
  const s = n.sentiment?.compound ?? 0;
  const toggle = async () => {
    const next = !mark;
    setMark(next);
    setErr(null);
    try {
      if (next) await post(`/news/${n.id}/bookmark`);
      else await del(`/news/${n.id}/bookmark`);
      onToggleBookmark?.(n, next);
    } catch (e) {
      setMark(!next);
      setErr((e as Error).message);
    }
  };
  return (
    <article className="border-b border-line py-2 last:border-0" data-testid="news-row">
      <div className="flex items-start gap-2">
        <div className={clsx("mt-1 h-2 w-2 shrink-0 rounded-full", s > 0.25 ? "bg-up" : s < -0.25 ? "bg-down" : "bg-muted")} title={`tone ${n.sentiment?.label} (${s.toFixed(2)})`} />
        <div className="min-w-0 flex-1">
          <div className="flex flex-wrap items-center gap-1.5">
            {n.is_breaking && <Pill tone="down">BREAKING</Pill>}
            <Pill tone={STORY_TONE[n.story_type] ?? "muted"} title="Story type (confirmed / report / analysis / opinion / rumor)">{n.story_type.replaceAll("_", " ")}</Pill>
            {n.duplicate_count > 1 && <Pill title="Same story seen at other publishers">+{n.duplicate_count - 1} sources</Pill>}
          </div>
          <a href={n.url} target="_blank" rel="noopener noreferrer nofollow" className="mt-0.5 block text-[13px] font-medium leading-snug hover:text-accent">
            {n.headline}
          </a>
          <div className="mt-0.5 flex flex-wrap items-center gap-x-2 text-[10px] text-muted">
            <span>{n.source}</span>
            <span className="num" title={`published ${n.published_at} · retrieved ${n.retrieved_at}`}>{fmtTime(n.published_at, settings.timezone)}</span>
            <span>{n.region}</span>
            {[...n.assets, ...n.tickers].map((a) => (
              <span key={a} className="text-accent">{a}</span>
            ))}
            <span title="Relevance score (0-1)">rel {n.relevance.toFixed(2)}</span>
            <button onClick={() => setOpen((o) => !o)} className="text-accent hover:underline" aria-expanded={open}>
              {open ? "less" : "analysis"}
            </button>
            <button onClick={toggle} aria-pressed={mark} aria-label={mark ? "Remove bookmark" : "Bookmark"} className={mark ? "text-warn" : "hover:text-fg"}>
              {mark ? "★ saved" : "☆ save"}
            </button>
          </div>
          {err && <div className="text-[10px] text-down">{err}</div>}
          {open && (
            <div className="mt-2 space-y-2 rounded border border-line bg-panel2 p-2 text-[11px]">
              <div>
                <span className="text-muted">Summary ({n.summary_method}): </span>
                {n.summary}
              </div>
              {n.analysis && (
                <div className="grid grid-cols-1 gap-2 md:grid-cols-3">
                  <div>
                    <div className="mb-0.5 font-semibold text-up">Reported by source</div>
                    <ul className="list-disc space-y-0.5 pl-4">{n.analysis.reported.map((x, i) => <li key={i}>{x}</li>)}</ul>
                  </div>
                  <div>
                    <div className="mb-0.5 font-semibold text-accent">Inferred ({n.analysis.method === "llm" ? "AI" : "rules"})</div>
                    <ul className="list-disc space-y-0.5 pl-4">{n.analysis.inferred.map((x, i) => <li key={i}>{x}</li>)}</ul>
                  </div>
                  <div>
                    <div className="mb-0.5 font-semibold text-warn">Uncertain</div>
                    <ul className="list-disc space-y-0.5 pl-4">{n.analysis.uncertain.map((x, i) => <li key={i}>{x}</li>)}</ul>
                  </div>
                </div>
              )}
              <div className="flex flex-wrap gap-3 text-muted">
                <span>Sentiment {n.sentiment.label} ({n.sentiment.compound.toFixed(2)})</span>
                <span>Volatility relevance {n.volatility_relevance.toFixed(2)}</span>
                <span>Time sensitivity {n.time_sensitivity}</span>
                <span>Confidence {n.confidence.toFixed(2)}</span>
                {n.event_tags.length > 0 && <span>Tags: {n.event_tags.join(", ")}</span>}
                <span>Categories: {n.categories.join(", ")}</span>
              </div>
              <a className="text-accent hover:underline" href={n.url} target="_blank" rel="noopener noreferrer nofollow">Read original at source ↗</a>
            </div>
          )}
        </div>
      </div>
    </article>
  );
}

export function EventRow({ e, compact = false }: { e: EconEvent; compact?: boolean }) {
  const { settings } = useSettings();
  const past = new Date(e.scheduled_at).getTime() < Date.now();
  return (
    <tr className={clsx("border-b border-line text-[12px]", past && "opacity-60")}>
      <td className="num whitespace-nowrap py-1.5 pr-2">{fmtTime(e.scheduled_at, settings.timezone)}{!e.time_known && " (time TBC)"}</td>
      <td className="pr-2"><Pill tone={e.importance === "high" ? "down" : e.importance === "medium" ? "warn" : "muted"}>{e.importance}</Pill></td>
      <td className="pr-2">{e.country}</td>
      <td className="pr-2"><a href={e.source_url} target="_blank" rel="noopener noreferrer" className="hover:text-accent">{e.name}</a></td>
      {!compact && (
        <>
          <td className="num pr-2 text-muted">{e.previous_value ?? <span title="Not available">n/a</span>}</td>
          <td className="num pr-2 text-muted" title="Consensus forecasts require a licensed data source">{e.expected_value ?? "n/a"}</td>
          <td className="num">{e.actual_value ?? <span className="text-muted">{past ? "n/a" : "pending"}</span>}</td>
        </>
      )}
    </tr>
  );
}

/** `compact` drops the value columns for narrow side panels (the Calendar page shows them in full). */
export function EventTable({ events, compact = false }: { events: EconEvent[]; compact?: boolean }) {
  return (
    <div className="overflow-x-auto">
      <table className={clsx("w-full text-left", !compact && "min-w-[640px]")}>
        <thead className="text-[10px] uppercase tracking-wider text-muted">
          <tr className="border-b border-line">
            <th className="py-1 font-medium">Time</th><th className="font-medium">Impact</th><th className="font-medium">Ctry</th><th className="font-medium">Event</th>
            {!compact && <><th className="font-medium">Previous</th><th className="font-medium">Expected</th><th className="font-medium">Actual</th></>}
          </tr>
        </thead>
        <tbody>{events.map((e) => <EventRow key={e.id} e={e} compact={compact} />)}</tbody>
      </table>
    </div>
  );
}

export function compactVol(v?: number | null) {
  return fmtCompact(v);
}
