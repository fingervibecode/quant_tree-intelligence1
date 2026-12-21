"use client";

import clsx from "clsx";
import Link from "next/link";
import { EventTable, NewsRow, PredictionSummary, QuoteTile } from "@/components/widgets";
import { Empty, ErrorBox, Freshness, LoadingBlock, Panel, QualityBadge, Segmented } from "@/components/ui";
import { fmtNum } from "@/lib/format";
import { useSettings } from "@/lib/settings";
import { useApi } from "@/lib/useApi";
import { RegimeBanner } from "@/components/researchUi";
import type { AlertsResp, ConvResp, DayResp } from "@/lib/researchTypes";
import type { EconEvent, NewsItem, Prediction, Quote } from "@/lib/types";
import { useState } from "react";
import { ActionBadge, MarketStateBadge } from "@/components/trading";
import { SimTag, Stat } from "@/components/ui";
import type { AgentStatus, Decision, Portfolio } from "@/lib/agentTypes";
import { fmtFrac, fmtUsd, signClass } from "@/lib/format";

function AgentSummary() {
  const st = useApi<AgentStatus>("/agent/status", 30000);
  const pf = useApi<Portfolio>("/agent/portfolio", 60000, 60000);
  const dec = useApi<{ items: Decision[] }>("/agent/decisions?limit=6", 30000);
  const vix = useApi<{ current: number; change_pct: number | null; regime: { name: string } }>("/vix", 300000, 90000);
  return (
    <div className="grid grid-cols-1 gap-3 lg:grid-cols-3">
      <Panel title={<>AI trading agent <SimTag text="paper" /></>} right={<Link className="text-[11px] text-accent" href="/agent">Agent →</Link>}>
        {st.error && !st.data && <ErrorBox error={st.error} compact />}
        {!st.data && !st.error && <LoadingBlock rows={2} />}
        {st.data && (
          <div className="space-y-2 text-[12px]">
            <div className="flex flex-wrap items-center gap-2">
              <MarketStateBadge state={st.data.market.state} reason={st.data.market.reason} />
              <span className={st.data.trading_active ? "text-up" : "text-warn"}>{st.data.trading_active ? "trading active" : st.data.paused ? "paused" : "monitoring only"}</span>
            </div>
            {dec.data && (dec.data.items.length ? dec.data.items.map((d) => (
              <div key={d.id} className="flex items-center gap-2 truncate"><ActionBadge action={d.outcome === "order_rejected" ? "REJECTED" : d.action} /><b>{d.symbol}</b><span className="truncate text-muted">{d.summary}</span></div>
            )) : <Empty>No decisions yet.</Empty>)}
          </div>
        )}
      </Panel>
      <Panel title="Simulated portfolio" right={<Link className="text-[11px] text-accent" href="/portfolio">Portfolio →</Link>}>
        {pf.error && !pf.data && <ErrorBox error={pf.error} compact />}
        {!pf.data && !pf.error && <LoadingBlock rows={2} />}
        {pf.data && (
          <div className="grid grid-cols-2 gap-2">
            <Stat label="Total value" value={fmtUsd(pf.data.equity, 0)} sub={<span className={signClass(pf.data.total_return_pct)}>{fmtFrac(pf.data.total_return_pct)}</span>} />
            <Stat label="Cash" value={fmtUsd(pf.data.cash, 0)} sub={`exposure ${fmtFrac(pf.data.exposure_pct, 0, false)}`} />
            <Stat label="Open positions" value={pf.data.open_count} />
            <Stat label="Unrealized" value={<span className={signClass(pf.data.unrealized_pnl)}>{fmtUsd(pf.data.unrealized_pnl, 0)}</span>} />
          </div>
        )}
      </Panel>
      <Panel title="VIX" right={<Link className="text-[11px] text-accent" href="/vix">VIX intelligence →</Link>}>
        {vix.error && !vix.data && <ErrorBox error={vix.error} compact />}
        {!vix.data && !vix.error && <LoadingBlock rows={2} />}
        {vix.data && (
          <div className="grid grid-cols-2 gap-2">
            <Stat label="VIX" value={vix.data.current.toFixed(2)} sub={<span className={signClass(vix.data.change_pct)}>{fmtFrac(vix.data.change_pct)}</span>} />
            <Stat label="Regime" value={vix.data.regime.name.replace("_", " ")} />
            <p className="col-span-2 text-[10px] text-muted">Expected volatility, not a market-direction predictor.</p>
          </div>
        )}
      </Panel>
    </div>
  );
}

