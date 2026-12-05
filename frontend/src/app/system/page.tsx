"use client";

import clsx from "clsx";
import { useState } from "react";
import { Empty, ErrorBox, Freshness, LoadingBlock, Panel, Pill, Segmented, Stat } from "@/components/ui";
import { fmtAgo, fmtNum, fmtTime } from "@/lib/format";
import { useSettings } from "@/lib/settings";
import { useApi } from "@/lib/useApi";

interface Component { name: string; kind: string; status: string; last_success: string | null; last_failure: string | null; last_error: string | null; error_count: number; consecutive_failures: number; detail?: Record<string, unknown> }
interface SystemResp {
  status: string; time: string; uptime_s: number; environment: string;
  database: { ok: boolean; dialect: string; candles: number; news_items: number };
  last_news_retrieval: string | null; errors_24h: number;
  resources: { cpu_percent: number; process_rss_mb: number; system_memory_percent: number; python: string };
  components: Component[];
  jobs: Record<string, { last_run?: string; ok?: boolean; duration_s?: number; error?: string; skipped?: string; result?: unknown }>;
  breakers: Record<string, { state: string; failures: number }>;
  integrations: Record<string, boolean>;
}
interface ErrorRow { id: number; ts: string; component: string; error_type: string; message: string }

const TONE: Record<string, "up" | "down" | "warn" | "muted"> = { ok: "up", degraded: "warn", down: "down", disabled: "muted", unknown: "muted" };
const INTEGRATION_LABEL: Record<string, string> = {
  finnhub: "Finnhub (earnings, profiles)", anthropic_llm: "Claude AI summaries", sec_user_agent_configured: "SEC contact user-agent",
  yahoo_enabled: "Yahoo chart (delayed equities)", kalshi_enabled: "Kalshi public markets", scheduler_enabled: "Background scheduler",
};

function uptime(s: number): string {
  const d = Math.floor(s / 86400), h = Math.floor((s % 86400) / 3600), m = Math.floor((s % 3600) / 60);
  return d ? `${d}d ${h}h` : h ? `${h}h ${m}m` : `${m}m`;
}

