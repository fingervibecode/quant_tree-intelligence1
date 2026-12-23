"use client";

import Link from "next/link";
import { useState } from "react";
import { HorizonBadge, SnapshotNote, StatusPill } from "@/components/researchUi";
import { Empty, ErrorBox, LoadingBlock, Panel, Segmented } from "@/components/ui";
import type { AlertItem, AlertsResp } from "@/lib/researchTypes";
import { useApi } from "@/lib/useApi";

const ORDER = ["confirmed", "potential", "watchlist"] as const;
const asList = (v: string | string[] | undefined) => (Array.isArray(v) ? v : v ? [v] : []);

function AlertCard({ a }: { a: AlertItem }) {
  const p = a.payload;
  return (
    <article className="rounded border border-line bg-panel p-2 text-[12px]" data-testid="alert">
      <div className="flex flex-wrap items-center gap-2">
        <StatusPill status={a.level} label={a.level_label} />
        <Link href={a.source === "daytrading" ? "/day-trading" : a.source === "11skill" ? `/11skill?asset=${a.symbol}` : `/research?s=${a.symbol}`} className="font-semibold hover:underline">{a.symbol}</Link>
        <HorizonBadge h={a.horizon} />
        <span className="text-muted">{a.title}</span>
        <span className="ml-auto text-[10px] text-muted">seen {a.seen_count}× · updated {new Date(a.updated_at).toLocaleString()}</span>
      </div>
      <div className="mt-1 grid gap-2 md:grid-cols-3">
        <div><span className="text-[10px] uppercase text-muted">What happened</span><div>{p.what_happened}</div>{asList(p.why_interesting).slice(0, 2).map((t) => <div key={t} className="text-muted">{t}</div>)}</div>
        <div><span className="text-[10px] uppercase text-muted">Conditions met</span>{(p.passed ?? []).slice(0, 5).map((t) => <div key={t} className="text-up">✓ {t}</div>)}</div>
        <div><span className="text-[10px] uppercase text-muted">Missing / invalidation</span>{(p.missing ?? []).slice(0, 4).map((t) => <div key={t} className="text-warn">… {t}</div>)}{asList(p.invalidation).slice(0, 1).map((t) => <div key={t} className="text-down">✗ {t}</div>)}</div>
      </div>
      {(p.indicators_changed?.length ?? 0) > 0 && <div className="mt-1 text-[10px] text-muted">Changed since last check: {p.indicators_changed!.join(", ")}</div>}
      {a.history.length > 1 && <div className="mt-1 text-[10px] text-muted">History: {a.history.map((h) => `${h.event} (${h.level}) ${new Date(h.t).toLocaleString()}`).join(" → ")}</div>}
    </article>
  );
}

export default function AlertsPage() {
  const [active, setActive] = useState<"active" | "all">("active");
  const d = useApi<AlertsResp>(`/research/alerts?active_only=${active === "active"}`, 60000, 20000);
  const r = d.data;
  return (
    <div className="space-y-3 p-3">
      <div className="flex flex-wrap items-center gap-2">
        <h1 className="text-lg font-semibold">Opportunity Alerts</h1>
        <Segmented label="Show" value={active} onChange={setActive} options={[{ v: "active", l: "Active" }, { v: "all", l: "Including expired" }]} />
      </div>
      {d.error && <ErrorBox error={d.error} onRetry={d.reload} />}
      {!r && !d.error && <LoadingBlock rows={6} />}
      {r && (
        <>
          <p className="text-[12px] text-muted">{r.rule} An alert never places an order and an incomplete setup is never shown as confirmed.</p>
          {ORDER.map((lv) => {
            const xs = r.alerts.filter((a) => a.level === lv);
            return (
              <Panel key={lv} title={`${r.levels[lv]} (${xs.length})`}>
                {xs.length ? <div className="space-y-2">{xs.map((a) => <AlertCard key={a.id} a={a} />)}</div> : <Empty>None.</Empty>}
              </Panel>
            );
          })}
          {active === "all" && (
            <Panel title="Expired">
              {r.alerts.filter((a) => a.level === "expired").map((a) => <AlertCard key={a.id} a={a} />)}
            </Panel>
          )}
          <SnapshotNote />
        </>
      )}
    </div>
  );
}
