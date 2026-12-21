"use client";

import { useState } from "react";
import { ConvictionCard } from "@/components/conviction";
import { NoTrade, RegimeBanner, SnapshotNote } from "@/components/researchUi";
import { Button, Empty, ErrorBox, LoadingBlock, Panel, Segmented } from "@/components/ui";
import type { ConvResp } from "@/lib/researchTypes";
import { useApi } from "@/lib/useApi";

export default function ConvictionPage() {
  const [h, setH] = useState<"swing" | "long_term">("swing");
  const d = useApi<ConvResp>(`/research/conviction?horizon=${h}`, 600000, 120000);
  const r = d.data;
  const rest = (r?.ranked ?? []).filter((x) => !x.total.high_conviction);
  return (
    <div className="space-y-3 p-3">
      <div className="flex flex-wrap items-center gap-2">
        <h1 className="text-lg font-semibold">High-Conviction Opportunities</h1>
        <Segmented label="Horizon" value={h} onChange={setH} options={[{ v: "swing", l: "Short-term swing" }, { v: "long_term", l: "Long-term" }]} />
        <Button className="ml-auto" onClick={d.reload}>Refresh</Button>
      </div>
      <RegimeBanner compact />
      {d.error && <ErrorBox error={d.error} onRetry={d.reload} />}
      {!r && !d.error && <LoadingBlock rows={6} />}
      {r && (
        <>
          {r.high_conviction.length === 0 ? (
            <NoTrade text="NO HIGH-CONVICTION OPPORTUNITY CURRENTLY IDENTIFIED." />
          ) : (
            <div className="space-y-2">{r.high_conviction.map((x) => <ConvictionCard key={x.symbol} x={x} defaultOpen />)}</div>
          )}
          <Panel title={`Other candidates evaluated (${rest.length})`} tip="These did not meet every high-conviction requirement. Shown for transparency, not as recommendations.">
            {rest.length ? <div className="space-y-2">{rest.map((x) => <ConvictionCard key={x.symbol} x={x} />)}</div> : <Empty>No other candidates.</Empty>}
          </Panel>
          <Panel title="Rules">
            <ul className="list-disc space-y-1 pl-4 text-[12px]">
              <li><b>High conviction:</b> {r.rules.high_conviction}</li>
              <li><b>Caps:</b> {r.rules.caps.join("; ")}</li>
              <li>The score (0–100) measures how many independent categories support the idea. It is <b>not</b> a probability of profit, and a high score never triggers an automatic purchase.</li>
              <li><b>Universe:</b> {r.universe}</li>
            </ul>
            {r.errors.length > 0 && <div className="mt-1 text-[10px] text-muted">Data issues: {r.errors.join("; ")}</div>}
          </Panel>
          <SnapshotNote at={r.generated_at} />
        </>
      )}
    </div>
  );
}
