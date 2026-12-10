"use client";

import clsx from "clsx";
import { useSearchParams } from "next/navigation";
import { Suspense, useMemo, useState } from "react";
import CandleChart, { type BoxDef, type LineDef, type MarkerDef, type Overlay, type PriceLineDef } from "@/components/CandleChart";
import { ExplainButton } from "@/components/trading";
import { Button, Empty, ErrorBox, Freshness, inputCls, LoadingBlock, Panel, Pill, QualityBadge, Segmented } from "@/components/ui";
import type { Bar } from "@/lib/types";
import { fmtCompact, fmtPrice } from "@/lib/format";
import { useApi } from "@/lib/useApi";

type TF = "1m" | "5m" | "15m" | "1h" | "4h" | "1d" | "1w";
const TFS: { v: TF; l: string }[] = [{ v: "1m", l: "1m" }, { v: "5m", l: "5m" }, { v: "15m", l: "15m" }, { v: "1h", l: "1H" }, { v: "4h", l: "4H" }, { v: "1d", l: "D" }, { v: "1w", l: "W" }];
interface Obj { type?: string; kind?: string; label?: string | null; direction?: string; bias?: string; state?: string; t?: number; t1?: number; t2?: number; from_t?: number; price?: number; low?: number; high?: number; touches?: number; last_t?: number; mitigated?: boolean; explanation?: string; basis?: string; timeframe?: string; points?: { t: number; price: number }[] }
interface Resp {
  symbol: string; interval: string; source: string; quality: string; bars: Bar[]; price: number; atr: number;
  structure: { trend: string; explanation: string; swings: Obj[]; breaks: Obj[] };
  support_resistance: Obj[]; trendlines: Obj[];
  liquidity: { equal_levels: Obj[]; pools: Obj[]; sweeps: Obj[] };
  smc: { fair_value_gaps: Obj[]; order_blocks: Obj[]; premium_discount: (Obj & { range_high: number; range_low: number; equilibrium: number; zone: string; position: number }) | null };
  patterns: Obj[];
  volume: { available: boolean; reason?: string; vwap_kind?: string; vwap?: { t: number; value: number }[]; rvol_last?: number | null; spikes?: Obj[]; profile?: { low: number; high: number; volume: number }[]; poc?: number; value_area_high?: number; value_area_low?: number; explanation?: string };
  data_notes: string[];
}
const LAYERS = ["structure", "sr", "trendlines", "liquidity", "fvg", "orderblocks", "premium", "patterns", "vwap", "profile"] as const;
type Layer = (typeof LAYERS)[number];
const LAYER_LABEL: Record<Layer, string> = { structure: "Structure (HH/HL, BOS/CHOCH)", sr: "Support / resistance", trendlines: "Trendlines", liquidity: "Liquidity (est.)", fvg: "Fair value gaps", orderblocks: "Order blocks / breakers", premium: "Premium / discount", patterns: "Candle patterns", vwap: "VWAP", profile: "Volume profile (POC/VA)" };
const C = { up: "#22c55e", down: "#ef4444", acc: "#38bdf8", warn: "#f59e0b", sim: "#a78bfa", mut: "#94a3b8" };
const ts = (t?: number) => (t ? new Date(t * 1000).toISOString().slice(0, 16).replace("T", " ") + " UTC" : "—");

