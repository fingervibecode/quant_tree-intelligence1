"use client";

import clsx from "clsx";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { Suspense, useCallback, useEffect, useMemo, useState } from "react";
import { AnalysisView } from "@/components/AnalysisView";
import { ClassBadge, OpportunityDetail } from "@/components/intel";
import { ExplainButton } from "@/components/trading";
import { Button, Empty, ErrorBox, Freshness, inputCls, LoadingBlock, Panel, Segmented } from "@/components/ui";
import { api, post } from "@/lib/api";
import type { Analysis } from "@/lib/agentTypes";
import { fmtCompact, fmtFrac, fmtPrice, signClass } from "@/lib/format";
import type { OpportunityAssessment, SnapshotRow } from "@/lib/intelTypes";
import { useApi } from "@/lib/useApi";

interface Opp {
  id: number; symbol: string; status: string; score: number; created_at: string; updated_at: string; analysis: Analysis;
  name: string | null; sector: string | null; industry: string | null; price: number | null; ret_1d: number | null;
  volume: number | null; avg_volume_20: number | null; trend: string | null; rsi14: number | null; vol_20d_ann: number | null;
  market_cap: number | null; current_score: number | null; opp_score: number | null; opp_class: string | null;
  opp_class_text: string | null; valuation_label: string | null; first_price: number | null;
}

type ClassF = "all" | "strong" | "moderate" | "neutral" | "overvalued" | "high_risk" | "avoid";
const CLASS_FILTER: { v: ClassF; l: string }[] = [
  { v: "all", l: "All" }, { v: "strong", l: "Strong" }, { v: "moderate", l: "Moderate" }, { v: "neutral", l: "Neutral" },
  { v: "overvalued", l: "Overvalued" }, { v: "high_risk", l: "High-risk" }, { v: "avoid", l: "Avoid" },
];

function ScoreCell({ v }: { v: number | null }) {
  if (v == null) return <span className="text-muted">—</span>;
  return (
    <span className="inline-flex items-center gap-1.5">
      <span className="relative inline-block h-1.5 w-14 overflow-hidden rounded bg-line/60">
        <span className={clsx("absolute inset-y-0 left-0", v >= 70 ? "bg-up/80" : v >= 55 ? "bg-accent/70" : v >= 45 ? "bg-warn/70" : "bg-down/70")} style={{ width: `${v}%` }} />
      </span>
      <span className="num font-semibold">{v.toFixed(0)}</span>
    </span>
  );
}

