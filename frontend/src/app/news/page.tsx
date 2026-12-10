"use client";

import { useMemo, useState } from "react";
import { Button, Empty, ErrorBox, Field, Freshness, inputCls, LoadingBlock, Panel } from "@/components/ui";
import { NewsIntel } from "@/components/NewsIntel";
import { NewsRow } from "@/components/widgets";
import { post } from "@/lib/api";
import type { NewsItem } from "@/lib/types";
import { useApi } from "@/lib/useApi";

const CATEGORIES = ["", "crypto", "bitcoin", "ethereum", "federal_reserve", "interest_rates", "inflation", "us_economy", "european_economy",
  "asian_markets", "geopolitics", "institutional", "regulation", "etf", "big_tech", "central_banks", "global_markets", "company_news", "sec_filings", "employment", "earnings"];
const STORY = ["", "confirmed_announcement", "report", "analysis", "opinion", "rumor_unverified", "breaking"];
const REGIONS = ["", "US", "Europe", "Asia", "Global"];
const PAGE = 40;

export default function News() {
  const [f, setF] = useState({ q: "", category: "", asset: "", ticker: "", region: "", story_type: "", sentiment: "", since: "", until: "", breaking: false, bookmarked: false, min_relevance: 0 });
  const [page, setPage] = useState(0);
  const [refreshMsg, setRefreshMsg] = useState<string | null>(null);
  const qs = useMemo(() => {
    const p = new URLSearchParams();
    Object.entries(f).forEach(([k, v]) => {
      if (v === "" || v === false || v === 0) return;
      if (k === "since" || k === "until") p.set(k, new Date(v as string).toISOString());
      else p.set(k, String(v));
    });
    p.set("limit", String(PAGE));
    p.set("offset", String(page * PAGE));
    return p.toString();
  }, [f, page]);
  const news = useApi<{ items: NewsItem[]; total: number; last_retrieval: string | null }>(`/news?${qs}`, 120000);
  const set = (patch: Partial<typeof f>) => {
    setPage(0);
    setF({ ...f, ...patch });
  };
  const sel = (k: keyof typeof f, opts: string[], label: string) => (
    <Field label={label}>
      <select className={inputCls} value={f[k] as string} onChange={(e) => set({ [k]: e.target.value } as Partial<typeof f>)} aria-label={label}>
        {opts.map((o) => <option key={o} value={o}>{o ? o.replaceAll("_", " ") : "all"}</option>)}
      </select>
    </Field>
  );
  const refresh = async () => {
    setRefreshMsg("Refreshing feeds…");
    try {
      const r = await post<{ added: number; feeds_ok: number; feeds_total: number }>("/news/refresh", undefined, 240000);
      setRefreshMsg(`${r.added} new items · ${r.feeds_ok}/${r.feeds_total} feeds OK`);
      news.reload();
    } catch (e) {
      setRefreshMsg((e as Error).message);
    }
  };
  const total = news.data?.total ?? 0;

  return (
    <div className="space-y-3">
    <h1 className="text-sm font-semibold uppercase tracking-[0.2em] text-muted">Global News</h1>
    <NewsIntel />
    <div className="grid grid-cols-1 gap-3 lg:grid-cols-[280px_minmax(0,1fr)]">
      <Panel title="Filters" bodyClass="space-y-2">
        <Field label="Search"><input className={inputCls} value={f.q} onChange={(e) => set({ q: e.target.value })} placeholder="headline or summary" aria-label="Search news" /></Field>
        {sel("category", CATEGORIES, "Category")}
        {sel("asset", ["", "BTC", "ETH", "SOL", "XRP", "DOGE"], "Crypto asset")}
        <Field label="Ticker"><input className={inputCls} value={f.ticker} onChange={(e) => set({ ticker: e.target.value.toUpperCase() })} placeholder="e.g. NVDA" aria-label="Ticker" /></Field>
        {sel("region", REGIONS, "Region")}
        {sel("story_type", STORY, "Story type")}
        {sel("sentiment", ["", "positive", "neutral", "negative"], "Sentiment")}
        <Field label="From"><input className={inputCls} type="datetime-local" value={f.since} onChange={(e) => set({ since: e.target.value })} aria-label="From date" /></Field>
        <Field label="To"><input className={inputCls} type="datetime-local" value={f.until} onChange={(e) => set({ until: e.target.value })} aria-label="To date" /></Field>
        <Field label={`Min relevance ${f.min_relevance.toFixed(2)}`}>
          <input type="range" min={0} max={1} step={0.05} value={f.min_relevance} onChange={(e) => set({ min_relevance: Number(e.target.value) })} aria-label="Minimum relevance" />
        </Field>
        <label className="flex items-center gap-2 text-xs"><input type="checkbox" checked={f.breaking} onChange={(e) => set({ breaking: e.target.checked })} /> Breaking only</label>
        <label className="flex items-center gap-2 text-xs"><input type="checkbox" checked={f.bookmarked} onChange={(e) => set({ bookmarked: e.target.checked })} /> Bookmarked only</label>
        <Button variant="ghost" onClick={() => { setPage(0); setF({ q: "", category: "", asset: "", ticker: "", region: "", story_type: "", sentiment: "", since: "", until: "", breaking: false, bookmarked: false, min_relevance: 0 }); }}>Reset filters</Button>
      </Panel>

      <Panel
        title="Global news intelligence"
        tip="Public RSS/Atom feeds only. Each item links to the original publisher. Duplicate stories across publishers are grouped."
        right={<><Freshness at={news.data?.last_retrieval ?? undefined} budgetS={900} label="retrieved" /><Button onClick={refresh}>Refresh feeds</Button></>}
      >
        {refreshMsg && <div className="mb-2 text-[11px] text-muted" role="status">{refreshMsg}</div>}
        {news.error && <ErrorBox error={news.error} onRetry={news.reload} />}
        {!news.data && !news.error && <LoadingBlock rows={10} />}
        {news.data && (news.data.items.length === 0 ? <Empty>No stories match these filters.</Empty> : (
          <>
            <div className="mb-1 text-[11px] text-muted">{total} unique stories</div>
            {news.data.items.map((n) => <NewsRow key={n.id} n={n} />)}
            <div className="mt-2 flex items-center justify-between text-xs">
              <Button disabled={page === 0} onClick={() => setPage((p) => p - 1)}>← Newer</Button>
              <span className="text-muted">page {page + 1} / {Math.max(1, Math.ceil(total / PAGE))}</span>
              <Button disabled={(page + 1) * PAGE >= total} onClick={() => setPage((p) => p + 1)}>Older →</Button>
            </div>
          </>
        ))}
      </Panel>
    </div>
    </div>
  );
}
