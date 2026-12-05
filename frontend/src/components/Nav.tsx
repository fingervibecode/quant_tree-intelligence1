"use client";

import clsx from "clsx";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { useEffect, useState } from "react";
import { useApi } from "@/lib/useApi";
import { useSettings } from "@/lib/settings";

export const NAV = [
  { href: "/", label: "Overview" },
  { href: "/markets", label: "Markets" },
  { href: "/stocks", label: "Stock Intelligence" },
  { href: "/models", label: "AI Models" },
  { href: "/quant", label: "Quant Engine" },
  { href: "/news", label: "News Intelligence" },
  { href: "/calendar", label: "Economic Calendar" },
  { href: "/paper", label: "Paper Trading" },
  { href: "/backtest", label: "Backtesting" },
  { href: "/analytics", label: "Analytics" },
  { href: "/system", label: "System" },
  { href: "/settings", label: "Settings" },
];

interface Health { status: string; db: boolean; time: string }

function BackendStatus({ h }: { h: ReturnType<typeof useApi<Health>> }) {
  const offline = !!h.error;
  return (
    <span
      data-testid="backend-status"
      title={offline ? `Backend unreachable: ${h.error?.message}` : "Backend reachable"}
      className={clsx("inline-flex items-center gap-1.5 text-[11px]", offline ? "text-down" : h.data ? "text-up" : "text-muted")}
    >
      <span className={clsx("h-2 w-2 rounded-full", offline ? "bg-down" : h.data ? "live-dot bg-up" : "bg-muted")} />
      {offline ? "API OFFLINE" : h.data ? (h.data.status === "ok" ? "API OK" : "API DEGRADED") : "CONNECTING"}
    </span>
  );
}

function OfflineBanner({ h }: { h: ReturnType<typeof useApi<Health>> }) {
  if (!h.error) return null;
  return (
    <div role="alert" className="border-b border-down/40 bg-down/10 px-4 py-1.5 text-center text-xs text-down">
      Backend offline — figures shown below are the last values received and are <b>not live</b>. Retrying automatically.
    </div>
  );
}

export function Nav() {
  const path = usePathname();
  const [open, setOpen] = useState(false);
  const { settings, update } = useSettings();
  const h = useApi<Health>("/health", 15000, 8000);
  useEffect(() => setOpen(false), [path]); // also covers browser back/forward
  const active = (href: string) => (href === "/" ? path === "/" : path.startsWith(href));
  return (
    <header className="sticky top-0 z-40 border-b border-line bg-bg/95 backdrop-blur">
      <div className="flex h-11 items-center gap-3 px-3">
        {/* The logo may shrink (truncate) on narrow screens; the controls on the right never do. */}
        <Link href="/" className="flex min-w-0 items-center gap-2 xl:shrink-0" aria-label="QUANT TREE INTELLIGENCE home">
          <svg width="20" height="20" viewBox="0 0 24 24" aria-hidden className="shrink-0 text-accent">
            <path fill="currentColor" d="M12 2l3 5h-2v3l4 3h-3v3l4 3h-5v3h-2v-3H6l4-3V13H7l4-3V7H9z" />
          </svg>
          {/* Between xl and 2xl the full nav is shown, so the wordmark is abbreviated to make room for it. */}
          <span className="truncate text-[13px] font-bold tracking-[0.08em] sm:tracking-[0.18em] xl:hidden 2xl:inline">
            QUANT TREE <span className="text-accent">INTELLIGENCE</span>
          </span>
          <span className="hidden text-[13px] font-bold tracking-[0.18em] xl:inline 2xl:hidden" aria-hidden>
            QT<span className="text-accent">I</span>
          </span>
        </Link>
        <nav aria-label="Main" className="hidden min-w-0 flex-1 items-center gap-0.5 overflow-x-auto xl:flex">
          {NAV.map((n) => (
            <Link
              key={n.href}
              href={n.href}
              aria-current={active(n.href) ? "page" : undefined}
              className={clsx(
                "whitespace-nowrap rounded px-2 py-1 text-[12px] font-medium",
                active(n.href) ? "bg-accent/10 text-accent" : "text-muted hover:text-fg",
              )}
            >
              {n.label}
            </Link>
          ))}
        </nav>
        <div className="ml-auto flex shrink-0 items-center gap-2 sm:gap-3">
          <span className="hidden rounded border border-sim/50 px-1.5 py-px text-[10px] font-semibold uppercase tracking-wider text-sim sm:inline xl:hidden 2xl:inline" title="Research & paper trading only. No real orders are ever placed.">
            Research · Paper only
          </span>
          <BackendStatus h={h} />
          <button
            aria-label={`Switch to ${settings.theme === "dark" ? "light" : "dark"} theme`}
            onClick={() => update({ theme: settings.theme === "dark" ? "light" : "dark" })}
            className="rounded border border-line px-1.5 py-0.5 text-xs text-muted hover:text-fg"
          >
            {settings.theme === "dark" ? "☀" : "☾"}
          </button>
          <button
            aria-label="Open navigation menu"
            aria-expanded={open}
            onClick={() => setOpen((o) => !o)}
            className="rounded border border-line px-2 py-0.5 text-sm xl:hidden"
          >
            ☰
          </button>
        </div>
      </div>
      {open && (
        <nav aria-label="Mobile" className="grid grid-cols-2 gap-1 border-t border-line bg-panel p-2 sm:grid-cols-3 xl:hidden">
          {NAV.map((n) => (
            <Link
              key={n.href}
              href={n.href}
              aria-current={active(n.href) ? "page" : undefined}
              onClick={() => setOpen(false)}
              className={clsx("rounded px-3 py-2.5 text-sm", active(n.href) ? "bg-accent/10 text-accent" : "text-fg hover:bg-panel2")}
            >
              {n.label}
            </Link>
          ))}
        </nav>
      )}
      <OfflineBanner h={h} />
    </header>
  );
}
