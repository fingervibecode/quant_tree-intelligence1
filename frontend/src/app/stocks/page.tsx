"use client";

import clsx from "clsx";
import dynamic from "next/dynamic";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useMemo, useState } from "react";
import { LinesChart } from "@/components/charts";
import { CorrelationPanels } from "@/components/research";
import { Button, Empty, ErrorBox, Freshness, inputCls, LoadingBlock, Panel, Pill, QualityBadge, Segmented, Stat } from "@/components/ui";
import { NewsRow } from "@/components/widgets";
import { del, post } from "@/lib/api";
import { fmtCompact, fmtNum, fmtPct, fmtPrice, fmtProb, fmtTime, signClass } from "@/lib/format";
import { useSettings } from "@/lib/settings";
import type { CandleResp, NewsItem, Quote } from "@/lib/types";
import { useApi } from "@/lib/useApi";

const CandleChart = dynamic(() => import("@/components/CandleChart"), { ssr: false, loading: () => <LoadingBlock rows={8} /> });

const INTERVALS = ["5m", "15m", "1h", "1d", "1w"] as const;
type Interval = (typeof INTERVALS)[number];
type Kind = "all" | "equity" | "etf" | "index";

interface Fact { value: number; period_end?: string; as_of?: string; note?: string; derived?: boolean; includes_derived_quarter?: boolean }
interface Fundamentals {
  available: boolean; reason?: string; entity?: string; title?: string; source?: string; source_url?: string;
  metrics?: Record<string, Fact | null>; unavailable?: Record<string, string>;
  quarters?: { period_end: string; revenue: number; derived: boolean }[];
  provider_profile?: { source: string; market_cap_musd?: number; industry?: string; name?: string };
  analyst_recommendations?: { source: string; latest: Record<string, number | string> };
}
type Probs = { negative: number; neutral: number; positive: number };
interface StockPred {
  symbol: string; horizon_days: number; as_of_bar: string; model_version: string; probabilities: Probs;
  models: Record<string, { probabilities: Probs; weight: number }>; disagreement: number; uncertain: boolean;
  validation: { n: number; log_loss: number; brier: number; accuracy: number; roc_auc_ovr: number | null; class_freq: number[] };
  per_model_validation: Record<string, { log_loss: number; brier: number; accuracy: number }>;
  neutral_band: string; disclaimer: string;
}
interface Version { version: string; status: string; created_at: string; n_samples: number; metrics: { ensemble?: { log_loss: number; brier: number; accuracy: number }; per_model?: Record<string, { log_loss: number }> } }

const FACT_ROWS: [string, string, "usd" | "pct" | "x" | "num"][] = [
  ["revenue_ttm", "Revenue (TTM)", "usd"], ["revenue_growth_yoy", "Revenue growth YoY (qtr)", "pct"], ["net_income_ttm", "Net income (TTM)", "usd"],
  ["gross_margin_ttm", "Gross margin", "pct"], ["operating_margin_ttm", "Operating margin", "pct"], ["net_margin_ttm", "Net margin", "pct"],
  ["eps_diluted_ttm", "Diluted EPS (TTM)", "num"], ["pe_ttm", "P/E (TTM)", "x"], ["free_cash_flow_ttm", "Free cash flow (TTM)", "usd"],
  ["cash", "Cash & equivalents", "usd"], ["long_term_debt", "Long-term debt", "usd"], ["shares_outstanding", "Shares outstanding", "num"],
  ["market_cap_computed", "Market cap (computed)", "usd"],
];

function fmtFact(f: Fact | null | undefined, kind: "usd" | "pct" | "x" | "num"): string {
  if (!f) return "n/a";
  if (kind === "usd") return `$${fmtCompact(f.value)}`;
  if (kind === "pct") return fmtPct(f.value * 100, 1);
  if (kind === "x") return `${fmtNum(f.value, 1)}×`;
  return Math.abs(f.value) >= 1e5 ? fmtCompact(f.value) : fmtNum(f.value, 2);
}

function ProbTriple({ p }: { p: Probs }) {
  return (
    <div className="flex h-2.5 w-full overflow-hidden rounded" aria-label={`negative ${fmtProb(p.negative)}, neutral ${fmtProb(p.neutral)}, positive ${fmtProb(p.positive)}`}>
      <div className="bg-down/80" style={{ width: `${p.negative * 100}%` }} />
      <div className="bg-muted/40" style={{ width: `${p.neutral * 100}%` }} />
      <div className="bg-up/80" style={{ width: `${p.positive * 100}%` }} />
    </div>
  );
}

