"use client";

import clsx from "clsx";
import { useState } from "react";
import { Checklist, HorizonBadge, NoTrade, ProbabilityBox, RegimeBanner, SnapshotNote, StatusPill } from "@/components/researchUi";
import { ExplainButton, KV } from "@/components/trading";
import { Button, Empty, ErrorBox, LoadingBlock, Panel, Pill } from "@/components/ui";
import { fmtCompact, fmtFrac, fmtNum, fmtPrice } from "@/lib/format";
import type { DayOpp, DayResp } from "@/lib/researchTypes";
import { useApi } from "@/lib/useApi";

const TF_ORDER = ["1m", "5m", "15m", "30m", "1h", "4h", "1d"];
const LIQ_TONE: Record<string, "up" | "accent" | "warn" | "down" | "muted"> = { excellent: "up", good: "accent", moderate: "warn", poor: "down", unknown: "muted" };

function num(v: unknown): number | null {
  return typeof v === "number" && Number.isFinite(v) ? v : null;
}

function Detail({ o }: { o: DayOpp }) {
  const ind = o.indicators;
  const lv = o.levels;
  return (
    <div className="grid gap-3 border-t border-line pt-3 lg:grid-cols-3">
      <div>
        <h4 className="mb-1 text-[10px] font-semibold uppercase tracking-wider text-muted">Setup checklist <ExplainButton topic="setup_quality" label="ⓘ" /></h4>
        <Checklist checks={o.checks} />
        <p className="mt-1 text-[10px] text-muted">Indicators are grouped into families (trend, location, momentum, volume, market); correlated indicators count once. {o.independent_confirmations} independent families confirm.</p>
      </div>
      <div className="space-y-2">
        <h4 className="text-[10px] font-semibold uppercase tracking-wider text-muted">Trade plan (simulated)</h4>
        <KV k="Entry" v={<span className="text-[11px]">{o.plan.entry}</span>} />
        <KV k="Confirmation" v={<span className="text-[11px]">{o.plan.confirmation}</span>} />
        <KV k="Invalidation" v={<span className="text-[11px]">{o.plan.invalidation}</span>} />
        <KV k="Stop" v={fmtPrice(o.plan.stop)} />
        <KV k="Target 1 / 2" v={`${fmtPrice(o.plan.target_1)} / ${fmtPrice(o.plan.target_2)}`} />
        <KV k={<>Reward / risk <ExplainButton topic="risk_reward" label="ⓘ" /></>} v={fmtNum(o.plan.risk_reward, 2)} />
        <KV k="Room to resistance" v={o.plan.room_to_resistance_r == null ? "—" : `${fmtNum(o.plan.room_to_resistance_r, 1)}R`} />
        <KV k={<>Est. round-trip costs <ExplainButton topic="slippage" label="ⓘ" /></>} v={`${fmtNum(o.plan.estimated_costs_bps, 1)} bps${o.plan.cost_in_r != null ? ` (${fmtNum(o.plan.cost_in_r, 2)}R)` : ""}`} />
        <ProbabilityBox p={o.statistical_probability} />
      </div>
      <div className="space-y-2">
        <h4 className="text-[10px] font-semibold uppercase tracking-wider text-muted">Liquidity <ExplainButton topic="liquidity" label="ⓘ" /></h4>
        <KV k="Status" v={<Pill tone={LIQ_TONE[o.liquidity.status]}>{o.liquidity.label}</Pill>} />
        <KV k="Avg daily $ volume (20d)" v={fmtCompact(o.liquidity.avg_dollar_volume_20d)} />
        <KV k={<>Spread <ExplainButton topic="bid_ask_spread" label="ⓘ" /></>} v={<span title={o.liquidity.spread_note}>{fmtNum(o.liquidity.spread_assumed_bps, 1)} bps <span className="text-warn">assumed</span></span>} />
        <KV k="Slippage (est.)" v={`${fmtNum(o.liquidity.slippage_estimate_bps, 1)} bps`} />
        <KV k={<>Order book <ExplainButton topic="order_book" label="ⓘ" /></>} v={<span className="text-muted">not available</span>} />
        <p className="text-[10px] text-muted">{o.liquidity.order_book.text}</p>
        <h4 className="pt-1 text-[10px] font-semibold uppercase tracking-wider text-muted">Levels & indicators</h4>
        <div className="grid grid-cols-2 gap-x-3 text-[11px]">
          <KV k={<>VWAP <ExplainButton topic="vwap" label="ⓘ" /></>} v={fmtPrice(num(lv.vwap))} />
          <KV k={<>ORB <ExplainButton topic="opening_range" label="ⓘ" /></>} v={`${fmtPrice(num(lv.orb_low))}–${fmtPrice(num(lv.orb_high))}`} />
          <KV k={<>PDH/PDL <ExplainButton topic="pdh_pdl" label="ⓘ" /></>} v={`${fmtPrice(num(lv.pdh))}/${fmtPrice(num(lv.pdl))}`} />
          <KV k="Pre-mkt H/L" v={`${fmtPrice(num(lv.premarket_high))}/${fmtPrice(num(lv.premarket_low))}`} />
          <KV k={<>RSI 7/14/21 <ExplainButton topic="rsi" label="ⓘ" /></>} v={`${fmtNum(num(ind.rsi7), 0)}/${fmtNum(num(ind.rsi14), 0)}/${fmtNum(num(ind.rsi21), 0)}`} />
          <KV k="EMA 9/20/50" v={`${fmtNum(num(ind.ema9), 2)}/${fmtNum(num(ind.ema20), 2)}/${fmtNum(num(ind.ema50), 2)}`} />
          <KV k="MACD hist" v={fmtNum(num(ind.macd_hist), 3)} />
          <KV k={<>ADX 5m <ExplainButton topic="adx" label="ⓘ" /></>} v={fmtNum(num(ind.adx_5m), 0)} />
          <KV k="Stoch RSI / MFI" v={`${fmtNum(num(ind.stoch_rsi), 2)} / ${fmtNum(num(ind.mfi), 0)}`} />
          <KV k="ATR (5m)" v={fmtNum(num(ind.atr_5m), 2)} />
          <KV k={<>RVOL time-of-day <ExplainButton topic="rvol" label="ⓘ" /></>} v={o.rvol_time_of_day == null ? "—" : `${fmtNum(o.rvol_time_of_day, 2)}x`} />
          <KV k="Opening range" v={<span className="text-[10px]">{o.opening_range ?? "—"}</span>} />
        </div>
        {o.patterns.length > 0 && (
          <div className="text-[11px]"><span className="text-muted">Recent 5m patterns: </span>{o.patterns.map((p) => `${p.name} (${p.status}, ${p.bars_ago} bars ago)`).join(" · ")}</div>
        )}
      </div>
    </div>
  );
}