function ChartInner() {
  const params = useSearchParams();
  const [sym, setSym] = useState((params.get("s") ?? "NVDA").toUpperCase());
  const [input, setInput] = useState(sym);
  const [tf, setTf] = useState<TF>("1d");
  const [layers, setLayers] = useState<Set<Layer>>(new Set(["structure", "sr", "fvg", "orderblocks", "vwap", "liquidity"]));
  const r = useApi<Resp>(`/chart-analysis/${encodeURIComponent(sym)}?interval=${tf}&limit=${tf === "1w" ? 400 : 300}`, 120000, 90000);
  const d = r.data;
  const on = (l: Layer) => layers.has(l);
  const toggle = (l: Layer) => setLayers((s) => { const n = new Set(s); if (n.has(l)) n.delete(l); else n.add(l); return n; });

  const draw = useMemo(() => {
    const boxes: BoxDef[] = [], lines: LineDef[] = [], markers: MarkerDef[] = [], priceLines: PriceLineDef[] = [], overlays: Overlay[] = [];
    if (!d) return { boxes, lines, markers, priceLines, overlays };
    if (on("structure")) {
      for (const s of d.structure.swings) if (s.t && s.label) markers.push({ t: s.t, position: s.kind === "high" ? "aboveBar" : "belowBar", color: s.kind === "high" ? C.down : C.up, shape: "circle", text: s.label });
      for (const b of d.structure.breaks.slice(-8)) if (b.t && b.from_t && b.price) lines.push({ points: [{ t: b.from_t, price: b.price }, { t: b.t, price: b.price }], color: b.type === "CHOCH" ? C.warn : b.direction === "bullish" ? C.up : C.down, label: `${b.type} ${b.direction === "bullish" ? "↑" : "↓"}`, dashed: true });
    }
    if (on("sr")) for (const z of d.support_resistance) boxes.push({ t1: z.last_t ?? d.bars[0].t, low: z.low!, high: z.high!, color: z.type === "support" ? C.up : C.down, label: `${z.type} ×${z.touches}` });
    if (on("trendlines")) for (const t of d.trendlines) if (t.points) lines.push({ points: t.points, color: C.acc, label: t.type });
    if (on("liquidity")) {
      for (const p of d.liquidity.pools.slice(0, 4)) priceLines.push({ price: p.price!, color: C.sim, title: p.type === "buy_side_liquidity" ? "BSL (est.)" : "SSL (est.)", dashed: true });
      for (const e of d.liquidity.equal_levels.slice(-4)) if (e.t1 && e.t2) lines.push({ points: [{ t: e.t1, price: e.price! }, { t: e.t2, price: e.price! }], color: C.sim, label: e.type === "equal_highs" ? "EQH" : "EQL" });
      for (const s of d.liquidity.sweeps.slice(-6)) if (s.t) markers.push({ t: s.t, position: s.type === "buy_side_sweep" ? "aboveBar" : "belowBar", color: C.sim, shape: "square", text: "sweep" });
    }
    if (on("fvg")) for (const g of d.smc.fair_value_gaps) boxes.push({ t1: g.t!, low: g.low!, high: g.high!, color: g.direction === "bullish" ? C.up : C.down, label: `FVG${g.state === "mitigated" ? " (mit.)" : ""}` });
    if (on("orderblocks")) for (const o of d.smc.order_blocks) boxes.push({ t1: o.t!, low: o.low!, high: o.high!, color: o.type === "breaker_block" ? C.warn : o.direction === "bullish" ? C.acc : C.sim, label: `${o.type === "breaker_block" ? "Breaker" : "OB"} ${o.direction === "bullish" ? "↑" : "↓"}` });
    if (on("premium") && d.smc.premium_discount) {
      const p = d.smc.premium_discount;
      priceLines.push({ price: p.equilibrium, color: C.mut, title: "EQ 50%", dashed: true }, { price: p.range_high, color: C.down, title: "Range high" }, { price: p.range_low, color: C.up, title: "Range low" });
    }
    if (on("patterns")) for (const p of d.patterns.slice(-15)) if (p.t) markers.push({ t: p.t, position: p.bias === "bearish" ? "aboveBar" : "belowBar", color: p.bias === "bullish" ? C.up : p.bias === "bearish" ? C.down : C.mut, shape: p.bias === "bullish" ? "arrowUp" : p.bias === "bearish" ? "arrowDown" : "circle", text: p.type?.replaceAll("_", " ") });
    if (on("vwap") && d.volume.available && d.volume.vwap) {
      const m = new Map(d.volume.vwap.map((x) => [x.t, x.value]));
      overlays.push({ name: "VWAP", color: C.warn, values: d.bars.map((b) => m.get(b.t) ?? null) });
    }
    if (on("profile") && d.volume.available && d.volume.poc) {
      priceLines.push({ price: d.volume.poc, color: C.warn, title: "POC" }, { price: d.volume.value_area_high!, color: C.mut, title: "VAH", dashed: true }, { price: d.volume.value_area_low!, color: C.mut, title: "VAL", dashed: true });
    }
    return { boxes, lines, markers, priceLines, overlays };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [d, layers]);

  const objects: { group: string; topic: string; o: Obj }[] = d ? [
    ...d.structure.breaks.map((o) => ({ group: o.type ?? "BOS", topic: (o.type ?? "bos").toLowerCase(), o })),
    ...d.support_resistance.map((o) => ({ group: o.type ?? "zone", topic: "liquidity", o })),
    ...d.trendlines.map((o) => ({ group: "trendline", topic: "hh_hl", o })),
    ...d.liquidity.pools.map((o) => ({ group: o.type ?? "pool", topic: "liquidity", o })),
    ...d.liquidity.equal_levels.map((o) => ({ group: o.type ?? "equal", topic: "liquidity", o })),
    ...d.liquidity.sweeps.map((o) => ({ group: o.type ?? "sweep", topic: "liquidity", o })),
    ...d.smc.fair_value_gaps.map((o) => ({ group: "fair value gap", topic: "fvg", o })),
    ...d.smc.order_blocks.map((o) => ({ group: o.type ?? "order block", topic: o.type === "breaker_block" ? "breaker" : "order_block", o })),
    ...d.patterns.map((o) => ({ group: o.type ?? "pattern", topic: "candlestick", o })),
    ...(d.volume.spikes ?? []).map((o) => ({ group: "volume spike", topic: "rvol", o })),
  ] : [];
  const [filter, setFilter] = useState("");

  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h1 className="text-sm font-semibold uppercase tracking-[0.2em] text-muted">Advanced Chart Analysis</h1>
        <form className="flex flex-wrap items-center gap-2" onSubmit={(e) => { e.preventDefault(); if (input.trim()) setSym(input.trim().toUpperCase()); }}>
          <input aria-label="Ticker" className={clsx(inputCls, "w-28")} value={input} onChange={(e) => setInput(e.target.value)} />
          <Button type="submit" variant="primary">Load</Button>
          <Segmented value={tf} options={TFS} onChange={setTf} label="Timeframe" />
        </form>
      </div>

      <Panel title={<>{sym} · {TFS.find((x) => x.v === tf)?.l} {d && <QualityBadge q={d.quality} />}</>} right={<Freshness at={r.updatedAt} stale={r.stale} budgetS={300} />}>
        <div className="mb-2 flex flex-wrap gap-1">
          {LAYERS.map((l) => (
            <button key={l} type="button" aria-pressed={on(l)} onClick={() => toggle(l)}
              className={clsx("rounded border px-2 py-0.5 text-[11px]", on(l) ? "border-accent bg-accent/10 text-accent" : "border-line text-muted hover:text-fg")}>
              {LAYER_LABEL[l]}
            </button>
          ))}
        </div>
        {r.error && !d && <ErrorBox error={r.error} onRetry={r.reload} />}
        {!d && !r.error && <LoadingBlock rows={10} />}
        {d && (
          <>
            <CandleChart bars={d.bars} height={480} overlays={draw.overlays} boxes={draw.boxes} lines={draw.lines} markers={draw.markers} priceLines={draw.priceLines} />
            <p className="mt-1 text-[10px] text-muted">Scroll / pinch to zoom, drag to pan. Source: {d.source} ({d.quality}). {d.bars.length} bars.</p>
          </>
        )}
      </Panel>

      {d && (
        <div className="grid grid-cols-1 gap-3 lg:grid-cols-3">
          <Panel title={<>Market structure <ExplainButton topic="hh_hl" /></>}>
            <p className="text-[12px]"><b className={clsx(d.structure.trend === "bullish" ? "text-up" : d.structure.trend === "bearish" ? "text-down" : "text-warn")}>{d.structure.trend}</b> — {d.structure.explanation}</p>
            {d.smc.premium_discount && <p className="mt-2 text-[12px]">{d.smc.premium_discount.explanation} <ExplainButton topic="premium_discount" /></p>}
            <p className="mt-2 text-[11px] text-muted">ATR {fmtPrice(d.atr)} · last price {fmtPrice(d.price)}</p>
          </Panel>
          <Panel title={<>Volume <ExplainButton topic="volume_profile" /></>}>
            {d.volume.available ? (
              <div className="text-[12px]">
                <p>POC <b className="num">{fmtPrice(d.volume.poc)}</b> · value area <span className="num">{fmtPrice(d.volume.value_area_low)}–{fmtPrice(d.volume.value_area_high)}</span></p>
                <p>RVOL (last bar) <b className="num">{d.volume.rvol_last?.toFixed(2) ?? "—"}</b> <ExplainButton topic="rvol" /> · {d.volume.vwap_kind} <ExplainButton topic="vwap" /></p>
                <div className="mt-2 space-y-px">
                  {[...(d.volume.profile ?? [])].reverse().map((b, i, arr) => {
                    const max = Math.max(...arr.map((x) => x.volume)) || 1;
                    return (
                      <div key={i} className="flex items-center gap-1 text-[9px]">
                        <span className="num w-14 shrink-0 text-right text-muted">{fmtPrice(b.low)}</span>
                        <div className="h-1.5 rounded-sm bg-warn/60" style={{ width: `${(b.volume / max) * 100}%` }} title={fmtCompact(b.volume)} />
                      </div>
                    );
                  })}
                </div>
                <p className="mt-1 text-[10px] text-muted">{d.volume.explanation}</p>
              </div>
            ) : <Empty>{d.volume.reason}</Empty>}
          </Panel>
          <Panel title="Data notes">
            <ul className="list-disc space-y-1 pl-4 text-[11px] text-muted">{d.data_notes.map((n) => <li key={n}>{n}</li>)}</ul>
            <p className="mt-2 text-[11px]"><Pill tone="accent">observed</Pill> seen directly in the bars · <Pill tone="sim">estimated</Pill> inferred from price structure</p>
          </Panel>
        </div>
      )}

      {d && (
        <Panel title={`Detected objects · ${objects.length}`} right={<input aria-label="Filter objects" className={clsx(inputCls, "w-40")} placeholder="filter…" value={filter} onChange={(e) => setFilter(e.target.value)} />}>
          <div className="max-h-[480px] overflow-auto">
            <table className="w-full min-w-[860px] text-[12px]">
              <thead className="sticky top-0 bg-panel text-left text-[10px] uppercase tracking-wider text-muted">
                <tr><th className="py-1">Object</th><th className="text-right">Price / zone</th><th>TF</th><th>Time</th><th>Basis</th><th>Explanation</th><th /></tr>
              </thead>
              <tbody>
                {objects.filter((x) => !filter || `${x.group} ${x.o.direction ?? ""} ${x.o.explanation ?? ""}`.toLowerCase().includes(filter.toLowerCase())).reverse().map((x, i) => (
                  <tr key={i} className="border-t border-line align-top">
                    <td className="py-1 pr-2 font-medium">{x.group.replaceAll("_", " ")}{x.o.direction ? ` · ${x.o.direction}` : ""}{x.o.bias ? ` · ${x.o.bias}` : ""}{x.o.state ? ` · ${x.o.state}` : ""}</td>
                    <td className="num pr-2 text-right">{x.o.low !== undefined ? `${fmtPrice(x.o.low)}–${fmtPrice(x.o.high)}` : fmtPrice(x.o.price)}</td>
                    <td className="pr-2">{x.o.timeframe}</td>
                    <td className="whitespace-nowrap pr-2 text-[11px] text-muted">{ts(x.o.t ?? x.o.t2 ?? x.o.points?.[0]?.t)}</td>
                    <td className="pr-2"><Pill tone={x.o.basis === "estimated" ? "sim" : "accent"}>{x.o.basis}</Pill></td>
                    <td className="text-[11px]">{x.o.explanation}</td>
                    <td className="pl-1"><ExplainButton topic={x.topic} /></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </Panel>
      )}
    </div>
  );
}

export default function ChartPage() {
  return <Suspense fallback={<LoadingBlock />}><ChartInner /></Suspense>;
}