interface SystemResp {
  status: string;
  components: { name: string; kind: string; status: string; last_success: string | null; last_error: string | null; error_count: number }[];
  errors_24h: number;
  resources: { cpu_percent: number; process_rss_mb: number };
}
interface Macro { series: Record<string, { label: string; value?: number; date?: string; unit?: string; unavailable?: boolean; previous?: number }> }
interface Sentiment { scores: Record<string, { score: number | null; n_stories: number }>; n_unique_stories: number; note: string }

function ResearchHub() {
  const alerts = useApi<AlertsResp>("/research/alerts", 120000, 20000);
  const sw = useApi<ConvResp>("/research/conviction?horizon=swing", 900000, 120000);
  const dt = useApi<DayResp>("/research/daytrading", 300000, 90000);
  const tiles: { href: string; label: string; value: React.ReactNode; sub: string }[] = [
    { href: "/conviction", label: "High conviction", value: sw.data ? sw.data.high_conviction.length : "…", sub: sw.data?.high_conviction.length ? sw.data.high_conviction.map((x) => x.symbol).join(", ") : "none identified" },
    { href: "/day-trading", label: "Day-trading setups", value: dt.data ? dt.data.opportunities.filter((o) => o.status === "confirmed").length : "…", sub: dt.data ? `${dt.data.opportunities.filter((o) => o.status === "potential" || o.status === "watch").length} developing · ${dt.data.session.state}` : "" },
    { href: "/alerts", label: "Active alerts", value: alerts.data ? alerts.data.alerts.length : "…", sub: alerts.data ? `${alerts.data.counts.confirmed ?? 0} confirmed · ${alerts.data.counts.potential ?? 0} potential · ${alerts.data.counts.watchlist ?? 0} watch` : "" },
  ];
  return (
    <Panel title="Research system" right={<Link href="/performance" className="text-[11px] text-accent hover:underline">Why the agent changed (v2) →</Link>}>
      <div className="grid grid-cols-1 gap-2 sm:grid-cols-3">
        {tiles.map((t) => (
          <Link key={t.href} href={t.href} className="rounded border border-line p-2 hover:border-accent/60">
            <div className="text-[10px] uppercase tracking-wider text-muted">{t.label}</div>
            <div className="num text-lg font-semibold">{t.value}</div>
            <div className="truncate text-[11px] text-muted">{t.sub}</div>
          </Link>
        ))}
      </div>
      {sw.data && sw.data.high_conviction.length === 0 && <div className="mt-2 text-center text-[11px] font-semibold text-warn">NO HIGH-CONVICTION OPPORTUNITY CURRENTLY IDENTIFIED.</div>}
    </Panel>
  );
}

