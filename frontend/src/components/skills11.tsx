"use client";

import clsx from "clsx";
import { useState } from "react";
import { Bullets, HorizonBadge, ScoreBar, Src } from "@/components/researchUi";
import { KV } from "@/components/trading";
import { Empty, Pill } from "@/components/ui";
import { fmtCompact, fmtFrac, fmtNum, fmtPrice, fmtTime } from "@/lib/format";
import type { AssetRow, AssetView, Consensus, Finding, RankItem, Ranking, SkillInfo, SkillStatus, Stance } from "@/lib/skills11Types";

type Tone = "up" | "down" | "warn" | "accent" | "muted" | "sim";

export const CLASS_TONE: Record<string, Tone> = {
  strong: "up", potential: "accent", watchlist: "warn", insufficient: "muted", avoid: "down",
};
export const STANCE_TONE: Record<Stance, Tone> = { support: "up", contradict: "down", neutral: "muted", context: "sim" };
const STANCE_LABEL: Record<Stance, string> = { support: "supports", contradict: "contradicts", neutral: "neutral", context: "context only" };

export function conclusionTone(label: string): Tone {
  if (label.startsWith("BUY")) return "up";
  if (label.startsWith("SELL")) return "down";
  if (label.startsWith("HOLD")) return "accent";
  return "warn";
}

const n = (v: unknown): number | null => (typeof v === "number" && Number.isFinite(v) ? v : null);
const s = (v: unknown): string => (v == null ? "—" : String(v));

export function Quality({ q }: { q?: string | null }) {
  if (!q) return null;
  const tone: Tone = q.startsWith("DELAYED") ? "warn" : q.startsWith("END-OF-DAY") || q.startsWith("HISTORICAL") ? "muted" : "accent";
  return <Pill tone={tone} title="Data quality label">{q}</Pill>;
}

/** One skill's card in the overview, with an expandable beginner-friendly explanation. */
export function SkillCard({ info, st }: { info: SkillInfo; st?: SkillStatus }) {
  const [open, setOpen] = useState(false);
  const statusTone: Tone = st?.status === "active" ? "up" : st?.status === "no data" ? "warn" : "muted";
  return (
    <article data-testid={`skill-${info.key}`} className="flex flex-col gap-2 rounded-md border border-line bg-panel p-3">
      <header className="flex items-start justify-between gap-2">
        <div>
          <h3 className="text-sm font-semibold">{info.name}</h3>
          <div className="text-[10px] text-muted">{info.origin} · {info.family.replace("_", " ")}</div>
        </div>
        <Pill tone={statusTone}>{st?.status ?? "not run"}</Pill>
      </header>
      <p className="text-[12px] text-muted">{info.analyzes}</p>
      <div className="flex flex-wrap gap-1 text-[10px]">
        {info.weight.day > 0 && <Pill tone="accent" title="Relevance weight in the day-trading consensus">day weight {info.weight.day}</Pill>}
        {info.weight.long > 0 && <Pill tone="accent" title="Relevance weight in the long-term consensus">long weight {info.weight.long}</Pill>}
        {!info.weight.day && !info.weight.long && <Pill tone="sim" title="Shown, but never moves the score">does not vote</Pill>}
        {info.gate && <Pill tone="warn" title="Can veto an opportunity with a critical risk">can veto</Pill>}
      </div>
      {st && (
        <div className="space-y-1 text-[11px]">
          <div className="text-muted">Latest run {fmtTime(st.last_run)} · {st.assets_analyzed} assets analysed</div>
          <div><span className="text-up">Supports</span> {st.supports.length ? st.supports.join(", ") : "none"}</div>
          <div><span className="text-down">Contradicts</span> {st.contradicts.length ? st.contradicts.join(", ") : "none"}</div>
          {st.important_findings.length > 0 && <Bullets items={st.important_findings.slice(0, 3)} />}
        </div>
      )}
      <button type="button" aria-expanded={open} onClick={() => setOpen((o) => !o)}
        className="self-start text-[11px] text-accent hover:underline">{open ? "Hide explanation ▴" : "How does it work? ▾"}</button>
      {open && (
        <div className="space-y-2 border-t border-line pt-2 text-[12px]">
          <p><b>In plain words:</b> {info.beginner}</p>
          <p><b>Data:</b> {info.data}</p>
          <p><b>Method:</b> {info.method}</p>
          <p><b className="text-up">Strengths:</b> {info.strengths}</p>
          <p><b className="text-warn">Limitations:</b> {info.limitations}</p>
          <p><b>In QTI:</b> {info.qti_adaptation}</p>
          <p className="text-[10px] text-muted">Source: {info.file}</p>
        </div>
      )}
    </article>
  );
}