function Row({ o }: { o: DayOpp }) {
  const [open, setOpen] = useState(o.status === "confirmed");
  const mtf = o.multi_timeframe;
  return (
    <article className="rounded-md border border-line bg-panel p-3" data-testid="day-opp">
      <button type="button" onClick={() => setOpen((x) => !x)} aria-expanded={open} className="flex w-full flex-wrap items-center gap-x-3 gap-y-1 text-left">
        <span className="text-base font-semibold">{o.symbol}</span>
        <HorizonBadge h="day_trading" />
        <StatusPill status={o.status} label={o.status_label} />
        <span className="num text-sm">{fmtPrice(o.price)}</span>
        <span className="text-[11px] text-muted">setup quality <span className="num text-fg">{o.setup_quality}</span>/100</span>
        <Pill tone={LIQ_TONE[o.liquidity.status]}>{o.liquidity.label}</Pill>
        <span className="flex gap-0.5" aria-label={`Multi-timeframe: ${mtf.text}`} title={mtf.text}>
          {TF_ORDER.map((tf) => (
            <span key={tf} className={clsx("rounded px-1 text-[9px]", mtf.trends[tf] === "up" ? "bg-up/20 text-up" : mtf.trends[tf] === "down" ? "bg-down/20 text-down" : "bg-line/50 text-muted")}>{tf}</span>
          ))}
        </span>
        {mtf.conflict && <Pill tone="warn">timeframe conflict</Pill>}
        <span className="ml-auto text-[11px] text-accent">{open ? "hide ▲" : "details ▼"}</span>
      </button>
      {o.missing.length > 0 && <div className="mt-1 text-[11px] text-muted"><span className="text-warn">Waiting for:</span> {o.missing.join(" · ")}</div>}
      {open && <div className="mt-2"><Detail o={o} /></div>}
    </article>
  );
}

