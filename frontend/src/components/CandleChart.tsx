"use client";

import { useEffect, useRef } from "react";
import type { Bar } from "@/lib/types";
import { useSettings } from "@/lib/settings";

export interface Overlay { name: string; values: (number | null)[]; color: string }

function cssVar(name: string): string {
  if (typeof window === "undefined") return "#888";
  return getComputedStyle(document.documentElement).getPropertyValue(name).trim() || "#888";
}

/** Candlesticks + volume (lightweight-charts), optional line overlays aligned to bars. */
export default function CandleChart({ bars, overlays = [], height = 360 }: { bars: Bar[]; overlays?: Overlay[]; height?: number }) {
  const ref = useRef<HTMLDivElement>(null);
  const { settings } = useSettings();

  useEffect(() => {
    if (!ref.current || !bars.length) return;
    let disposed = false;
    let cleanup = () => {};
    import("lightweight-charts").then(({ createChart, CrosshairMode }) => {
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
        ls.setData(
          bars.flatMap((b, i) => (o.values[i] === null || o.values[i] === undefined ? [] : [{ time: b.t as never, value: o.values[i] as number }])),
        );
      }
      chart.timeScale().fitContent();
      const ro = new ResizeObserver(() => chart.applyOptions({ width: el.clientWidth }));
      ro.observe(el);
      cleanup = () => {
        ro.disconnect();
        chart.remove();
      };
    });
    return () => {
      disposed = true;
      cleanup();
    };
  }, [bars, overlays, height, settings.theme]);

  return <div ref={ref} style={{ height }} className="w-full" data-testid="candle-chart" />;
}