export default function Overview() {
  const { settings, update } = useSettings();
  const poll = settings.refresh_seconds * 1000;
  const [asset, setAsset] = useState<"BTC" | "ETH" | "SOL">((settings.default_asset as "BTC") ?? "BTC");
  const quotes = useApi<{ quotes: Quote[] }>("/crypto/quotes", poll);
  const pred = useApi<Prediction>(`/models/${asset}/prediction`, 60000);
  const eq = useApi<{ items: Quote[] }>("/stocks/watchlist", 120000, 60000);
  const macro = useApi<Macro>("/macro", 600000, 60000);
  const news = useApi<{ items: NewsItem[]; last_retrieval: string | null }>("/news?limit=12&min_relevance=0.3", 120000);
  const sent = useApi<Sentiment>("/news/sentiment?hours=24", 300000);
  const cal = useApi<{ events: EconEvent[] }>("/calendar?days_back=0&days_ahead=21", 600000);
  const sys = useApi<SystemResp>("/system", 30000);
  const show = (id: string) => settings.panels[id] !== false;

  const btc = quotes.data?.quotes.find((q) => q.symbol === "BTC");
  const vol = sys.data && macro.data?.series.VIXCLS;

  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h1 className="text-sm font-semibold uppercase tracking-[0.2em] text-muted">Dashboard</h1>
        <div className="flex items-center gap-3 text-[11px] text-muted">
          <span>Global status: <b className={clsx(sys.data?.status === "ok" ? "text-up" : sys.data ? "text-warn" : "text-muted")}>{sys.data?.status?.toUpperCase() ?? "…"}</b></span>
          {btc?.change_24h_pct !== undefined && <span>BTC 24h <b className="num">{fmtNum(btc.change_24h_pct)}%</b></span>}
          {vol && !vol.unavailable && <span title={`FRED VIXCLS, ${vol.date}`}>VIX <b className="num">{fmtNum(vol.value)}</b></span>}
          <span>News (24h): <b className="num">{sent.data?.n_unique_stories ?? "—"}</b> stories</span>
          <Link href="/settings" className="text-accent hover:underline">Configure panels</Link>
          <Segmented label="Layout" value={settings.layout} onChange={(v) => update({ layout: v })} options={[{ v: "new", l: "New layout" }, { v: "classic", l: "Classic" }]} />
        </div>
      </div>

      {settings.layout !== "classic" && <RegimeBanner />}
      {settings.layout !== "classic" && <ResearchHub />}

      <AgentSummary />

      {show("prices") && (
        <Panel title="Crypto markets" right={<Freshness at={quotes.updatedAt} stale={quotes.stale} budgetS={60} />}>
          {quotes.error && !quotes.data && <ErrorBox error={quotes.error} onRetry={quotes.reload} />}
          {!quotes.data && !quotes.error && <LoadingBlock rows={2} />}
          {quotes.data && (
            <div className="grid grid-cols-2 gap-2 sm:grid-cols-4 lg:grid-cols-8">
              {quotes.data.quotes.map((q) => <QuoteTile key={q.symbol} q={quotes.stale ? { ...q, quality: "cached" } : q} href="/markets" />)}
            </div>
          )}
        </Panel>
      )}

      <div className="grid grid-cols-1 gap-3 lg:grid-cols-3">
        {show("prediction") && (
          <Panel
            title="AI prediction center"
            className="lg:col-span-2"
            tip="Ensemble estimate that the asset closes the current UTC hour above its opening price"
            right={<><Segmented value={asset} options={["BTC", "ETH", "SOL"] as const} onChange={setAsset} label="Asset" /><Freshness at={pred.updatedAt} stale={pred.stale} budgetS={120} /></>}
          >
            {pred.error && !pred.data && <ErrorBox error={pred.error} onRetry={pred.reload} />}
            {!pred.data && !pred.error && <LoadingBlock />}
            {pred.data && <PredictionSummary p={pred.data} />}
            {pred.data && <Link href="/models" className="mt-2 inline-block text-[11px] text-accent hover:underline">Model details, calibration & versions →</Link>}
          </Panel>
        )}
        {show("sentiment") && (
          <Panel title="News sentiment · 24h" tip={sent.data?.note} right={<Freshness at={sent.updatedAt} stale={sent.stale} budgetS={600} />}>
            {sent.error && !sent.data && <ErrorBox error={sent.error} onRetry={sent.reload} />}
            {sent.data && (
              <div className="space-y-2">
                {Object.entries(sent.data.scores).map(([k, v]) => (
                  <div key={k} className="grid grid-cols-[110px_1fr_60px] items-center gap-2 text-[11px]">
                    <span className="truncate">{k.replace("_", " ")}</span>
                    <div className="relative h-2 rounded bg-panel2">
                      <div className="absolute inset-y-0 left-1/2 w-px bg-line" />
                      {v.score !== null && (
                        <div className={clsx("absolute inset-y-0 rounded", v.score >= 0 ? "left-1/2 bg-up/70" : "bg-down/70")}
                          style={v.score >= 0 ? { width: `${v.score * 50}%` } : { left: `${50 + v.score * 50}%`, width: `${-v.score * 50}%` }} />
                      )}
                    </div>
                    <span className="num text-right text-muted">{v.score === null ? "n/a" : v.score.toFixed(2)} <span className="text-[9px]">({v.n_stories})</span></span>
                  </div>
                ))}
                <p className="text-[10px] text-muted">Tone of coverage only — not a price predictor.</p>
              </div>
            )}
          </Panel>
        )}
      </div>

      <div className="grid grid-cols-1 gap-3 lg:grid-cols-3">
        {show("equities") && (
          <Panel title="Equities & indices" className="lg:col-span-2" right={<><QualityBadge q="delayed" /><Freshness at={eq.updatedAt} stale={eq.stale} budgetS={300} /></>}>
            {eq.error && !eq.data && <ErrorBox error={eq.error} onRetry={eq.reload} />}
            {!eq.data && !eq.error && <LoadingBlock rows={3} />}
            {eq.data && (
              <div className="grid grid-cols-2 gap-2 sm:grid-cols-4 xl:grid-cols-5">
                {eq.data.items.slice(0, 20).map((q) => <QuoteTile key={q.symbol} q={q} href={`/stocks?s=${encodeURIComponent(q.symbol)}`} />)}
              </div>
            )}
          </Panel>
        )}
        {show("macro") && (
          <Panel title="Macro (FRED)" right={<Freshness at={macro.updatedAt} stale={macro.stale} budgetS={3600} />}>
            {macro.error && !macro.data && <ErrorBox error={macro.error} onRetry={macro.reload} />}
            {!macro.data && !macro.error && <LoadingBlock />}
            {macro.data && (
              <table className="w-full text-[12px]">
                <tbody>
                  {Object.entries(macro.data.series).map(([k, s]) => (
                    <tr key={k} className="border-b border-line last:border-0">
                      <td className="py-1 pr-2 text-muted">{s.label}</td>
                      <td className="num text-right">{s.unavailable ? <span className="text-down">n/a</span> : fmtNum(s.value, 2)}</td>
                      <td className="num pl-2 text-right text-[10px] text-muted">{s.date}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </Panel>
        )}
      </div>

      <div className="grid grid-cols-1 gap-3 lg:grid-cols-3">
        {show("news") && (
          <Panel title="Global news" className="lg:col-span-2" right={<><Freshness at={news.data?.last_retrieval ?? undefined} budgetS={900} label="retrieved" /><Link className="text-[11px] text-accent" href="/news">All news →</Link></>}>
            {news.error && !news.data && <ErrorBox error={news.error} onRetry={news.reload} />}
            {!news.data && !news.error && <LoadingBlock rows={6} />}
            {news.data && (news.data.items.length ? news.data.items.map((n) => <NewsRow key={n.id} n={n} />) : <Empty>No news collected yet.</Empty>)}
          </Panel>
        )}
        <div className="space-y-3">
          {show("calendar") && (
            <Panel title="Upcoming events" right={<Link className="text-[11px] text-accent" href="/calendar">Calendar →</Link>}>
              {cal.error && !cal.data && <ErrorBox error={cal.error} onRetry={cal.reload} />}
              {cal.data && (cal.data.events.length ? <EventTable compact events={cal.data.events.slice(0, 8)} /> : <Empty>No scheduled events in range.</Empty>)}
            </Panel>
          )}
          {show("system") && (
            <Panel title="System & data feeds" right={<Link className="text-[11px] text-accent" href="/system">Monitor →</Link>}>
              {sys.error && <ErrorBox error={sys.error} compact />}
              {sys.data && (
                <div className="space-y-1 text-[11px]">
                  {sys.data.components.filter((c) => c.kind === "feed" || c.kind === "service").map((c) => (
                    <div key={c.name} className="flex items-center justify-between gap-2">
                      <span className="truncate">{c.name}</span>
                      <span className={clsx("num", c.status === "ok" ? "text-up" : c.status === "degraded" ? "text-warn" : "text-down")} title={c.last_error ?? ""}>{c.status}</span>
                    </div>
                  ))}
                  <div className="pt-1 text-muted">Errors (24h): <span className="num">{sys.data.errors_24h}</span> · CPU <span className="num">{sys.data.resources.cpu_percent}%</span></div>
                </div>
              )}
            </Panel>
          )}
        </div>
      </div>
    </div>
  );
}