export default function DayTradingPage() {
  const d = useApi<DayResp>("/research/daytrading", 120000, 90000);
  const [filter, setFilter] = useState<"all" | "actionable">("all");
  const r = d.data;
  const list = (r?.opportunities ?? []).filter((o) => filter === "all" || ["confirmed", "potential", "watch"].includes(o.status));
  const mins = r?.session.seconds_to_close != null ? Math.round(r.session.seconds_to_close / 60) : null;
  return (
    <div className="space-y-3 p-3">
      <div className="flex flex-wrap items-center gap-2">
        <h1 className="text-lg font-semibold">Day Trading</h1>
        <HorizonBadge h="day_trading" />
        <span className="text-[11px] text-muted">Intraday setups on liquid instruments only · bars delayed ~15 min · paper trading only</span>
        <Button className="ml-auto" onClick={d.reload}>Refresh</Button>
      </div>
      <RegimeBanner compact />
      {d.error && <ErrorBox error={d.error} onRetry={d.reload} />}
      {!r && !d.error && <LoadingBlock rows={6} />}
      {r && (
        <>
          <div className="grid gap-3 md:grid-cols-4">
            <Panel title="Session">
              <div className="text-sm font-semibold uppercase">{r.session.state}</div>
              <div className="text-[11px] text-muted">{mins != null ? `${Math.floor(mins / 60)}h ${mins % 60}m until the close` : r.session.next_open ? `Next open ${new Date(r.session.next_open).toLocaleString()}` : ""}</div>
            </Panel>
            <Panel title="Market environment">
              <div className={clsx("text-sm font-semibold", r.market.market_ok ? "text-up" : "text-down")}>{r.market.market_ok ? "Supportive" : "Not supportive"}</div>
              <div className="text-[11px] text-muted">{r.market.market_text}</div>
            </Panel>
            <Panel title="SPY / QQQ">
              {(["SPY", "QQQ"] as const).map((k) => r.market[k] && (
                <KV key={k} k={k} v={<span className={r.market[k]!.above_vwap ? "text-up" : "text-down"}>{fmtFrac(r.market[k]!.change, 2)} · {r.market[k]!.above_vwap ? "above" : "below"} VWAP</span>} />
              ))}
            </Panel>
            <Panel title="Macro today">
              {r.market.macro_today?.length ? r.market.macro_today.map((e) => <div key={e.title} className="text-[11px]">{e.title}</div>) : <div className="text-[11px] text-muted">No high-impact releases scheduled today.</div>}
            </Panel>
          </div>
          {r.message && <NoTrade text={r.message} />}
          <div className="flex items-center gap-2 text-[11px]">
            <span className="text-muted">Show</span>
            {(["all", "actionable"] as const).map((f) => (
              <button key={f} type="button" onClick={() => setFilter(f)} className={clsx("rounded border px-2 py-0.5", filter === f ? "border-accent text-accent" : "border-line text-muted")}>{f === "all" ? "All instruments" : "Confirmed / potential / watch"}</button>
            ))}
          </div>
          {list.length ? <div className="space-y-2">{list.map((o) => <Row key={o.symbol} o={o} />)}</div> : <Empty>No instruments match.</Empty>}
          <Panel title="How to read this page">
            <ul className="list-disc space-y-1 pl-4 text-[12px]">
              <li><b>CONFIRMED SETUP</b> only when every required check passes, reward/risk ≥ 2 and the timeframes do not conflict. <b>WATCH – WAITING FOR CONFIRMATION</b> means the setup is incomplete.</li>
              <li>{r.evidence_note}</li>
              <li>{r.universe_rule}</li>
              <li>Spread is an assumption by dollar-volume tier, not a live quote; Level-2 order-book data is not available. Visible order-book size would not prove genuine intent anyway.</li>
            </ul>
            {r.errors.length > 0 && <div className="mt-2 text-[10px] text-muted">Data issues: {r.errors.join("; ")}</div>}
          </Panel>
          <SnapshotNote at={r.generated_at} />
        </>
      )}
    </div>
  );
}
