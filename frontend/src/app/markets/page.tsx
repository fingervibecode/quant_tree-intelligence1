"use client";

import clsx from "clsx";
import dynamic from "next/dynamic";
import { useMemo, useState } from "react";
import { DepthChart, LinesChart } from "@/components/charts";
import { ErrorBox, Freshness, LoadingBlock, Panel, QualityBadge, Segmented, Stat } from "@/components/ui";
import { QuoteTile } from "@/components/widgets";
import { fmtCompact, fmtNum, fmtPct, fmtPrice, fmtTime } from "@/lib/format";
import { useSettings } from "@/lib/settings";
import type { CandleResp, Quote } from "@/lib/types";
import { useApi } from "@/lib/useApi";

const CandleChart = dynamic(() => import("@/components/CandleChart"), { ssr: false, loading: () => <LoadingBlock rows={8} /> });

interface Book { mid: number; spread_bps: number; imbalance: number; bid_depth_usd: number; ask_depth_usd: number; band_bps: number; bids: [number, number][]; asks: [number, number][]; source: string; quality: string; as_of: string }
interface Perp { instrument: string; funding_rate: number; next_funding_time: string; open_interest_ccy: number | null; perp_last: number; basis_vs_spot_bps: number | null; basis_note: string; as_of: string }

const INTERVALS = ["1m", "5m", "15m", "1h", "1d"] as const;
type Interval = (typeof INTERVALS)[number];

