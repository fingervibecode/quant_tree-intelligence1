"use client";

import clsx from "clsx";
import { LinesChart } from "@/components/charts";
import { ExplainButton, KindTag, KV } from "@/components/trading";
import { Empty, Pill } from "@/components/ui";
import { fmtFrac, fmtPrice } from "@/lib/format";
import {
  CLASS_TONE, INTERP_TEXT, type Evaluation, type FinalAssessment, type Interpretation, type OpportunityAssessment,
  type PatternItem, type Valuation, type WhyItem,
} from "@/lib/intelTypes";

/** Semi-circular 0-100 gauge. `invert` colors low values red (score) vs high values red (valuation expensiveness). */
export function Gauge({ value, label, sub, invert = false, size = 150 }: { value: number | null | undefined; label: string; sub?: string; invert?: boolean; size?: number }) {
  const v = value == null ? null : Math.max(0, Math.min(100, value));
  const r = 52, cx = 60, cy = 60;
  const pt = (p: number) => {
    const a = Math.PI * (1 - p / 100);
    return [cx + r * Math.cos(a), cy - r * Math.sin(a)];
  };
  const arc = (p0: number, p1: number) => {
    const [x0, y0] = pt(p0), [x1, y1] = pt(p1);
    return `M ${x0} ${y0} A ${r} ${r} 0 0 1 ${x1} ${y1}`;
  };
  const bands = invert
    ? ["var(--up)", "var(--up)", "var(--muted)", "var(--warn)", "var(--down)"]
    : ["var(--down)", "var(--warn)", "var(--muted)", "var(--accent)", "var(--up)"];
  const [nx, ny] = v == null ? [cx, cy] : pt(v);
  return (
    <figure className="flex flex-col items-center" aria-label={`${label}: ${v == null ? "unavailable" : v.toFixed(0)} of 100`} role="img">
      <svg viewBox="0 0 120 70" width={size} height={size * 0.58}>
        {bands.map((c, i) => <path key={i} d={arc(i * 20 + 0.8, (i + 1) * 20 - 0.8)} stroke={c} strokeOpacity={0.45} strokeWidth={9} fill="none" />)}
        {v != null && <line x1={cx} y1={cy} x2={nx} y2={ny} stroke="var(--fg)" strokeWidth={2} strokeLinecap="round" />}
        <circle cx={cx} cy={cy} r={3} fill="var(--fg)" />
        <text x={cx} y={cy - 14} textAnchor="middle" className="num" fontSize="16" fontWeight="600" fill="var(--fg)">{v == null ? "—" : v.toFixed(0)}</text>
      </svg>
      <figcaption className="text-center text-[11px] font-semibold">{label}</figcaption>
      {sub && <div className="text-center text-[10px] text-muted">{sub}</div>}
    </figure>
  );
}

export function ClassBadge({ cls, text }: { cls: string | null | undefined; text?: string | null }) {
  if (!cls) return <Pill>not assessed</Pill>;
  return <Pill tone={CLASS_TONE[cls] ?? "muted"} title="Rules-based recommendation class - nothing is bought automatically">{text ?? cls}</Pill>;
}

/** How each factor contributed to the opportunity score. */
export function ScoreBreakdown({ ev, symbol }: { ev: Evaluation; symbol: string }) {
  return (
    <div className="space-y-1.5" data-testid="score-breakdown">
      {ev.components.map((c) => (
        <div key={c.key} className="text-[11px]">
          <div className="flex items-center gap-2">
            <span className="w-36 shrink-0 truncate">{c.label}</span>
            <div className="relative h-2 flex-1 overflow-hidden rounded bg-line/60">
              <div className={clsx("h-full", c.value >= 60 ? "bg-up/70" : c.value >= 40 ? "bg-accent/60" : "bg-down/60")} style={{ width: `${c.value}%` }} />
            </div>
            <span className="num w-8 text-right">{c.value.toFixed(0)}</span>
            <span className="num w-20 text-right text-muted" title="weight / points contributed to the score">w{c.weight} · +{c.contribution.toFixed(1)}</span>
            <ExplainButton topic={c.topic} context={`${symbol}: ${c.detail}`} />
          </div>
          <div className="pl-[9.5rem] text-[10px] text-muted">{c.detail}</div>
        </div>
      ))}
      {ev.extension_flags.length > 0 && (
        <div className="rounded border border-warn/40 bg-warn/5 p-1.5 text-[11px] text-warn">
          Extension penalty (−{(ev.raw_score - ev.score).toFixed(0)}): {ev.extension_flags.join(" · ")} — a rising price alone is not a reason to buy.
        </div>
      )}
      {ev.missing_components.length > 0 && (
        <div className="text-[10px] text-muted">Not available (weights renormalized): {ev.missing_components.join(", ")} · completeness {(ev.completeness * 100).toFixed(0)}%</div>
      )}
      <p className="text-[10px] text-muted">{ev.disclaimer}</p>
    </div>
  );
}

