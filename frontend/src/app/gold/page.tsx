"use client";

import clsx from "clsx";
import { biasOf, HistoryChart, NewsList, TacticsMiniPanel, TechPanel, VerdictPanel, type NewsLite, type OhlcPoint, type TacticsMini, type Tech, type Verdict } from "@/components/marketIntel";
import { Empty, ErrorBox, LoadingBlock, Panel, Pill, QualityBadge, Stat } from "@/components/ui";
import { fmtFrac, fmtNum, fmtUsd } from "@/lib/format";
import { useApi } from "@/lib/useApi";

interface Driver {
  key: string; name: string; value: number | null; source: string; reading: string; date?: string;
  change_20d?: number | null; change_20d_bp?: number | null; change_60obs?: number | null; corr_60d?: number | null; corr_250d?: number | null;
  news?: NewsLite[];
}
interface GoldResp {
  generated_at: string; name: string;
  quote: { price: number; change_24h_pct: number | null; source: string; quality: string; as_of: string } | null;
  technicals: { "1d": Tech; "1h": Tech | null }; extension_vs_sma200: number | null; history: Record<string, OhlcPoint[]>;
  drivers: Driver[];
  uncertainty_check: { high_vix_days: number; high_vix_avg_20d: number | null; high_vix_share_up: number | null; calm_days: number; calm_avg_20d: number | null; calm_share_up: number | null; period: string; note: string } | null;
  news: NewsLite[]; sentiment: { positive: number; negative: number; neutral: number; n: number }; tactics: TacticsMini;
  assessment: Verdict; errors: Record<string, string>; data_note: string;
}

export default function GoldPage() {
  const g = useApi<GoldResp>("/intel/gold", 120000, 45000);
  if (g.error && !g.data) return <ErrorBox error={g.error} onRetry={g.reload} />;
  if (!g.data) return <LoadingBlock rows={8} />;
  const d = g.data;
  const t = d.technicals["1d"];
  const u = d.uncertainty_check;
  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-end justify-between gap-2">
        <div>
          <h1 className="text-lg font-semibold">Gold intelligence</h1>
          <p className="text-xs text-muted">{d.name}: technicals, measured macro drivers and news. Gold is not assumed to rise in uncertain times; the relationship is measured.</p>
        </div>
        {d.quote && <span className="flex items-center gap-2 text-xs text-muted"><QualityBadge q={d.quote.quality} /> {d.quote.source}</span>}
      </div>
      <div className="grid grid-cols-2 gap-2 sm:grid-cols-3 lg:grid-cols-5">
        <Stat label="Gold (GC=F)" value={fmtUsd(d.quote?.price ?? t.price)} sub={d.quote?.change_24h_pct !== null && d.quote?.change_24h_pct !== undefined ? <span className={d.quote.change_24h_pct >= 0 ? "text-up" : "text-down"}>{fmtNum(d.quote.change_24h_pct, 2)}% day</span> : undefined} />
        <Stat label="Trend (daily)" value={<span className={t.trend === "uptrend" ? "text-up" : t.trend === "downtrend" ? "text-down" : ""}>{t.trend}</span>} />
        <Stat label="RSI14 (daily)" value={fmtNum(t.rsi14, 1)} />
        <Stat label="vs 200-day avg" value={fmtFrac(d.extension_vs_sma200, 1)} />
        <Stat label="20-day change" value={<span className={(t.change["20"] ?? 0) >= 0 ? "text-up" : "text-down"}>{fmtFrac(t.change["20"], 1)}</span>} />
      </div>
      <VerdictPanel v={d.assessment} />
      <HistoryChart history={d.history} bias={biasOf(t)} />
      <Panel title="What is moving gold? (measured drivers)" tip="Correlations are of daily changes over the last 60 / 250 trading days. They change over time and do not imply causation.">
        <div className="overflow-x-auto">
          <table className="w-full text-xs">
            <thead className="text-muted"><tr className="text-left"><th className="py-1 font-normal">Driver</th><th className="font-normal">Value</th><th className="font-normal">Change</th><th className="font-normal">Corr 60d</th><th className="font-normal">Corr 250d</th><th className="font-normal">Reading</th><th className="font-normal">Source</th></tr></thead>
            <tbody>
              {d.drivers.map((x) => (
                <tr key={x.key} className="border-t border-line/40 align-top">
                  <td className="py-1 font-semibold">{x.name}</td>
                  <td className="num">{x.value === null ? "—" : fmtNum(x.value, 2)}{x.date ? <span className="block text-[10px] text-muted">{x.date}</span> : null}</td>
                  <td className="num">{x.change_20d !== undefined && x.change_20d !== null ? fmtFrac(x.change_20d, 1) + " 20d" : x.change_20d_bp !== undefined && x.change_20d_bp !== null ? `${x.change_20d_bp.toFixed(0)} bp 20d` : x.change_60obs !== undefined && x.change_60obs !== null ? `${x.change_60obs >= 0 ? "+" : ""}${x.change_60obs.toFixed(2)} pp 3m` : "—"}</td>
                  <td className={clsx("num", (x.corr_60d ?? 0) > 0 ? "text-up" : "text-down")}>{x.corr_60d === null || x.corr_60d === undefined ? "—" : x.corr_60d.toFixed(2)}</td>
                  <td className="num">{x.corr_250d === null || x.corr_250d === undefined ? "—" : x.corr_250d.toFixed(2)}</td>
                  <td className="max-w-md">{x.reading}</td><td className="text-muted">{x.source}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </Panel>
      <div className="grid gap-3 lg:grid-cols-2">
        <Panel title="Does gold actually rise when fear is high? (measured)">
          {u ? (
            <div className="text-xs">
              <table className="w-full"><thead className="text-muted"><tr className="text-left"><th className="font-normal">After days with</th><th className="font-normal">Days</th><th className="font-normal">Avg 20d return</th><th className="font-normal">Share up</th></tr></thead>
                <tbody>
                  <tr className="border-t border-line/40"><td className="py-0.5">VIX ≥ 25 (fear)</td><td className="num">{u.high_vix_days}</td><td className="num">{fmtFrac(u.high_vix_avg_20d, 2)}</td><td className="num">{fmtFrac(u.high_vix_share_up, 0, false)}</td></tr>
                  <tr className="border-t border-line/40"><td className="py-0.5">VIX &lt; 16 (calm)</td><td className="num">{u.calm_days}</td><td className="num">{fmtFrac(u.calm_avg_20d, 2)}</td><td className="num">{fmtFrac(u.calm_share_up, 0, false)}</td></tr>
                </tbody></table>
              <p className="mt-1 text-[11px] text-muted">{u.note} Period {u.period}. Overlapping windows: far fewer independent observations than days.</p>
            </div>
          ) : <Empty>Not available.</Empty>}
        </Panel>
        <TacticsMiniPanel t={d.tactics} asset="gold" />
      </div>
      <div className="grid gap-3 lg:grid-cols-2">
        <TechPanel t={t} title="Technicals · daily" />
        <NewsList items={d.news} title="Gold news (7 days)" />
      </div>
      <p className="text-[11px] text-muted">{d.data_note} {Object.keys(d.errors).length > 0 && <Pill tone="warn">Unavailable: {Object.keys(d.errors).join(", ")}</Pill>}</p>
    </div>
  );
}