function StocksInner() {
  const { settings } = useSettings();
  const router = useRouter();
  const params = useSearchParams();
  const sym = (params.get("s") ?? "NVDA").toUpperCase();
  const select = (s: string) => router.replace(`/stocks?s=${encodeURIComponent(s)}`, { scroll: false });

  const wl = useApi<{ items: Quote[] }>("/stocks/watchlist", Math.max(30, settings.refresh_seconds) * 1000);
  const [kind, setKind] = useState<Kind>("all");
  const [sort, setSort] = useState<"list" | "change" | "symbol">("list");
  const [filter, setFilter] = useState("");
  const [add, setAdd] = useState("");
  const [msg, setMsg] = useState<string | null>(null);

  const [interval, setInterval] = useState<Interval>("1d");
  const [ov, setOv] = useState({ sma: true, ema: false, bb: false });
  const [h, setH] = useState<"1" | "5" | "20">("5");
  const q = useApi<Quote>(`/stocks/${encodeURIComponent(sym)}/quote`, Math.max(20, settings.refresh_seconds) * 1000);
  const c = useApi<CandleResp>(`/stocks/${encodeURIComponent(sym)}/candles?interval=${interval}&limit=300`, 120000);
  const f = useApi<Fundamentals>(`/stocks/${encodeURIComponent(sym)}/fundamentals`, 0);
  const news = useApi<{ items: NewsItem[] }>(`/stocks/${encodeURIComponent(sym)}/news?limit=25`, 300000);
  const vers = useApi<{ family: string; versions: Version[] }>(`/stocks/${encodeURIComponent(sym)}/models?h=${h}`, 0);
  // Only ask for a prediction once an active model exists (otherwise the API answers 409 "train it first").
  const hasModel = !!vers.data?.versions.some((v) => v.status === "active");
  const noModel = !!vers.data && !hasModel;
  const pred = useApi<StockPred>(hasModel ? `/stocks/${encodeURIComponent(sym)}/prediction?h=${h}` : null, 600000);
  const earn = useApi<{ available: boolean; reason?: string; source?: string; items: { symbol: string; date: string; hour?: string; epsEstimate?: number | null; epsActual?: number | null; quarter?: number; year?: number }[] }>("/stocks/earnings/calendar?days=45", 3600000);
  const [trainMsg, setTrainMsg] = useState<string | null>(null);
  const [training, setTraining] = useState(false);

  const rows = useMemo(() => {
    let r = (wl.data?.items ?? []).filter((x) => kind === "all" || x.kind === kind);
    if (filter) r = r.filter((x) => x.symbol.includes(filter.toUpperCase()) || String(x.extra?.name ?? "").toUpperCase().includes(filter.toUpperCase()));
    if (sort === "change") r = [...r].sort((a, b) => (b.change_24h_pct ?? -1e9) - (a.change_24h_pct ?? -1e9));
    if (sort === "symbol") r = [...r].sort((a, b) => a.symbol.localeCompare(b.symbol));
    return r;
  }, [wl.data, kind, filter, sort]);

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
    const ind = c.data?.indicators;
    if (!c.data || !ind) return [];
    return c.data.bars.map((b, i) => ({ t: b.t * 1000, rsi: ind.rsi14[i], macd: ind.macd[i], signal: ind.macd_signal[i] }));
  }, [c.data]);
  const tfmt = (v: unknown) => fmtTime(v as number, settings.timezone, interval === "1d" || interval === "1w");

  const addTicker = async () => {
    const s = add.trim().toUpperCase();
    if (!s) return;
    setMsg(`Validating ${s}…`);
    try {
      const r = await post<{ symbol: string; existing?: boolean }>(`/stocks/watchlist/${encodeURIComponent(s)}`);
      setMsg(r.existing ? `${r.symbol} already on the watchlist` : `Added ${r.symbol}`);
      setAdd("");
      wl.reload();
    } catch (e) {
      setMsg(`Could not add ${s}: ${(e as Error).message}`);
    }
  };
  const remove = async (s: string) => {
    try {
      await del(`/stocks/watchlist/${encodeURIComponent(s)}`);
      wl.reload();
    } catch (e) {
      setMsg((e as Error).message);
    }
  };
  const train = async () => {
    setTraining(true);
    setTrainMsg(`Training ${sym} ${h}d models (walk-forward)…`);
    try {
      const r = await post<{ version: string; status: string; note?: string }>(`/stocks/${encodeURIComponent(sym)}/train?h=${h}`, undefined, 600000);
      setTrainMsg(`${r.version}: ${r.status}${r.note ? `. ${r.note}` : ""}`);
      vers.reload();
      pred.reload();
    } catch (e) {
      setTrainMsg((e as Error).message);
    } finally {
      setTraining(false);
    }
  };
  const promote = async (v: string) => {
    try {
      await post(`/stocks/${encodeURIComponent(sym)}/promote/${encodeURIComponent(v)}?h=${h}`);
      vers.reload();
      pred.reload();
    } catch (e) {
      setTrainMsg((e as Error).message);
    }
  };

  const qx = q.data?.extra as Record<string, string | number | null> | undefined;
  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h1 className="text-sm font-semibold uppercase tracking-[0.2em] text-muted">Stock Intelligence</h1>
        <span className="text-[11px] text-warn">Equity quotes are provider-delayed unless marked LIVE. Never treat them as real-time.</span>
      </div>

      <div className="grid grid-cols-1 gap-3 xl:grid-cols-[360px_minmax(0,1fr)]">
        <Panel title="Watchlist" bodyClass="space-y-2 p-2" right={<Freshness at={wl.updatedAt} stale={wl.stale} budgetS={180} />}>
          <div className="flex flex-wrap gap-1">
            <Segmented value={kind} options={["all", "equity", "etf", "index"] as const} onChange={setKind} label="Instrument type" />
            <Segmented value={sort} options={[{ v: "list", l: "list" }, { v: "change", l: "chg" }, { v: "symbol", l: "A–Z" }]} onChange={setSort} label="Sort" />
          </div>
          <input className={inputCls} placeholder="Filter…" value={filter} onChange={(e) => setFilter(e.target.value)} aria-label="Filter watchlist" />
          <form className="flex gap-1" onSubmit={(e) => { e.preventDefault(); addTicker(); }}>
            <input className={inputCls} placeholder="Add ticker (e.g. NFLX, SPY, ^VIX)" value={add} onChange={(e) => setAdd(e.target.value)} aria-label="Add ticker" maxLength={12} />
            <Button type="submit" variant="primary">Add</Button>
          </form>
          {msg && <div className="text-[11px] text-muted" role="status">{msg}</div>}
          {wl.error && <ErrorBox error={wl.error} onRetry={wl.reload} />}
          {!wl.data && !wl.error && <LoadingBlock rows={10} />}
          <div className="max-h-[560px] overflow-auto">
            <table className="w-full text-xs">
              <tbody className="num">
                {rows.map((x) => (
                  <tr key={x.symbol} className={clsx("cursor-pointer border-t border-line/50 hover:bg-panel2", x.symbol === sym && "bg-accent/10")} onClick={() => select(x.symbol)}>
                    <td className="py-1 pl-1">
                      <div className="font-sans font-semibold">{x.symbol}</div>
                      <div className="max-w-[120px] truncate font-sans text-[10px] text-muted">{String(x.extra?.name ?? x.kind ?? "")}</div>
                    </td>
                    <td className="text-right">{x.price !== undefined ? fmtPrice(x.price) : <span className="text-down">n/a</span>}</td>
                    <td className={clsx("text-right", signClass(x.change_24h_pct))}>{fmtPct(x.change_24h_pct)}</td>
                    <td className="pl-1 text-right"><QualityBadge q={x.quality} /></td>
                    <td className="w-6 text-right">
                      <button className="px-1 text-muted hover:text-down" title={`Remove ${x.symbol}`} aria-label={`Remove ${x.symbol}`}
                        onClick={(e) => { e.stopPropagation(); remove(x.symbol); }}>×</button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
            {wl.data && rows.length === 0 && <Empty>No symbols match.</Empty>}
          </div>
        </Panel>

        <div className="min-w-0 space-y-3">
          <Panel
            title={<>{sym}{qx?.name ? <span className="normal-case tracking-normal text-fg"> · {String(qx.name)}</span> : null}</>}
            right={<>{q.data && <QualityBadge q={q.data.quality} />}{qx?.market_session && <Pill tone={qx.market_session === "regular" ? "up" : "muted"}>{`session: ${qx.market_session}`}</Pill>}<Freshness at={q.data?.as_of} budgetS={q.data?.freshness?.status === "market_closed" ? 1e9 : 1800} label="quote" /></>}
          >
            {q.error && <ErrorBox error={q.error} onRetry={q.reload} />}
            {!q.data && !q.error && <LoadingBlock />}
            {q.data && (
              <div className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-6">
                <Stat label="Last (regular)" value={fmtPrice(q.data.price)} sub={<span className={signClass(q.data.change_24h_pct)}>{fmtPct(q.data.change_24h_pct)} {q.data.change_basis}</span>} />
                <Stat label="Pre-market" value={qx?.pre_market_price != null ? fmtPrice(Number(qx.pre_market_price)) : "—"} sub={qx?.pre_market_time ? fmtTime(String(qx.pre_market_time), settings.timezone) : "no pre-market trade"} />
                <Stat label="After-hours" value={qx?.post_market_price != null ? fmtPrice(Number(qx.post_market_price)) : "—"} sub={qx?.post_market_time ? fmtTime(String(qx.post_market_time), settings.timezone) : "no after-hours trade"} />
                <Stat label="Day range" value={fmtPrice(q.data.low_24h)} sub={`to ${fmtPrice(q.data.high_24h)}`} />
                <Stat label="52-week range" value={qx?.fifty_two_week_low != null ? fmtPrice(Number(qx.fifty_two_week_low)) : "—"} sub={qx?.fifty_two_week_high != null ? `to ${fmtPrice(Number(qx.fifty_two_week_high))}` : undefined} />
                <Stat label="Volume" value={fmtCompact(q.data.volume_24h)} sub={c.data?.avg_volume_20 ? `20-bar avg ${fmtCompact(c.data.avg_volume_20)}` : undefined} />
              </div>
            )}
            {q.data && <div className="mt-2 text-[10px] text-muted">{q.data.source} · {String(qx?.exchange ?? "")} · as of {fmtTime(q.data.as_of, settings.timezone)} · {String(qx?.provider_note ?? "")}</div>}
          </Panel>

          <Panel
            title="Price chart"
            right={
              <>
                <Segmented value={interval} options={INTERVALS} onChange={setInterval} label="Timeframe" />
                {(["sma", "ema", "bb"] as const).map((k) => (
                  <label key={k} className="flex items-center gap-1 text-[11px] text-muted">
                    <input type="checkbox" checked={ov[k]} onChange={(e) => setOv({ ...ov, [k]: e.target.checked })} /> {k.toUpperCase()}
                  </label>
                ))}
                {c.data && <QualityBadge q={c.data.quality} />}
              </>
            }
          >
            {c.error && <ErrorBox error={c.error} onRetry={c.reload} />}
            {c.data && <CandleChart bars={c.data.bars} overlays={overlays} height={340} />}
            {c.data && <div className="mt-1 text-[10px] text-muted">{c.data.source} · {c.data.validation.kept} bars · {c.data.note}</div>}
          </Panel>

          {c.data?.signals && (
            <div className="grid grid-cols-1 gap-3 lg:grid-cols-3">
              <Panel title="Technical signals" tip="Rule-based readings of the indicators; descriptive, not predictive.">
                <div className="grid grid-cols-2 gap-x-3 gap-y-1 text-[11px]">
                  {Object.entries(c.data.signals).map(([k, v]) => (
                    <div key={k} className="flex justify-between gap-2 border-b border-line/40 py-0.5">
                      <span className="text-muted">{k.replaceAll("_", " ")}</span>
                      <span className="num truncate">{typeof v === "number" ? fmtNum(v, 2) : String(v ?? "—")}</span>
                    </div>
                  ))}
                </div>
              </Panel>
              <Panel title="RSI (14)"><LinesChart data={indRows} x="t" xFmt={tfmt} series={[{ key: "rsi", color: "var(--accent)" }]} refY={[30, 70]} yDomain={[0, 100]} /></Panel>
              <Panel title="MACD (12,26,9)"><LinesChart data={indRows} x="t" xFmt={tfmt} series={[{ key: "macd", color: "var(--accent)" }, { key: "signal", color: "#f59e0b" }]} refY={[0]} /></Panel>
            </div>
          )}

          <div className="grid grid-cols-1 gap-3 xl:grid-cols-2">
            <Panel
              title={`ML outlook · ${h}-day horizon`}
              tip="3-class model of the forward h-day return: negative / neutral / positive, where neutral is a band of ±0.25 × 60d daily vol × √h. Validated with purged walk-forward."
              right={<><Segmented value={h} options={[{ v: "1", l: "1d" }, { v: "5", l: "5d" }, { v: "20", l: "20d" }]} onChange={setH} label="Horizon" /><Button onClick={train} disabled={training}>{training ? "Training…" : "Train"}</Button></>}
            >
              {trainMsg && <div className="mb-2 text-[11px] text-muted" role="status">{trainMsg}</div>}
              {(noModel || pred.error?.status === 409) && <Empty>No model for {sym} at this horizon yet. Press Train (needs ≥ 400 stored daily bars).</Empty>}
              {pred.error && pred.error.status !== 409 && <ErrorBox error={pred.error} onRetry={pred.reload} />}
              {vers.error && !pred.data && <ErrorBox error={vers.error} onRetry={vers.reload} />}
              {((!vers.data && !vers.error) || (hasModel && !pred.data && !pred.error)) && <LoadingBlock rows={3} />}
              {pred.data && (
                <div className="space-y-2">
                  <div className="grid grid-cols-3 gap-2">
                    <Stat label="Negative" value={<span className="text-down">{fmtProb(pred.data.probabilities.negative)}</span>} />
                    <Stat label="Neutral" value={fmtProb(pred.data.probabilities.neutral)} />
                    <Stat label="Positive" value={<span className="text-up">{fmtProb(pred.data.probabilities.positive)}</span>} />
                  </div>
                  <ProbTriple p={pred.data.probabilities} />
                  <div className="flex flex-wrap gap-1">
                    {pred.data.uncertain ? <Pill tone="warn">UNCERTAIN</Pill> : <Pill tone="accent">models agree</Pill>}
                    <Pill>{`disagreement ${fmtNum(pred.data.disagreement, 3)}`}</Pill>
                    <Pill>{`as of bar ${pred.data.as_of_bar.slice(0, 10)}`}</Pill>
                  </div>
                  <table className="w-full text-[11px]">
                    <thead className="text-left text-[10px] uppercase text-muted"><tr><th>Model</th><th className="w-1/3">Neg / Neu / Pos</th><th className="text-right">Weight</th><th className="text-right">OOS log loss</th></tr></thead>
                    <tbody className="num">
                      {Object.entries(pred.data.models).map(([m, v]) => (
                        <tr key={m} className="border-t border-line/50">
                          <td className="py-1 font-sans">{m}</td><td><ProbTriple p={v.probabilities} /></td>
                          <td className="text-right">{fmtNum(v.weight, 2)}</td><td className="text-right">{fmtNum(pred.data!.per_model_validation[m]?.log_loss, 4)}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                  <div className="text-[10px] text-muted">
                    Ensemble OOS: n={pred.data.validation.n}, log loss {fmtNum(pred.data.validation.log_loss, 4)}, accuracy {fmtProb(pred.data.validation.accuracy)},
                    class freq {pred.data.validation.class_freq.map((x) => fmtProb(x, 0)).join(" / ")}. Weights are chosen on the same OOS data (optimistic). {pred.data.disclaimer}
                  </div>
                </div>
              )}
              {vers.data && vers.data.versions.length > 0 && (
                <div className="mt-3">
                  <div className="mb-1 text-[10px] uppercase tracking-wider text-muted">Versions</div>
                  {vers.data.versions.slice(0, 6).map((v) => (
                    <div key={v.version} className="flex items-center justify-between gap-2 border-t border-line/50 py-1 text-[11px]">
                      <span className="num truncate" title={v.version}>{v.version.split("-").slice(-2).join("-")}</span>
                      <span className="num text-muted">LL {fmtNum(v.metrics.ensemble?.log_loss, 4)}</span>
                      <Pill tone={v.status === "active" ? "up" : v.status === "candidate" ? "warn" : "muted"}>{v.status}</Pill>
                      {v.status === "candidate" && <Button onClick={() => promote(v.version)} title="Make this version active after reviewing its metrics">Promote</Button>}
                    </div>
                  ))}
                </div>
              )}
            </Panel>

            <Panel title="Fundamentals" tip="From SEC EDGAR XBRL filings. TTM = sum of the last four reported quarters (Q4 derived from annual minus Q1–Q3 where needed)." right={f.data?.source_url && <a className="text-[10px] text-accent" href={f.data.source_url} target="_blank" rel="noopener noreferrer">SEC filings ↗</a>}>
              {f.error && <ErrorBox error={f.error} onRetry={f.reload} />}
              {!f.data && !f.error && <LoadingBlock rows={8} />}
              {f.data && !f.data.available && <Empty>{f.data.reason}</Empty>}
              {f.data?.available && (
                <div className="space-y-2">
                  <div className="text-[11px] text-muted">{f.data.entity} · {f.data.source}</div>
                  <div className="grid grid-cols-1 gap-x-4 sm:grid-cols-2">
                    {FACT_ROWS.map(([k, label, kind]) => {
                      const v = f.data!.metrics?.[k];
                      return (
                        <div key={k} className="flex justify-between gap-2 border-b border-line/40 py-0.5 text-[11px]" title={v ? `${v.period_end ?? v.as_of ?? ""}${v.note ? ` · ${v.note}` : ""}${v.includes_derived_quarter ? " · includes a derived Q4" : ""}` : "Not reported in filings"}>
                          <span className="text-muted">{label}</span><span className={clsx("num", !v && "text-muted")}>{fmtFact(v, kind)}</span>
                        </div>
                      );
                    })}
                    <div className="flex justify-between gap-2 border-b border-line/40 py-0.5 text-[11px]" title={f.data.unavailable?.forward_pe}>
                      <span className="text-muted">Forward P/E</span><span className="text-muted">unavailable</span>
                    </div>
                    <div className="flex justify-between gap-2 border-b border-line/40 py-0.5 text-[11px]" title={f.data.unavailable?.analyst_estimates}>
                      <span className="text-muted">Analyst estimates</span><span className="text-muted">{f.data.analyst_recommendations ? "see below" : "unavailable"}</span>
                    </div>
                  </div>
                  {f.data.quarters && f.data.quarters.length > 1 && (
                    <div>
                      <div className="text-[10px] uppercase tracking-wider text-muted">Quarterly revenue</div>
                      <LinesChart data={f.data.quarters.map((r) => ({ t: r.period_end, rev: r.revenue }))} x="t" series={[{ key: "rev", color: "var(--accent)", name: "revenue" }]} yFmt={(v) => fmtCompact(v)} height={130} />
                    </div>
                  )}
                  {f.data.analyst_recommendations && (
                    <div className="text-[11px] text-muted">
                      Analyst recommendations ({f.data.analyst_recommendations.source}, {String(f.data.analyst_recommendations.latest.period ?? "")}):{" "}
                      {["strongBuy", "buy", "hold", "sell", "strongSell"].map((k) => `${k} ${f.data!.analyst_recommendations!.latest[k] ?? 0}`).join(" · ")}
                    </div>
                  )}
                </div>
              )}
            </Panel>
          </div>

          <div className="grid grid-cols-1 gap-3 xl:grid-cols-2">
            <Panel title={`${sym} news`} right={<Freshness at={news.updatedAt} stale={news.stale} budgetS={900} />}>
              {news.error && <ErrorBox error={news.error} onRetry={news.reload} />}
              {news.data && (news.data.items.length ? news.data.items.map((n) => <NewsRow key={n.id} n={n} />) : <Empty>No stored stories tagged {sym} yet.</Empty>)}
              {!news.data && !news.error && <LoadingBlock rows={6} />}
            </Panel>
            <Panel title="Earnings calendar (watchlist)">
              {earn.error && <ErrorBox error={earn.error} onRetry={earn.reload} />}
              {earn.data && !earn.data.available && <Empty>{earn.data.reason}</Empty>}
              {earn.data?.available && (earn.data.items.length ? (
                <table className="w-full text-[11px]">
                  <thead className="text-left text-[10px] uppercase text-muted"><tr><th>Date</th><th>Symbol</th><th>When</th><th className="text-right">EPS est.</th><th className="text-right">EPS actual</th></tr></thead>
                  <tbody className="num">
                    {earn.data.items.map((e) => (
                      <tr key={`${e.symbol}-${e.date}`} className={clsx("border-t border-line/50", e.symbol === sym && "text-accent")}>
                        <td className="py-1">{e.date}</td><td>{e.symbol}</td><td>{e.hour || "—"}</td>
                        <td className="text-right">{fmtNum(e.epsEstimate ?? null, 2)}</td><td className="text-right">{fmtNum(e.epsActual ?? null, 2)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              ) : <Empty>No watchlist earnings in the next 45 days.</Empty>)}
              {earn.data?.available && <div className="mt-1 text-[10px] text-muted">Source: {earn.data.source}. Estimates are the provider&apos;s, not this app&apos;s.</div>}
            </Panel>
          </div>
        </div>
      </div>

      <CorrelationPanels focus={[sym]} />
    </div>
  );
}

export default function Stocks() {
  return (
    <Suspense fallback={<LoadingBlock rows={10} />}>
      <StocksInner />
    </Suspense>
  );
}
