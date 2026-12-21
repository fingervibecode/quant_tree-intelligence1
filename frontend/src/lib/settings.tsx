"use client";

import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState } from "react";
import { api, put } from "./api";

export type Theme = "dark" | "light";
export interface Settings {
  theme: Theme;
  timezone: string; // "" = browser local
  panels: Record<string, boolean>;
  default_asset: string;
  refresh_seconds: number;
  /** "new" = research layout (regime banner, research hub); "classic" = the original dashboard. */
  layout: "new" | "classic";
}

export const OVERVIEW_PANELS: { id: string; label: string }[] = [
  { id: "prices", label: "Crypto prices" },
  { id: "prediction", label: "AI prediction" },
  { id: "equities", label: "Equities & indices" },
  { id: "macro", label: "Macro" },
  { id: "news", label: "News" },
  { id: "sentiment", label: "News sentiment" },
  { id: "calendar", label: "Upcoming events" },
  { id: "system", label: "System & data feeds" },
];

const DEFAULTS: Settings = {
  theme: "dark",
  timezone: "",
  panels: Object.fromEntries(OVERVIEW_PANELS.map((p) => [p.id, true])),
  default_asset: "BTC",
  refresh_seconds: 15,
  layout: "new",
};
const KEY = "qti.settings.v1";

interface Ctx {
  settings: Settings;
  update: (patch: Partial<Settings>) => void;
  syncError: string | null;
}
const SettingsContext = createContext<Ctx>({ settings: DEFAULTS, update: () => {}, syncError: null });

export function SettingsProvider({ children }: { children: React.ReactNode }) {
  const [settings, setSettings] = useState<Settings>(DEFAULTS);
  const [syncError, setSyncError] = useState<string | null>(null);

  useEffect(() => {
    try {
      const raw = localStorage.getItem(KEY);
      if (raw) setSettings((s) => ({ ...s, ...JSON.parse(raw) }));
    } catch {
      /* corrupted local settings: ignore and keep defaults */
    }
    // Server copy wins when available (persists across devices / browsers).
    api<Partial<Settings>>("/settings")
      .then((srv) => {
        if (srv && Object.keys(srv).length) setSettings((s) => ({ ...s, ...srv, panels: { ...s.panels, ...(srv.panels ?? {}) } }));
      })
      .catch(() => setSyncError("Settings stored locally only (backend unreachable)"));
  }, []);

  useEffect(() => {
    document.documentElement.dataset.theme = settings.theme;
  }, [settings.theme]);

  // Persist locally whenever settings change (after the initial load).
  const loaded = useRef(false);
  useEffect(() => {
    if (!loaded.current) {
      loaded.current = true;
      return;
    }
    try {
      localStorage.setItem(KEY, JSON.stringify(settings));
    } catch {
      /* storage full / disabled */
    }
  }, [settings]);

  const update = useCallback((patch: Partial<Settings>) => {
    // State updaters must stay pure (StrictMode runs them twice), so the backend write happens outside.
    setSettings((s) => ({ ...s, ...patch }));
    put("/settings", patch)
      .then(() => setSyncError(null))
      .catch(() => setSyncError("Could not save settings to the backend; saved in this browser only"));
  }, []);

  const value = useMemo(() => ({ settings, update, syncError }), [settings, update, syncError]);
  return <SettingsContext.Provider value={value}>{children}</SettingsContext.Provider>;
}

export const useSettings = () => useContext(SettingsContext);
