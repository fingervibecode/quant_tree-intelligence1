"use client";

import { useState } from "react";
import { LinesChart } from "@/components/charts";
import { ErrorBox, LoadingBlock, Panel, Segmented } from "@/components/ui";
import { fmtNum } from "@/lib/format";
import { useApi } from "@/lib/useApi";

export interface CorrResp {
  label: string; window: number; start: string; end: string; n_days: number;
  matrix: { symbols: string[]; values: number[][] };
  pairs: Record<string, { full_period: number; ci95: [number, number] | null; n: number; latest_rolling: number | null; series: { t: string; r: number }[] }>;
  errors: Record<string, string>; sources: Record<string, string>; error?: string;
}

/** Diverging cell colour: up (positive) / down (negative), intensity by |r|. */
export function corrColor(r: number | null | undefined): string {
  if (r === null || r === undefined || Number.isNaN(r)) return "transparent";
  const a = Math.min(1, Math.abs(r)) * 0.55;
  return r >= 0 ? `color-mix(in srgb, var(--up) ${Math.round(a * 100)}%, transparent)` : `color-mix(in srgb, var(--down) ${Math.round(a * 100)}%, transparent)`;
}

export function CorrelationPanels({ focus }: { focus?: string[] }) {
  const [win, setWin] = useState<"30" | "60" | "120">("60");
  const c = useApi<CorrResp>(`/research/correlations?window=${win}`, 3600000);
  const [pair, setPair] = useState<string | null>(null);
  const all = c.data?.pairs ? Object.entries(c.data.pairs) : [];
  const focused = focus ? all.filter(([k]) => focus.some((f) => k.split("~").includes(f))) : all;
  const pairs = focused.length ? focused : all;
  const sel = pair && c.data?.pairs[pair] ? pair : pairs[0]?.[0];
  return (
    <div className="grid grid-cols-1 gap-3 xl:grid-cols-2">
      <Panel
        title="Cross-asset correlation (daily returns)"
        tip="Pearson correlation of daily log returns over common trading days (yields: daily changes). Crypto weekend days are dropped to align with equities."
        right={<Segmented value={win} options={[{ v: "30", l: "30d" }, { v: "60", l: "60d" }, { v: "120", l: "120d" }]} onChange={setWin} label="Rolling window" />}
      >
        {c.error && <ErrorBox error={c.error} onRetry={c.reload} />}
        {!c.data && !c.error && <LoadingBlock rows={8} />}
        {c.data?.error && <ErrorBox error={new Error(c.data.error)} />}
        {c.data?.matrix && (
          <>
            <div className="overflow-x-auto">
              <table className="num text-[10px]" aria-label="Correlation matrix">
                <thead>
                  <tr><th />{c.data.matrix.symbols.map((s) => <th key={s} className="px-1 py-0.5 font-medium text-muted">{s}</th>)}</tr>
                </thead>
                <tbody>
                  {c.data.matrix.symbols.map((s, i) => (
                    <tr key={s}>
                      <th className="pr-2 text-left font-medium text-muted">{s}</th>
                      {c.data!.matrix.values[i].map((v, j) => (
                        <td key={j} className="px-1.5 py-1 text-center" style={{ background: corrColor(i === j ? null : v) }}>{i === j ? "—" : fmtNum(v, 2)}</td>
                      ))}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            <div className="mt-2 text-[10px] text-muted">
              {c.data.n_days} common days, {c.data.start} → {c.data.end}. {c.data.label}
              {Object.keys(c.data.errors ?? {}).length > 0 && <span className="text-warn"> Missing: {Object.keys(c.data.errors).join(", ")}.</span>}
            </div>
          </>
        )}
      </Panel>
      <Panel title="Key relationships" tip="Full-period correlation with a 95% Fisher confidence interval and the rolling-window path.">
        {c.data?.pairs && (
          <>
            <div className="mb-2 flex flex-wrap gap-1">
              {pairs.map(([k, v]) => (
                <button key={k} onClick={() => setPair(k)} aria-pressed={sel === k}
                  className={`rounded border px-1.5 py-0.5 text-[10px] ${sel === k ? "border-accent text-accent" : "border-line text-muted hover:text-fg"}`}>
                  {k} <span className="num">{fmtNum(v.full_period, 2)}</span>
                </button>
              ))}
            </div>
            {sel && c.data.pairs[sel] && (
              <>
                <div className="mb-1 text-[11px] text-muted">
                  {sel}: r = <span className="num text-fg">{fmtNum(c.data.pairs[sel].full_period, 3)}</span>
                  {c.data.pairs[sel].ci95 && <> (95% CI {fmtNum(c.data.pairs[sel].ci95![0], 2)} … {fmtNum(c.data.pairs[sel].ci95![1], 2)})</>}
                  , latest {win}d rolling <span className="num text-fg">{fmtNum(c.data.pairs[sel].latest_rolling, 3)}</span>
                </div>
                <LinesChart data={c.data.pairs[sel].series} x="t" series={[{ key: "r", color: "var(--accent)", name: `${win}d corr` }]} refY={[0]} yDomain={[-1, 1]} height={200} />
              </>
            )}
            {pairs.length === 0 && <div className="text-xs text-muted">No pairs available.</div>}
          </>
        )}
      </Panel>
    </div>
  );
}
