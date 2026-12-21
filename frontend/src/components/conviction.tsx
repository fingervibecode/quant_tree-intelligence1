"use client";

import clsx from "clsx";
import Link from "next/link";
import { useState } from "react";
import { Bullets, Checklist, HorizonBadge, ScoreBar } from "@/components/researchUi";
import { ExplainButton, KV } from "@/components/trading";
import { Pill } from "@/components/ui";
import { fmtFrac, fmtNum, fmtPrice } from "@/lib/format";
import type { ConvItem } from "@/lib/researchTypes";

const GROUP_LABEL: Record<string, string> = { fundamental: "Fundamental", corporate: "Corporate", technical: "Technical", context: "Market context" };
const LT_TONE: Record<string, "up" | "accent" | "warn" | "down" | "muted"> = {
  undervalued_quality: "up", fairly_valued_quality: "accent", overvalued: "warn", distressed: "down", value_trap: "down", mixed: "muted",
};

export function labelTone(label: string): "up" | "accent" | "warn" | "down" | "muted" {
  if (label.startsWith("High")) return "up";
  if (label.startsWith("Interesting")) return "accent";
  if (label.startsWith("Watch")) return "warn";
  return "down";
}

export function ConvictionCard({ x, defaultOpen = false }: { x: ConvItem; defaultOpen?: boolean }) {
  const [open, setOpen] = useState(defaultOpen);
  const groups = Object.entries(x.components).reduce<Record<string, [string, ConvItem["components"][string]][]>>((acc, [k, c]) => {
    (acc[c.group] ??= []).push([k, c]);
    return acc;
  }, {});
  const lt = x.long_term;
  const ne = x.research_summary?.next_earnings;
  return (
    <article className={clsx("rounded-md border bg-panel p-3", x.total.high_conviction ? "border-up/60" : "border-line")} data-testid="conviction-card">
      <header className="flex flex-wrap items-center gap-x-3 gap-y-1">
        <Link href={`/research?s=${x.symbol}`} className="text-base font-semibold hover:underline">{x.symbol}</Link>
        <span className="text-[11px] text-muted">{x.company}</span>
        <HorizonBadge h={x.horizon === "long_term" ? "long_term" : "swing"} />
        <Pill tone={labelTone(x.total.label)}>{x.total.label}</Pill>
        {lt && <Pill tone={LT_TONE[lt.classification] ?? "muted"}>{lt.label}</Pill>}
        <span className="num text-sm">{fmtPrice(x.price)}</span>
        <span className="ml-auto text-right">
          <span className="num text-lg font-semibold">{x.total.score}</span><span className="text-[11px] text-muted">/100</span>
          <span className="block text-[9px] text-muted">opportunity quality · not a probability <ExplainButton topic="opportunity_score" label="ⓘ" /></span>
        </span>
      </header>
      <div className="mt-2 grid gap-3 md:grid-cols-2">
        <div>
          <div className="text-[10px] font-semibold uppercase tracking-wider text-muted">Why it is interesting</div>
          <Bullets items={x.narrative.why_interesting.slice(0, 4)} tone="up" />
          <div className="mt-1 text-[10px] font-semibold uppercase tracking-wider text-muted">Why now</div>
          <Bullets items={x.narrative.why_now.slice(0, 3)} />
        </div>
        <div>
          <div className="text-[10px] font-semibold uppercase tracking-wider text-muted">Not yet confirmed</div>
          <Bullets items={x.narrative.not_yet.slice(0, 4)} tone="warn" />
          <div className="mt-1 text-[10px] font-semibold uppercase tracking-wider text-muted">Main risks</div>
          <Bullets items={x.narrative.risks.slice(0, 3)} tone="down" />
        </div>
      </div>
      <div className="mt-2 grid gap-2 text-[11px] md:grid-cols-4">
        <KV k="Stop / invalidation" v={fmtPrice(x.risk_reward?.stop)} />
        <KV k="Target" v={fmtPrice(x.risk_reward?.target)} />
        <KV k="Reward / risk" v={fmtNum(x.risk_reward?.rr, 2)} />
        <KV k="Next earnings" v={ne ? `${ne.date?.slice(0, 10)} (${ne.status ?? (ne.confirmed ? "confirmed" : "estimated")})` : "—"} />
      </div>
      {x.total.caps.length > 0 && <div className="mt-1 text-[11px] text-warn">Score capped: {x.total.caps.join("; ")}</div>}
      <button type="button" onClick={() => setOpen((o) => !o)} aria-expanded={open} className="mt-2 text-[11px] text-accent hover:underline">
        {open ? "Hide score breakdown ▲" : "Score breakdown, catalysts and invalidation ▼"}
      </button>
      {open && (
        <div className="mt-2 grid gap-3 border-t border-line pt-2 lg:grid-cols-3">
          <div className="space-y-2 lg:col-span-2">
            {Object.entries(groups).map(([g, items]) => (
              <div key={g}>
                <div className="text-[10px] font-semibold uppercase tracking-wider text-muted">{GROUP_LABEL[g] ?? g}{x.total.supportive_groups.includes(g) && <span className="text-up"> · supportive</span>}</div>
                {items.map(([k, c]) => (
                  <div key={k} className="grid grid-cols-[150px_1fr] items-center gap-2 py-0.5 text-[11px]" title={c.why}>
                    <span className="truncate">{c.label}</span>
                    <div><ScoreBar score={c.score} label={c.label} /><div className="text-[10px] text-muted">{c.why}</div></div>
                  </div>
                ))}
              </div>
            ))}
            <div className="text-[10px] text-muted">Data coverage {fmtFrac(x.total.coverage, 0, false)} · {x.total.note}</div>
          </div>
          <div className="space-y-2">
            <div><div className="text-[10px] font-semibold uppercase tracking-wider text-muted">Catalysts</div><Bullets items={x.narrative.catalysts} /></div>
            <div><div className="text-[10px] font-semibold uppercase tracking-wider text-muted">Invalidation</div><Bullets items={x.narrative.invalidation} tone="down" /></div>
            {x.gates && <div><div className="text-[10px] font-semibold uppercase tracking-wider text-muted">Decision-engine v2 gates</div><Checklist checks={x.gates.checks} /></div>}
            {lt && (
              <div>
                <div className="text-[10px] font-semibold uppercase tracking-wider text-muted">Long-term thesis</div>
                <Bullets items={lt.thesis} />
                <div className="text-[10px] text-muted">{lt.label_basis}</div>
              </div>
            )}
          </div>
        </div>
      )}
    </article>
  );
}
