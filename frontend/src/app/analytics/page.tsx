"use client";

import { useMemo, useState } from "react";
import { LinesChart } from "@/components/charts";
import { CorrelationPanels } from "@/components/research";
import { Empty, ErrorBox, Field, inputCls, LoadingBlock, Panel, Pill, Segmented, Stat } from "@/components/ui";
import { fmtNum, fmtPct, fmtTime, signClass } from "@/lib/format";
import { useSettings } from "@/lib/settings";
import type { CandleResp } from "@/lib/types";
import { useApi } from "@/lib/useApi";

interface RegimeResp {
  asset: string;
  current: { regime: string | null; flags?: Record<string, unknown>; stats?: Record<string, number>; reason?: string };
  history: { t: number; regime: string | null; vol_pct: number | null; trend_t: number | null; close: number }[];
  method: string; source: string;
}
interface EventItem { news_id: number; headline: string; source: string; url: string; published_at: string; sentiment: string | null; post_return: number; car_z: number; volume_ratio: number }
interface EventStudy {
  asset: string; events: number; caveats?: string[]; items?: EventItem[]; note?: string;
  window_bars?: { pre: number; post: number; bar: string };
  aggregate: { mean_car_z: number; t_stat: number; p_value: number; mean_abs_car_z: number; note: string; mean_vol_ratio_post_pre: number; avg_path: number[] } | null;
  by_sentiment?: Record<string, { n: number; mean_car_z: number }>;
}

const ASSETS = ["BTC", "ETH", "SOL"] as const;
const REGIME_TONE: Record<string, "up" | "down" | "warn" | "accent" | "muted"> = {
  low_vol_sideways: "muted", low_vol_trending: "accent", high_vol_sideways: "warn", high_vol_trending: "warn", vol_expansion: "down", unusual: "down",
};

