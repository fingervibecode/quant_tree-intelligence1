"use client";

import Link from "next/link";
import { useState } from "react";
import { HorizonBadge, SnapshotNote } from "@/components/researchUi";
import { ExplainButton } from "@/components/trading";
import { Button, Empty, ErrorBox, LoadingBlock, Panel, Pill } from "@/components/ui";
import { fmtFrac, fmtNum, fmtPrice } from "@/lib/format";
import type { ReversalScan } from "@/lib/researchTypes";
import { useApi } from "@/lib/useApi";

const CLASSES = [
  { key: "forming", label: "Possible reversal forming", tone: "warn" },
  { key: "early", label: "Early reversal confirmation", tone: "accent" },
  { key: "confirmed", label: "Confirmed technical recovery setup", tone: "up" },
  { key: "none", label: "No convincing reversal evidence", tone: "muted" },
  { key: "value_trap", label: "Potential value trap", tone: "down" },
] as const;

export default function ReversalsPage() {
  const d = useApi<ReversalScan>("/research/reversals", 900000, 300000);
  const [f, setF] = useState<string>("all");
  const r = d.data;
  const rows = (r?.results ?? []).filter((x) => f === "all" || x.conclusion.key === f);
  return (
    <div className="space-y-3 p-3">
      <div className="flex flex-wrap items-center gap-2">
        <h1 className="text-lg font-semibold">Historical Lows & Reversals</h1>
        <HorizonBadge h="swing" />
        <ExplainButton topic="trend_reversal" label="ⓘ" />
        <Button className="ml-auto" onClick={d.reload}>Refresh</Button>
      </div>
      <p className="text-[12px] text-muted">Stocks near multi-year lows, with the technical and fundamental evidence for and against a recovery. A low price alone never makes a stock cheap, and QTI never claims to find the exact bottom.</p>
      {d.error && <ErrorBox error={d.error} onRetry={d.reload} />}
      {!r && !d.error && <LoadingBlock rows={6} />}
      {r && (
        <>
          <div className="flex flex-wrap gap-2 text-[11px]">
            <button type="button" onClick={() => setF("all")} className={f === "all" ? "text-accent underline" : "text-muted"}>All ({r.results.length})</button>
            {CLASSES.map((c) => (
              <button key={c.key} type="button" onClick={() => setF(c.key)} aria-pressed={f === c.key}><Pill tone={c.tone}>{c.label}: {r.counts[c.key] ?? 0}</Pill></button>
            ))}
          </div>
          <Panel title="Candidates" bodyClass="p-0">
            {rows.length ? (
              <div className="overflow-x-auto">
                <table className="w-full min-w-[900px] text-[12px]">
                  <thead className="text-left text-[10px] uppercase tracking-wider text-muted">
                    <tr><th className="px-3 py-1">Symbol</th><th>Conclusion</th><th className="text-right">Price</th><th className="text-right">vs 52w low</th><th className="text-right">From 52w high</th><th className="text-right">RSI</th><th>Evidence</th><th>Fundamentals</th><th>Still required</th></tr>
                  </thead>
                  <tbody>
                    {rows.map((x) => {
                      const c = CLASSES.find((k) => k.key === x.conclusion.key);
                      return (
                        <tr key={x.symbol} className="border-t border-line/60 align-top">
                          <td className="px-3 py-1"><Link className="font-semibold hover:underline" href={`/research?s=${x.symbol}#reversal`}>{x.symbol}</Link></td>
                          <td><Pill tone={c?.tone ?? "muted"}>{x.conclusion.label}</Pill></td>
                          <td className="num text-right">{fmtPrice(x.lows.price)}</td>
                          <td className="num text-right">{fmtFrac(x.lows.dist_52w, 1)}</td>
                          <td className="num text-right">{fmtFrac(x.lows.drawdown_from_52w_high, 0)}</td>
                          <td className="num text-right">{fmtNum(x.technical.rsi, 0)}</td>
                          <td className="max-w-[260px] text-[11px]">
                            {x.technical.confirmations.map((e) => <div key={e.key} className="text-up">✓ {e.label}</div>)}
                            {x.technical.early.slice(0, 3).map((e) => <div key={e.key} className="text-accent">◦ {e.label}</div>)}
                            {x.technical.bearish.slice(0, 2).map((b) => <div key={b} className="text-down">✗ {b.slice(0, 60)}</div>)}
                          </td>
                          <td className="text-[11px]">{x.financial_condition ? x.financial_condition.classification.replace(/_/g, " ") : "—"}<div className="text-muted">{x.valuation?.label_text ?? ""}</div></td>
                          <td className="max-w-[240px] text-[11px] text-muted">{x.technical.confirmation_required.slice(0, 2).join(" ")}</td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            ) : <div className="p-3"><Empty>No stocks in this class.</Empty></div>}
          </Panel>
          <SnapshotNote at={r.generated_at} extra={r.method} />
        </>
      )}
    </div>
  );
}
