"use client";

import clsx from "clsx";
import { biasOf, HistoryChart, NewsList, TacticsMiniPanel, TechPanel, VerdictPanel, type NewsLite, type OhlcPoint, type TacticsMini, type Tech, type Verdict } from "@/components/marketIntel";
import { Empty, ErrorBox, LoadingBlock, Panel, Pill, QualityBadge, Stat } from "@/components/ui";
import { fmtCompact, fmtFrac, fmtNum, fmtPrice, fmtUsd } from "@/lib/format";
import { useApi } from "@/lib/useApi";

interface SolResp {
  generated_at: string;
  quote: { price: number; change_24h_pct: number | null; volume_24h: number | null; high_24h: number | null; low_24h: number | null; source: string; quality: string; as_of: string } | null;
  market: { market_cap_usd: number | null; volume_24h_usd: number | null; circulating_supply: number | null; total_supply: number | null; ath_usd: number | null; ath_change_pct: number | null; market_cap_rank: number | null; source: string; last_updated: string | null } | null;
  network: { tps_total: number; tps_non_vote: number | null; samples: number; window_minutes: number; source: string; note: string } | null;
  derivatives: { funding_rate: number | null; open_interest: number | null; source: string; as_of: string } | null;
  technicals: { "1d": Tech; "1h": Tech | null; "15m": Tech | null };
  relative_strength: { vs_btc_20d: number | null; vs_btc_60d: number | null; corr_60d: number | null } | null;
  volatility_30d_ann: number | null; history: Record<string, OhlcPoint[]>; news: NewsLite[]; catalysts: NewsLite[];
  sentiment: { positive: number; negative: number; neutral: number; n: number; net: number | null; method: string };
  tactics: TacticsMini; assessment: Verdict; errors: Record<string, string>; data_note: string;
}

