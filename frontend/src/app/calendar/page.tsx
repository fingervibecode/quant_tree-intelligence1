"use client";

import { useState } from "react";
import { Button, Empty, ErrorBox, Freshness, LoadingBlock, Panel, Segmented } from "@/components/ui";
import { EventTable } from "@/components/widgets";
import { post } from "@/lib/api";
import type { EconEvent } from "@/lib/types";
import { useApi } from "@/lib/useApi";

export default function Calendar() {
  const [imp, setImp] = useState<"all" | "high" | "medium">("all");
  const [country, setCountry] = useState<"all" | "US" | "EA">("all");
  const [range, setRange] = useState<"14" | "30" | "60" | "120">("60");
  const qs = new URLSearchParams({ days_back: "7", days_ahead: range, ...(imp !== "all" ? { importance: imp } : {}), ...(country !== "all" ? { country } : {}) });
  const cal = useApi<{ events: EconEvent[]; sources: string[] }>(`/calendar?${qs}`, 600000);
  const [msg, setMsg] = useState<string | null>(null);
  const now = Date.now();
  const upcoming = cal.data?.events.filter((e) => new Date(e.scheduled_at).getTime() >= now) ?? [];
  const recent = cal.data?.events.filter((e) => new Date(e.scheduled_at).getTime() < now).reverse() ?? [];
  const refresh = async () => {
    setMsg("Refreshing…");
    try {
      const r = await post<{ events: number }>("/calendar/refresh", undefined, 180000);
      setMsg(`${r.events} events loaded`);
      cal.reload();
    } catch (e) {
      setMsg((e as Error).message);
    }
  };
  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h1 className="text-sm font-semibold uppercase tracking-[0.2em] text-muted">Economic Calendar</h1>
        <div className="flex flex-wrap items-center gap-2">
          <Segmented value={imp} options={["all", "high", "medium"] as const} onChange={setImp} label="Importance" />
          <Segmented value={country} options={[{ v: "all", l: "all" }, { v: "US", l: "US" }, { v: "EA", l: "Euro area" }]} onChange={setCountry} label="Country" />
          <Segmented value={range} options={[{ v: "14", l: "2w" }, { v: "30", l: "1m" }, { v: "60", l: "2m" }, { v: "120", l: "4m" }]} onChange={setRange} label="Range" />
          <Button onClick={refresh}>Refresh</Button>
          <Freshness at={cal.updatedAt} stale={cal.stale} budgetS={3600} />
        </div>
      </div>
      {msg && <div className="text-[11px] text-muted" role="status">{msg}</div>}
      <p className="text-[11px] text-muted">
        Sources: official BLS & BEA release calendars, Federal Reserve FOMC calendar, ECB Governing Council calendar; previous/actual from FRED.
        Consensus forecasts (&quot;expected&quot;) need a licensed data source and are shown as n/a rather than invented. Times shown in your selected timezone.
      </p>
      {cal.error && <ErrorBox error={cal.error} onRetry={cal.reload} />}
      {!cal.data && !cal.error && <LoadingBlock rows={8} />}
      {cal.data && (
        <>
          <Panel title={`Upcoming (${upcoming.length})`}>{upcoming.length ? <EventTable events={upcoming} /> : <Empty>No upcoming events match.</Empty>}</Panel>
          <Panel title={`Recent (${recent.length})`}>{recent.length ? <EventTable events={recent} /> : <Empty>No recent events.</Empty>}</Panel>
        </>
      )}
    </div>
  );
}