export function RankingList({ r, onPick }: { r: Ranking; onPick: (sym: string, h: "day" | "long") => void }) {
  return (
    <div className="space-y-1">
      <h3 className="text-[11px] font-semibold uppercase tracking-wider text-muted">{r.title}</h3>
      {r.items.length === 0 ? (
        <div data-testid="no-opportunities" className="rounded border border-warn/40 bg-warn/5 px-2 py-2 text-center text-[11px] font-semibold text-warn">
          {r.message}
        </div>
      ) : (
        <ol className="space-y-1">
          {r.items.map((x, i) => <RankRow key={`${x.symbol}-${x.horizon}`} x={x} i={i} onPick={onPick} />)}
        </ol>
      )}
    </div>
  );
}

function RankRow({ x, i, onPick }: { x: RankItem; i: number; onPick: (sym: string, h: "day" | "long") => void }) {
  return (
    <li className="rounded border border-line/70 px-2 py-1.5">
      <button type="button" onClick={() => onPick(x.symbol, x.horizon)} className="flex w-full items-center gap-2 text-left">
        <span className="num w-4 text-[11px] text-muted">{i + 1}</span>
        <span className="font-semibold text-accent">{x.symbol}</span>
        <span className="min-w-0 flex-1 truncate text-[11px] text-muted">{x.name} · {x.category}</span>
        <span className="w-24"><ScoreBar score={x.score} /></span>
      </button>
      <div className="mt-0.5 flex flex-wrap items-center gap-1 pl-6 text-[10px]">
        <Pill tone="accent">{x.classification}</Pill>
        <Pill tone={conclusionTone(x.conclusion)}>{x.conclusion}</Pill>
        <span className="text-muted">Skills: {x.supporting.join(", ") || "—"}</span>
      </div>
      <p className="pl-6 text-[11px] text-muted">{x.reason}</p>
    </li>
  );
}

