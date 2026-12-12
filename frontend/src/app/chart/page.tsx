"use client";

import clsx from "clsx";
import { useSearchParams } from "next/navigation";
import { Suspense, useMemo, useState } from "react";
import CandleChart, { type BoxDef, type LineDef, type MarkerDef, type Overlay, type PriceLineDef } from "@/components/CandleChart";
import { InterpretationBox, PatternTable } from "@/components/intel";
import { ExplainButton } from "@/components/trading";
import { Button, Empty, ErrorBox, Freshness, inputCls, LoadingBlock, Panel, Pill, QualityBadge, Segmented } from "@/components/ui";
import type { Bar } from "@/lib/types";
import { fmtCompact, fmtPrice } from "@/lib/format";
import type { Interpretation, LiquidityMap, LiqTarget, LiqZone, PatternItem } from "@/lib/intelTypes";
import { useApi } from "@/lib/useApi";

type TF = "1m" | "5m" | "15m" | "1h" | "4h" | "1d" | "1w";
const TFS: { v: TF; l: string }[] = [{ v: "1m", l: "1m" }, { v: "5m", l: "5m" }, { v: "15m", l: "15m" }, { v: "1h", l: "1H" }, { v: "4h", l: "4H" }, { v: "1d", l: "D" }, { v: "1w", l: "W" }];
interface Obj { type?: string; kind?: string; label?: string | null; direction?: string; bias?: string; state?: string; t?: number; t1?: number; t2?: number; from_t?: number; price?: number; low?: number; high?: number; touches?: number; last_t?: number; mitigated?: boolean; explanation?: string; basis?: string; timeframe?: string; points?: { t: number; price: number }[] }
interface Resp {
  symbol: string; interval: string; source: string; quality: string; bars: Bar[]; price: number; atr: number;
  structure: { trend: string; explanation: string; swings: Obj[]; breaks: Obj[] };
  support_resistance: Obj[]; trendlines: Obj[];
  liquidity: LiquidityMap;
  smc: { fair_value_gaps: Obj[]; order_blocks: Obj[]; premium_discount: (Obj & { range_high: number; range_low: number; equilibrium: number; zone: string; position: number }) | null };
  patterns: PatternItem[];
  pattern_analysis?: { interpretation: Interpretation; warnings: string[]; notes: string[] };
  volume: { available: boolean; reason?: string; vwap_kind?: string; vwap?: { t: number; value: number }[]; rvol_last?: number | null; spikes?: Obj[]; profile?: { low: number; high: number; volume: number }[]; poc?: number; value_area_high?: number; value_area_low?: number; explanation?: string };
  data_notes: string[];
}
const LAYERS = ["structure", "sr", "trendlines", "liquidity", "fvg", "orderblocks", "premium", "patterns", "vwap", "profile"] as const;
type Layer = (typeof LAYERS)[number];
const LAYER_LABEL: Record<Layer, string> = { structure: "Structure (HH/HL, BOS/CHOCH)", sr: "Support / resistance", trendlines: "Trendlines", liquidity: "Liquidity (est.)", fvg: "Fair value gaps", orderblocks: "Order blocks / breakers", premium: "Premium / discount", patterns: "Patterns", vwap: "VWAP", profile: "Volume profile (POC/VA)" };
const LIQ_LAYERS = ["swing_high", "swing_low", "equal_highs", "equal_lows", "pdh", "pdl", "pwh", "pwl", "stop_cluster"] as const;
const LIQ_SHORT: Record<string, string> = { swing_high: "Swing highs", swing_low: "Swing lows", equal_highs: "Equal highs", equal_lows: "Equal lows", pdh: "PDH", pdl: "PDL", pwh: "PWH", pwl: "PWL", stop_cluster: "Stop clusters" };
const LIQ_TOPIC: Record<string, string> = { swing_high: "buy_side_liquidity", swing_low: "sell_side_liquidity", equal_highs: "equal_highs", equal_lows: "equal_highs", pdh: "pdh_pdl", pdl: "pdh_pdl", pwh: "pwh_pwl", pwl: "pwh_pwl", stop_cluster: "stop_cluster" };

/** Buy-side (above highs) teal, sell-side (below lows) orange; swept/broken muted; weak "potential" levels dashed. */
function zoneStyle(z: LiqZone): { color: string; dashed: boolean; opacity: number; tag: string } {
  if (z.status !== "untapped") return { color: "#94a3b8", dashed: true, opacity: 0.05, tag: z.status };
  const color = z.side === "buy" ? "#2dd4bf" : "#fb923c";
  return z.strength >= 50 ? { color, dashed: false, opacity: 0.12, tag: "confirmed" } : { color, dashed: true, opacity: 0.06, tag: "potential" };
}
const C = { up: "#22c55e", down: "#ef4444", acc: "#38bdf8", warn: "#f59e0b", sim: "#a78bfa", mut: "#94a3b8" };
const ts = (t?: number) => (t ? new Date(t * 1000).toISOString().slice(0, 16).replace("T", " ") + " UTC" : "—");

