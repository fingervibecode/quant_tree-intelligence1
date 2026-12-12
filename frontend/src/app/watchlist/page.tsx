"use client";

import clsx from "clsx";
import Link from "next/link";
import { Fragment, useState } from "react";
import { AnalysisView } from "@/components/AnalysisView";
import { ClassBadge } from "@/components/intel";
import { Button, Empty, ErrorBox, Freshness, inputCls, LoadingBlock, Panel, Pill } from "@/components/ui";
import { del, post } from "@/lib/api";
import type { Analysis } from "@/lib/agentTypes";
import type { Quote } from "@/lib/types";
import { fmtFrac, fmtPrice, fmtTime, signClass } from "@/lib/format";
import { useApi } from "@/lib/useApi";

interface Detail {
  symbol: string; kind: string; added_at: string; source: string; reason: string; status: string; status_note: string;
  added_price: number | null; analysis: (Analysis & { opportunity?: { evaluation?: { score: number; class: string; class_text: string }; generated_at?: string } }) | null;
  score: number | null; price: number | null;
}
const STATUS_TONE: Record<string, "up" | "down" | "warn" | "muted" | "accent"> = { watching: "accent", strengthening: "up", weakening: "warn", invalidated: "down" };

export default function WatchlistPage() {
  const det = useApi<{ items: Detail[] }>("/watchlist/details", 120000);
  const quotes = useApi<{ items: Quote[] }>("/stocks/watchlist", 120000, 60000);
  const [sym, setSym] = useState("");
  const [msg, setMsg] = useState<string>();
  const [busy, setBusy] = useState(false);
  const [open, setOpen] = useState<string | null>(null);
  const q = new Map((quotes.data?.items ?? []).map((x) => [x.symbol, x]));

  const run = async (fn: () => Promise<unknown>, ok: string) => {
    setBusy(true); setMsg(undefined);
    try { await fn(); setMsg(ok); } catch (e) { setMsg((e as Error).message); } finally { setBusy(false); det.reload(); quotes.reload(); }
  };

  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h1 className="text-sm font-semibold uppercase tracking-[0.2em] text-muted">Watchlist</h1>
        <form className="flex items-center gap-2" onSubmit={(e) => { e.preventDefault(); const s = sym.trim().toUpperCase(); if (s) run(() => post(`/stocks/watchlist/${encodeURIComponent(s)}`), `${s} added.`).then(() => setSym("")); }}>
          <input aria-label="Ticker to add" className={clsx(inputCls, "w-32")} placeholder="Add ticker" value={sym} onChange={(e) => setSym(e.target.value)} />
          <Button type="submit" variant="primary" disabled={busy}>Add</Button>
        </form>
      </div>
      <p className="text-[11px] text-muted">
        Symbols added by <b>AI discovery</b> come with the analysis that triggered them and a status that updates as new data arrives. Being on the
        watchlist never causes a purchase: the agent decides only by its own rules.
      </p>
      {msg && <p className="text-[11px] text-muted" role="status">{msg}</p>}
      <Panel title="Symbols" right={<Freshness at={det.updatedAt} stale={det.stale} budgetS={600} />}>
        {det.error && !det.data && <ErrorBox error={det.error} onRetry={det.reload} />}
        {!det.data && !det.error && <LoadingBlock rows={6} />}
        {det.data && (det.data.items.length ? (
          <div className="overflow-x-auto">
            <table className="w-full min-w-[900px] text-[12px]">
              <thead className="text-left text-[10px] uppercase tracking-wider text-muted [&_th]:px-1.5">
                <tr><th className="py-1">Ticker</th><th>Source</th><th>Status</th><th className="text-right">Price</th><th className="text-right">Day</th><th className="text-right">Since added</th><th className="text-right">Score</th><th>AI recommendation</th><th>Added</th><th>Reason / status note</th><th /></tr>
              </thead>
              <tbody className="[&_td]:px-1.5">
                {det.data.items.map((w) => {
                  const qt = q.get(w.symbol);
                  const px = qt?.price ?? w.price;
                  const since = w.added_price && px ? px / w.added_price - 1 : null;
                  return (
                    <Fragment key={w.symbol}>
                      <tr className="border-t border-line align-top">
                        <td className="py-1 font-semibold"><Link href={`/stocks?s=${encodeURIComponent(w.symbol)}`} className="hover:text-accent">{w.symbol}</Link><div className="text-[10px] font-normal text-muted">{String(qt?.extra?.name ?? w.kind)}</div></td>
                        <td><Pill tone={w.source === "ai_discovery" ? "sim" : "muted"}>{w.source.replace("_", " ")}</Pill></td>
                        <td><Pill tone={STATUS_TONE[w.status] ?? "muted"}>{w.status}</Pill></td>
                        <td className="num text-right">{fmtPrice(px)}</td>
                        <td className={clsx("num text-right", signClass(qt?.change_24h_pct))}>{qt?.change_24h_pct !== undefined && qt?.change_24h_pct !== null ? fmtFrac(qt.change_24h_pct / 100) : "—"}</td>
                        <td className={clsx("num text-right", signClass(since))}>{fmtFrac(since)}</td>
                        <td className="num text-right">{w.score?.toFixed(2) ?? "—"}</td>
                        <td className="text-[11px]">{w.analysis?.opportunity?.evaluation ? (
                          <Link href={`/opportunities?symbol=${encodeURIComponent(w.symbol)}`} className="inline-flex flex-col gap-0.5 hover:opacity-80" title="Open the full AI Buy Opportunity analysis">
                            <ClassBadge cls={w.analysis.opportunity.evaluation.class} text={w.analysis.opportunity.evaluation.class_text} />
                            <span className="num text-muted">{w.analysis.opportunity.evaluation.score.toFixed(0)}/100{w.analysis.opportunity.generated_at && ` · ${w.analysis.opportunity.generated_at.slice(0, 10)}`}</span>
                          </Link>) : <Link href={`/opportunities?symbol=${encodeURIComponent(w.symbol)}`} className="text-accent hover:underline">assess</Link>}</td>
                        <td className="text-[11px] text-muted">{fmtTime(w.added_at)}</td>
                        <td className="max-w-[320px] text-[11px]">{w.status_note || w.reason || <span className="text-muted">manual</span>}</td>
                        <td className="whitespace-nowrap pl-2 text-[11px]">
                          {w.analysis?.points && <button type="button" className="text-accent hover:underline" onClick={() => setOpen(open === w.symbol ? null : w.symbol)}>{open === w.symbol ? "hide" : "analysis"}</button>}
                          {" · "}
                          <Link href={`/chart?s=${encodeURIComponent(w.symbol)}`} className="text-accent hover:underline">chart</Link>
                          {" · "}
                          <button type="button" className="text-down hover:underline" disabled={busy} onClick={() => run(() => del(`/stocks/watchlist/${encodeURIComponent(w.symbol)}`), `${w.symbol} removed.`)}>remove</button>
                        </td>
                      </tr>
                      {open === w.symbol && w.analysis?.points && (
                        <tr className="bg-bg2"><td colSpan={11} className="p-3"><AnalysisView a={w.analysis} /></td></tr>
                      )}
                    </Fragment>
                  );
                })}
              </tbody>
            </table>
          </div>
        ) : <Empty>Your watchlist is empty.</Empty>)}
      </Panel>
    </div>
  );
}
