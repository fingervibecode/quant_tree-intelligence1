"use client";

import { useEffect, useRef, useState } from "react";
import type { Bar } from "@/lib/types";
import { useSettings } from "@/lib/settings";

export interface Overlay { name: string; values: (number | null)[]; color: string }
export interface PriceLineDef { price: number; color: string; title: string; dashed?: boolean }
export interface MarkerDef { t: number; position: "aboveBar" | "belowBar"; color: string; shape: "arrowUp" | "arrowDown" | "circle" | "square"; text?: string }
/** Rectangle from t1 to t2 (or to the right edge) between low and high. */
export interface BoxDef { t1: number; t2?: number; low: number; high: number; color: string; label?: string }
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
  boxes: { x: number; y: number; w: number; h: number; color: string; label?: string }[];
  lines: { d: string; color: string; label?: string; x: number; y: number; dashed?: boolean }[];
}

/**
 * Candlesticks + volume (lightweight-charts; wheel/drag to zoom & scroll), optional indicator overlays, horizontal
 * price lines, markers, and an SVG layer for zones (boxes) and trendlines that follows zoom/scroll.
 */
export default function CandleChart({
  bars, overlays = NO_OVERLAYS, height = 360, priceLines = NO_LINES, markers = NO_MARKERS, boxes = NO_BOXES, lines = NO_TLINES,
}: {
  bars: Bar[]; overlays?: Overlay[]; height?: number; priceLines?: PriceLineDef[]; markers?: MarkerDef[];
  boxes?: BoxDef[]; lines?: LineDef[];
}) {
  const ref = useRef<HTMLDivElement>(null);
  const { settings } = useSettings();
  const [geo, setGeo] = useState<Geo>({ boxes: [], lines: [] });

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
          g.boxes.push({ x: Math.min(x1, x2), y: Math.min(y1, y2), w: Math.max(2, Math.abs(x2 - x1)), h: Math.max(1, Math.abs(y2 - y1)), color: bx.color, label: bx.label });
        }
        for (const ln of lines) {
          const pts = ln.points.map((p) => ({ x: xOf(Math.min(p.t, lastT)), y: cs.priceToCoordinate(p.price) }));
          if (pts.some((p) => p.x === null || p.y === null)) continue;
          g.lines.push({ d: pts.map((p, i) => `${i ? "L" : "M"}${p.x},${p.y}`).join(" "), color: ln.color, label: ln.label, x: pts[0].x as number, y: pts[0].y as number, dashed: ln.dashed });
        }
        setGeo(g);
      };
      const onRange = () => requestAnimationFrame(redraw);
      chart.timeScale().subscribeVisibleLogicalRangeChange(onRange);
      const ro = new ResizeObserver(() => {
        chart.applyOptions({ width: el.clientWidth });
        onRange();
      });
      ro.observe(el);
      onRange();
      cleanup = () => {
        chart.timeScale().unsubscribeVisibleLogicalRangeChange(onRange);
        ro.disconnect();
        chart.remove();
      };
    });
    return () => {
      disposed = true;
      cleanup();
    };
  }, [bars, overlays, height, settings.theme, priceLines, markers, boxes, lines]);

  return (
    <div className="relative w-full" style={{ height }}>
      <div ref={ref} style={{ height }} className="w-full" data-testid="candle-chart" />
      {(geo.boxes.length > 0 || geo.lines.length > 0) && (
        <svg className="pointer-events-none absolute inset-0 z-10" width="100%" height={height} aria-hidden>
          {geo.boxes.map((b, i) => (
            <g key={`b${i}`}>
              <rect x={b.x} y={b.y} width={b.w} height={b.h} fill={b.color} fillOpacity={0.14} stroke={b.color} strokeOpacity={0.6} strokeWidth={0.75} />
              {b.label && <text x={b.x + 3} y={b.y + 10} fontSize={9} fill={b.color}>{b.label}</text>}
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
  );
}
