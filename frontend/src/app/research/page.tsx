"use client";

import clsx from "clsx";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useState } from "react";
import { Bullets, HorizonBadge, ScoreBar, SnapshotNote, Src } from "@/components/researchUi";
import { ExplainButton, KV } from "@/components/trading";
import { Button, Empty, ErrorBox, inputCls, LoadingBlock, Panel, Pill } from "@/components/ui";
import { fmtCompact, fmtFrac, fmtNum, fmtPrice } from "@/lib/format";
import type { CompanyResp, ReversalResult } from "@/lib/researchTypes";
import { useApi } from "@/lib/useApi";

const TONE: Record<string, "up" | "down" | "warn" | "muted" | "accent"> = {
  positive: "up", negative: "down", caution: "warn", neutral: "muted", uncertain: "warn", improving: "up", stable: "accent",
  deteriorating: "down", temporarily_struggling: "warn", financially_distressed: "down", structurally_weak: "down",
  increasing: "up", decreasing: "warn", material: "warn", ordinary: "muted", high: "warn",
};
const REV_TONE: Record<string, "up" | "accent" | "warn" | "down" | "muted"> = { confirmed: "up", early: "accent", forming: "warn", none: "muted", value_trap: "down" };

function H({ children, topic }: { children: React.ReactNode; topic?: string }) {
  return <h3 className="mb-1 mt-2 flex items-center gap-1 text-[10px] font-semibold uppercase tracking-wider text-muted first:mt-0">{children}{topic && <ExplainButton topic={topic} label="ⓘ" />}</h3>;
}

function Reversal({ symbol }: { symbol: string }) {
  const d = useApi<ReversalResult>(`/research/reversal/${symbol}`, undefined, 90000);
  const r = d.data;
  return (
    <Panel title="Is this a possible bottom reversal?" id="reversal" tip="Evidence near historical lows. QTI never claims to identify the exact bottom.">
      {d.error && <ErrorBox error={d.error} compact />}
      {!r && !d.error && <LoadingBlock rows={3} />}
      {r && !r.available && <Empty>Not enough price history.</Empty>}
      {r && r.available && (
        <div className="grid gap-3 md:grid-cols-3">
          <div>
            <div className="mb-1"><Pill tone={REV_TONE[r.conclusion.key] ?? "muted"}>{r.conclusion.label}</Pill></div>
            <p className="text-[12px]">{r.conclusion.why}</p>
            <p className="mt-1 text-[10px] text-muted">{r.conclusion.disclaimer}</p>
          </div>
          <div className="text-[11px]">
            <H>Distance from lows</H>
            <KV k="52-week low" v={`${fmtPrice(r.lows.low_52w)} (${fmtFrac(r.lows.dist_52w, 1)})`} />
            <KV k="3-year low" v={`${fmtPrice(r.lows.low_3y)} (${fmtFrac(r.lows.dist_3y, 1)})`} />
            <KV k="5-year low" v={`${fmtPrice(r.lows.low_5y)} (${fmtFrac(r.lows.dist_5y, 1)})`} />
            <KV k="From 52-week high" v={fmtFrac(r.lows.drawdown_from_52w_high, 1)} />
            {r.lows.available_history_note && <div className="text-[10px] text-muted">{r.lows.available_history_note}</div>}
            <KV k="Up/down volume (20d)" v={fmtNum(r.technical.volume.up_down_volume_ratio_20d, 2)} />
          </div>
          <div className="text-[11px]">
            <H topic="trend_reversal">Evidence</H>
            {[...r.technical.confirmations.map((e) => ({ ...e, t: "confirmation" })), ...r.technical.early.map((e) => ({ ...e, t: "early" }))].map((e) => (
              <div key={e.key + e.t}><span className={e.t === "confirmation" ? "text-up" : "text-accent"}>{e.t === "confirmation" ? "✓ " : "◦ "}{e.label}</span> <span className="text-muted">{e.text}</span></div>
            ))}
            {r.technical.bearish.map((b) => <div key={b} className="text-down">✗ {b}</div>)}
            <H>Still required</H>
            <Bullets items={r.technical.confirmation_required} tone="warn" />
          </div>
        </div>
      )}
    </Panel>
  );
}

