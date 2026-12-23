"use client";

import clsx from "clsx";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { useEffect, useRef, useState } from "react";
import { useApi } from "@/lib/useApi";
import { useSettings } from "@/lib/settings";

/** Primary sections (short label in the desktop bar, full name for screen readers and the mobile menu). */
export const NAV = [
  { href: "/", label: "Dashboard", short: "Dashboard" },
  { href: "/agent", label: "AI Trading Agent", short: "AI Agent" },
  { href: "/vix", label: "VIX Intelligence", short: "VIX" },
  { href: "/opportunities", label: "AI Buy Opportunities", short: "Buy Opps" },
  { href: "/tactics", label: "Tactics", short: "Tactics" },
  { href: "/hot-stocks", label: "Top 3 Hot Stocks", short: "Top 3" },
  { href: "/solana", label: "Solana Intelligence", short: "Solana" },
  { href: "/gold", label: "Gold Intelligence", short: "Gold" },
  { href: "/scanner", label: "Market Scanner", short: "Scanner" },
  { href: "/chart", label: "Advanced Chart Analysis", short: "Charts" },
  { href: "/portfolio", label: "Portfolio", short: "Portfolio" },
  { href: "/trades", label: "Trade History", short: "Trades" },
  { href: "/learned", label: "What the AI Has Learned", short: "Learned" },
  { href: "/news", label: "Global News", short: "News" },
  { href: "/watchlist", label: "Watchlist", short: "Watchlist" },
  { href: "/assistant", label: "AI Assistant", short: "Assistant" },
  { href: "/settings", label: "Settings", short: "Settings" },
];
/** Research system (decision engine v2, company research, horizons), grouped under "Research". */
export const RESEARCH = [
  { href: "/conviction", label: "High-Conviction Opportunities" },
  { href: "/day-trading", label: "Day Trading" },
  { href: "/long-term", label: "Long-Term Investing" },
  { href: "/research", label: "Company Research" },
  { href: "/reversals", label: "Historical Lows & Reversals" },
  { href: "/regime", label: "Market Regime" },
  { href: "/events", label: "Earnings & Event Calendar" },
  { href: "/alerts", label: "Opportunity Alerts" },
  { href: "/performance", label: "Performance & Benchmarks" },
  { href: "/accuracy", label: "Prediction Accuracy" },
];
/** Existing research tools, grouped under "More". */
export const MORE = [
  { href: "/markets", label: "Markets" },
  { href: "/stocks", label: "Stock Intelligence" },
  { href: "/models", label: "AI Models" },
  { href: "/quant", label: "Quant Engine" },
  { href: "/calendar", label: "Economic Calendar" },
  { href: "/paper", label: "Paper Trading" },
  { href: "/backtest", label: "Backtesting" },
  { href: "/analytics", label: "Analytics" },
  { href: "/system", label: "System" },
];