function ChartInner() {
  const params = useSearchParams();
  const [sym, setSym] = useState((params.get("s") ?? "NVDA").toUpperCase());
  const [input, setInput] = useState(sym);
  const [tf, setTf] = useState<TF>("1d");
  const [layers, setLayers] = useState<Set<Layer>>(new Set(["structure", "sr", "liquidity", "patterns"]));
  const [liqOn, setLiqOn] = useState<Set<string>>(new Set(LIQ_LAYERS));
  const [showSwept, setShowSwept] = useState(false);
  const [liqAll, setLiqAll] = useState(false);
  const [selPattern, setSelPattern] = useState<string | null>(null);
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
      const vis = d.liquidity.zones.filter((z) => liqOn.has(z.layer) && (showSwept || z.status === "untapped"))
        .sort((a, b) => b.strength - a.strength).slice(0, liqAll ? undefined : 10);
      for (const z of vis) {
        const st = zoneStyle(z);
        boxes.push({ t1: z.t, t2: z.swept_t ?? undefined, low: z.low, high: z.high, color: st.color, dashed: st.dashed, opacity: st.opacity, labelRight: true,
          label: `${z.side === "buy" ? "BSL" : "SSL"} · ${LIQ_SHORT[z.layer] ?? z.layer} · ${z.strength}${z.status !== "untapped" ? ` · ${z.status}` : ""}` });
      }
      for (const s of (d.liquidity.sweeps ?? []).slice(-6)) if (s.t) markers.push({ t: s.t, position: s.type === "buy_side_sweep" ? "aboveBar" : "belowBar", color: C.sim, shape: "square", text: "sweep" });
    }
    if (on("fvg")) for (const g of d.smc.fair_value_gaps) boxes.push({ t1: g.t!, low: g.low!, high: g.high!, color: g.direction === "bullish" ? C.up : C.down, label: `FVG${g.state === "mitigated" ? " (mit.)" : ""}` });
    if (on("orderblocks")) for (const o of d.smc.order_blocks) boxes.push({ t1: o.t!, low: o.low!, high: o.high!, color: o.type === "breaker_block" ? C.warn : o.direction === "bullish" ? C.acc : C.sim, label: `${o.type === "breaker_block" ? "Breaker" : "OB"} ${o.direction === "bullish" ? "↑" : "↓"}` });
    if (on("premium") && d.smc.premium_discount) {
      const p = d.smc.premium_discount;
      priceLines.push({ price: p.equilibrium, color: C.mut, title: "EQ 50%", dashed: true }, { price: p.range_high, color: C.down, title: "Range high" }, { price: p.range_low, color: C.up, title: "Range low" });
    }
    if (on("patterns")) {
      const topChart = new Set(d.patterns.filter((p) => p.category === "chart" && p.status !== "failed" && p.status !== "objective_reached")
        .sort((a, b) => b.confidence - a.confidence).slice(0, 2).map((p) => p.id));
      for (const p of d.patterns) {
        const col = p.bias === "bullish" ? C.up : p.bias === "bearish" ? C.down : C.mut;
        if (p.category === "candlestick") {
          markers.push({ t: p.t, position: p.bias === "bearish" ? "aboveBar" : "belowBar", color: col, shape: p.bias === "bullish" ? "arrowUp" : p.bias === "bearish" ? "arrowDown" : "circle", text: p.name });
        } else if (p.category === "chart" && (selPattern === null ? topChart.has(p.id) : selPattern === p.id)) {
          const t0 = p.t_start ?? p.t;
          for (const lv of p.levels.slice(0, 3)) lines.push({ points: [{ t: t0, price: lv.price }, { t: p.t, price: lv.price }], color: col, label: `${p.name}: ${lv.label}`, dashed: p.status !== "confirmed" });
        } else if (p.category === "structure" && selPattern === p.id) {
          for (const lv of p.levels.slice(0, 2)) priceLines.push({ price: lv.price, color: col, title: `${p.name}: ${lv.label}`, dashed: true });
        }
      }
    }
    if (on("vwap") && d.volume.available && d.volume.vwap) {
      const m = new Map(d.volume.vwap.map((x) => [x.t, x.value]));
      overlays.push({ name: "VWAP", color: C.warn, values: d.bars.map((b) => m.get(b.t) ?? null) });
    }
    if (on("profile") && d.volume.available && d.volume.poc) {
      priceLines.push({ price: d.volume.poc, color: C.warn, title: "POC" }, { price: d.volume.value_area_high!, color: C.mut, title: "VAH", dashed: true }, { price: d.volume.value_area_low!, color: C.mut, title: "VAL", dashed: true });
    }
    return { boxes, lines, markers, priceLines, overlays };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [d, layers, liqOn, showSwept, liqAll, selPattern]);

  const objects: { group: string; topic: string; o: Obj }[] = d ? [
    ...d.structure.breaks.map((o) => ({ group: o.type ?? "BOS", topic: (o.type ?? "bos").toLowerCase(), o })),
    ...d.support_resistance.map((o) => ({ group: o.type ?? "zone", topic: "liquidity", o })),
    ...d.trendlines.map((o) => ({ group: "trendline", topic: "hh_hl", o })),
    ...(d.liquidity.sweeps ?? []).map((o) => ({ group: "liquidity sweep", topic: "liquidity_sweep", o: o as Obj })),
    ...d.smc.fair_value_gaps.map((o) => ({ group: "fair value gap", topic: "fvg", o })),
    ...d.smc.order_blocks.map((o) => ({ group: o.type ?? "order block", topic: o.type === "breaker_block" ? "breaker" : "order_block", o })),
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
        {on("liquidity") && (
          <div className="mb-2 flex flex-wrap items-center gap-1 text-[11px]" aria-label="Liquidity layers">
            <span className="text-muted">Liquidity layers:</span>
            {LIQ_LAYERS.map((l) => (
              <button key={l} type="button" aria-pressed={liqOn.has(l)} onClick={() => setLiqOn((s) => { const n = new Set(s); if (n.has(l)) n.delete(l); else n.add(l); return n; })}
                className={clsx("rounded border px-1.5 py-px text-[10px]", liqOn.has(l) ? "border-sim bg-sim/10 text-sim" : "border-line text-muted hover:text-fg")}>{LIQ_SHORT[l]}</button>
            ))}
            <label className="ml-2 flex items-center gap-1 text-muted"><input type="checkbox" checked={showSwept} onChange={(e) => setShowSwept(e.target.checked)} /> show swept / broken</label>
            <label className="flex items-center gap-1 text-muted" title="By default only the 10 strongest zones are drawn"><input type="checkbox" checked={liqAll} onChange={(e) => setLiqAll(e.target.checked)} /> all zones</label>
            <span className="ml-2 text-[10px] text-muted">
              <span className="text-[#2dd4bf]">■ buy-side</span> · <span className="text-[#fb923c]">■ sell-side</span> · solid = confirmed (strength ≥ 50) · dashed = potential · grey = swept/broken
            </span>
          </div>
        )}
        {r.error && !d && <ErrorBox error={r.error} onRetry={r.reload} />}
        {!d && !r.error && <LoadingBlock rows={10} />}
        {d && (
          <>
            <CandleChart bars={d.bars} height={480} overlays={draw.overlays} boxes={draw.boxes} lines={draw.lines} markers={draw.markers} priceLines={draw.priceLines}
              patternBias={d.pattern_analysis?.interpretation.label.includes("bullish") ? "bullish" : d.pattern_analysis?.interpretation.label.includes("bearish") ? "bearish" : null} />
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
        <Panel title={<>Pattern analysis · {d.patterns.length} <ExplainButton topic="chart_pattern" /></>} id="pattern-analysis"
          right={selPattern && <Button variant="ghost" onClick={() => setSelPattern(null)}>Show all on chart</Button>}>
          <InterpretationBox it={d.pattern_analysis?.interpretation} />
          {(d.pattern_analysis?.warnings ?? []).map((w) => <p key={w} className="mt-1 text-[11px] text-warn" role="status">⚠ {w}</p>)}
          <div className="mt-2"><PatternTable items={d.patterns} selected={selPattern} onSelect={(p) => setSelPattern(p.id === selPattern ? null : p.id)} /></div>
          <p className="mt-1 text-[10px] text-muted">By default the two strongest active chart patterns are drawn; click a row to draw that pattern instead. Confidence is a fit-quality score from validated rules on the bars shown, not a probability. {(d.pattern_analysis?.notes ?? []).join(" ")}</p>
        </Panel>
      )}

      {d && <LiquidityPanel m={d.liquidity} />}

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

function TargetRow({ label, t }: { label: string; t: LiqTarget | null }) {
  if (!t) return <tr className="border-t border-line"><td className="py-1 text-muted">{label}</td><td colSpan={4} className="text-muted">none untapped</td></tr>;
  return (
    <tr className="border-t border-line">
      <td className="py-1 text-muted">{label}</td>
      <td className="font-semibold">{t.label} <span className={t.side === "buy" ? "text-[#2dd4bf]" : "text-[#fb923c]"}>{t.side === "buy" ? "BSL" : "SSL"}</span></td>
      <td className="num text-right">{fmtPrice(t.level)}</td>
      <td className="num text-right">{t.distance_atr > 0 ? "+" : ""}{t.distance_atr.toFixed(1)} ATR ({(t.distance_pct * 100).toFixed(1)}%)</td>
      <td className="num text-right">{t.strength}</td>
    </tr>
  );
}

function LiquidityPanel({ m }: { m: LiquidityMap }) {
  const [showAll, setShowAll] = useState(false);
  const zones = [...m.zones].sort((a, b) => (a.status === "untapped" ? 0 : 1) - (b.status === "untapped" ? 0 : 1) || b.strength - a.strength);
  return (
    <div className="grid grid-cols-1 gap-3 lg:grid-cols-3">
      <Panel title={<>Where is the price most likely to seek liquidity? <ExplainButton topic="liquidity_target" /></>} id="liquidity-targets">
        <table className="w-full text-[11px]" data-testid="liquidity-targets">
          <tbody>
            <TargetRow label="Primary" t={m.targets.primary} />
            <TargetRow label="Best above" t={m.targets.best_above} />
            <TargetRow label="Best below" t={m.targets.best_below} />
            <TargetRow label="Nearest above" t={m.targets.nearest_above} />
            <TargetRow label="Nearest below" t={m.targets.nearest_below} />
          </tbody>
        </table>
        <ul className="mt-2 list-disc pl-4 text-[11px]">{m.targets.reasons.map((r) => <li key={r}>{r}</li>)}</ul>
        <p className="mt-1 text-[10px] text-muted">{m.targets.why_it_matters} {m.targets.method}</p>
        <p className="mt-1 rounded border border-sim/40 bg-sim/5 p-1.5 text-[10px] text-sim">{m.note}</p>
      </Panel>
      <Panel title={`Liquidity zones · ${m.zones.length}`} className="lg:col-span-2" right={<Button variant="ghost" onClick={() => setShowAll((s) => !s)}>{showAll ? "Top 12" : "Show all"}</Button>}>
        {m.warnings.map((w) => <p key={w} className="mb-1 text-[11px] text-warn" role="status">⚠ {w}</p>)}
        <div className="max-h-[420px] overflow-auto">
          <table className="w-full min-w-[760px] text-[11px]" data-testid="liquidity-zones">
            <thead className="sticky top-0 bg-panel text-left text-[10px] uppercase tracking-wider text-muted"><tr><th className="py-1">Zone</th><th>Side</th><th className="text-right">Price range</th><th className="text-right">Strength</th><th>TF</th><th>Status</th><th>Explanation</th></tr></thead>
            <tbody>
              {(showAll ? zones : zones.slice(0, 12)).map((z) => {
                const st = zoneStyle(z);
                return (
                  <tr key={z.id} className="border-t border-line align-top">
                    <td className="py-1 font-medium">{z.label} <ExplainButton topic={LIQ_TOPIC[z.layer] ?? "liquidity"} context={z.explanation} title={z.label} /></td>
                    <td style={{ color: st.color }}>{z.side === "buy" ? "buy-side" : "sell-side"}</td>
                    <td className="num text-right">{fmtPrice(z.low)}–{fmtPrice(z.high)}</td>
                    <td className="num text-right">{z.strength}</td>
                    <td>{z.timeframe}</td>
                    <td><Pill tone={z.status === "untapped" ? (st.tag === "confirmed" ? "accent" : "muted") : z.status === "swept" ? "warn" : "down"}>{z.status === "untapped" ? st.tag : z.status}</Pill>{z.swept_t && <div className="text-[10px] text-muted">{ts(z.swept_t)}</div>}</td>
                    <td className="max-w-[340px] text-[10px]">{z.explanation}{z.confluence.length > 0 && <div className="text-muted">Confluence: {z.confluence.join(", ")}</div>}<div className="text-muted">basis: {z.basis} (from price, not order-book data)</div></td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      </Panel>
    </div>
  );
}

export default function ChartPage() {
  return <Suspense fallback={<LoadingBlock />}><ChartInner /></Suspense>;
}