export default function System() {
  const { settings } = useSettings();
  const sys = useApi<SystemResp>("/system", 15000);
  const errs = useApi<ErrorRow[]>("/errors?limit=200", 30000);
  const [kind, setKind] = useState<"all" | "feed" | "job" | "model" | "service">("all");
  const [onlyBad, setOnlyBad] = useState(false);
  const comps = (sys.data?.components ?? []).filter((c) => (kind === "all" || c.kind === kind) && (!onlyBad || c.status !== "ok"));

  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h1 className="text-sm font-semibold uppercase tracking-[0.2em] text-muted">System</h1>
        <Freshness at={sys.updatedAt} stale={sys.stale} budgetS={45} />
      </div>
      {sys.error && <ErrorBox error={sys.error} onRetry={sys.reload} />}
      {!sys.data && !sys.error && <LoadingBlock rows={8} />}
      {sys.data && (
        <>
          <Panel title="Overview" right={<Pill tone={TONE[sys.data.status] ?? "muted"}>{sys.data.status.toUpperCase()}</Pill>}>
            <div className="grid grid-cols-2 gap-3 sm:grid-cols-4 lg:grid-cols-8">
              <Stat label="Uptime" value={uptime(sys.data.uptime_s)} sub={sys.data.environment} />
              <Stat label="Database" value={<span className={sys.data.database.ok ? "text-up" : "text-down"}>{sys.data.database.ok ? "OK" : "DOWN"}</span>} sub={sys.data.database.dialect} />
              <Stat label="Candles stored" value={fmtNum(sys.data.database.candles, 0)} />
              <Stat label="News items" value={fmtNum(sys.data.database.news_items, 0)} sub={`last ${fmtAgo(sys.data.last_news_retrieval)}`} />
              <Stat label="Errors (24h)" value={<span className={sys.data.errors_24h ? "text-warn" : ""}>{sys.data.errors_24h}</span>} />
              <Stat label="CPU" value={`${fmtNum(sys.data.resources.cpu_percent, 0)}%`} />
              <Stat label="Process memory" value={`${fmtNum(sys.data.resources.process_rss_mb, 0)} MB`} sub={`system ${fmtNum(sys.data.resources.system_memory_percent, 0)}%`} />
              <Stat label="Python" value={sys.data.resources.python} />
            </div>
          </Panel>

          <div className="grid grid-cols-1 gap-3 xl:grid-cols-3">
            <Panel
              title={`Components (${comps.length})`}
              className="xl:col-span-2"
              right={<><Segmented value={kind} options={["all", "feed", "job", "model", "service"] as const} onChange={setKind} label="Component type" />
                <label className="flex items-center gap-1 text-[11px] text-muted"><input type="checkbox" checked={onlyBad} onChange={(e) => setOnlyBad(e.target.checked)} /> problems only</label></>}
            >
              {comps.length === 0 ? <Empty>No components match.</Empty> : (
                <div className="max-h-[480px] overflow-auto">
                  <table className="w-full text-[11px]">
                    <thead className="sticky top-0 bg-panel text-left text-[10px] uppercase text-muted">
                      <tr><th>Component</th><th>Status</th><th>Last success</th><th className="text-right">Errors</th><th>Last error</th></tr>
                    </thead>
                    <tbody>
                      {comps.map((c) => (
                        <tr key={c.name} className="border-t border-line/50 align-top">
                          <td className="py-1 pr-2"><div className="font-medium">{c.name}</div><div className="text-[10px] text-muted">{c.kind}</div></td>
                          <td><Pill tone={TONE[c.status] ?? "muted"}>{c.status}</Pill>{c.consecutive_failures > 0 && <div className="num text-[10px] text-warn">{c.consecutive_failures} in a row</div>}</td>
                          <td className="num whitespace-nowrap pr-2">{c.last_success ? fmtAgo(c.last_success) : "never"}</td>
                          <td className="num pr-2 text-right">{c.error_count}</td>
                          <td className="max-w-[320px] break-words text-muted" title={c.last_failure ? fmtTime(c.last_failure, settings.timezone) : undefined}>{c.last_error ?? "—"}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </Panel>
            <div className="space-y-3">
              <Panel title="Background jobs" tip="Each job holds a database lease so only one worker runs it at a time.">
                {Object.keys(sys.data.jobs).length === 0 ? <Empty>No job has run yet (scheduler may be disabled).</Empty> : Object.entries(sys.data.jobs).map(([k, j]) => (
                  <div key={k} className="flex items-start justify-between gap-2 border-t border-line/50 py-1 text-[11px] first:border-t-0">
                    <div className="min-w-0">
                      <div className="font-medium">{k}</div>
                      {j.error && <div className="break-words text-down">{j.error}</div>}
                      {j.skipped && <div className="text-muted">{j.skipped}</div>}
                    </div>
                    <div className="shrink-0 text-right">
                      <Pill tone={j.ok === false ? "down" : j.ok ? "up" : "muted"}>{j.ok === false ? "failed" : j.ok ? "ok" : "—"}</Pill>
                      <div className="num text-[10px] text-muted">{j.last_run ? fmtAgo(j.last_run) : ""}{j.duration_s != null ? ` · ${j.duration_s}s` : ""}</div>
                    </div>
                  </div>
                ))}
              </Panel>
              <Panel title="Circuit breakers" tip="A provider's breaker opens after repeated failures and blocks calls for a cool-down, then lets one trial request through.">
                {Object.keys(sys.data.breakers).length === 0 ? <Empty>No breakers registered yet.</Empty> : (
                  <div className="flex flex-wrap gap-1">
                    {Object.entries(sys.data.breakers).map(([k, b]) => (
                      <Pill key={k} tone={b.state === "closed" ? "up" : b.state === "open" ? "down" : "warn"} title={`${b.failures} recent failures`}>{`${k}: ${b.state}`}</Pill>
                    ))}
                  </div>
                )}
              </Panel>
              <Panel title="Integrations">
                {Object.entries(sys.data.integrations).map(([k, v]) => (
                  <div key={k} className="flex justify-between border-t border-line/50 py-0.5 text-[11px] first:border-t-0">
                    <span className="text-muted">{INTEGRATION_LABEL[k] ?? k}</span>
                    <span className={clsx(v ? "text-up" : "text-muted")}>{v ? "enabled" : "not configured"}</span>
                  </div>
                ))}
                <div className="mt-1 text-[10px] text-muted">Keys are configured server-side via environment variables and never sent to the browser.</div>
              </Panel>
            </div>
          </div>
        </>
      )}

      <Panel title="Error log" right={<Freshness at={errs.updatedAt} stale={errs.stale} budgetS={90} />}>
        {errs.error && <ErrorBox error={errs.error} onRetry={errs.reload} />}
        {errs.data && (errs.data.length === 0 ? <Empty>No errors recorded.</Empty> : (
          <div className="max-h-96 overflow-auto">
            <table className="w-full text-[11px]">
              <thead className="sticky top-0 bg-panel text-left text-[10px] uppercase text-muted"><tr><th>Time</th><th>Component</th><th>Type</th><th>Message</th></tr></thead>
              <tbody>
                {errs.data.map((e) => (
                  <tr key={e.id} className="border-t border-line/50 align-top">
                    <td className="num whitespace-nowrap py-1 pr-2">{fmtTime(e.ts, settings.timezone)}</td>
                    <td className="pr-2">{e.component}</td><td className="pr-2 text-warn">{e.error_type}</td>
                    <td className="break-words text-muted">{e.message}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ))}
      </Panel>
    </div>
  );
}
