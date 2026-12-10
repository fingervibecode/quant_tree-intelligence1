"use client";

import Link from "next/link";
import { useState } from "react";
import { ExplainButton, KindTag, KV } from "@/components/trading";
import { Button, Pill } from "@/components/ui";
import { post } from "@/lib/api";
import type { Analysis } from "@/lib/agentTypes";
import { fmtPrice } from "@/lib/format";

/** The 10-point rules-based analysis with entry / stop / targets and data-kind labels. */
export function AnalysisView({ a }: { a: Analysis }) {
  const [msg, setMsg] = useState<string>();
  return (
    <div className="space-y-2 text-[12px]">
      <div className="flex flex-wrap items-center gap-2">
        <b className="text-base">{a.symbol}</b>
        <span className="text-muted">{a.company?.name}</span>
        {a.company?.sector && <Pill>{a.company.sector}</Pill>}
        <span className="num">${fmtPrice(a.price)}</span>
        <span className="text-muted">score <b className="num text-fg">{a.score.toFixed(2)}</b> <ExplainButton topic="score" /></span>
        <span className="text-[10px] text-muted">data as of {a.as_of.slice(0, 10)}</span>
        <span className="ml-auto flex gap-1">
          <Link href={`/chart?s=${encodeURIComponent(a.symbol)}`} className="rounded border border-line px-2 py-0.5 text-[11px] hover:border-accent">Chart analysis</Link>
          <Link href={`/stocks?s=${encodeURIComponent(a.symbol)}`} className="rounded border border-line px-2 py-0.5 text-[11px] hover:border-accent">Detail</Link>
          <Button onClick={() => post(`/stocks/watchlist/${encodeURIComponent(a.symbol)}`).then(() => setMsg("Added to watchlist (no order placed).")).catch((e: Error) => setMsg(e.message))}>+ Watchlist</Button>
        </span>
      </div>
      {msg && <p className="text-[11px] text-muted" role="status">{msg}</p>}
      <div className="grid grid-cols-2 gap-2 sm:grid-cols-5">
        <KV k="Entry zone" v={`${fmtPrice(a.levels.entry_low)}–${fmtPrice(a.levels.entry_high)}`} />
        <KV k="Stop" v={<span className="text-down">{fmtPrice(a.levels.stop)}</span>} />
        <KV k="Target 1" v={<span className="text-up">{fmtPrice(a.levels.target_1)}</span>} />
        <KV k="Target 2" v={<span className="text-up">{fmtPrice(a.levels.target_2)}</span>} />
        <KV k={<>R/R <ExplainButton topic="risk_reward" /></>} v={a.levels.risk_reward_t1 ? `${a.levels.risk_reward_t1.toFixed(1)}R` : "—"} />
      </div>
      <ol className="grid grid-cols-1 gap-2 md:grid-cols-2">
        {a.points.map((p) => (
          <li key={p.n} className="rounded border border-line p-2">
            <div className="mb-1 flex items-center gap-2 font-semibold"><span className="num text-muted">{p.n}.</span>{p.title}<KindTag kind={p.kind} /></div>
            <ul className="list-disc space-y-0.5 pl-4 text-[11px]">{p.items.map((it, i) => <li key={i}>{it}</li>)}</ul>
          </li>
        ))}
      </ol>
      {a.catalysts.length > 0 && (
        <div><div className="text-[10px] uppercase tracking-wider text-muted">Recent news</div>
          <ul className="text-[11px]">{a.catalysts.map((c) => <li key={c.url}><a className="text-accent hover:underline" href={c.url} target="_blank" rel="noreferrer noopener">{c.headline}</a> <span className="text-muted">· {c.source} · {c.published_at.slice(0, 16).replace("T", " ")} UTC</span></li>)}</ul>
        </div>
      )}
      <div className="text-[11px]"><span className="text-[10px] uppercase tracking-wider text-muted">Risks: </span>{a.risks.join(" · ")}</div>
      <p className="text-[10px] text-muted">{a.disclaimer} Legend: <KindTag kind="fact" /> observed data · <KindTag kind="estimate" /> computed level · <KindTag kind="interpretation" /> rules-based reading.</p>
    </div>
  );
}
