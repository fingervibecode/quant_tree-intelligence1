"use client";

import Link from "next/link";
import { ConvictionCard } from "@/components/conviction";
import { HorizonBadge, NoTrade, SnapshotNote } from "@/components/researchUi";
import { ExplainButton } from "@/components/trading";
import { Button, Empty, ErrorBox, LoadingBlock, Panel, Pill } from "@/components/ui";
import { fmtFrac, fmtNum } from "@/lib/format";
import type { ConvItem, ConvResp } from "@/lib/researchTypes";
import { useApi } from "@/lib/useApi";

const CLASSES: { key: string; label: string; tone: "up" | "accent" | "warn" | "down" | "muted" }[] = [
  { key: "undervalued_quality", label: "Undervalued quality company", tone: "up" },
  { key: "fairly_valued_quality", label: "Fairly valued quality company", tone: "accent" },
  { key: "overvalued", label: "Overvalued", tone: "warn" },
  { key: "distressed", label: "Financially distressed", tone: "down" },
  { key: "value_trap", label: "Potential value trap", tone: "down" },
  { key: "mixed", label: "Mixed / not enough evidence", tone: "muted" },
];

const METRICS: { k: string; l: string; topic: string; pct?: boolean }[] = [
  { k: "pe_ttm", l: "P/E", topic: "pe_ratio" }, { k: "forward_pe", l: "Fwd P/E", topic: "forward_pe" },
  { k: "peg_trailing", l: "PEG*", topic: "peg_ratio" }, { k: "price_to_sales", l: "P/S", topic: "price_to_sales" },
  { k: "price_to_book", l: "P/B", topic: "valuation_pb" }, { k: "ev_ebitda", l: "EV/EBITDA", topic: "ev_ebitda" },
  { k: "fcf_yield", l: "FCF yield", topic: "fcf_yield", pct: true },
];

function Table({ items }: { items: ConvItem[] }) {
  return (
    <div className="overflow-x-auto">
      <table className="w-full min-w-[820px] text-[12px]">
        <thead className="text-left text-[10px] uppercase tracking-wider text-muted">
          <tr>
            <th className="py-1">Symbol</th><th>Classification</th><th className="text-right">Score</th>
            {METRICS.map((m) => <th key={m.k} className="text-right">{m.l} <ExplainButton topic={m.topic} label="ⓘ" /></th>)}
            <th className="text-right">D/E</th><th className="text-right">ROIC</th>
          </tr>
        </thead>
        <tbody>
          {items.map((x) => {
            const lt = x.long_term;
            const cls = CLASSES.find((c) => c.key === lt?.classification);
            return (
              <tr key={x.symbol} className="border-t border-line/60">
                <td className="py-1"><Link className="font-semibold hover:underline" href={`/research?s=${x.symbol}`}>{x.symbol}</Link></td>
                <td>{lt ? <Pill tone={cls?.tone ?? "muted"}>{lt.label}</Pill> : "—"}</td>
                <td className="num text-right">{x.total.score}</td>
                {METRICS.map((m) => {
                  const v = lt?.valuation_metrics?.[m.k];
                  return <td key={m.k} className="num text-right">{v == null ? <span className="text-muted" title={lt?.unavailable?.[m.k === "forward_pe" ? "forward_pe" : m.k] ?? "not available"}>n/a</span> : m.pct ? fmtFrac(v, 1, false) : fmtNum(v, 1)}</td>;
                })}
                <td className="num text-right text-muted" title="Not in the current long-term profile">n/a</td>
                <td className="num text-right text-muted" title={lt?.unavailable?.roic ?? "not available"}>n/a</td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}

export default function LongTermPage() {
  const d = useApi<ConvResp>("/research/conviction?horizon=long_term", 900000, 120000);
  const r = d.data;
  return (
    <div className="space-y-3 p-3">
      <div className="flex flex-wrap items-center gap-2">
        <h1 className="text-lg font-semibold">Long-Term Investing</h1>
        <HorizonBadge h="long_term" />
        <span className="text-[11px] text-muted">Business quality, financial health and valuation — from official SEC filings</span>
        <Button className="ml-auto" onClick={d.reload}>Refresh</Button>
      </div>
      {d.error && <ErrorBox error={d.error} onRetry={d.reload} />}
      {!r && !d.error && <LoadingBlock rows={6} />}
      {r && (
        <>
          <div className="flex flex-wrap gap-2">
            {CLASSES.map((c) => {
              const n = r.ranked.filter((x) => x.long_term?.classification === c.key).length;
              return <Pill key={c.key} tone={c.tone}>{c.label}: {n}</Pill>;
            })}
          </div>
          {r.high_conviction.length === 0 && <NoTrade text="NO HIGH-CONVICTION OPPORTUNITY CURRENTLY IDENTIFIED." />}
          <Panel title="Valuation overview" tip="Values from SEC XBRL filings and delayed prices. A falling share price alone never makes a stock cheap.">
            {r.ranked.length ? <Table items={r.ranked} /> : <Empty>No candidates.</Empty>}
            <p className="mt-2 text-[10px] text-muted">* PEG uses last year&apos;s earnings growth (trailing), not analyst forecasts. Forward P/E needs consensus estimates that are not in official filings; ROIC and debt-to-equity are not yet extracted reliably, so they are shown as n/a rather than estimated.</p>
          </Panel>
          <div className="space-y-2">{r.ranked.map((x) => <ConvictionCard key={x.symbol} x={x} defaultOpen={x.total.high_conviction} />)}</div>
          <SnapshotNote at={r.generated_at} extra="Long-term classification uses quality, health and valuation together; a potential value trap is flagged when fundamentals deteriorate." />
        </>
      )}
    </div>
  );
}