export default function Markets() {
  const { settings } = useSettings();
  const quotes = useApi<{ quotes: Quote[] }>("/crypto/quotes", settings.refresh_seconds * 1000);
  const [asset, setAsset] = useState("BTC");
  const [interval, setInterval] = useState<Interval>("1h");
  const [ov, setOv] = useState({ sma: true, ema: false, bb: false });
  const c = useApi<CandleResp>(`/crypto/${asset}/candles?interval=${interval}&limit=300`, 60000);
  const book = useApi<Book>(`/crypto/${asset}/book`, 10000);
  const perp = useApi<Perp>(["BTC", "ETH", "SOL"].includes(asset) ? `/crypto/${asset}/perp` : null, 60000);
  const q = quotes.data?.quotes.find((x) => x.symbol === asset);

  const overlays = useMemo(() => {
    const ind = c.data?.indicators;
    if (!ind) return [];
    const o = [];
    if (ov.sma) o.push({ name: "SMA20", values: ind.sma20, color: "#f59e0b" }, { name: "SMA50", values: ind.sma50, color: "#60a5fa" });
    if (ov.ema) o.push({ name: "EMA9", values: ind.ema9, color: "#f472b6" }, { name: "EMA21", values: ind.ema21, color: "#34d399" });
    if (ov.bb) o.push({ name: "BB upper", values: ind.bb_upper, color: "#94a3b8" }, { name: "BB lower", values: ind.bb_lower, color: "#94a3b8" });
    return o;
  }, [c.data, ov]);

  const indRows = useMemo(() => {
    if (!c.data?.indicators) return [];
    const ind = c.data.indicators;
    return c.data.bars.map((b, i) => ({ t: b.t * 1000, rsi: ind.rsi14[i], macd: ind.macd[i], signal: ind.macd_signal[i], hist: ind.macd_hist[i], hv: ind.hv20[i] }));
  }, [c.data]);
  const tfmt = (v: unknown) => fmtTime(v as number, settings.timezone, interval === "1d");

  return (
    <div className="space-y-3">
      {quotes.error && !quotes.data && <ErrorBox error={quotes.error} onRetry={quotes.reload} />}
      <div className="grid grid-cols-2 gap-2 sm:grid-cols-4 lg:grid-cols-8">
        {quotes.data?.quotes.map((x) => (
          <button key={x.symbol} onClick={() => setAsset(x.symbol)} className={clsx("text-left", asset === x.symbol && "rounded ring-1 ring-accent")} aria-pressed={asset === x.symbol}>
            <QuoteTile q={quotes.stale ? { ...x, quality: "cached" } : x} />
          </button>
        ))}
      </div>

      <div className="grid grid-cols-1 gap-3 xl:grid-cols-4">
        <Panel
          title={`${asset}-USD chart`}
          className="xl:col-span-3"
          right={
            <>
              <Segmented value={interval} options={INTERVALS} onChange={setInterval} label="Interval" />
              {(["sma", "ema", "bb"] as const).map((k) => (
                <label key={k} className="flex items-center gap-1 text-[11px] text-muted">
                  <input type="checkbox" checked={ov[k]} onChange={(e) => setOv({ ...ov, [k]: e.target.checked })} /> {k.toUpperCase()}
                </label>
              ))}
              {c.data && <QualityBadge q={c.data.quality} />}
              <Freshness at={c.updatedAt} stale={c.stale} budgetS={180} />
            </>
          }
        >
          {c.error && <ErrorBox error={c.error} onRetry={c.reload} />}
          {c.data && <CandleChart bars={c.data.bars} overlays={overlays} height={380} />}
          {c.data && (
            <div className="mt-1 text-[10px] text-muted">
              Source {c.data.source} · {c.data.validation.kept} bars · {c.data.validation.missing_bars} missing (not filled) · {c.data.validation.invalid} invalid dropped
            </div>
          )}
        </Panel>
        <div className="space-y-3">
          <Panel title="Quote" right={q && <QualityBadge q={q.quality} />}>
            {q?.price !== undefined ? (
              <div className="grid grid-cols-2 gap-3">
                <Stat label="Price" value={fmtPrice(q.price)} sub={<span className={clsx((q.change_24h_pct ?? 0) >= 0 ? "text-up" : "text-down")}>{fmtPct(q.change_24h_pct)} 24h</span>} />
                <Stat label="Spread" value={`${fmtNum(q.spread_bps, 2)} bps`} sub={`${fmtPrice(q.bid)} / ${fmtPrice(q.ask)}`} />
                <Stat label="24h volume" value={`$${fmtCompact(q.volume_24h)}`} />
                <Stat label="24h range" value={`${fmtPrice(q.low_24h)}`} sub={`to ${fmtPrice(q.high_24h)}`} />
              </div>
            ) : <LoadingBlock />}
          </Panel>
          <Panel title="Order book" tip="Depth within ±50 bps of mid; imbalance = (bid − ask) / (bid + ask)" right={<Freshness at={book.updatedAt} stale={book.stale} budgetS={30} />}>
            {book.error && <ErrorBox error={book.error} compact />}
            {book.data && (
              <>
                <div className="mb-2 grid grid-cols-3 gap-2">
                  <Stat label="Imbalance" value={<span className={book.data.imbalance >= 0 ? "text-up" : "text-down"}>{fmtNum(book.data.imbalance, 3)}</span>} />
                  <Stat label="Bid depth" value={`$${fmtCompact(book.data.bid_depth_usd)}`} />
                  <Stat label="Ask depth" value={`$${fmtCompact(book.data.ask_depth_usd)}`} />
                </div>
                <DepthChart bids={book.data.bids} asks={book.data.asks} height={170} />
                <div className="text-[10px] text-muted">{book.data.source} · top 40 levels</div>
              </>
            )}
          </Panel>
          {perp.data && (
            <Panel title="Perpetual (OKX)" tip={perp.data.basis_note}>
              <div className="grid grid-cols-2 gap-3">
                <Stat label="Funding rate" value={`${(perp.data.funding_rate * 100).toFixed(4)}%`} sub={`next ${fmtTime(perp.data.next_funding_time, settings.timezone)}`} />
                <Stat label="Basis vs spot" value={`${fmtNum(perp.data.basis_vs_spot_bps, 1)} bps`} />
                <Stat label="Open interest" value={`${fmtCompact(perp.data.open_interest_ccy)} ${asset}`} />
                <Stat label="Perp last" value={fmtPrice(perp.data.perp_last)} />
              </div>
            </Panel>
          )}
          {perp.error && <ErrorBox error={perp.error} compact />}
        </div>
      </div>

      {c.data?.indicators && (
        <div className="grid grid-cols-1 gap-3 lg:grid-cols-3">
          <Panel title="RSI (14)">
            <LinesChart data={indRows} x="t" xFmt={tfmt} series={[{ key: "rsi", color: "var(--accent)" }]} refY={[30, 70]} yDomain={[0, 100]} />
          </Panel>
          <Panel title="MACD (12,26,9)">
            <LinesChart data={indRows} x="t" xFmt={tfmt} series={[{ key: "macd", color: "var(--accent)" }, { key: "signal", color: "#f59e0b" }]} refY={[0]} />
          </Panel>
          <Panel title="Historical volatility (20, annualized)">
            <LinesChart data={indRows} x="t" xFmt={tfmt} series={[{ key: "hv", color: "var(--sim)" }]} yFmt={(v) => `${(v * 100).toFixed(0)}%`} />
          </Panel>
        </div>
      )}
    </div>
  );
}