export function WhyNow({ items }: { items: WhyItem[] }) {
  return (
    <ol className="grid grid-cols-1 gap-2 lg:grid-cols-2" data-testid="why-now">
      {items.map((q) => (
        <li key={q.n} className="rounded border border-line p-2 text-[11px]">
          <div className="mb-1 flex items-center gap-1.5 font-semibold">
            <span className="num text-muted">{q.n}.</span>{q.question}<KindTag kind={q.kind} /><ExplainButton topic={q.topic} context={q.answer[0]} />
          </div>
          <ul className="list-disc space-y-0.5 pl-4">{q.answer.map((a, i) => <li key={i}>{a}</li>)}</ul>
        </li>
      ))}
    </ol>
  );
}

const VERDICT_TONE: Record<string, "up" | "down" | "muted" | "warn"> = { favorable: "up", unfavorable: "down", mixed: "warn", unknown: "muted" };

/** "IS THIS A SMART OPPORTUNITY RIGHT NOW?" */
export function SmartOpportunity({ f, symbol }: { f: FinalAssessment; symbol: string }) {
  const List = ({ h, xs, topic }: { h: string; xs: string[]; topic?: string }) => (
    <div>
      <div className="flex items-center gap-1 text-[10px] uppercase tracking-wider text-muted">{h}{topic && <ExplainButton topic={topic} context={xs[0]} />}</div>
      {xs.length ? <ul className="list-disc pl-4 text-[11px]">{xs.map((x, i) => <li key={i}>{x}</li>)}</ul> : <div className="text-[11px] text-muted">none</div>}
    </div>
  );
  return (
    <div className="space-y-2" data-testid="smart-opportunity">
      <div className="flex flex-wrap items-center gap-2">
        <ClassBadge cls={f.class} text={f.class_text} />
        <Pill tone={f.direction === "bullish" ? "up" : f.direction === "bearish" ? "down" : "muted"}>direction: {f.direction}</Pill>
        <span className="text-[12px]">{f.overall}</span>
      </div>
      <div className="grid grid-cols-1 gap-2 md:grid-cols-2">
        {(["short_term", "long_term"] as const).map((k) => (
          <div key={k} className="rounded border border-line p-2 text-[11px]">
            <div className="flex items-center gap-2 font-semibold">{k === "short_term" ? "Short-term trade" : "Long-term investment"}
              <Pill tone={VERDICT_TONE[f[k].verdict] ?? "muted"}>{f[k].verdict}</Pill>
              {f[k].score != null && <span className="num text-muted">{f[k].score!.toFixed(0)}/100</span>}
            </div>
            <div className="text-[10px] text-muted">{f[k].basis}</div>
          </div>
        ))}
      </div>
      <p className="text-[10px] text-muted">{f.horizon_note}</p>
      <div className="grid grid-cols-1 gap-x-4 gap-y-2 md:grid-cols-2">
        <List h="Main reasons" xs={f.main_reasons} topic="opportunity_score" />
        <List h="Supporting patterns" xs={f.supporting_patterns} topic="chart_pattern" />
        <List h="Liquidity" xs={f.liquidity} topic="liquidity_target" />
        <List h="Main risks" xs={f.main_risks} topic="risk" />
        <List h="Confirmation needed" xs={f.confirmation_needed} />
        <div className="space-y-0.5">
          <KV k={<>Relative valuation <ExplainButton topic="valuation_gauge" context={f.relative_valuation} /></>} v={f.relative_valuation} />
          <KV k={<>Entry area <ExplainButton topic="entry_zone" context={`${symbol}: ${f.entry_area}`} /></>} v={f.entry_area} />
          <KV k={<>Invalidation <ExplainButton topic="stop_loss" /></>} v={<span className="text-down">{fmtPrice(f.invalidation)}</span>} />
          <KV k={<>Risk / reward <ExplainButton topic="risk_reward" context={f.risk_reward} /></>} v={f.risk_reward} />
        </div>
      </div>
    </div>
  );
}

