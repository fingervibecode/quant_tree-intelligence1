"use client";

import clsx from "clsx";
import { useEffect, useMemo, useRef, useState } from "react";
import type { Bar } from "@/lib/types";
import { useSettings } from "@/lib/settings";
import { divergences, readRsi, rsi as rsiCalc } from "@/lib/rsi";

export interface Overlay { name: string; values: (number | null)[]; color: string }
export interface PriceLineDef { price: number; color: string; title: string; dashed?: boolean }
export interface MarkerDef { t: number; position: "aboveBar" | "belowBar"; color: string; shape: "arrowUp" | "arrowDown" | "circle" | "square"; text?: string }
/** Rectangle from t1 to t2 (or to the right edge) between low and high. */
export interface BoxDef { t1: number; t2?: number; low: number; high: number; color: string; label?: string; opacity?: number; dashed?: boolean; labelRight?: boolean }
export interface LineDef { points: { t: number; price: number }[]; color: string; label?: string; dashed?: boolean }

// Stable empty defaults: a fresh [] per render would re-create the chart on every render.
const NO_OVERLAYS: Overlay[] = [];
const NO_LINES: PriceLineDef[] = [];
const NO_MARKERS: MarkerDef[] = [];
const NO_BOXES: BoxDef[] = [];
const NO_TLINES: LineDef[] = [];

function cssVar(name: string): string {
  if (typeof window === "undefined") return "#888";
  return getComputedStyle(document.documentElement).getPropertyValue(name).trim() || "#888";
}

interface Geo {
  boxes: { x: number; y: number; w: number; h: number; color: string; label?: string; opacity?: number; dashed?: boolean; labelRight?: boolean }[];
  lines: { d: string; color: string; label?: string; x: number; y: number; dashed?: boolean }[];
}

/**
 * Candlesticks + volume (lightweight-charts; wheel/drag to zoom & scroll), optional indicator overlays, horizontal
 * price lines, markers, and an SVG layer for zones (boxes) and trendlines that follows zoom/scroll.
 */