function Research({ symbol }: { symbol: string }) {
  const d = useApi<CompanyResp>(`/research/company/${symbol}`, undefined, 120000);
  const r = d.data;
  if (d.error) return <ErrorBox error={d.error} onRetry={d.reload} />;
  if (!r) return <LoadingBlock rows={10} />;
  if (!r.available) return <Empty>{r.reason ?? "Company research is not available for this symbol (official SEC filings are needed)."}</Empty>;
  const fh = r.financial_health;
  const v = r.valuation;
  const m = r.management;
  const sm = r.smart_money;
  const ev = r.events;
  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center gap-2">
        <h2 className="text-base font-semibold">{r.company} ({r.symbol})</h2>
        <HorizonBadge h="long_term" />
        <span className="num text-sm">{fmtPrice(r.price)}</span>
        <span className="text-[11px] text-muted">{r.profile?.sicDescription} · {r.profile?.exchanges?.join(", ")}</span>
        {r.edgar_url && <span className="text-[11px]"><Src url={r.edgar_url}>SEC EDGAR filings ↗</Src></span>}
      </div>
      <div className="grid gap-3 lg:grid-cols-3">
        <Panel title="Financial health" tip={fh?.source}>
          {fh?.available ? (
            <>
              <div className="flex items-center gap-2"><Pill tone={TONE[fh.classification ?? ""] ?? "muted"}>{fh.classification?.replace(/_/g, " ")}</Pill><div className="flex-1"><ScoreBar score={fh.score} /></div></div>
              <p className="mt-1 text-[11px] text-muted">{fh.why}</p>
              <ul className="mt-1 space-y-0.5 text-[11px]">{fh.signals?.map((s) => <li key={s.name}><span className={clsx(s.status === "positive" ? "text-up" : s.status === "negative" ? "text-down" : "text-muted")}>●</span> <b>{s.name}:</b> {s.text}</li>)}</ul>
              <div className="mt-1 grid grid-cols-2 gap-x-3 text-[11px]">
                <KV k="Revenue TTM" v={fmtCompact(fh.metrics?.revenue_ttm)} />
                <KV k="Net margin" v={fmtFrac(fh.metrics?.net_margin, 1, false)} />
                <KV k={<>FCF TTM <ExplainButton topic="free_cash_flow" label="ⓘ" /></>} v={fmtCompact(fh.metrics?.fcf_ttm)} />
                <KV k="Debt / cash" v={`${fmtCompact(fh.metrics?.debt)} / ${fmtCompact(fh.metrics?.cash)}`} />
                <KV k={<>Shares 1y <ExplainButton topic="dilution" label="ⓘ" /></>} v={fmtFrac(fh.metrics?.share_change_1y, 1)} />
              </div>
              <p className="mt-1 text-[10px] text-muted">{fh.guidance}</p>
            </>
          ) : <Empty>Financial data unavailable.</Empty>}
        </Panel>
        <Panel title="Valuation vs its own history">
          {v?.available ? (
            <>
              <div className="flex items-center gap-2"><Pill tone="accent">{v.label_text}</Pill><span className="text-[10px] text-muted">gauge {fmtNum(v.score, 0)}/100 (100 = most expensive)</span></div>
              {Object.entries(v.metrics ?? {}).map(([k, mm]) => (
                <KV key={k} k={<>{mm.label} <ExplainButton topic={mm.topic} label="ⓘ" /></>} v={<>{fmtNum(mm.current, 2)} <span className="text-muted">pct {fmtNum(mm.percentile, 0)} · median {fmtNum(mm.median, 1)}</span></>} />
              ))}
              {v.forward_pe && !v.forward_pe.available && <p className="mt-1 text-[10px] text-muted">Forward P/E: {v.forward_pe.reason}</p>}
              <Bullets items={v.explanation?.slice(0, 2)} />
            </>
          ) : <Empty>Valuation unavailable.</Empty>}
        </Panel>
        <Panel title="Management & leadership">
          {m ? (
            <>
              <Pill tone={TONE[m.status] ?? "muted"}>{m.status}</Pill>
              <p className="mt-1 text-[11px]">{m.why}</p>
              <p className="text-[10px] text-muted">A new CEO or CFO is never automatically treated as positive.</p>
              <H>Leadership changes (8-K Item 5.02)</H>
              {m.changes.length ? m.changes.slice(0, 4).map((c) => (
                <div key={c.url} className="text-[11px]"><Src url={c.url}>{c.date}</Src> <span className="text-muted">{c.excerpt?.slice(0, 220) ?? c.explanation}</span></div>
              )) : <div className="text-[11px] text-muted">No leadership-change filings in the last two years.</div>}
              <H>Officers seen in recent Form 4 filings</H>
              <div className="text-[11px]">{m.officers_seen_in_form4.slice(0, 6).map((o) => `${o.name} (${o.role})`).join(" · ") || "—"}</div>
              <p className="mt-1 text-[10px] text-muted">{m.track_record.text} {m.track_record.proxy_url && <Src url={m.track_record.proxy_url}>Proxy statement ↗</Src>}</p>
            </>
          ) : <Empty>Unavailable.</Empty>}
        </Panel>
      </div>
      <Reversal symbol={symbol} />
      <Panel title="Smart money & insider activity" id="smart-money" tip="From SEC Form 4, Schedule 13D/13G. Filings are delayed; holdings never prove future buying.">
        {sm ? (
          <div className="grid gap-3 lg:grid-cols-3">
            <div>
              <H topic="form_4">Insiders</H>
              <Pill tone={TONE[sm.insider.signal] ?? "muted"}>{sm.insider.signal}</Pill>
              <p className="mt-1 text-[11px]">{sm.insider.summary}</p>
              <div className="mt-1 text-[11px]">
                <KV k="Open-market buys" v={`${sm.insider.open_market_buys} (${fmtCompact(sm.insider.buy_value)})`} />
                <KV k="Discretionary sells" v={`${sm.insider.discretionary_sells} (${fmtCompact(sm.insider.sell_value)})`} />
              </div>
              <p className="mt-1 text-[10px] text-muted">{sm.insider.note}</p>
            </div>
            <div className="lg:col-span-2">
              <H topic="rule_10b5_1">Recent insider transactions</H>
              <div className="max-h-56 overflow-y-auto">
                <table className="w-full text-[11px]">
                  <thead className="text-left text-[10px] text-muted"><tr><th>Date</th><th>Insider</th><th>Type</th><th className="text-right">Shares</th><th className="text-right">Value</th><th>Plan</th></tr></thead>
                  <tbody>
                    {sm.insider.transactions.slice(0, 25).map((t, i) => (
                      <tr key={i} className="border-t border-line/50">
                        <td><Src url={t.url}>{t.transaction_date}</Src></td><td title={t.role}>{t.insider}</td>
                        <td className={t.code === "P" ? "text-up" : t.code === "S" && t.discretionary ? "text-down" : "text-muted"}>{t.code} · {t.meaning}</td>
                        <td className="num text-right">{fmtCompact(t.shares)}</td><td className="num text-right">{fmtCompact(t.value)}</td>
                        <td>{t.plan_10b5_1 ? "10b5-1" : t.discretionary ? "discretionary" : "—"}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
            <div>
              <H topic="schedule_13d_13g">Large holders (≥5%)</H>
              {sm.large_holders.length ? sm.large_holders.map((h) => <KV key={h.url} k={<Src url={h.url}>{h.name}</Src>} v={`${fmtNum(h.percent, 2)}% · ${h.form} ${h.filed}`} />) : <div className="text-[11px] text-muted">No 13D/13G filings found.</div>}
            </div>
            <div>
              <H topic="institutional_ownership">Holder changes</H>
              <Pill tone={TONE[sm.institutional_trend.label] ?? "muted"}>{sm.institutional_trend.label}</Pill>
              <p className="text-[11px]">{sm.institutional_trend.text}</p>
              {sm.holder_changes.map((c) => <div key={c.name + c.to_filed} className="text-[11px]">{c.name}: {fmtNum(c.from_pct, 2)}% → {c.to_pct === 0 ? "below 5% / reporting change" : `${fmtNum(c.to_pct, 2)}%`} <span className="text-muted">({c.to_filed})</span></div>)}
              {sm.activists.length > 0 && <div className="mt-1 text-[11px] text-warn">Possible activist (13D): {sm.activists.map((a) => a.name).join(", ")}</div>}
            </div>
            <div>
              <H>Reporting delays</H>
              {Object.entries(sm.delays).map(([k, t]) => <div key={k} className="text-[10px] text-muted"><b>{k.toUpperCase()}:</b> {t}</div>)}
              <p className="mt-1 text-[10px] text-warn">{sm.caveat}</p>
            </div>
          </div>
        ) : <Empty>Unavailable.</Empty>}
      </Panel>
      <Panel title="Partnerships, contracts & corporate developments" tip={r.developments?.rule}>
        <p className="mb-2 text-[12px]">{r.developments?.summary}</p>
        <div className="grid gap-2 md:grid-cols-2">
          {r.developments?.filed.slice(0, 8).map((f) => (
            <div key={f.url} className="rounded border border-line p-2 text-[11px]">
              <div className="flex flex-wrap items-center gap-1"><Pill tone={TONE[f.materiality] ?? "muted"}>{f.materiality}</Pill>{f.binding && <Pill tone="up">binding</Pill>}<b>{f.title}</b></div>
              <KV k="What" v={<span className="text-[11px]">{f.what ?? f.title}</span>} />
              <KV k="Who" v={<span className="text-[11px]">{f.who}</span>} />
              <KV k="When" v={f.when ?? f.date} />
              <KV k="Officially confirmed" v={f.officially_confirmed ? "yes (SEC filing)" : "no"} />
              <KV k="Amounts" v={f.amounts_mentioned?.join(", ") || "not stated"} />
              <div className="mt-1 text-muted">{f.impact}</div>
              {f.excerpt && <div className="mt-1 italic text-muted">“{f.excerpt.slice(0, 260)}…”</div>}
              <div className="mt-1"><Src url={f.url}>{f.source} ↗</Src></div>
            </div>
          ))}
        </div>
        {(r.developments?.reported_in_news.length ?? 0) > 0 && (
          <>
            <H>Reported in the news (not officially confirmed)</H>
            {r.developments!.reported_in_news.slice(0, 6).map((n) => <div key={n.url ?? n.headline} className="text-[11px]"><Src url={n.url}>{n.headline}</Src> <span className="text-muted">— {n.source}, {n.published_at.slice(0, 10)} · {n.classification.reliability}</span></div>)}
          </>
        )}
      </Panel>
      <div className="grid gap-3 lg:grid-cols-2">
        <Panel title="News intelligence">
          {r.news?.length ? r.news.slice(0, 12).map((n) => (
            <div key={n.url ?? n.headline} className="border-b border-line/50 py-1 text-[11px] last:border-0">
              <div><Src url={n.url}>{n.headline}</Src></div>
              <div className="flex flex-wrap gap-1 text-[10px] text-muted">
                <span>{n.source} · {new Date(n.published_at).toLocaleString()}</span>
                {n.classification.types.map((t) => <Pill key={t.key}>{t.label}</Pill>)}
                <Pill tone={TONE[n.classification.importance] ?? "muted"}>{n.classification.importance}</Pill>
                {n.classification.speculative && <Pill tone="warn">speculative</Pill>}
                {n.classification.preliminary && <Pill tone="warn">preliminary</Pill>}
                {n.reaction?.since_publication != null && <span>price since: {fmtFrac(n.reaction.since_publication, 1)}</span>}
              </div>
              <div className="text-[10px] text-muted">{n.classification.business_impact}</div>
            </div>
          )) : <Empty>No recent company news stored.</Empty>}
        </Panel>
        <Panel title="Earnings & corporate events">
          {ev?.next_earnings ? (
            <KV k="Next earnings" v={<>{ev.next_earnings.date?.slice(0, 10)} <Pill tone={ev.next_earnings.confirmed ? "up" : "warn"}>{ev.next_earnings.status}</Pill> <span className="text-muted">{ev.next_earnings.time}</span></>} />
          ) : <div className="text-[11px] text-muted">No earnings date available.</div>}
          {ev?.historical_reaction && (
            <p className="mt-1 text-[11px]">Past {ev.historical_reaction.n} earnings: median move {fmtFrac(ev.historical_reaction.median_abs_move, 1, false)} vs a typical day of {fmtFrac(ev.historical_reaction.typical_daily_move, 2, false)} ({fmtNum(ev.historical_reaction.ratio, 1)}×). <span className="text-muted">{ev.historical_reaction.method}</span></p>
          )}
          <H>Recent filings timeline</H>
          {r.filings_timeline?.slice(0, 10).map((f) => <div key={f.url} className="text-[11px]"><Src url={f.url}>{f.date}</Src> · {f.title} <span className="text-muted">({f.source})</span></div>)}
          {ev?.not_available && <div className="mt-1 text-[10px] text-muted">{Object.values(ev.not_available).join(" ")}</div>}
        </Panel>
      </div>
      {(r.errors?.length ?? 0) > 0 && <div className="text-[10px] text-muted">Some sources failed: {r.errors!.join("; ")}</div>}
      <SnapshotNote at={r._snapshot?.created_at} extra="Sources: SEC EDGAR (official filings), stored news, delayed prices. Nothing is invented: missing data is shown as unavailable." />
    </div>
  );
}

function Inner() {
  const sp = useSearchParams();
  const router = useRouter();
  const sym = (sp.get("s") ?? "").toUpperCase();
  const [q, setQ] = useState(sym);
  return (
    <div className="space-y-3 p-3">
      <form className="flex flex-wrap items-center gap-2" onSubmit={(e) => { e.preventDefault(); if (q.trim()) router.push(`/research?s=${encodeURIComponent(q.trim().toUpperCase())}`); }}>
        <h1 className="text-lg font-semibold">Company Research</h1>
        <input aria-label="Ticker symbol" value={q} onChange={(e) => setQ(e.target.value)} placeholder="e.g. AAPL" className={clsx(inputCls, "w-32 uppercase")} />
        <Button type="submit">Research</Button>
      </form>
      {sym ? <Research key={sym} symbol={sym} /> : <Empty>Enter a ticker to see management, financial health, contracts, insider activity, news intelligence and bottom-reversal evidence.</Empty>}
    </div>
  );
}

export default function ResearchPage() {
  return <Suspense fallback={<LoadingBlock rows={6} />}><Inner /></Suspense>;
}