export default function Analytics() {
  const { settings } = useSettings();
  const [asset, setAsset] = useState<(typeof ASSETS)[number]>("BTC");
  const c = useApi<CandleResp>(`/crypto/${asset}/candles?interval=1h&limit=500`, 300000);
  const reg = useApi<RegimeResp>(`/regime/${asset}`, 300000);
  const [es, setEs] = useState({ days: 14, min_relevance: 0.4, post: 12 });
  const ev = useApi<EventStudy>(`/research/event-study/${asset}?days=${es.days}&min_relevance=${es.min_relevance}&post=${es.post}&pre=12`, 900000);
  const tfmt = (v: unknown) => fmtTime(v as number, settings.timezone);

  const volRows = useMemo(() => {
    const ind = c.data?.indicators;
    if (!c.data || !ind) return [];
    return c.data.bars.map((b, i) => ({ t: b.t * 1000, hv20: ind.hv20?.[i], atr: ind.atr14?.[i] != null && b.c ? (ind.atr14[i]! / b.c) * 100 : null, relvol: ind.rel_volume?.[i] }));
  }, [c.data]);
  const regRows = useMemo(() => (reg.data?.history ?? []).map((r) => ({ t: r.t * 1000, vol_pct: r.vol_pct, trend_t: r.trend_t, close: r.close })), [reg.data]);
  const regimeSpans = useMemo(() => {
    const h = reg.data?.history ?? [];
    const counts: Record<string, number> = {};
    h.forEach((r) => { if (r.regime) counts[r.regime] = (counts[r.regime] ?? 0) + 1; });
    return Object.entries(counts).sort((a, b) => b[1] - a[1]).map(([k, n]) => ({ k, share: n / Math.max(1, h.length) }));
  }, [reg.data]);

  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h1 className="text-sm font-semibold uppercase tracking-[0.2em] text-muted">Analytics</h1>
        <Segmented value={asset} options={ASSETS} onChange={setAsset} label="Asset" />
      </div>

      <div className="grid grid-cols-1 gap-3 xl:grid-cols-3">
        <Panel title={`Market regime · ${asset}`} tip={reg.data?.method}>
          {reg.error && <ErrorBox error={reg.error} onRetry={reg.reload} />}
          {!reg.data && !reg.error && <LoadingBlock />}
          {reg.data && (
            <div className="space-y-2">
              <div className="flex items-center gap-2">
                <Pill tone={REGIME_TONE[reg.data.current.regime ?? ""] ?? "muted"}>{reg.data.current.regime?.replaceAll("_", " ") ?? "undetermined"}</Pill>
                <span className="text-[10px] text-muted">{reg.data.source}</span>
              </div>
              {reg.data.current.reason && <p className="text-xs text-muted">{reg.data.current.reason}</p>}
              <div className="grid grid-cols-2 gap-2">
                {Object.entries(reg.data.current.stats ?? {}).slice(0, 6).map(([k, v]) => <Stat key={k} label={k.replaceAll("_", " ")} value={fmtNum(v, 3)} />)}
              </div>
              <div>
                <div className="mb-1 text-[10px] uppercase tracking-wider text-muted">Time in regime (last {reg.data.history.length} samples)</div>
                {regimeSpans.map((r) => (
                  <div key={r.k} className="flex items-center gap-2 text-[11px]">
                    <span className="w-32 truncate">{r.k.replaceAll("_", " ")}</span>
                    <div className="h-1.5 flex-1 rounded bg-line"><div className="h-1.5 rounded bg-accent" style={{ width: `${r.share * 100}%` }} /></div>
                    <span className="num w-10 text-right text-muted">{(r.share * 100).toFixed(0)}%</span>
                  </div>
                ))}
              </div>
            </div>
          )}
        </Panel>
        <Panel title="Volatility percentile & trend t-stat" className="xl:col-span-2" tip="Realized-vol percentile vs trailing history (0–1) and OLS trend t-statistic over the regime lookback.">
          {regRows.length > 0 ? (
            <div className="grid grid-cols-1 gap-2 md:grid-cols-2">
              <LinesChart data={regRows} x="t" xFmt={tfmt} series={[{ key: "vol_pct", color: "var(--warn)", name: "vol pct" }]} yDomain={[0, 1]} refY={[0.8, 0.2]} height={180} />
              <LinesChart data={regRows} x="t" xFmt={tfmt} series={[{ key: "trend_t", color: "var(--accent)", name: "trend t" }]} refY={[2, -2, 0]} height={180} />
            </div>
          ) : !reg.error && <LoadingBlock rows={6} />}
        </Panel>
      </div>

      <div className="grid grid-cols-1 gap-3 lg:grid-cols-3">
        <Panel title="Realized volatility (20 × 1h, annualized)">
          {c.error && <ErrorBox error={c.error} compact />}
          {volRows.length ? <LinesChart data={volRows} x="t" xFmt={tfmt} series={[{ key: "hv20", color: "var(--sim)", name: "HV20" }]} yFmt={(v) => `${(v * 100).toFixed(0)}%`} /> : <LoadingBlock />}
        </Panel>
        <Panel title="ATR(14) as % of price">
          {volRows.length ? <LinesChart data={volRows} x="t" xFmt={tfmt} series={[{ key: "atr", color: "var(--accent)", name: "ATR %" }]} yFmt={(v) => `${v.toFixed(2)}%`} /> : <LoadingBlock />}
        </Panel>
        <Panel title="Relative volume (vs 20-bar avg)">
          {volRows.length ? <LinesChart data={volRows} x="t" xFmt={tfmt} series={[{ key: "relvol", color: "#f59e0b", name: "rel. vol" }]} refY={[1]} /> : <LoadingBlock />}
        </Panel>
      </div>

      <Panel
        title={`News event study · ${asset}`}
        tip="Price behaviour around first reports of relevant stories, measured on stored 5m bars. Association, not causation."
        right={
          <>
            <Field label="Days"><input className={`${inputCls} w-16`} type="number" min={1} max={60} value={es.days} onChange={(e) => setEs({ ...es, days: Math.max(1, Math.min(60, Number(e.target.value))) })} aria-label="Days back" /></Field>
            <Field label="Min relevance"><input className={`${inputCls} w-20`} type="number" step={0.05} min={0} max={1} value={es.min_relevance} onChange={(e) => setEs({ ...es, min_relevance: Number(e.target.value) })} aria-label="Minimum relevance" /></Field>
            <Field label="Post bars"><input className={`${inputCls} w-16`} type="number" min={3} max={48} value={es.post} onChange={(e) => setEs({ ...es, post: Math.max(3, Math.min(48, Number(e.target.value))) })} aria-label="Post-event bars" /></Field>
          </>
        }
      >
        {ev.error && <ErrorBox error={ev.error} onRetry={ev.reload} />}
        {!ev.data && !ev.error && <LoadingBlock rows={5} />}
        {ev.data && (
          <div className="space-y-3">
            {ev.data.aggregate ? (
              <div className="grid grid-cols-1 gap-3 md:grid-cols-[minmax(0,1fr)_minmax(0,1fr)]">
                <div className="grid grid-cols-2 gap-3 sm:grid-cols-3">
                  <Stat label="Events" value={ev.data.events} />
                  <Stat label="Mean CAR z" value={fmtNum(ev.data.aggregate.mean_car_z, 3)} sub={`t = ${fmtNum(ev.data.aggregate.t_stat, 2)}, p = ${fmtNum(ev.data.aggregate.p_value, 3)}`} />
                  <Stat label="Mean |z|" value={fmtNum(ev.data.aggregate.mean_abs_car_z, 3)} sub="≈0.80 if no effect" tip={ev.data.aggregate.note} />
                  <Stat label="Post / pre vol" value={fmtNum(ev.data.aggregate.mean_vol_ratio_post_pre, 2)} />
                  {Object.entries(ev.data.by_sentiment ?? {}).map(([k, v]) => <Stat key={k} label={`${k} (n=${v.n})`} value={fmtNum(v.mean_car_z, 3)} sub="mean CAR z" />)}
                </div>
                <div>
                  <div className="text-[10px] uppercase tracking-wider text-muted">Average cumulative log return path (bar 0 = publication)</div>
                  <LinesChart
                    data={ev.data.aggregate.avg_path.map((v, i) => ({ bar: i - (ev.data!.window_bars?.pre ?? 12), r: v * 100 }))}
                    x="bar" series={[{ key: "r", color: "var(--accent)", name: "avg CAR %" }]} refY={[0]} yFmt={(v) => `${v.toFixed(2)}%`} height={150}
                  />
                </div>
              </div>
            ) : <Empty>{ev.data.note ?? "Not enough events yet."}</Empty>}
            {ev.data.items && ev.data.items.length > 0 && (
              <div className="max-h-72 overflow-auto">
                <table className="w-full text-xs">
                  <thead className="sticky top-0 bg-panel text-left text-[10px] uppercase text-muted">
                    <tr><th>Published</th><th>Headline</th><th>Sent.</th><th className="text-right">Post ret.</th><th className="text-right">CAR z</th><th className="text-right">Vol ×</th></tr>
                  </thead>
                  <tbody className="num">
                    {ev.data.items.slice().reverse().map((e) => (
                      <tr key={e.news_id} className="border-t border-line/50 align-top">
                        <td className="whitespace-nowrap py-1 pr-2">{fmtTime(e.published_at, settings.timezone)}</td>
                        <td className="pr-2 font-sans"><a href={e.url} target="_blank" rel="noopener noreferrer" className="hover:text-accent">{e.headline}</a> <span className="text-muted">· {e.source}</span></td>
                        <td>{e.sentiment ?? "—"}</td>
                        <td className={`text-right ${signClass(e.post_return)}`}>{fmtPct(e.post_return * 100, 2)}</td>
                        <td className="text-right">{fmtNum(e.car_z, 2)}</td>
                        <td className="text-right">{fmtNum(e.volume_ratio, 2)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
            <ul className="list-disc space-y-0.5 pl-4 text-[10px] text-muted">{ev.data.caveats?.map((c) => <li key={c}>{c}</li>)}</ul>
          </div>
        )}
      </Panel>

      <CorrelationPanels />
    </div>
  );
}
