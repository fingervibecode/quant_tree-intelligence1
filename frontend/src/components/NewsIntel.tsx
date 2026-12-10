"use client";

import clsx from "clsx";
import { useState } from "react";
import { Empty, ErrorBox, Freshness, LoadingBlock, Panel, Pill } from "@/components/ui";
import { fmtFrac, fmtPrice, signClass } from "@/lib/format";
import { useApi } from "@/lib/useApi";

interface Reaction { symbol: string; reference_close: number; reference_date: string; latest_close: number; latest_date: string; move: number; large_vs_normal_range: boolean; note: string }
interface Theme {
  theme: string; title: string; count: number; sectors: string[]; why: string; average_tone?: number | null;
  affected_tickers?: [string, number][]; reactions?: Reaction[];
  items: { id: number; headline: string; source: string; url: string; published_at: string; tickers: string[]; story_type: string; duplicates: number }[];
}
interface Resp { window_hours: number; unique_stories: number; themes: Theme[]; method: string; priced_in_note: string }

/** Macro themes (Fed, rates, inflation, employment, geopolitics, earnings) with affected sectors and observed reactions. */
export function NewsIntel() {
  const r = useApi<Resp>("/news/intelligence?hours=72", 300000);
  const [open, setOpen] = useState<string | null>(null);
  return (
    <Panel title="News intelligence · 72h" tip={r.data?.method} right={<Freshness at={r.updatedAt} stale={r.stale} budgetS={900} />}>
      {r.error && !r.data && <ErrorBox error={r.error} onRetry={r.reload} />}
      {!r.data && !r.error && <LoadingBlock rows={3} />}
      {r.data && (r.data.unique_stories ? (
        <>
          <div className="grid grid-cols-1 gap-2 sm:grid-cols-2 xl:grid-cols-3">
            {r.data.themes.map((t) => (
              <button key={t.theme} type="button" onClick={() => setOpen(open === t.theme ? null : t.theme)} disabled={!t.count}
                className={clsx("rounded border p-2 text-left text-[12px] disabled:opacity-50", open === t.theme ? "border-accent" : "border-line hover:border-accent/60")}>
                <div className="flex items-center justify-between"><b>{t.title}</b><span className="num text-muted">{t.count}</span></div>
                <div className="mt-1 flex flex-wrap gap-1">{t.sectors.map((s) => <Pill key={s}>{s}</Pill>)}</div>
                {t.average_tone !== undefined && t.average_tone !== null && <div className="mt-1 text-[10px] text-muted">avg tone {t.average_tone.toFixed(2)}</div>}
              </button>
            ))}
          </div>
          {open && (() => {
            const t = r.data.themes.find((x) => x.theme === open)!;
            return (
              <div className="mt-3 rounded border border-line p-2 text-[12px]">
                <p className="mb-2 text-muted">{t.why}</p>
                {t.affected_tickers && t.affected_tickers.length > 0 && <p className="mb-2">Mentioned companies: {t.affected_tickers.map(([s, n]) => `${s} (${n})`).join(", ")}</p>}
                {t.reactions && t.reactions.length > 0 && (
                  <table className="mb-2 w-full text-[11px]">
                    <thead className="text-left text-[10px] uppercase text-muted"><tr><th>Ticker</th><th className="text-right">Before</th><th className="text-right">Latest</th><th className="text-right">Move</th><th>Observation</th></tr></thead>
                    <tbody>{t.reactions.map((x) => (
                      <tr key={x.symbol} className="border-t border-line"><td>{x.symbol}</td><td className="num text-right">{fmtPrice(x.reference_close)} <span className="text-muted">{x.reference_date}</span></td>
                        <td className="num text-right">{fmtPrice(x.latest_close)}</td><td className={clsx("num text-right", signClass(x.move))}>{fmtFrac(x.move)}</td><td className="text-muted">{x.note}</td></tr>
                    ))}</tbody>
                  </table>
                )}
                <ul className="space-y-1">{t.items.map((n) => (
                  <li key={n.id}><a href={n.url} target="_blank" rel="noreferrer noopener" className="hover:text-accent">{n.headline}</a>
                    <span className="text-[10px] text-muted"> · {n.source} · {n.published_at.slice(0, 16).replace("T", " ")} UTC · {n.story_type.replaceAll("_", " ")}{n.duplicates ? ` · +${n.duplicates} similar` : ""}</span></li>
                ))}</ul>
              </div>
            );
          })()}
          <p className="mt-2 text-[10px] text-muted">{r.data.unique_stories} unique stories (duplicates merged). {r.data.priced_in_note}</p>
        </>
      ) : <Empty>No stories in the last 72 hours yet.</Empty>)}
    </Panel>
  );
}
