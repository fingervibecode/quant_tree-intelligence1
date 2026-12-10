"use client";

import clsx from "clsx";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useMemo, useState } from "react";
import { Button, Empty, ErrorBox, Field, Freshness, inputCls, LoadingBlock, Panel } from "@/components/ui";
import { api, post } from "@/lib/api";
import type { Coverage, ScanItem } from "@/lib/agentTypes";
import { fmtAgo, fmtCompact, fmtFrac, fmtPrice, signClass } from "@/lib/format";
import { useApi } from "@/lib/useApi";

interface Resp { total: number; items: ScanItem[]; sectors: string[]; coverage: Coverage }
interface Hit { symbol: string; name: string; exchange: string; sector: string | null }

const CAPS: Record<string, [number | null, number | null]> = {
  any: [null, null], mega: [2e11, null], large: [1e10, 2e11], mid: [2e9, 1e10], small: [3e8, 2e9], micro: [null, 3e8],
};
const COLS: { key: keyof ScanItem; label: string; fmt: (i: ScanItem) => React.ReactNode; right?: boolean }[] = [
  { key: "price", label: "Price", fmt: (i) => fmtPrice(i.price), right: true },
  { key: "ret_1d", label: "1D", fmt: (i) => <span className={signClass(i.ret_1d)}>{fmtFrac(i.ret_1d)}</span>, right: true },
  { key: "ret_20d", label: "1M", fmt: (i) => <span className={signClass(i.ret_20d)}>{fmtFrac(i.ret_20d, 1)}</span>, right: true },
  { key: "ret_60d", label: "3M", fmt: (i) => <span className={signClass(i.ret_60d)}>{fmtFrac(i.ret_60d, 1)}</span>, right: true },
  { key: "market_cap", label: "Mkt cap", fmt: (i) => fmtCompact(i.market_cap), right: true },
  { key: "avg_volume_20", label: "Avg vol", fmt: (i) => fmtCompact(i.avg_volume_20), right: true },
  { key: "rvol", label: "RVOL", fmt: (i) => i.rvol?.toFixed(2) ?? "—", right: true },
  { key: "vol_20d_ann", label: "Volatility", fmt: (i) => fmtFrac(i.vol_20d_ann, 0, false), right: true },
  { key: "rsi14", label: "RSI", fmt: (i) => i.rsi14?.toFixed(0) ?? "—", right: true },
  { key: "score", label: "Score", fmt: (i) => i.score?.toFixed(2) ?? "—", right: true },
];

