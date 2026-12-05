"use client";

import {
  Area, AreaChart, Bar, BarChart, CartesianGrid, Line, LineChart, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis,
} from "recharts";

const axis = { stroke: "var(--muted)", fontSize: 10, tickLine: false, axisLine: { stroke: "var(--line)" } };
const tip = { contentStyle: { background: "var(--panel)", border: "1px solid var(--line)", fontSize: 11, color: "var(--fg)" }, labelStyle: { color: "var(--muted)" } };

export interface SeriesDef { key: string; color: string; name?: string; dashed?: boolean }

export function LinesChart({
  data, x, series, height = 160, refY, yDomain, xFmt, yFmt,
}: {
  data: Record<string, unknown>[]; x: string; series: SeriesDef[]; height?: number; refY?: number[];
  yDomain?: [number | "auto", number | "auto"]; xFmt?: (v: unknown) => string; yFmt?: (v: number) => string;
}) {
  return (
    <ResponsiveContainer width="100%" height={height}>
      <LineChart data={data} margin={{ top: 4, right: 8, left: -12, bottom: 0 }}>
        <CartesianGrid stroke="var(--line)" strokeDasharray="2 4" />
        <XAxis dataKey={x} {...axis} tickFormatter={xFmt as never} minTickGap={30} />
        <YAxis {...axis} domain={yDomain ?? ["auto", "auto"]} tickFormatter={yFmt as never} width={52} />
        <Tooltip {...tip} labelFormatter={xFmt as never} formatter={(v: number) => (yFmt ? yFmt(v) : typeof v === "number" ? v.toFixed(4) : v)} />
        {refY?.map((y) => <ReferenceLine key={y} y={y} stroke="var(--muted)" strokeDasharray="3 3" />)}
        {series.map((s) => (
          <Line key={s.key} type="monotone" dataKey={s.key} name={s.name ?? s.key} stroke={s.color} dot={false} strokeWidth={1.4}
            strokeDasharray={s.dashed ? "4 3" : undefined} isAnimationActive={false} connectNulls={false} />
        ))}
      </LineChart>
    </ResponsiveContainer>
  );
}

export function BarsChart({
  data, x, y, height = 160, color = "var(--accent)", xFmt, yFmt, colorBySign,
}: {
  data: Record<string, unknown>[]; x: string; y: string; height?: number; color?: string; xFmt?: (v: unknown) => string;
  yFmt?: (v: number) => string; colorBySign?: boolean;
}) {
  return (
    <ResponsiveContainer width="100%" height={height}>
      <BarChart data={data} margin={{ top: 4, right: 8, left: -12, bottom: 0 }}>
        <CartesianGrid stroke="var(--line)" strokeDasharray="2 4" />
        <XAxis dataKey={x} {...axis} tickFormatter={xFmt as never} minTickGap={20} />
        <YAxis {...axis} tickFormatter={yFmt as never} width={52} />
        <Tooltip {...tip} formatter={(v: number) => (yFmt ? yFmt(v) : v)} />
        <Bar dataKey={y} fill={color} isAnimationActive={false}
          shape={colorBySign ? ((props: { x: number; y: number; width: number; height: number; payload: Record<string, number> }) => (
            <rect x={props.x} y={props.y} width={props.width} height={props.height}
              fill={props.payload[y] >= 0 ? "var(--up)" : "var(--down)"} opacity={0.75} />
          )) as never : undefined} />
      </BarChart>
    </ResponsiveContainer>
  );
}

export function FanChart({ data, height = 240, yFmt }: { data: { x: number; p5: number; p25: number; p50: number; p75: number; p95: number }[]; height?: number; yFmt?: (v: number) => string }) {
  const rows = data.map((d) => ({ x: d.x, outer: [d.p5, d.p95], inner: [d.p25, d.p75], p50: d.p50 }));
  return (
    <ResponsiveContainer width="100%" height={height}>
      <AreaChart data={rows} margin={{ top: 4, right: 8, left: 4, bottom: 0 }}>
        <CartesianGrid stroke="var(--line)" strokeDasharray="2 4" />
        <XAxis dataKey="x" {...axis} />
        <YAxis {...axis} tickFormatter={yFmt as never} width={64} />
        <Tooltip {...tip} formatter={(v: number | number[]) => (Array.isArray(v) ? v.map((z) => (yFmt ? yFmt(z) : z.toFixed(0))).join(" – ") : yFmt ? yFmt(v) : v)} />
        <Area dataKey="outer" stroke="none" fill="var(--sim)" fillOpacity={0.15} isAnimationActive={false} name="5–95%" />
        <Area dataKey="inner" stroke="none" fill="var(--sim)" fillOpacity={0.3} isAnimationActive={false} name="25–75%" />
        <Area dataKey="p50" stroke="var(--sim)" fill="none" isAnimationActive={false} name="median" />
      </AreaChart>
    </ResponsiveContainer>
  );
}

export function Histogram({ counts, edges, height = 160, fmt, color = "var(--sim)" }: { counts: number[]; edges: number[]; height?: number; fmt?: (v: number) => string; color?: string }) {
  const data = counts.map((c, i) => ({ x: (edges[i] + edges[i + 1]) / 2, c }));
  return <BarsChart data={data} x="x" y="c" height={height} color={color} xFmt={(v) => (fmt ? fmt(v as number) : String(v))} />;
}

export function DepthChart({ bids, asks, height = 200 }: { bids: [number, number][]; asks: [number, number][]; height?: number }) {
  let cb = 0;
  const b = bids.map(([p, q]) => ({ p, bid: (cb += p * q) })).reverse();
  let ca = 0;
  const a = asks.map(([p, q]) => ({ p, ask: (ca += p * q) }));
  const data = [...b, ...a];
  return (
    <ResponsiveContainer width="100%" height={height}>
      <AreaChart data={data} margin={{ top: 4, right: 8, left: 4, bottom: 0 }}>
        <CartesianGrid stroke="var(--line)" strokeDasharray="2 4" />
        <XAxis dataKey="p" {...axis} type="number" domain={["dataMin", "dataMax"]} tickFormatter={(v: number) => v.toFixed(0)} />
        <YAxis {...axis} tickFormatter={(v: number) => Intl.NumberFormat("en", { notation: "compact" }).format(v)} width={52} />
        <Tooltip {...tip} formatter={(v: number) => `$${Intl.NumberFormat("en", { notation: "compact" }).format(v)}`} />
        <Area type="stepAfter" dataKey="bid" stroke="var(--up)" fill="var(--up)" fillOpacity={0.2} isAnimationActive={false} />
        <Area type="stepAfter" dataKey="ask" stroke="var(--down)" fill="var(--down)" fillOpacity={0.2} isAnimationActive={false} />
      </AreaChart>
    </ResponsiveContainer>
  );
}
