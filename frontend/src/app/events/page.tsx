"use client";

import clsx from "clsx";
import Link from "next/link";
import { useState } from "react";
import { HorizonBadge, SnapshotNote } from "@/components/researchUi";
import { Empty, ErrorBox, LoadingBlock, Panel, Pill, Segmented } from "@/components/ui";
import type { CalEvent } from "@/lib/researchTypes";
import { useApi } from "@/lib/useApi";

interface CalResp { events: CalEvent[]; symbols_checked: number; errors: string[]; legend: Record<string, string> }

export default function EventsPage() {
  const [days, setDays] = useState<"7" | "30" | "60">("30");
  const [view, setView] = useState<"all" | "day" | "long">("all");
  const d = useApi<CalResp>(`/research/events?days=${days}`, 1800000, 120000);
  const now = Date.now();
  const evs = (d.data?.events ?? []).filter((e) => {
    const t = new Date(e.date).getTime();
    if (view === "day") return t - now < 3 * 86400000; // events that matter for the next sessions
    if (view === "long") return e.kind === "earnings" || e.importance === "high";
    return true;
  });
  return (
    <div className="space-y-3 p-3">
      <div className="flex flex-wrap items-center gap-2">
        <h1 className="text-lg font-semibold">Earnings & Event Calendar</h1>
        <Segmented label="Window" value={days} onChange={setDays} options={[{ v: "7", l: "7 days" }, { v: "30", l: "30 days" }, { v: "60", l: "60 days" }]} />
        <Segmented label="Filter" value={view} onChange={setView} options={[{ v: "all", l: "All" }, { v: "day", l: "Day trading (next 3 days)" }, { v: "long", l: "Long-term (earnings, high impact)" }]} />
      </div>
      {d.error && <ErrorBox error={d.error} onRetry={d.reload} />}
      {!d.data && !d.error && <LoadingBlock rows={8} />}
      {d.data && (
        <Panel title={`${evs.length} events`} bodyClass="p-0">
          {evs.length ? (
            <table className="w-full text-[12px]">
              <thead className="text-left text-[10px] uppercase tracking-wider text-muted"><tr><th className="px-3 py-1">When</th><th>Event</th><th>Status</th><th>Relevance</th><th>Source</th></tr></thead>
              <tbody>
                {evs.map((e, i) => {
                  const soon = new Date(e.date).getTime() - now < 2 * 86400000;
                  return (
                    <tr key={i} className={clsx("border-t border-line/60", soon && "bg-warn/5")}>
                      <td className="num px-3 py-1 text-[11px]">{e.kind === "earnings" ? e.date.slice(0, 10) : new Date(e.date).toLocaleString()}{e.time && <div className="text-muted">{e.time}</div>}</td>
                      <td>{e.symbol ? <Link className="font-semibold hover:underline" href={`/research?s=${e.symbol}`}>{e.title}</Link> : e.title}{e.previous && <span className="text-[11px] text-muted"> (prev {e.previous})</span>}</td>
                      <td><Pill tone={e.confirmed ? "up" : "warn"}>{e.status ?? (e.confirmed ? "confirmed" : "estimated")}</Pill></td>
                      <td className="text-[11px]">
                        {e.kind === "earnings" ? <><HorizonBadge h="day_trading" /> <span className="text-muted">avoid new intraday/swing entries just before</span></> : <span className="text-muted">{e.impact ?? "market-wide"}</span>}
                      </td>
                      <td className="text-[11px]">{e.url ? <a className="text-accent hover:underline" href={e.url} target="_blank" rel="noopener noreferrer">{e.source ?? "source"} ↗</a> : e.source}</td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          ) : <div className="p-3"><Empty>No events in this window.</Empty></div>}
        </Panel>
      )}
      {d.data && (
        <div className="text-[11px] text-muted">
          {Object.entries(d.data.legend).map(([k, v]) => <div key={k}><b>{k}:</b> {v}</div>)}
          <div>{d.data.symbols_checked} companies checked (day-trading universe + conviction candidates). Dividend and split dates are not in the configured sources and are not shown.</div>
          {d.data.errors.length > 0 && <div>Errors: {d.data.errors.join("; ")}</div>}
        </div>
      )}
      <SnapshotNote />
    </div>
  );
}