export default function ScannerPage() {
  const router = useRouter();
  const [q, setQ] = useState("");
  const [hits, setHits] = useState<Hit[]>([]);
  const [f, setF] = useState({ sector: "", cap: "any", minVol: "", volMin: "", volMax: "", ret: "", trend: "", rsi: "", above200: "", rvol: "" });
  const [sort, setSort] = useState<keyof ScanItem>("score");
  const [desc, setDesc] = useState(true);
  const [msg, setMsg] = useState<string>();

  const qs = useMemo(() => {
    const p = new URLSearchParams({ sort: String(sort), desc: String(desc), limit: "200" });
    if (q.trim()) p.set("q", q.trim());
    if (f.sector) p.set("sector", f.sector);
    const [lo, hi] = CAPS[f.cap];
    if (lo !== null) p.set("min_cap", String(lo));
    if (hi !== null) p.set("max_cap", String(hi));
    if (f.minVol) p.set("min_avg_volume", f.minVol);
    if (f.volMin) p.set("min_vol", String(Number(f.volMin) / 100));
    if (f.volMax) p.set("max_vol", String(Number(f.volMax) / 100));
    if (f.ret === "up") p.set("min_ret_20d", "0");
    if (f.ret === "up10") p.set("min_ret_20d", "0.1");
    if (f.ret === "down") p.set("max_ret_20d", "0");
    if (f.trend) p.set("trend", f.trend);
    if (f.rsi === "oversold") p.set("rsi_max", "30");
    if (f.rsi === "overbought") p.set("rsi_min", "70");
    if (f.rsi === "neutral") { p.set("rsi_min", "40"); p.set("rsi_max", "60"); }
    if (f.above200) p.set("above_sma200", f.above200);
    if (f.rvol) p.set("min_rvol", f.rvol);
    return p.toString();
  }, [q, f, sort, desc]);
  const data = useApi<Resp>(`/scanner?${qs}`, 120000);

  useEffect(() => {
    if (q.trim().length < 1) { setHits([]); return; }
    const t = setTimeout(() => {
      api<{ items: Hit[] }>(`/scanner/search?q=${encodeURIComponent(q.trim())}&limit=8`).then((r) => setHits(r.items)).catch(() => setHits([]));
    }, 250);
    return () => clearTimeout(t);
  }, [q]);

  const open = (sym: string) => router.push(`/stocks?s=${encodeURIComponent(sym)}`);
  const scanNow = async (sym: string) => {
    setMsg(`Scanning ${sym}…`);
    try {
      await post(`/scanner/scan/${encodeURIComponent(sym)}`, undefined, 60000);
      setMsg(`${sym} scanned.`);
      data.reload();
    } catch (e) {
      setMsg(`${sym}: ${(e as Error).message}`);
    }
  };
  const set = (k: keyof typeof f) => (e: React.ChangeEvent<HTMLInputElement | HTMLSelectElement>) => setF({ ...f, [k]: e.target.value });
  const cov = data.data?.coverage;
  const sortBy = (k: keyof ScanItem) => { if (k === sort) setDesc(!desc); else { setSort(k); setDesc(true); } };

  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h1 className="text-sm font-semibold uppercase tracking-[0.2em] text-muted">Market Scanner</h1>
        {cov && (
          <span className="text-[11px] text-muted" title={`${cov.source}. ${cov.note}`}>
            Coverage: <b className="num text-fg">{cov.scanned.toLocaleString()}</b> of <b className="num text-fg">{cov.universe.toLocaleString()}</b> listed stocks scanned
            ({cov.scanned_last_48h.toLocaleString()} in 48h) · last scan {fmtAgo(cov.last_scan)}
          </span>
        )}
      </div>

      <Panel title="Search & filters">
        <div className="relative mb-3">
          <input aria-label="Search by ticker or company name" className={inputCls} placeholder="Search ticker or company name (e.g. NVDA, Microsoft)…" value={q} onChange={(e) => setQ(e.target.value)} />
          {hits.length > 0 && (
            <ul className="absolute z-30 mt-1 w-full rounded border border-line bg-panel text-[12px] shadow-lg">
              {hits.map((h) => (
                <li key={h.symbol} className="flex items-center justify-between gap-2 border-b border-line px-2 py-1 last:border-0">
                  <button type="button" className="flex-1 truncate text-left hover:text-accent" onClick={() => open(h.symbol)}>
                    <b>{h.symbol}</b> <span className="text-muted">{h.name} · {h.exchange}{h.sector ? ` · ${h.sector}` : ""}</span>
                  </button>
                  <button type="button" className="text-[10px] text-accent hover:underline" onClick={() => scanNow(h.symbol)}>scan now</button>
                </li>
              ))}
            </ul>
          )}
        </div>
        {msg && <p className="mb-2 text-[11px] text-muted" role="status">{msg}</p>}
        <div className="grid grid-cols-2 gap-2 sm:grid-cols-3 lg:grid-cols-5 xl:grid-cols-10">
          <Field label="Sector"><select className={inputCls} value={f.sector} onChange={set("sector")}><option value="">All</option>{data.data?.sectors.map((s) => <option key={s}>{s}</option>)}</select></Field>
          <Field label="Market cap"><select className={inputCls} value={f.cap} onChange={set("cap")}>
            <option value="any">Any</option><option value="mega">Mega &gt;$200B</option><option value="large">Large $10–200B</option><option value="mid">Mid $2–10B</option><option value="small">Small $0.3–2B</option><option value="micro">Micro &lt;$300M</option></select></Field>
          <Field label="Min avg volume"><input className={inputCls} inputMode="numeric" placeholder="e.g. 1000000" value={f.minVol} onChange={set("minVol")} /></Field>
          <Field label="Volatility min %"><input className={inputCls} inputMode="numeric" value={f.volMin} onChange={set("volMin")} /></Field>
          <Field label="Volatility max %"><input className={inputCls} inputMode="numeric" value={f.volMax} onChange={set("volMax")} /></Field>
          <Field label="1M performance"><select className={inputCls} value={f.ret} onChange={set("ret")}><option value="">Any</option><option value="up">Positive</option><option value="up10">&gt; +10%</option><option value="down">Negative</option></select></Field>
          <Field label="Trend"><select className={inputCls} value={f.trend} onChange={set("trend")}><option value="">Any</option><option value="uptrend">Uptrend</option><option value="downtrend">Downtrend</option><option value="recovering">Recovering</option><option value="weakening">Weakening</option><option value="sideways">Sideways</option></select></Field>
          <Field label="RSI"><select className={inputCls} value={f.rsi} onChange={set("rsi")}><option value="">Any</option><option value="oversold">Oversold &lt;30</option><option value="neutral">40–60</option><option value="overbought">Overbought &gt;70</option></select></Field>
          <Field label="vs 200-day avg"><select className={inputCls} value={f.above200} onChange={set("above200")}><option value="">Any</option><option value="true">Above</option><option value="false">Below</option></select></Field>
          <Field label="Min RVOL"><input className={inputCls} inputMode="decimal" placeholder="e.g. 1.5" value={f.rvol} onChange={set("rvol")} /></Field>
        </div>
      </Panel>

      <Panel title={`Results${data.data ? ` · ${data.data.total.toLocaleString()}` : ""}`} right={<Freshness at={data.updatedAt} stale={data.stale} budgetS={600} />}>
        {data.error && !data.data && <ErrorBox error={data.error} onRetry={data.reload} />}
        {!data.data && !data.error && <LoadingBlock rows={8} />}
        {data.data && (data.data.items.length ? (
          <div className="overflow-x-auto">
            <table className="w-full min-w-[1100px] text-[12px]">
              <thead className="text-left text-[10px] uppercase tracking-wider text-muted">
                <tr>
                  <th className="py-1">Ticker</th><th>Name</th><th>Sector</th><th>Trend</th>
                  {COLS.map((c) => (
                    <th key={c.key} className={clsx(c.right && "text-right")}>
                      <button type="button" onClick={() => sortBy(c.key)} className={clsx("uppercase", sort === c.key ? "text-accent" : "hover:text-fg")}>
                        {c.label}{sort === c.key ? (desc ? " ↓" : " ↑") : ""}
                      </button>
                    </th>
                  ))}
                  <th />
                </tr>
              </thead>
              <tbody>
                {data.data.items.map((i) => (
                  <tr key={i.symbol} className="cursor-pointer border-t border-line hover:bg-panel2" onClick={() => open(i.symbol)}>
                    <td className="py-1 font-semibold">{i.symbol}</td>
                    <td className="max-w-[220px] truncate" title={i.industry ?? undefined}>{i.name ?? "—"}</td>
                    <td className="text-muted">{i.sector ?? "—"}</td>
                    <td>{i.trend}</td>
                    {COLS.map((c) => <td key={c.key} className="num text-right">{c.fmt(i)}</td>)}
                    <td className="whitespace-nowrap pl-2 text-[11px]">
                      <Link onClick={(e) => e.stopPropagation()} href={`/chart?s=${encodeURIComponent(i.symbol)}`} className="text-accent hover:underline">chart</Link>
                      {" · "}
                      <Link onClick={(e) => e.stopPropagation()} href={`/opportunities?symbol=${encodeURIComponent(i.symbol)}`} className="text-accent hover:underline">analysis</Link>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : (
          <Empty>
            No scanned stocks match. {cov && cov.scanned === 0 ? "The scanner has not scanned any stocks yet — it starts a few minutes after the backend starts and works through the universe in batches." : "Loosen the filters, or search a ticker above and use “scan now”."}
          </Empty>
        ))}
        <div className="mt-2 flex items-center gap-2 text-[10px] text-muted">
          <span>Universe: SEC NYSE/Nasdaq/Cboe listings · prices & technicals: Yahoo daily bars (delayed) · market cap = price × SEC-reported shares outstanding.</span>
          <Button variant="ghost" onClick={() => post("/scanner/universe/refresh", undefined, 120000).then(() => data.reload()).catch((e: Error) => setMsg(e.message))}>Refresh universe</Button>
        </div>
      </Panel>
    </div>
  );
}
