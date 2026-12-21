"use client";

import { Field, inputCls, Panel, Segmented } from "@/components/ui";
import { API_BASE } from "@/lib/api";
import { OVERVIEW_PANELS, useSettings } from "@/lib/settings";

const TIMEZONES = ["", "UTC", "America/New_York", "America/Chicago", "America/Los_Angeles", "Europe/London", "Europe/Berlin", "Europe/Stockholm", "Asia/Tokyo", "Asia/Hong_Kong", "Asia/Singapore", "Australia/Sydney"];
const ASSETS = ["BTC", "ETH", "SOL", "XRP", "DOGE", "ADA", "AVAX", "LINK"];

export default function SettingsPage() {
  const { settings, update, syncError } = useSettings();
  return (
    <div className="max-w-3xl space-y-3">
      <h1 className="text-sm font-semibold uppercase tracking-[0.2em] text-muted">Settings</h1>
      {syncError ? <div className="text-[11px] text-warn" role="status">{syncError}</div> : <div className="text-[11px] text-muted">Saved in this browser and on the backend.</div>}

      <Panel title="Display" bodyClass="grid gap-3 sm:grid-cols-2">
        <Field label="Theme">
          <Segmented value={settings.theme} options={["dark", "light"] as const} onChange={(theme) => update({ theme })} label="Theme" />
        </Field>
        <Field label="Dashboard layout" hint="New: market-regime banner and research summary on top. Classic: the original dashboard. Nothing is removed in either.">
          <Segmented value={settings.layout} options={[{ v: "new", l: "New" }, { v: "classic", l: "Classic" }]} onChange={(layout) => update({ layout })} label="Dashboard layout" />
        </Field>
        <Field label="Time zone">
          <select className={inputCls} value={settings.timezone} onChange={(e) => update({ timezone: e.target.value })} aria-label="Time zone">
            {TIMEZONES.map((t) => <option key={t} value={t}>{t || "Browser local time"}</option>)}
          </select>
        </Field>
        <Field label="Default crypto asset">
          <select className={inputCls} value={settings.default_asset} onChange={(e) => update({ default_asset: e.target.value })} aria-label="Default asset">
            {ASSETS.map((a) => <option key={a}>{a}</option>)}
          </select>
        </Field>
        <Field label={`Quote refresh: every ${settings.refresh_seconds}s`} hint="Lower values make more requests to the backend; providers are cached and rate-limited server-side.">
          <input type="range" min={5} max={120} step={5} value={settings.refresh_seconds} onChange={(e) => update({ refresh_seconds: Number(e.target.value) })} aria-label="Refresh interval seconds" />
        </Field>
      </Panel>

      <Panel title="Overview panels">
        <div className="grid grid-cols-1 gap-1 sm:grid-cols-2">
          {OVERVIEW_PANELS.map((p) => (
            <label key={p.id} className="flex items-center gap-2 text-xs">
              <input type="checkbox" checked={settings.panels[p.id] !== false} onChange={(e) => update({ panels: { ...settings.panels, [p.id]: e.target.checked } })} />
              {p.label}
            </label>
          ))}
        </div>
      </Panel>

      <Panel title="About data & safety" bodyClass="space-y-1 text-[11px] text-muted">
        <p>Backend API: <span className="num text-fg">{API_BASE}</span></p>
        <p>This is a research and paper-trading tool. It never places real orders, never connects wallets and never asks for private keys. Every balance and P&amp;L is simulated.</p>
        <p>Data labels: LIVE = real-time provider data; DELAYED = provider-delayed quotes; HISTORICAL = stored bars; CACHED = last good value after a failed refresh; SIMULATED / HYPOTHETICAL = produced by this app&apos;s models.</p>
        <p>API keys (Finnhub, Anthropic, SEC contact) are set as server environment variables and are never exposed to this page.</p>
      </Panel>
    </div>
  );
}