function Bell() {
  const n = useApi<{ unread: number }>("/notifications?limit=1&unread_only=true", 60000, 8000);
  const unread = n.data?.unread ?? 0;
  return (
    <Link href="/agent" aria-label={`Notifications${unread ? ` (${unread} unread)` : ""}`} title="Agent & watchlist notifications"
      className="relative rounded border border-line px-1.5 py-0.5 text-xs text-muted hover:text-fg">
      🔔
      {unread > 0 && <span className="num absolute -right-1.5 -top-1.5 rounded-full bg-accent px-1 text-[9px] font-bold text-bg">{unread > 99 ? "99+" : unread}</span>}
    </Link>
  );
}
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
  const [more, setMore] = useState(false);
  const [res, setRes] = useState(false);
  const moreRef = useRef<HTMLDivElement>(null);
  const resRef = useRef<HTMLDivElement>(null);
  const { settings, update } = useSettings();
  const h = useApi<Health>("/health", 15000, 8000);
  useEffect(() => { setOpen(false); setMore(false); setRes(false); }, [path]); // also covers browser back/forward
  useEffect(() => {
    if (!more) return;
    const close = (e: MouseEvent) => { if (moreRef.current && !moreRef.current.contains(e.target as Node)) setMore(false); };
    document.addEventListener("mousedown", close);
    return () => document.removeEventListener("mousedown", close);
  }, [more]);
  useEffect(() => {
    if (!res) return;
    const close = (e: MouseEvent) => { if (resRef.current && !resRef.current.contains(e.target as Node)) setRes(false); };
    document.addEventListener("mousedown", close);
    return () => document.removeEventListener("mousedown", close);
  }, [res]);
  const active = (href: string) => (href === "/" ? path === "/" : path.startsWith(href));
  const moreActive = MORE.some((m) => active(m.href));
  const resActive = RESEARCH.some((m) => active(m.href));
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
        <nav aria-label="Main" className="hidden min-w-0 flex-1 items-center gap-0 xl:flex 2xl:gap-0.5">
          <div ref={resRef} className="relative">
            <button type="button" aria-expanded={res} aria-haspopup="true" onClick={() => setRes((m) => !m)}
              className={clsx("mr-1 whitespace-nowrap rounded border px-1.5 py-1 text-[12px] font-semibold", resActive ? "border-accent/60 bg-accent/10 text-accent" : "border-accent/30 text-accent hover:bg-accent/5")}>
              Research ▾
            </button>
            {res && (
              <nav aria-label="Research sections" className="absolute left-0 top-8 z-50 w-60 rounded border border-line bg-panel p-1 shadow-lg">
                {RESEARCH.map((m) => (
                  <Link key={m.href} href={m.href} aria-current={active(m.href) ? "page" : undefined} onClick={() => setRes(false)}
                    className={clsx("block rounded px-2 py-1.5 text-[12px]", active(m.href) ? "bg-accent/10 text-accent" : "text-fg hover:bg-panel2")}>
                    {m.label}
                  </Link>
                ))}
              </nav>
            )}
          </div>
          <Link href="/11skill" aria-label="11SKILL Intelligence Center" title="11SKILL Intelligence Center – eleven trading skills and a consensus engine"
            aria-current={active("/11skill") ? "page" : undefined}
            className={clsx("mr-0.5 whitespace-nowrap rounded border px-1.5 py-1 text-[12px] font-bold", active("/11skill") ? "border-sim/70 bg-sim/15 text-sim" : "border-sim/40 text-sim hover:bg-sim/10")}>
            11SKILL
          </Link>
          {NAV.map((n) => (
            <Link
              key={n.href}
              href={n.href}
              aria-label={n.label}
              title={n.label}
              aria-current={active(n.href) ? "page" : undefined}
              className={clsx(
                "whitespace-nowrap rounded px-1 py-1 text-[12px] font-medium 2xl:px-2",
                active(n.href) ? "bg-accent/10 text-accent" : "text-muted hover:text-fg",
              )}
            >
              {n.short}
            </Link>
          ))}
          <div ref={moreRef} className="relative">
            <button type="button" aria-expanded={more} aria-haspopup="true" onClick={() => setMore((m) => !m)}
              className={clsx("whitespace-nowrap rounded px-1 py-1 text-[12px] font-medium 2xl:px-2", moreActive ? "bg-accent/10 text-accent" : "text-muted hover:text-fg")}>
              More ▾
            </button>
            {more && (
              <nav aria-label="More sections" className="absolute right-0 top-8 z-50 w-48 rounded border border-line bg-panel p-1 shadow-lg">
                {MORE.map((m) => (
                  <Link key={m.href} href={m.href} aria-current={active(m.href) ? "page" : undefined} onClick={() => setMore(false)}
                    className={clsx("block rounded px-2 py-1.5 text-[12px]", active(m.href) ? "bg-accent/10 text-accent" : "text-fg hover:bg-panel2")}>
                    {m.label}
                  </Link>
                ))}
              </nav>
            )}
          </div>
        </nav>
        <div className="ml-auto flex shrink-0 items-center gap-2 sm:gap-3">
          <span className="hidden rounded border border-sim/50 px-1.5 py-px text-[10px] font-semibold uppercase tracking-wider text-sim sm:inline xl:hidden 2xl:inline" title="Research & paper trading only. No real orders are ever placed.">
            Research · Paper only
          </span>
          <Bell />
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
          <Link href="/11skill" aria-current={active("/11skill") ? "page" : undefined} onClick={() => setOpen(false)}
            className={clsx("col-span-full rounded border border-sim/40 px-3 py-2.5 text-sm font-bold text-sim", active("/11skill") && "bg-sim/15")}>
            11SKILL Intelligence Center
          </Link>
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
          <div className="col-span-full mt-1 border-t border-line pt-1 text-[10px] uppercase tracking-wider text-muted">Research</div>
          {RESEARCH.map((n) => (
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
          <div className="col-span-full mt-1 border-t border-line pt-1 text-[10px] uppercase tracking-wider text-muted">More tools</div>
          {MORE.map((n) => (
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