export function AssetTable({ rows, onPick }: { rows: AssetRow[]; onPick: (sym: string, h: "day" | "long") => void }) {
  if (!rows.length) return <Empty>No assets match these filters.</Empty>;
  return (
    <div className="overflow-x-auto">
      <table className="w-full text-[12px]">
        <thead className="text-left text-[10px] uppercase tracking-wider text-muted">
          <tr>
            <th className="py-1 pr-2">Asset</th><th className="pr-2">Category</th><th className="pr-2">Timeframe</th>
            <th className="pr-2">Price / NAV</th><th className="w-28 pr-2">Score</th><th className="pr-2">Classification</th>
            <th className="pr-2">Conclusion</th><th className="pr-2">Supporting</th><th>Against</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((a) => (
            <tr key={`${a.symbol}-${a.horizon}`} className="border-t border-line/60 align-top">
              <td className="py-1 pr-2">
                <button type="button" onClick={() => onPick(a.symbol, a.horizon)} className="font-semibold text-accent hover:underline">{a.symbol}</button>
                <div className="max-w-[12rem] truncate text-[10px] text-muted" title={a.name}>{a.name}</div>
              </td>
              <td className="pr-2 text-[11px]">{a.category}<div className="text-[10px] text-muted">{a.subcategories.filter((c) => c !== a.category).join(" · ")}</div></td>
              <td className="pr-2"><HorizonBadge h={a.horizon === "day" ? "day_trading" : "long_term"} /></td>
              <td className="pr-2"><span className="num">{fmtPrice(a.price?.value)}</span><div><Quality q={a.price?.quality} /></div></td>
              <td className="pr-2"><ScoreBar score={a.score} /><div className="text-[10px] text-muted">coverage {fmtFrac(a.coverage, 0, false)}</div></td>
              <td className="pr-2"><Pill tone={CLASS_TONE[a.classification]}>{a.classification_label}</Pill>{a.critical && <div className="text-[10px] text-down">critical risk</div>}</td>
              <td className="pr-2"><Pill tone={conclusionTone(a.conclusion_label)}>{a.conclusion_label}</Pill>
                {a.entry_status && <div className="text-[10px] text-muted">entry: {a.entry_status}</div>}</td>
              <td className="pr-2 text-[11px] text-up">{a.supporting.join(", ") || "—"}</td>
              <td className="text-[11px] text-down">{a.contradicting.join(", ") || "—"}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export function ConsensusBox({ c }: { c: Consensus }) {
  return (
    <div data-testid="consensus" className="space-y-2">
      <div className="flex flex-wrap items-center gap-2">
        <span className="num text-2xl font-semibold">{c.score}</span><span className="text-[10px] text-muted">/100 · {c.score_note}</span>
      </div>
      <div className="flex flex-wrap gap-1">
        <Pill tone={CLASS_TONE[c.classification]}>{c.classification_label}</Pill>
        <Pill tone={conclusionTone(c.conclusion_label)}>{c.conclusion_label}</Pill>
        <Pill tone="muted">evidence coverage {fmtFrac(c.coverage, 0, false)}</Pill>
        {c.held_in_paper && <Pill tone="sim">held in paper portfolio</Pill>}
      </div>
      <p className="text-[12px]"><b>{c.conclusion_label}:</b> {c.conclusion_meaning}</p>
      {c.critical.length > 0 && (
        <div role="alert" className="rounded border border-down/50 bg-down/5 px-2 py-1 text-[12px] text-down">
          Critical risk (vetoes the opportunity): {c.critical.map((x) => `${x.skill} – ${x.reason}`).join("; ")}
        </div>
      )}
      <div><h4 className="text-[10px] font-semibold uppercase tracking-wider text-muted">Why</h4><Bullets items={c.why} /></div>
      <div className="grid gap-2 sm:grid-cols-2">
        <div><h4 className="text-[10px] font-semibold uppercase tracking-wider text-up">Supporting skills</h4>
          <Bullets tone="up" items={c.supporting.map((x) => `${x.skill}: ${x.summary}`)} /></div>
        <div><h4 className="text-[10px] font-semibold uppercase tracking-wider text-down">Disagreeing skills</h4>
          <Bullets tone="down" items={c.contradicting.map((x) => `${x.skill}: ${x.summary}`)} /></div>
      </div>
      <div className="text-[11px]">
        <span className="text-muted">Evidence families (each counted once, −1 … +1): </span>
        {Object.entries(c.families).map(([k, v]) => (
          <span key={k} className={clsx("mr-2 num", v > 0.1 ? "text-up" : v < -0.1 ? "text-down" : "text-muted")}>{k.replace("_", " ")} {fmtNum(v, 2)}</span>
        ))}
      </div>
      {c.context_only.length > 0 && <div className="text-[11px] text-muted">Shown as context, not voting: {c.context_only.join(", ")}</div>}
      <div><h4 className="text-[10px] font-semibold uppercase tracking-wider text-warn">Missing information · what new evidence could change this</h4>
        <Bullets tone="warn" items={c.missing} /></div>
      <p className="text-[10px] text-muted">{c.disclaimer}</p>
    </div>
  );
}

export function FindingRow({ f, name }: { f: Finding; name: string }) {
  const [open, setOpen] = useState(false);
  const has = f.points.length > 0 || f.missing.length > 0;
  return (
    <li className="border-b border-line/60 py-1.5 last:border-0">
      <div className="flex flex-wrap items-center gap-2">
        <span className="w-40 shrink-0 text-[12px] font-semibold">{name}</span>
        <Pill tone={f.status === "ok" ? STANCE_TONE[f.stance] : "muted"}>{f.status === "ok" ? STANCE_LABEL[f.stance] : f.status.replace("_", " ")}</Pill>
        {f.critical && <Pill tone="down">critical</Pill>}
        <span className="text-[10px] text-muted">reliability {f.reliability}{f.stance === "support" || f.stance === "contradict" ? ` · strength ${fmtNum(f.strength, 2)}` : ""}</span>
        {has && <button type="button" onClick={() => setOpen((o) => !o)} aria-expanded={open} className="text-[11px] text-accent hover:underline">{open ? "less" : "details"}</button>}
      </div>
      <p className="text-[12px] text-muted">{f.summary}</p>
      {open && (
        <div className="mt-1 space-y-1 pl-2">
          <Bullets items={f.points} />
          {f.missing.length > 0 && <div className="text-[11px] text-warn">Missing: {f.missing.join("; ")}</div>}
          {f.source && <div className="text-[10px] text-muted">Source: {f.source}{f.as_of ? ` · as of ${f.as_of}` : ""}</div>}
        </div>
      )}
    </li>
  );
}

function DayPanel({ a }: { a: AssetView }) {
  const d = a.day ?? {};
  const plan = d.plan as Record<string, unknown> | null | undefined;
  const tmc = (d.timemachine ?? {}) as Record<string, unknown>;
  const mc = tmc.mc as Record<string, unknown> | null | undefined;
  const entry = (d.entry ?? {}) as Record<string, unknown>;
  return (
    <div className="grid gap-3 md:grid-cols-3">
      <div>
        <h4 className="text-[10px] font-semibold uppercase tracking-wider text-muted">Entry Timer</h4>
        <p className="text-[12px]">{s(entry.text)}</p>
        <p className="text-[10px] text-muted">{s(entry.data_note)}</p>
      </div>
      <div>
        <h4 className="text-[10px] font-semibold uppercase tracking-wider text-muted">Exit plan (simulated)</h4>
        {plan && plan.ok ? (
          <>
            <KV k="Entry" v={fmtPrice(n(plan.entry))} /><KV k="Stop" v={fmtPrice(n(plan.stop))} />
            <KV k="Target" v={fmtPrice(n(plan.target))} /><KV k="Reward : risk" v={`${fmtNum(n(plan.target_r), 1)} : 1`} />
            <KV k="Flat by" v={s(plan.flat_by)} />
          </>
        ) : <p className="text-[12px] text-muted">{plan ? s(plan.reason) : "No plan without an opening range."}</p>}
      </div>
      <div>
        <h4 className="text-[10px] font-semibold uppercase tracking-wider text-muted">Time Machine (simulation)</h4>
        {mc ? (
          <>
            <KV k="Target first" v={fmtFrac(n(mc.p_target), 1, false)} /><KV k="Stop first" v={fmtFrac(n(mc.p_stop), 1, false)} />
            <KV k="Neither by the close" v={fmtFrac(n(mc.p_neither), 1, false)} /><KV k="Average R" v={fmtNum(n(mc.avg_R), 2)} />
            <p className="text-[11px]">{s(mc.verdict)}</p>
          </>
        ) : <p className="text-[12px] text-muted">{tmc.ok === false ? s(tmc.reason) : "Runs only after a real closed-bar trigger."}</p>}
        <p className="text-[10px] text-muted">{s(tmc.basis)}</p>
      </div>
    </div>
  );
}

function FundPanel({ a }: { a: AssetView }) {
  const f = a.fund;
  if (!f) return null;
  const np = f.nport as Record<string, unknown>;
  const pm = f.prices;
  const top10 = (np.top10 as { name: string; pct: number; country?: string }[] | undefined) ?? [];
  const groups = (k: string) => Object.entries((np[k] as Record<string, number> | undefined) ?? {}).slice(0, 6);
  return (
    <div className="grid gap-3 md:grid-cols-3">
      <div>
        <h4 className="text-[10px] font-semibold uppercase tracking-wider text-muted">Structure (SEC N-PORT)</h4>
        {np.ok ? (
          <>
            <KV k="Report period" v={s(np.report_period_end)} />
            <KV k="Net assets" v={fmtCompact(n(np.net_assets))} />
            <KV k="Holdings" v={s(np.holdings)} />
            <KV k="Top-10 weight" v={fmtFrac(n(np.top10_pct), 1, false)} />
            <KV k="Effective holdings" v={fmtNum(n(np.effective_holdings), 0)} />
            <KV k="Expense ratio" v={<span className="text-muted" title={f.expense_ratio_note}>n/a – see prospectus</span>} />
            <p className="text-[10px] text-muted"><Src url={f.edgar_url}>SEC filing list</Src> · holdings as of the report period (published with a lag).</p>
          </>
        ) : <p className="text-[12px] text-muted">{s(np.reason)}</p>}
      </div>
      <div>
        <h4 className="text-[10px] font-semibold uppercase tracking-wider text-muted">Performance & risk (past, not a forecast)</h4>
        <KV k="Return 1y" v={fmtFrac(n(pm.ret_1y), 1)} /><KV k="3y / year" v={fmtFrac(n(pm.ret_3y_ann), 1)} />
        <KV k="5y / year" v={fmtFrac(n(pm.ret_5y_ann), 1)} /><KV k="Volatility 1y" v={fmtFrac(n(pm.vol_1y), 0, false)} />
        <KV k="Worst fall 1y / 5y" v={`${fmtFrac(n(pm.max_dd_1y), 0)} / ${fmtFrac(n(pm.max_dd_5y), 0)}`} />
        <KV k={`Tracking error vs ${f.benchmark ?? "—"} (proxy)`} v={fmtFrac(n(pm.tracking_error_1y), 2, false)} />
        <KV k="Beta 1y" v={fmtNum(n(pm.beta_1y), 2)} />
        <KV k="Avg daily traded value" v={pm.adv_usd == null ? "NAV once a day" : fmtCompact(n(pm.adv_usd))} />
      </div>
      <div className="space-y-2">
        <h4 className="text-[10px] font-semibold uppercase tracking-wider text-muted">Top holdings</h4>
        <ul className="text-[11px]">{top10.map((h) => <li key={h.name} className="flex justify-between gap-2"><span className="truncate">{h.name}</span><span className="num">{fmtFrac(h.pct, 1, false)}</span></li>)}</ul>
        {[["countries", "Countries"], ["sectors_matched", `Sectors (matched, coverage ${fmtFrac(n(np.sector_coverage), 0, false)})`], ["currencies", "Currencies"]].map(([k, l]) => (
          <div key={k} className="text-[11px]"><span className="text-muted">{l}: </span>{groups(k).map(([g, v]) => `${g} ${fmtFrac(v, 0, false)}`).join(", ") || "—"}</div>
        ))}
      </div>
    </div>
  );
}

/** Full research view of one asset for one timeframe. */
export function AssetViewCard({ a, names }: { a: AssetView; names: Record<string, string> }) {
  const t = a.technical ?? {};
  return (
    <article data-testid={`asset-${a.symbol}-${a.horizon}`} className="space-y-3 rounded-md border border-line bg-panel p-3">
      <header className="flex flex-wrap items-center gap-2">
        <h3 className="text-lg font-semibold">{a.symbol}</h3>
        <span className="text-[12px] text-muted">{a.name}</span>
        <HorizonBadge h={a.horizon === "day" ? "day_trading" : "long_term"} />
        <Pill tone="muted">{a.category}</Pill>
        <span className="num ml-auto text-sm">{fmtPrice(a.price?.value)}</span>
        <Quality q={a.price?.quality} />
        {a.price?.time && <span className="text-[10px] text-muted">{fmtTime(a.price.time)}</span>}
      </header>
      <div className="grid gap-3 lg:grid-cols-2">
        <ConsensusBox c={a.consensus} />
        <div>
          <h4 className="mb-1 text-[10px] font-semibold uppercase tracking-wider text-muted">What each skill found</h4>
          <ul>{a.findings.map((f) => <FindingRow key={f.skill} f={f} name={names[f.skill] ?? f.skill} />)}</ul>
        </div>
      </div>
      {a.horizon === "day" && <DayPanel a={a} />}
      {a.fund && <FundPanel a={a} />}
      <div className="grid gap-3 md:grid-cols-3">
        <div>
          <h4 className="text-[10px] font-semibold uppercase tracking-wider text-muted">Technical (daily, historical)</h4>
          <KV k="Trend" v={s(t.trend)} /><KV k="RSI 14" v={fmtNum(n(t.rsi14), 0)} />
          <KV k="50 / 200-day avg" v={`${fmtPrice(n(t.sma50))} / ${fmtPrice(n(t.sma200))}`} />
          <KV k="52-week range" v={`${fmtPrice(n(t.low_52w))} – ${fmtPrice(n(t.high_52w))}`} />
          <KV k="Return 20d / 1y" v={`${fmtFrac(n(t.ret_20d), 1)} / ${fmtFrac(n(t.ret_1y), 1)}`} />
          <KV k="Volatility (ann.)" v={fmtFrac(n(t.vol_ann), 0, false)} />
          <KV k="Avg daily $ volume" v={fmtCompact(n(t.adv_usd))} />
        </div>
        <div>
          <h4 className="text-[10px] font-semibold uppercase tracking-wider text-muted">Fundamentals & valuation (SEC filings)</h4>
          {a.fundamentals?.changes?.length ? <Bullets items={a.fundamentals.changes.slice(0, 5)} /> : <p className="text-[11px] text-muted">No reported company figures for this asset.</p>}
          {a.valuation && Object.keys(a.valuation).length > 0 && (
            <>
              <KV k="P/E (trailing, diluted)" v={fmtNum(n(a.valuation.pe_ttm), 1)} />
              <KV k="Dividend yield (TTM)" v={fmtFrac(n(a.valuation.dividend_yield), 2, false)} />
              <KV k="Market cap (est.)" v={fmtCompact(n(a.valuation.market_cap))} />
            </>
          )}
        </div>
        <div className="space-y-2">
          <h4 className="text-[10px] font-semibold uppercase tracking-wider text-down">Risks</h4>
          <Bullets tone="down" items={a.risks} />
          <h4 className="text-[10px] font-semibold uppercase tracking-wider text-warn">What would invalidate the thesis</h4>
          <p className="text-[12px]">{a.invalidation}</p>
        </div>
      </div>
      <div className="grid gap-3 md:grid-cols-2">
        <div>
          <h4 className="text-[10px] font-semibold uppercase tracking-wider text-muted">News & filings (leads, not facts)</h4>
          <ul className="space-y-0.5 text-[11px]">
            {(a.filings ?? []).map((f) => <li key={f.url}><Src url={f.url}>{f.filed} · 8-K {f.items.join(", ")}</Src> <span className="text-muted">{f.titles.join("; ")}</span></li>)}
            {(a.news ?? []).map((h, i) => <li key={i}><Src url={h.url}>{h.title}</Src> <span className="text-muted">{h.source ?? ""} {h.time ? fmtTime(h.time) : ""}</span></li>)}
            {!(a.news?.length || a.filings?.length) && <li className="text-muted">No recent headlines or filings found.</li>}
          </ul>
        </div>
        <div>
          <h4 className="text-[10px] font-semibold uppercase tracking-wider text-muted">Catalysts</h4>
          <ul className="space-y-0.5 text-[11px]">
            {(a.catalysts ?? []).map((c, i) => <li key={i}>{c.date ? `${String(c.date).slice(0, 10)} · ` : ""}{c.url ? <Src url={c.url}>{c.event}</Src> : c.event}</li>)}
            {!a.catalysts?.length && <li className="text-muted">None found.</li>}
          </ul>
        </div>
      </div>
      {a.errors && a.errors.length > 0 && <p className="text-[10px] text-warn">Unavailable sources: {a.errors.join("; ")}</p>}
    </article>
  );
}
