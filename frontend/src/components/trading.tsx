"use client";

import clsx from "clsx";
import { useEffect, useRef, useState } from "react";
import { api } from "@/lib/api";

const ACTION_STYLE: Record<string, string> = {
  BUY: "border-up/60 bg-up/15 text-up",
  SELL: "border-down/60 bg-down/15 text-down",
  HOLD: "border-accent/50 bg-accent/10 text-accent",
  SKIP: "border-line text-muted",
  REDUCE: "border-warn/60 bg-warn/10 text-warn",
  CLOSED: "border-muted/50 text-muted",
  REJECTED: "border-down/50 bg-down/5 text-down line-through decoration-1",
};

/** Visual indicator for BUY / SELL / HOLD / SKIP / CLOSED / REJECTED. */
export function ActionBadge({ action, title }: { action: string; title?: string }) {
  const a = action.toUpperCase();
  return (
    <span data-testid="action-badge" title={title} className={clsx("inline-block min-w-[46px] rounded border px-1.5 py-px text-center text-[10px] font-bold tracking-wider", ACTION_STYLE[a] ?? "border-line text-muted")}>
      {a}
    </span>
  );
}

const ORDER_STYLE: Record<string, string> = {
  pending: "border-warn/50 text-warn", submitted: "border-warn/50 text-warn", filled: "border-up/50 text-up",
  rejected: "border-down/50 text-down", cancelled: "border-line text-muted",
};
const ORDER_TIP: Record<string, string> = {
  pending: "Recorded, not yet sent to the broker", submitted: "Sent; waiting for the broker's confirmation",
  filled: "Execution confirmed by the broker (simulated paper broker)", rejected: "Not executed - see reason",
  cancelled: "Cancelled before execution",
};

export function OrderStatus({ status }: { status: string }) {
  return (
    <span title={ORDER_TIP[status]} className={clsx("inline-block rounded border px-1.5 py-px text-[10px] font-semibold uppercase", ORDER_STYLE[status] ?? "border-line text-muted")}>
      {status === "filled" ? "✓ filled" : status}
    </span>
  );
}

interface Expl { title: string; simple: string; professional: string; how?: string | null; why?: string | null; limits?: string | null; example?: string | null; detailed?: string | null }

/** "Explain this to me": what it means, how it was calculated, why it matters, how it affects this stock and its
 * limitations. Simple by default; the advanced view adds the professional definition and the calculation. */
export function ExplainButton({ topic, label = "?", context, title: heading }: { topic: string; label?: string; context?: string | null; title?: string }) {
  const [open, setOpen] = useState(false);
  const [pro, setPro] = useState(false);
  const [data, setData] = useState<Expl>();
  const [err, setErr] = useState<string>();
  const box = useRef<HTMLSpanElement>(null);
  useEffect(() => {
    if (!open || data) return;
    api<Expl>(`/explain/${encodeURIComponent(topic)}`).then(setData).catch((e: Error) => setErr(e.message));
  }, [open, data, topic]);
  useEffect(() => {
    if (!open) return;
    const close = (e: MouseEvent) => { if (box.current && !box.current.contains(e.target as Node)) setOpen(false); };
    const esc = (e: KeyboardEvent) => { if (e.key === "Escape") setOpen(false); };
    document.addEventListener("mousedown", close);
    document.addEventListener("keydown", esc);
    return () => { document.removeEventListener("mousedown", close); document.removeEventListener("keydown", esc); };
  }, [open]);
  const Sec = ({ h, children }: { h: string; children: React.ReactNode }) => (
    <span className="mt-1.5 block"><span className="block text-[9px] font-semibold uppercase tracking-wider text-muted">{h}</span><span className="block leading-relaxed">{children}</span></span>
  );
  return (
    <span ref={box} className="relative inline-block">
      <button type="button" onClick={(e) => { e.stopPropagation(); setOpen((o) => !o); }} aria-expanded={open} aria-label={`Explain ${topic}`}
        className="rounded-full border border-accent/50 px-1.5 text-[10px] leading-4 text-accent hover:bg-accent/10">
        {label}
      </button>
      {open && (
        <span role="dialog" onClick={(e) => e.stopPropagation()} className="absolute left-0 top-5 z-50 block max-h-[70vh] w-80 overflow-y-auto rounded border border-line bg-panel p-2.5 text-left text-[11px] font-normal normal-case tracking-normal text-fg shadow-lg">
          {err && <span className="text-down">{err}</span>}
          {!data && !err && <span className="text-muted">Loading…</span>}
          {data && (
            <>
              <span className="mb-1 block font-semibold">{heading ?? data.title}</span>
              <Sec h="What it means">{pro ? data.professional : data.simple}</Sec>
              {pro && data.detailed && data.detailed !== data.professional && <Sec h="Detailed explanation">{data.detailed}</Sec>}
              {pro && data.how && <Sec h="How it was calculated">{data.how}</Sec>}
              {data.example && <Sec h="Example">{data.example}</Sec>}
              {data.why && <Sec h="Why it matters">{data.why}</Sec>}
              {context && <Sec h="How it affects this stock">{context}</Sec>}
              {data.limits && <Sec h="Limitations">{data.limits}</Sec>}
              <button type="button" onClick={() => setPro((p) => !p)} className="mt-2 text-[10px] text-accent hover:underline">
                {pro ? "Simpler explanation" : "Professional detail →"}
              </button>
            </>
          )}
        </span>
      )}
    </span>
  );
}

export function KV({ k, v, className }: { k: React.ReactNode; v: React.ReactNode; className?: string }) {
  return (
    <div className={clsx("flex items-baseline justify-between gap-2 border-b border-line/60 py-0.5 text-[12px] last:border-0", className)}>
      <span className="text-muted">{k}</span>
      <span className="num text-right">{v}</span>
    </div>
  );
}

export function MarketStateBadge({ state, reason }: { state: string; reason?: string | null }) {
  const map: Record<string, string> = { regular: "border-up/50 text-up", pre: "border-warn/50 text-warn", post: "border-warn/50 text-warn", closed: "border-down/40 text-down" };
  const label: Record<string, string> = { regular: "Market open", pre: "Pre-market", post: "After-hours", closed: "Market closed" };
  return (
    <span title={reason ?? undefined} className={clsx("inline-flex items-center gap-1 rounded border px-1.5 py-px text-[10px] font-semibold uppercase tracking-wider", map[state] ?? "border-line text-muted")}>
      {state === "regular" && <span className="live-dot h-1.5 w-1.5 rounded-full bg-up" />}
      {label[state] ?? state}
    </span>
  );
}

/** Data-kind label for analysis items: fact / estimate / interpretation. */
export function KindTag({ kind }: { kind: string }) {
  const map: Record<string, string> = { fact: "border-accent/40 text-accent", estimate: "border-warn/40 text-warn", interpretation: "border-sim/40 text-sim", unavailable: "border-line text-muted" };
  return <span className={clsx("rounded border px-1 py-px text-[9px] uppercase tracking-wider", map[kind] ?? "border-line text-muted")}>{kind}</span>;
}