export default function SolanaPage() {
  const s = useApi<SolResp>("/intel/solana", 60000, 45000);
  if (s.error && !s.data) return <ErrorBox error={s.error} onRetry={s.reload} />;
  if (!s.data) return <LoadingBlock rows={8} />;
  const d = s.data;
  const q = d.quote;
  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-end justify-between gap-2">
        <div>
          <h1 className="text-lg font-semibold">Solana intelligence</h1>
          <p className="text-xs text-muted">Market data, technicals, network activity, derivatives positioning, news and a transparent assessment. Paper trading only.</p>
        </div>
        {q && <span className="flex items-center gap-2 text-xs text-muted"><QualityBadge q={q.quality} /> {q.source} · {new Date(q.as_of).toLocaleTimeString()}</span>}
      </div>
      <div className="grid grid-cols-2 gap-2 sm:grid-cols-3 lg:grid-cols-6">
        <Stat label="SOL price" value={q ? fmtUsd(q.price) : "—"} sub={q?.change_24h_pct !== null && q?.change_24h_pct !== undefined ? <span className={q.change_24h_pct >= 0 ? "text-up" : "text-down"}>{fmtNum(q.change_24h_pct, 2)}% 24h</span> : undefined} />
        <Stat label="24h volume" value={d.market?.volume_24h_usd ? `$${fmtCompact(d.market.volume_24h_usd)}` : q?.volume_24h ? `${fmtCompact(q.volume_24h)} SOL` : "—"} sub={d.market ? "CoinGecko, all venues" : "Coinbase"} />
        <Stat label="Market cap" value={d.market?.market_cap_usd ? `$${fmtCompact(d.market.market_cap_usd)}` : "—"} sub={d.market?.market_cap_rank ? `rank #${d.market.market_cap_rank}` : "unavailable"} />
        <Stat label="From all-time high" value={d.market?.ath_change_pct !== null && d.market?.ath_change_pct !== undefined ? `${d.market.ath_change_pct.toFixed(1)}%` : "—"} sub={d.market?.ath_usd ? `ATH ${fmtUsd(d.market.ath_usd)}` : undefined} />
        <Stat label="30d volatility (ann.)" value={fmtFrac(d.volatility_30d_ann, 0, false)} />
        <Stat label="vs BTC (20d)" value={<span className={(d.relative_strength?.vs_btc_20d ?? 0) >= 0 ? "text-up" : "text-down"}>{fmtFrac(d.relative_strength?.vs_btc_20d, 1)}</span>} sub={d.relative_strength?.corr_60d !== null && d.relative_strength?.corr_60d !== undefined ? `corr ${d.relative_strength.corr_60d.toFixed(2)}` : undefined} />
      </div>
      <VerdictPanel v={d.assessment} />
      <HistoryChart history={d.history} bias={biasOf(d.technicals["1d"])} />
      <div className="grid gap-3 lg:grid-cols-2">
        <TechPanel t={d.technicals["1d"]} title="Technicals · daily" />
        {d.technicals["1h"] ? <TechPanel t={d.technicals["1h"]} title="Technicals · hourly" /> : <Empty>Hourly data unavailable.</Empty>}
      </div>
      <div className="grid gap-3 lg:grid-cols-3">
        <Panel title="Network activity" tip="Measured from the Solana public RPC; reflects the last ~30 minutes only.">
          {d.network ? (
            <div className="space-y-1 text-xs">
              <div className="flex justify-between"><span className="text-muted">Transactions / s (all)</span><span className="num">{d.network.tps_total.toFixed(0)}</span></div>
              <div className="flex justify-between"><span className="text-muted">Non-vote transactions / s</span><span className="num">{d.network.tps_non_vote?.toFixed(0) ?? "—"}</span></div>
              <p className="text-[11px] text-muted">{d.network.note} Source: {d.network.source}.</p>
            </div>
          ) : <Empty>Network data unavailable{d.errors.network ? `: ${d.errors.network}` : ""}.</Empty>}
        </Panel>
        <Panel title="Derivatives positioning">
          {d.derivatives ? (
            <div className="space-y-1 text-xs">
              <div className="flex justify-between"><span className="text-muted">Perp funding (per 8h)</span><span className={clsx("num", (d.derivatives.funding_rate ?? 0) > 0 ? "text-up" : "text-down")}>{d.derivatives.funding_rate !== null ? `${(d.derivatives.funding_rate * 100).toFixed(4)}%` : "—"}</span></div>
              <p className="text-[11px] text-muted">Positive funding: longs pay shorts (bullish crowding). Extreme values often precede squeezes. Source: {d.derivatives.source}.</p>
            </div>
          ) : <Empty>Derivatives data unavailable.</Empty>}
        </Panel>
        <Panel title="Sentiment (news tone, 10 days)">
          <div className="text-xs">
            <div className="flex gap-3"><span className="text-up">{d.sentiment.positive} positive</span><span className="text-down">{d.sentiment.negative} negative</span><span className="text-muted">{d.sentiment.neutral} neutral</span></div>
            <p className="mt-1 text-[11px] text-muted">{d.sentiment.method}</p>
            {d.catalysts.length > 0 && <div className="mt-2"><span className="text-muted">Possible catalysts in headlines:</span><ul className="mt-0.5 list-disc pl-4">{d.catalysts.map((c) => <li key={c.url}>{c.headline}</li>)}</ul></div>}
          </div>
        </Panel>
      </div>
      <div className="grid gap-3 lg:grid-cols-2">
        <TacticsMiniPanel t={d.tactics} asset="SOL" />
        <NewsList items={d.news} title="Solana ecosystem news" />
      </div>
      <p className="text-[11px] text-muted">{d.data_note} {Object.keys(d.errors).length > 0 && <Pill tone="warn">Unavailable: {Object.keys(d.errors).join(", ")}</Pill>}</p>
      <p className="text-[10px] text-muted">Market price {q ? fmtPrice(q.price) : "—"} is live; history is delayed/historical; nothing here is a prediction or investment advice.</p>
    </div>
  );
}
