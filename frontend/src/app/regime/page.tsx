"use client";

import clsx from "clsx";
import { RegimeBanner, SnapshotNote } from "@/components/researchUi";
import { ExplainButton, KV } from "@/components/trading";
import { ErrorBox, LoadingBlock, Panel, Pill } from "@/components/ui";
import { fmtFrac, fmtNum, fmtPrice } from "@/lib/format";
import type { RegimeResp, Suitability } from "@/lib/researchTypes";
import { useApi } from "@/lib/useApi";

const VERDICT: Record<string, "up" | "muted" | "down" | "warn"> = { favourable: "up", neutral: "muted", unfavourable: "down", insufficient: "warn" };

function SuitTable({ rows }: { rows: Suitability[] | undefined }) {
  if (!rows?.length) return <div className="text-[11px] text-muted">Not enough research results yet.</div>;
  return (
    <ul className="space-y-1 text-[12px]">
      {rows.map((s) => <li key={s.family}><Pill tone={VERDICT[s.verdict] ?? "muted"}>{s.verdict}</Pill> <b>{s.family}</b> <span className="text-[11px] text-muted">{s.why}</span></li>)}
    </ul>
  );
}

export default function RegimePage() {
  const d = useApi<RegimeResp>("/research/regime", 300000, 60000);
  const r = d.data;
  return (
    <div className="space-y-3 p-3">
      <div className="flex items-center gap-2"><h1 className="text-lg font-semibold">Market Regime</h1><ExplainButton topic="market_regime" label="ⓘ" /></div>
      <RegimeBanner />
      {d.error && <ErrorBox error={d.error} onRetry={d.reload} />}
      {!r && !d.error && <LoadingBlock rows={6} />}
      {r && (
        <>
          <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-4">
            {(["spy", "qqq"] as const).map((k) => r[k] && (
              <Panel key={k} title={k === "spy" ? "S&P 500 (SPY)" : "Nasdaq-100 (QQQ)"}>
                <KV k="Trend" v={<Pill tone={r[k]!.label === "bull" ? "up" : r[k]!.label === "bear" ? "down" : "muted"}>{r[k]!.label}</Pill>} />
                <KV k="Close" v={fmtPrice(r[k]!.close)} />
                <KV k="50 / 200-day" v={`${fmtPrice(r[k]!.sma50)} / ${fmtPrice(r[k]!.sma200)}`} />
                <KV k="20d / 60d" v={`${fmtFrac(r[k]!.ret_20d, 1)} / ${fmtFrac(r[k]!.ret_60d, 1)}`} />
              </Panel>
            ))}
            <Panel title="Volatility">
              <KV k={<>VIX <ExplainButton topic="vix" label="ⓘ" /></>} v={fmtNum(r.volatility?.vix, 1)} />
              <KV k={<>VIX / VIX3M <ExplainButton topic="term_structure" label="ⓘ" /></>} v={fmtNum(r.volatility?.term_ratio, 2)} />
              <KV k="SPY realised vol (20d)" v={fmtFrac(r.volatility?.spy_realized_vol_20d, 0, false)} />
              <KV k="Percentile (5y)" v={fmtFrac(r.volatility?.realized_vol_percentile_5y, 0, false)} />
            </Panel>
            <Panel title="Breadth & rates">
              <KV k={<>Above 50-day <ExplainButton topic="breadth" label="ⓘ" /></>} v={fmtFrac(r.breadth?.pct_above_sma50, 0, false)} />
              <KV k="Above 200-day" v={fmtFrac(r.breadth?.pct_above_sma200, 0, false)} />
              <KV k="10-year yield" v={`${fmtNum(r.rates?.ten_year, 2)}% (${fmtNum(r.rates?.change_20d_pts, 2)} pts 20d)`} />
              <div className="text-[10px] text-muted">{r.breadth?.sample_note}</div>
            </Panel>
          </div>
          <div className="grid gap-3 lg:grid-cols-2">
            <Panel title="Strategy suitability — daily, long side" tip={r.suitability_note}><SuitTable rows={r.strategy_suitability} /></Panel>
            <Panel title="Strategy suitability — intraday (15m / 1h), long side"><SuitTable rows={r.strategy_suitability_intraday} /></Panel>
          </div>
          <div className="grid gap-3 lg:grid-cols-2">
            <Panel title="Sectors (20-day return)">
              <div className="grid grid-cols-2 gap-x-4 text-[11px] sm:grid-cols-3">
                {r.sectors?.map((s) => (
                  <div key={s.symbol} className="flex justify-between border-b border-line/50 py-0.5"><span>{s.sector} <span className="text-muted">{s.symbol}</span></span><span className={clsx("num", (s.ret_20d ?? 0) >= 0 ? "text-up" : "text-down")}>{fmtFrac(s.ret_20d, 1)}</span></div>
                ))}
              </div>
              <div className="mt-1 text-[11px] text-muted">Leaders: {r.sector_summary?.leaders.join(", ")} · Laggards: {r.sector_summary?.laggards.join(", ")}</div>
            </Panel>
            <Panel title="Macro events — next 7 days">
              {r.macro_next_7d?.length ? r.macro_next_7d.map((e) => (
                <div key={e.title + e.date} className="text-[11px]"><span className="num text-muted">{new Date(e.date).toLocaleString()}</span> · {e.url ? <a href={e.url} target="_blank" rel="noopener noreferrer" className="text-accent hover:underline">{e.title}</a> : e.title} {e.previous && <span className="text-muted">(prev {e.previous})</span>}</div>
              )) : <div className="text-[11px] text-muted">No scheduled high-impact releases.</div>}
            </Panel>
          </div>
          <SnapshotNote at={r._snapshot?.created_at} extra={`${r.method ?? ""} ${r.data_quality ?? ""}`} />
        </>
      )}
    </div>
  );
}