/** Relative value analysis: gauge, metric table vs own history and sector, and monthly multiple history. */
export function ValuationPanel({ v, compact = false }: { v: Valuation; compact?: boolean }) {
  if (!v.available) return <Empty>Relative valuation unavailable: {v.reason ?? "no SEC fundamentals for this symbol"}. Nothing is estimated in its place.</Empty>;
  const ms = Object.entries(v.metrics ?? {});
  const series = (v.chart ?? []).map((r) => ({ ...r, d: new Date(Number(r.t) * 1000).toISOString().slice(0, 7) }));
  return (
    <div className="space-y-2" data-testid="valuation-panel">
      <div className="flex flex-wrap items-start gap-4">
        <Gauge value={v.score} invert label={v.label_text ?? "—"} sub="0 = cheapest vs own history · 100 = most expensive" />
        <div className="min-w-[260px] flex-1 space-y-1 text-[11px]">
          {(v.explanation ?? []).map((x, i) => <p key={i}>{x}</p>)}
          {(v.justification ?? []).length > 0 && <div><span className="text-[10px] uppercase tracking-wider text-muted">Growth context: </span>{v.justification!.join(" ")}</div>}
          {(v.fundamental_risks ?? []).length > 0 && <div className="text-warn"><span className="text-[10px] uppercase tracking-wider">Fundamental risks: </span>{v.fundamental_risks!.join(" · ")}</div>}
          <div className="text-[10px] text-muted">
            Revenue TTM YoY {fmtFrac(v.growth?.revenue_ttm_yoy ?? null, 0)} · Net income TTM YoY {fmtFrac(v.growth?.net_income_ttm_yoy ?? null, 0)}
            {" · "}Forward P/E: {v.forward_pe?.available ? "available" : <span title={v.forward_pe?.reason}>unavailable (no consensus estimates)</span>}
          </div>
        </div>
      </div>
      <div className="overflow-x-auto">
        <table className="w-full min-w-[720px] text-[11px]">
          <thead className="text-left text-[10px] uppercase tracking-wider text-muted [&_th]:px-1.5">
            <tr><th className="py-1">Metric</th><th className="text-right">Current</th><th className="text-right">Hist. median</th><th className="text-right">20–80% range</th><th className="text-right">Percentile</th><th className="text-right">Sector median</th><th className="text-right">vs sector</th><th>History</th></tr>
          </thead>
          <tbody className="[&_td]:px-1.5">
            {ms.map(([k, m]) => {
              const f = (x: number | null | undefined) => (x == null ? "—" : k === "fcf_yield" ? fmtFrac(x, 1, false) : x.toFixed(1));
              return (
                <tr key={k} className="border-t border-line">
                  <td className="py-1">{m.label} <ExplainButton topic={m.topic} context={m.status === "ok" ? `${v.symbol ?? ""} ${m.label} ${f(m.current)} vs its median ${f(m.median)} (percentile ${m.percentile?.toFixed(0)}).` : m.reason} /></td>
                  <td className="num text-right font-semibold">{f(m.current)}</td>
                  <td className="num text-right">{f(m.median)}</td>
                  <td className="num text-right">{m.p20 != null ? `${f(m.p20)}–${f(m.p80)}` : "—"}</td>
                  <td className={clsx("num text-right", (m.expensiveness ?? 50) >= 80 ? "text-down" : (m.expensiveness ?? 50) <= 20 ? "text-up" : "")}>{m.percentile != null ? m.percentile.toFixed(0) : "—"}</td>
                  <td className="num text-right">{m.sector_median != null ? `${f(m.sector_median)} (n=${m.sector_n})` : "—"}</td>
                  <td className="num text-right">{m.vs_sector != null ? fmtFrac(m.vs_sector, 0) : "—"}</td>
                  <td className="text-[10px] text-muted">{m.status === "ok" ? `${m.history_points} mo since ${m.since?.slice(0, 4)}` : m.status === "insufficient_history" ? `only ${m.history_points} months` : m.reason ?? "unavailable"}</td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
      {!compact && series.length > 0 && (
        <div>
          <div className="text-[10px] uppercase tracking-wider text-muted">Monthly multiples (point in time, as first reported)</div>
          <LinesChart data={series} x="d" height={170} series={[
            { key: "pe", name: "P/E", color: "var(--accent)" }, { key: "ev_ebitda", name: "EV/EBITDA", color: "var(--sim)" },
            { key: "ps", name: "P/S", color: "var(--warn)" },
          ]} yFmt={(x) => x.toFixed(0)} />
        </div>
      )}
      <p className="text-[10px] text-muted">{v.method} Sources: {Object.values(v.sources ?? {}).join(" · ")}. As of {v.as_of}. A falling share price alone never makes a stock “cheap”: only multiples of earnings, sales, book value and cash flow are compared.</p>
    </div>
  );
}

export function InterpretationBox({ it }: { it: Interpretation | null | undefined }) {
  if (!it) return null;
  const tone = it.label.includes("bullish") ? "up" : it.label.includes("bearish") ? "down" : "muted";
  return (
    <div className="space-y-1 text-[11px]" data-testid="interpretation">
      <div className="flex items-center gap-2">
        <span className="text-[10px] uppercase tracking-wider text-muted">Overall chart interpretation</span>
        <Pill tone={tone}>{INTERP_TEXT[it.label] ?? it.label}</Pill>
        <span className="num text-muted" title="Weighted bullish vs bearish evidence">bull {it.bullish_weight.toFixed(2)} · bear {it.bearish_weight.toFixed(2)}</span>
      </div>
      <p>{it.summary}</p>
      {it.conflict && <p className="rounded border border-warn/40 bg-warn/5 p-1.5 text-warn">⚠ {it.conflict}</p>}
      <p className="text-[10px] text-muted">{it.method}</p>
    </div>
  );
}

const STATUS_TONE: Record<string, "up" | "down" | "muted" | "warn" | "accent"> = {
  confirmed: "accent", developing: "muted", awaiting_confirmation: "warn", failed: "down", objective_reached: "up",
};

export function PatternTable({ items, onSelect, selected }: { items: PatternItem[]; onSelect?: (p: PatternItem) => void; selected?: string | null }) {
  if (!items.length) return <Empty>No patterns detected on this timeframe. That is a valid result, not missing data.</Empty>;
  return (
    <div className="overflow-x-auto">
      <table className="w-full min-w-[820px] text-[11px]" data-testid="pattern-table">
        <thead className="text-left text-[10px] uppercase tracking-wider text-muted [&_th]:px-1.5">
          <tr><th className="py-1">Pattern</th><th>Type</th><th>Bias</th><th>Status</th><th>TF</th><th>Detected</th><th className="text-right">Conf.</th><th>Levels</th><th>Confirmation / invalidation</th></tr>
        </thead>
        <tbody className="[&_td]:px-1.5 [&_td]:align-top">
          {items.map((p) => (
            <tr key={p.id} onClick={() => onSelect?.(p)} className={clsx("border-t border-line", onSelect && "cursor-pointer hover:bg-panel2", selected === p.id && "bg-accent/5")}>
              <td className="py-1 font-semibold">{p.name} <ExplainButton topic={p.topic} context={p.explanation} title={p.name} /></td>
              <td className="text-muted">{p.category}</td>
              <td><Pill tone={p.bias === "bullish" ? "up" : p.bias === "bearish" ? "down" : "muted"}>{p.bias}</Pill></td>
              <td><Pill tone={STATUS_TONE[p.status] ?? "muted"}>{p.status.replace(/_/g, " ")}</Pill></td>
              <td>{p.timeframe}</td>
              <td className="num whitespace-nowrap text-muted">{p.detected_at.slice(0, 16).replace("T", " ")}<div className="text-[10px]">{p.bars_ago} bars ago</div></td>
              <td className="num text-right" title="Fit-quality score, not a probability">{p.confidence}</td>
              <td className="num text-[10px]">{p.levels.map((l) => <div key={l.label}>{l.label}: {fmtPrice(l.price)}</div>)}</td>
              <td className="max-w-[320px] text-[10px]">{p.confirmation}<div className="text-muted">{p.explanation}</div></td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

/** Full opportunity detail: recommendation center, why now, score breakdown, valuation and the final assessment. */
export function OpportunityDetail({ a }: { a: OpportunityAssessment }) {
  const m = a.metrics;
  const num = (k: string) => (typeof m[k] === "number" ? (m[k] as number) : null);
  return (
    <div className="space-y-3 text-[12px]">
      <div className="flex flex-wrap items-start gap-4">
        <Gauge value={a.evaluation.score} label="AI Opportunity Score" sub="ranking, not a probability" />
        <div className="min-w-[260px] flex-1 space-y-1">
          <div className="flex flex-wrap items-center gap-2">
            <b className="text-base">{a.symbol}</b><span className="text-muted">{a.company?.name}</span>
            {a.company?.sector && <Pill>{a.company.sector}</Pill>}
            <ClassBadge cls={a.evaluation.class} text={a.evaluation.class_text} /><ExplainButton topic="opportunity_class" context={a.evaluation.class_reason} />
          </div>
          <p>{a.evaluation.class_reason}</p>
          <div className="grid grid-cols-2 gap-x-4 sm:grid-cols-4">
            <KV k="Price" v={`$${fmtPrice(a.price)}`} />
            <KV k="Day" v={<span className={clsx((num("ret_1d") ?? 0) >= 0 ? "text-up" : "text-down")}>{fmtFrac(num("ret_1d"))}</span>} />
            <KV k="Market cap" v={a.company?.market_cap ? `$${(a.company.market_cap / 1e9).toFixed(1)}B` : "—"} />
            <KV k="Volume" v={num("volume") ? `${(num("volume")! / 1e6).toFixed(1)}M (${num("rvol")?.toFixed(1)}x)` : "—"} />
            <KV k="Trend" v={String(m.trend ?? "—")} />
            <KV k={<>RSI <ExplainButton topic="rsi" /></>} v={num("rsi14")?.toFixed(0) ?? "—"} />
            <KV k="20d / 60d" v={`${fmtFrac(num("ret_20d"), 0)} / ${fmtFrac(num("ret_60d"), 0)}`} />
            <KV k={<>Market <ExplainButton topic="vix_buy_environment" context={a.environment?.why?.join(" ")} /></>} v={a.environment?.assessment_text ?? "—"} />
          </div>
          <div className="text-[10px] text-muted">
            Data: {a.data_quality.prices} · price as of {a.data_quality.price_as_of.slice(0, 16).replace("T", " ")} UTC · {a.data_quality.fundamentals} · analysed {a.generated_at.slice(0, 16).replace("T", " ")} UTC
          </div>
          {a.data_quality.warnings.length > 0 && (
            <ul className="rounded border border-warn/40 bg-warn/5 p-1.5 text-[11px] text-warn" role="status">
              {a.data_quality.warnings.map((w, i) => <li key={i}>⚠ {w}</li>)}
            </ul>
          )}
        </div>
      </div>
      <section>
        <h3 className="mb-1 text-[11px] font-semibold uppercase tracking-[0.12em] text-muted">Is this a smart opportunity right now?</h3>
        <SmartOpportunity f={a.final} symbol={a.symbol} />
      </section>
      <section>
        <h3 className="mb-1 text-[11px] font-semibold uppercase tracking-[0.12em] text-muted">Why buy this stock right now? <span className="normal-case tracking-normal">— 10 questions</span></h3>
        <WhyNow items={a.why_now} />
      </section>
      <section>
        <h3 className="mb-1 flex items-center gap-1 text-[11px] font-semibold uppercase tracking-[0.12em] text-muted">Score breakdown <ExplainButton topic="opportunity_score" /></h3>
        <ScoreBreakdown ev={a.evaluation} symbol={a.symbol} />
      </section>
      <section>
        <h3 className="mb-1 text-[11px] font-semibold uppercase tracking-[0.12em] text-muted">Relative value analysis</h3>
        <ValuationPanel v={a.valuation} />
      </section>
      <section>
        <h3 className="mb-1 text-[11px] font-semibold uppercase tracking-[0.12em] text-muted">Chart patterns (daily)</h3>
        <InterpretationBox it={a.chart_summary.interpretation} />
        <div className="mt-1"><PatternTable items={a.chart_summary.patterns} /></div>
      </section>
      <div className="grid grid-cols-1 gap-3 md:grid-cols-2">
        <section>
          <h3 className="mb-1 flex items-center gap-1 text-[11px] font-semibold uppercase tracking-[0.12em] text-muted">Catalyst <ExplainButton topic="catalyst" /></h3>
          <p className="text-[11px]">{a.catalyst.text} <KindTag kind={a.catalyst.kind === "confirmed" ? "fact" : a.catalyst.kind === "estimate" ? "estimate" : "unavailable"} /></p>
          <h3 className="mb-1 mt-2 text-[11px] font-semibold uppercase tracking-[0.12em] text-muted">Recent news</h3>
          {a.news.length ? (
            <ul className="space-y-0.5 text-[11px]">{a.news.map((n) => (
              <li key={n.id}><a className="text-accent hover:underline" href={n.url} target="_blank" rel="noreferrer noopener">{n.headline}</a>{" "}
                <span className="text-muted">· {n.source} · {n.published_at.slice(0, 16).replace("T", " ")} UTC{n.tone != null && ` · tone ${n.tone.toFixed(2)}`}</span></li>
            ))}</ul>
          ) : <p className="text-[11px] text-muted">No recent headlines ingested for this symbol.</p>}
        </section>
        <section>
          <h3 className="mb-1 text-[11px] font-semibold uppercase tracking-[0.12em] text-muted">Fundamentals & technicals</h3>
          <ul className="list-disc pl-4 text-[11px]">{[...a.fundamentals, ...a.technical].map((x, i) => <li key={i}>{x}</li>)}</ul>
        </section>
      </div>
      <p className="text-[10px] text-muted">{a.disclaimer}</p>
    </div>
  );
}
