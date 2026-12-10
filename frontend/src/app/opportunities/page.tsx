"use client";

import clsx from "clsx";
import { useSearchParams } from "next/navigation";
import { Suspense, useEffect, useState } from "react";
import { AnalysisView } from "@/components/AnalysisView";
import { Button, Empty, ErrorBox, Freshness, inputCls, LoadingBlock, Panel, Segmented } from "@/components/ui";
import { api } from "@/lib/api";
import type { Analysis } from "@/lib/agentTypes";
import { fmtCompact, fmtFrac, fmtPrice, signClass } from "@/lib/format";
import { useApi } from "@/lib/useApi";

interface Opp {
  id: number; symbol: string; status: string; score: number; created_at: string; analysis: Analysis; name: string | null;
  sector: string | null; industry: string | null; price: number | null; ret_1d: number | null; volume: number | null;
  avg_volume_20: number | null; trend: string | null; rsi14: number | null; vol_20d_ann: number | null;
  support: number[] | null; resistance: number[] | null; market_cap: number | null; current_score: number | null;
}

function OppInner() {
  const params = useSearchParams();
  const [status, setStatus] = useState<"active" | "invalidated" | "expired">("active");
  const list = useApi<{ items: Opp[] }>(`/opportunities?status=${status}`, 120000);
  const [selected, setSelected] = useState<string | null>(params.get("symbol"));
  const [ticker, setTicker] = useState("");
  const [custom, setCustom] = useState<Analysis>();
  const [loading, setLoading] = useState(false);
  const [err, setErr] = useState<string>();

  const analyze = async (sym: string) => {
    if (!sym.trim()) return;
    setLoading(true); setErr(undefined); setCustom(undefined);
    try {
      setCustom(await api<Analysis>(`/analysis/${encodeURIComponent(sym.trim().toUpperCase())}`, { timeoutMs: 90000 }));
    } catch (e) {
      setErr((e as Error).message);
    } finally {
      setLoading(false);
    }
  };
  useEffect(() => {
    const s = params.get("symbol");
    if (s) setSelected(s);
  }, [params]);

  const sel = list.data?.items.find((o) => o.symbol === selected);
  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h1 className="text-sm font-semibold uppercase tracking-[0.2em] text-muted">AI Stock Opportunities</h1>
        <form className="flex items-center gap-2" onSubmit={(e) => { e.preventDefault(); analyze(ticker); }}>
          <input aria-label="Ticker to analyze" className={clsx(inputCls, "w-32")} placeholder="Analyze ticker" value={ticker} onChange={(e) => setTicker(e.target.value)} />
          <Button type="submit" variant="primary" disabled={loading}>{loading ? "Analyzing…" : "Analyze"}</Button>
        </form>
      </div>
      <p className="text-[11px] text-muted">
        Opportunities are found automatically by the scanner using rules on real daily data (delayed). Strong ones are added to the watchlist with a
        notification — <b>nothing is ever bought because of this</b>. Scores are heuristics, not probabilities.
      </p>
      {err && <ErrorBox error={new Error(err)} />}
      {custom && <Panel title={`Analysis · ${custom.symbol}`}><AnalysisView a={custom} /></Panel>}

      <Panel title="Detected opportunities" right={<><Segmented value={status} options={["active", "invalidated", "expired"] as const} onChange={setStatus} label="Status" /><Freshness at={list.updatedAt} stale={list.stale} budgetS={600} /></>}>
        {list.error && !list.data && <ErrorBox error={list.error} onRetry={list.reload} />}
        {!list.data && !list.error && <LoadingBlock rows={5} />}
        {list.data && (list.data.items.length ? (
          <div className="overflow-x-auto">
            <table className="w-full min-w-[900px] text-[12px]">
              <thead className="text-left text-[10px] uppercase tracking-wider text-muted [&_th]:px-1.5">
                <tr><th className="py-1">Ticker</th><th>Name</th><th>Sector</th><th className="text-right">Price</th><th className="text-right">Day</th><th className="text-right">Mkt cap</th><th className="text-right">Volume</th><th>Trend</th><th className="text-right">RSI</th><th className="text-right">Vol</th><th className="text-right">Score</th><th>Found</th></tr>
              </thead>
              <tbody className="[&_td]:px-1.5">
                {list.data.items.map((o) => (
                  <tr key={o.id} onClick={() => setSelected(o.symbol === selected ? null : o.symbol)}
                    className={clsx("cursor-pointer border-t border-line hover:bg-panel2", o.symbol === selected && "bg-accent/5")}>
                    <td className="px-1.5 py-1 font-semibold">{o.symbol}</td>
                    <td className="max-w-[200px] truncate">{o.name ?? "—"}</td>
                    <td className="text-muted">{o.sector ?? "—"}</td>
                    <td className="num text-right">{fmtPrice(o.price)}</td>
                    <td className={clsx("num text-right", signClass(o.ret_1d))}>{fmtFrac(o.ret_1d)}</td>
                    <td className="num text-right">{fmtCompact(o.market_cap)}</td>
                    <td className="num text-right">{fmtCompact(o.volume)}</td>
                    <td>{o.trend}</td>
                    <td className="num text-right">{o.rsi14?.toFixed(0) ?? "—"}</td>
                    <td className="num text-right">{fmtFrac(o.vol_20d_ann, 0, false)}</td>
                    <td className="num text-right">{o.score.toFixed(2)}{o.current_score !== null && Math.abs(o.current_score - o.score) > 0.01 && <span className="text-[10px] text-muted"> → {o.current_score.toFixed(2)}</span>}</td>
                    <td className="text-[11px] text-muted">{o.created_at.slice(0, 10)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : <Empty>No {status} opportunities yet. The scanner works through the market in batches; check the Market Scanner for coverage.</Empty>)}
      </Panel>
      {sel && <Panel title={`Analysis · ${sel.symbol}`}><AnalysisView a={sel.analysis} /></Panel>}
    </div>
  );
}

export default function OpportunitiesPage() {
  return <Suspense fallback={<LoadingBlock />}><OppInner /></Suspense>;
}