function Detail({ symbol, fallback }: { symbol: string; fallback?: Analysis }) {
  const [a, setA] = useState<OpportunityAssessment>();
  const [err, setErr] = useState<Error>();
  const [loading, setLoading] = useState(false);
  const [hist, setHist] = useState<SnapshotRow[]>();
  const [showTen, setShowTen] = useState(false);
  const [msg, setMsg] = useState<string>();
  const load = useCallback(async (refresh = false) => {
    setLoading(true); setErr(undefined);
    try {
      const r = await api<OpportunityAssessment>(`/opportunity/${encodeURIComponent(symbol)}${refresh ? "?refresh=true" : ""}`, { timeoutMs: 120000 });
      setA(r);
      api<{ items: SnapshotRow[] }>(`/opportunity/${encodeURIComponent(symbol)}/history?limit=30`).then((h) => setHist(h.items)).catch(() => setHist([]));
    } catch (e) {
      setErr(e as Error);
    } finally {
      setLoading(false);
    }
  }, [symbol]);
  useEffect(() => { load(); }, [load]);

  return (
    <Panel title={`AI Buy Opportunity · ${symbol}`} right={<>
      {a && <span className="text-[10px] text-muted">analysed {a.generated_at.slice(0, 16).replace("T", " ")} UTC</span>}
      <Button onClick={() => load(true)} disabled={loading}>{loading ? "Analysing…" : "Re-analyse"}</Button>
      <Button onClick={() => post(`/stocks/watchlist/${encodeURIComponent(symbol)}`).then(() => setMsg("Added to watchlist. No order was placed.")).catch((e: Error) => setMsg(e.message))}>+ Watchlist</Button>
      <Link href={`/chart?s=${encodeURIComponent(symbol)}`} className="rounded border border-line px-2 py-0.5 text-[11px] hover:border-accent">Chart analysis</Link>
    </>}>
      {msg && <p className="mb-2 text-[11px] text-muted" role="status">{msg}</p>}
      {err && <ErrorBox error={err} onRetry={() => load()} />}
      {!a && !err && <LoadingBlock rows={8} />}
      {a && <OpportunityDetail a={a} />}
      {hist && hist.length > 0 && (
        <div className="mt-3 overflow-x-auto">
          <h3 className="mb-1 text-[11px] font-semibold uppercase tracking-[0.12em] text-muted">Analysis history (preserved snapshots)</h3>
          <table className="w-full min-w-[640px] text-[11px]" data-testid="analysis-history">
            <thead className="text-left text-[10px] uppercase tracking-wider text-muted"><tr><th>When (UTC)</th><th className="text-right">Price</th><th className="text-right">Score</th><th>Class</th><th>Valuation</th><th>Market</th><th>Chart</th></tr></thead>
            <tbody>
              {hist.map((h) => {
                const s = (h.summary ?? {}) as Record<string, unknown>;
                return (
                  <tr key={h.created_at} className="border-t border-line">
                    <td className="num py-0.5">{h.created_at.slice(0, 16).replace("T", " ")}</td>
                    <td className="num text-right">{fmtPrice(h.price)}</td>
                    <td className="num text-right">{h.score?.toFixed(1) ?? "—"}</td>
                    <td><ClassBadge cls={h.recommendation} text={h.class_text} /></td>
                    <td className="text-muted">{h.valuation_label?.replace(/_/g, " ") ?? "—"}</td>
                    <td className="text-muted">{String(s.environment ?? "—").replace(/_/g, " ")}</td>
                    <td className="text-muted">{String(s.chart ?? "—").replace(/_/g, " ")}</td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}
      {fallback && (
        <div className="mt-3">
          <button className="text-[11px] text-accent hover:underline" onClick={() => setShowTen((s) => !s)}>{showTen ? "Hide" : "Show"} the 10-point analysis stored at discovery</button>
          {showTen && <div className="mt-2"><AnalysisView a={fallback} /></div>}
        </div>
      )}
    </Panel>
  );
}

function OppInner() {
  const params = useSearchParams();
  const [status, setStatus] = useState<"active" | "invalidated" | "expired">("active");
  const [cls, setCls] = useState<ClassF>("all");
  const [sector, setSector] = useState("all");
  const [minScore, setMinScore] = useState(0);
  const list = useApi<{ items: Opp[] }>(`/opportunities?status=${status}`, 120000);
  const [selected, setSelected] = useState<string | null>(params.get("symbol"));
  const [ticker, setTicker] = useState("");

  useEffect(() => {
    const s = params.get("symbol");
    if (s) setSelected(s.toUpperCase());
  }, [params]);

  const items = useMemo(() => list.data?.items ?? [], [list.data]);
  const sectors = useMemo(() => ["all", ...Array.from(new Set(items.map((o) => o.sector).filter(Boolean) as string[])).sort()], [items]);
  const shown = items.filter((o) => (cls === "all" || o.opp_class === cls) && (sector === "all" || o.sector === sector)
    && (o.opp_score ?? o.score * 100) >= minScore);
  const sel = items.find((o) => o.symbol === selected);

  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h1 className="flex items-center gap-2 text-sm font-semibold uppercase tracking-[0.2em] text-muted">AI Buy Opportunities <ExplainButton topic="opportunity_score" /></h1>
        <form className="flex items-center gap-2" onSubmit={(e) => { e.preventDefault(); if (ticker.trim()) setSelected(ticker.trim().toUpperCase()); }}>
          <input aria-label="Ticker to analyze" className={clsx(inputCls, "w-32")} placeholder="Analyze ticker" value={ticker} onChange={(e) => setTicker(e.target.value)} />
          <Button type="submit" variant="primary">Analyze</Button>
        </form>
      </div>
      <p className="text-[11px] text-muted">
        The scanner discovers candidates from real (delayed) daily data and scores them 0–100 across technical setup, momentum, relative valuation,
        fundamentals, volume, news, risk/reward and market conditions. Strong and moderate ones are added to the watchlist with a notification and re-assessed
        as conditions change — <b>nothing is ever bought automatically</b>. A rising price alone never earns a high score; the score is a ranking, not a probability.
      </p>

      <Panel title="Recommendation center" right={<>
        <Segmented value={status} options={["active", "invalidated", "expired"] as const} onChange={setStatus} label="Status" />
        <Freshness at={list.updatedAt} stale={list.stale} budgetS={600} />
      </>}>
        <div className="mb-2 flex flex-wrap items-center gap-2 text-[11px]">
          <Segmented value={cls} options={CLASS_FILTER} onChange={setCls} label="Class" />
          <label className="flex items-center gap-1 text-muted">Sector
            <select aria-label="Sector filter" className={clsx(inputCls, "w-44 py-0.5 text-[11px]")} value={sector} onChange={(e) => setSector(e.target.value)}>
              {sectors.map((s) => <option key={s} value={s}>{s === "all" ? "All sectors" : s}</option>)}
            </select>
          </label>
          <label className="flex items-center gap-1 text-muted">Min score
            <input aria-label="Minimum score" type="range" min={0} max={90} step={5} value={minScore} onChange={(e) => setMinScore(Number(e.target.value))} />
            <span className="num w-6">{minScore}</span>
          </label>
          <span className="ml-auto text-muted">{shown.length} of {items.length}</span>
        </div>
        {list.error && !list.data && <ErrorBox error={list.error} onRetry={list.reload} />}
        {!list.data && !list.error && <LoadingBlock rows={5} />}
        {list.data && (shown.length ? (
          <div className="overflow-x-auto">
            <table className="w-full min-w-[1100px] text-[12px]" data-testid="opportunity-table">
              <thead className="text-left text-[10px] uppercase tracking-wider text-muted [&_th]:px-1.5">
                <tr><th className="py-1">Ticker</th><th>Name</th><th>Sector</th><th className="text-right">Price</th><th className="text-right">Day</th><th className="text-right">Mkt cap</th><th className="text-right">Volume</th><th>Trend</th><th>Valuation</th><th>Class</th><th>AI score</th><th className="text-right" title="Price change since the opportunity was found (tracking only, not a trade)">Since found</th><th>Found / updated</th></tr>
              </thead>
              <tbody className="[&_td]:px-1.5">
                {shown.map((o) => {
                  const perf = o.first_price && o.price ? o.price / o.first_price - 1 : null;
                  return (
                    <tr key={o.id} onClick={() => setSelected(o.symbol === selected ? null : o.symbol)}
                      className={clsx("cursor-pointer border-t border-line hover:bg-panel2", o.symbol === selected && "bg-accent/5")}>
                      <td className="px-1.5 py-1 font-semibold">{o.symbol}</td>
                      <td className="max-w-[180px] truncate">{o.name ?? "—"}</td>
                      <td className="max-w-[140px] truncate text-muted">{o.sector ?? "—"}</td>
                      <td className="num text-right">{fmtPrice(o.price)}</td>
                      <td className={clsx("num text-right", signClass(o.ret_1d))}>{fmtFrac(o.ret_1d)}</td>
                      <td className="num text-right">{fmtCompact(o.market_cap)}</td>
                      <td className="num text-right">{fmtCompact(o.volume)}</td>
                      <td>{o.trend ?? "—"}</td>
                      <td className="text-muted">{o.valuation_label ?? "—"}</td>
                      <td><ClassBadge cls={o.opp_class} text={o.opp_class_text} /></td>
                      <td><ScoreCell v={o.opp_score} /></td>
                      <td className={clsx("num text-right", signClass(perf))}>{fmtFrac(perf)}</td>
                      <td className="text-[11px] text-muted">{o.created_at.slice(0, 10)}{o.updated_at && o.updated_at.slice(0, 10) !== o.created_at.slice(0, 10) && <> · {o.updated_at.slice(0, 10)}</>}</td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        ) : <Empty>No {status} opportunities match the filters. The scanner works through the market in batches; you can analyze any ticker above.</Empty>)}
      </Panel>
      {selected && <Detail key={selected} symbol={selected} fallback={sel?.analysis?.points ? sel.analysis : undefined} />}
    </div>
  );
}

export default function OpportunitiesPage() {
  return <Suspense fallback={<LoadingBlock />}><OppInner /></Suspense>;
}