export default function CandleChart({
  bars, overlays = NO_OVERLAYS, height = 360, priceLines = NO_LINES, markers = NO_MARKERS, boxes = NO_BOXES, lines = NO_TLINES,
  showRsi = true, patternBias = null,
}: {
  bars: Bar[]; overlays?: Overlay[]; height?: number; priceLines?: PriceLineDef[]; markers?: MarkerDef[];
  boxes?: BoxDef[]; lines?: LineDef[];
  /** RSI panel under the chart, synced to its zoom/scroll. */
  showRsi?: boolean;
  /** Chart-pattern reading, used to say whether RSI confirms or contradicts it. */
  patternBias?: "bullish" | "bearish" | null;
}) {
  const ref = useRef<HTMLDivElement>(null);
  const rsiRef = useRef<HTMLDivElement>(null);
  const { settings } = useSettings();
  const [geo, setGeo] = useState<Geo>({ boxes: [], lines: [] });
  const [rsiOn, setRsiOn] = useState(showRsi);
  const [period, setPeriod] = useState(14);
  const rsiH = 120;
  const rsiData = useMemo(() => {
    if (!rsiOn || bars.length < period + 2) return null;
    const r = rsiCalc(bars.map((b) => b.c), period);
    const t = bars.map((b) => b.t);
    const divs = divergences(t, bars.map((b) => b.h), bars.map((b) => b.l), r);
    const step = bars.length > 1 ? bars[bars.length - 1].t - bars[bars.length - 2].t : 86400;
    return { r, divs, reading: readRsi(r, divs, patternBias, t[t.length - 1], step) };
  }, [bars, period, rsiOn, patternBias]);

  useEffect(() => {
    if (!ref.current || !bars.length) return;
    let disposed = false;
    let cleanup = () => {};
    import("lightweight-charts").then(({ createChart, CrosshairMode, LineStyle }) => {
      if (disposed || !ref.current) return;
      const el = ref.current;
      const fg = cssVar("--muted");
      const line = cssVar("--line");
      const chart = createChart(el, {
        height,
        width: el.clientWidth,
        layout: { background: { color: "transparent" }, textColor: fg, fontSize: 11 },
        grid: { vertLines: { color: line }, horzLines: { color: line } },
        rightPriceScale: { borderColor: line },
        timeScale: { borderColor: line, timeVisible: true, secondsVisible: false },
        crosshair: { mode: CrosshairMode.Normal },
      });
      const up = cssVar("--up");
      const down = cssVar("--down");
      const cs = chart.addCandlestickSeries({ upColor: up, downColor: down, borderUpColor: up, borderDownColor: down, wickUpColor: up, wickDownColor: down });
      // lightweight-charts expects UTCTimestamp seconds
      cs.setData(bars.map((b) => ({ time: b.t as never, open: b.o, high: b.h, low: b.l, close: b.c })));
      const vs = chart.addHistogramSeries({ priceFormat: { type: "volume" }, priceScaleId: "vol" });
      chart.priceScale("vol").applyOptions({ scaleMargins: { top: 0.8, bottom: 0 } });
      vs.setData(bars.map((b) => ({ time: b.t as never, value: b.v, color: b.c >= b.o ? `${up}55` : `${down}55` })));
      for (const o of overlays) {
        const ls = chart.addLineSeries({ color: o.color, lineWidth: 1, priceLineVisible: false, lastValueVisible: false, title: o.name });
        ls.setData(bars.flatMap((b, i) => (o.values[i] === null || o.values[i] === undefined ? [] : [{ time: b.t as never, value: o.values[i] as number }])));
      }
      for (const p of priceLines) {
        cs.createPriceLine({ price: p.price, color: p.color, lineWidth: 1, lineStyle: p.dashed ? LineStyle.Dashed : LineStyle.Solid, axisLabelVisible: true, title: p.title });
      }
      if (markers.length) {
        const valid = new Set(bars.map((b) => b.t));
        cs.setMarkers(markers.filter((m) => valid.has(m.t)).sort((a, b) => a.t - b.t)
          .map((m) => ({ time: m.t as never, position: m.position, color: m.color, shape: m.shape, text: m.text })));
      }
      chart.timeScale().fitContent();

      const lastT = bars[bars.length - 1].t;
      const xOf = (t: number): number | null => {
        let best = bars[0].t; // snap to the last bar at or before t
        for (const b of bars) {
          if (b.t <= t) best = b.t;
          else break;
        }
        const x = chart.timeScale().timeToCoordinate(best as never);
        return x === null ? null : Number(x);
      };
      const redraw = () => {
        if (disposed) return;
        const width = el.clientWidth;
        const g: Geo = { boxes: [], lines: [] };
        for (const bx of boxes) {
          const x1 = xOf(bx.t1) ?? 0;
          const x2 = bx.t2 ? (xOf(bx.t2) ?? width) : width - 60;
          const y1 = cs.priceToCoordinate(bx.high);
          const y2 = cs.priceToCoordinate(bx.low);
          if (y1 === null || y2 === null) continue;
          g.boxes.push({ x: Math.min(x1, x2), y: Math.min(y1, y2), w: Math.max(2, Math.abs(x2 - x1)), h: Math.max(1, Math.abs(y2 - y1)), color: bx.color, label: bx.label, opacity: bx.opacity, dashed: bx.dashed, labelRight: bx.labelRight });
        }
        // right-edge zone labels: drop any label that would overlap one already placed (zones stay drawn)
        const placed: number[] = [];
        for (const b of g.boxes) {
          if (!b.labelRight || !b.label) continue;
          if (placed.some((y) => Math.abs(y - b.y) < 11)) b.label = undefined;
          else placed.push(b.y);
        }
        for (const ln of lines) {
          const pts = ln.points.map((p) => ({ x: xOf(Math.min(p.t, lastT)), y: cs.priceToCoordinate(p.price) }));
          if (pts.some((p) => p.x === null || p.y === null)) continue;
          g.lines.push({ d: pts.map((p, i) => `${i ? "L" : "M"}${p.x},${p.y}`).join(" "), color: ln.color, label: ln.label, x: pts[0].x as number, y: pts[0].y as number, dashed: ln.dashed });
        }
        setGeo(g);
      };
      // RSI panel: a second chart below, its visible range kept identical to the price chart
      let rchart: ReturnType<typeof createChart> | null = null;
      if (rsiData && rsiRef.current) {
        rchart = createChart(rsiRef.current, {
          height: rsiH, width: el.clientWidth,
          layout: { background: { color: "transparent" }, textColor: fg, fontSize: 10 },
          grid: { vertLines: { color: line }, horzLines: { color: line } },
          rightPriceScale: { borderColor: line, minimumWidth: chart.priceScale("right").width() },
          timeScale: { borderColor: line, timeVisible: true, secondsVisible: false, visible: false },
          crosshair: { mode: CrosshairMode.Normal },
          handleScroll: false, handleScale: false,
        });
        const rs = rchart.addLineSeries({ color: cssVar("--accent"), lineWidth: 1, priceLineVisible: false, title: `RSI ${period}` });
        rs.setData(bars.flatMap((b, i) => (rsiData.r[i] === null ? [] : [{ time: b.t as never, value: rsiData.r[i] as number }])));
        rs.createPriceLine({ price: 70, color: down, lineWidth: 1, lineStyle: LineStyle.Dashed, axisLabelVisible: true, title: "70" });
        rs.createPriceLine({ price: 30, color: up, lineWidth: 1, lineStyle: LineStyle.Dashed, axisLabelVisible: true, title: "30" });
        rs.createPriceLine({ price: 50, color: line, lineWidth: 1, lineStyle: LineStyle.Dotted, axisLabelVisible: false, title: "" });
        const dm = rsiData.divs.slice(-6).map((d) => ({ time: d.t2 as never, position: d.kind === "bullish" ? "belowBar" as const : "aboveBar" as const,
          color: d.kind === "bullish" ? up : down, shape: "circle" as const, text: d.kind === "bullish" ? "bull div" : "bear div" }));
        rs.setMarkers(dm);
        // keep both price scales the same width so the time axes line up
        const w = Math.max(chart.priceScale("right").width(), 50);
        chart.applyOptions({ rightPriceScale: { minimumWidth: w } });
        rchart.applyOptions({ rightPriceScale: { minimumWidth: w } });
      }
      const syncRsi = () => {
        const range = chart.timeScale().getVisibleLogicalRange();
        if (rchart && range) rchart.timeScale().setVisibleLogicalRange(range);
      };
      const onRange = () => {
        syncRsi();
        requestAnimationFrame(redraw);
      };
      chart.timeScale().subscribeVisibleLogicalRangeChange(onRange);
      const ro = new ResizeObserver(() => {
        chart.applyOptions({ width: el.clientWidth });
        rchart?.applyOptions({ width: el.clientWidth });
        onRange();
      });
      ro.observe(el);
      onRange();
      cleanup = () => {
        chart.timeScale().unsubscribeVisibleLogicalRangeChange(onRange);
        ro.disconnect();
        chart.remove();
        rchart?.remove();
      };
    });
    return () => {
      disposed = true;
      cleanup();
    };
  }, [bars, overlays, height, settings.theme, priceLines, markers, boxes, lines, rsiData, period]);

  const rd = rsiData?.reading;
  return (
    <div className="w-full">
    <div className="relative w-full" style={{ height }}>
      <div ref={ref} style={{ height }} className="w-full" data-testid="candle-chart" />
      {(geo.boxes.length > 0 || geo.lines.length > 0) && (
        <svg className="pointer-events-none absolute inset-0 z-10" width="100%" height={height} aria-hidden>
          {geo.boxes.map((b, i) => (
            <g key={`b${i}`}>
              <rect x={b.x} y={b.y} width={b.w} height={b.h} fill={b.color} fillOpacity={b.opacity ?? 0.14} stroke={b.color} strokeOpacity={0.6} strokeWidth={0.75} strokeDasharray={b.dashed ? "4 3" : undefined} />
              {b.label && (b.labelRight
                ? <text x={b.x + b.w - 3} y={b.y - 2} fontSize={9} fill={b.color} textAnchor="end">{b.label}</text>
                : <text x={b.x + 3} y={b.y + 10} fontSize={9} fill={b.color}>{b.label}</text>)}
            </g>
          ))}
          {geo.lines.map((l, i) => (
            <g key={`l${i}`}>
              <path d={l.d} stroke={l.color} strokeWidth={1.2} fill="none" strokeDasharray={l.dashed ? "4 3" : undefined} />
              {l.label && <text x={l.x + 3} y={l.y - 3} fontSize={9} fill={l.color}>{l.label}</text>}
            </g>
          ))}
        </svg>
      )}
    </div>
    <div className="mt-1 border-t border-line pt-1" data-testid="rsi-panel">
      <div className="flex flex-wrap items-center gap-2 text-[11px] text-muted">
        <button type="button" onClick={() => setRsiOn((v) => !v)} className="rounded border border-line px-1.5 py-0.5 hover:text-fg" aria-pressed={rsiOn}>
          RSI panel {rsiOn ? "on" : "off"}
        </button>
        {rsiOn && (
          <>
            <label className="flex items-center gap-1">period
              <input type="number" min={2} max={50} value={period} aria-label="RSI period"
                onChange={(e) => setPeriod(Math.max(2, Math.min(50, Number(e.target.value) || 14)))}
                className="w-12 rounded border border-line bg-bg px-1 py-0.5 text-fg" />
            </label>
            {rd && rd.value !== null && (
              <span className={clsx("num font-semibold", rd.zone === "overbought" ? "text-down" : rd.zone === "oversold" ? "text-up" : "text-fg")} data-testid="rsi-value">
                RSI {period}: {rd.value.toFixed(1)}
              </span>
            )}
            {rd && <span>trend {rd.trend}</span>}
            {rd?.divergence && <span className={rd.divergence.kind === "bullish" ? "text-up" : "text-down"}>{rd.divergence.kind} divergence</span>}
          </>
        )}
      </div>
      {rsiOn && <div ref={rsiRef} style={{ height: rsiData ? rsiH : 0 }} className="w-full" />}
      {rsiOn && rd && (
        <p className="mt-1 text-[11px] leading-snug text-muted">
          {rd.text} {rd.agreement} <span className="text-muted/70">70/30 are zones, not automatic buy or sell signals.</span>
        </p>
      )}
    </div>
    </div>
  );
}
