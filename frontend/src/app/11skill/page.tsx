"use client";

import { useEffect, useMemo, useState } from "react";
import { HorizonBadge, NoTrade, SnapshotNote, StatusPill } from "@/components/researchUi";
import { AssetTable, AssetViewCard, RankingList, SkillCard } from "@/components/skills11";
import { Button, Empty, ErrorBox, inputCls, LoadingBlock, Panel, Pill, Segmented } from "@/components/ui";
import { post } from "@/lib/api";
import { fmtFrac, fmtNum, fmtTime } from "@/lib/format";
import type { AlertItem, AssetDetail, AssetsResp, AssetView, Overview, PerfResp, RuleStat, Summ } from "@/lib/skills11Types";
import { useApi } from "@/lib/useApi";

const TABS = [
  { v: "overview", l: "Overview" }, { v: "scanner", l: "Scanner" }, { v: "day", l: "Day trading" },
  { v: "long", l: "Long-term" }, { v: "funds", l: "ETFs & funds" }, { v: "top", l: "Top opportunities" },
  { v: "consensus", l: "Consensus" }, { v: "performance", l: "Performance" }, { v: "alerts", l: "Alerts" },
] as const;
type Tab = (typeof TABS)[number]["v"];

function SummRow({ k, x }: { k: string; x: Summ }) {
  return (
    <tr className="border-t border-line/60">
      <td className="py-0.5 pr-2">{k}</td><td className="num pr-2">{x.calls}</td>
      <td className="num pr-2">{x.accuracy == null ? "—" : fmtFrac(x.accuracy, 0, false)}</td>
      <td className="num pr-2 text-[10px] text-muted">{x.ci95 ? `${fmtFrac(x.ci95[0], 0, false)}–${fmtFrac(x.ci95[1], 0, false)}` : "—"}</td>
      <td className="num pr-2">{x.false_bullish}</td><td className="num pr-2">{x.false_bearish}</td>
      <td className="num pr-2">{fmtFrac(x.avg_return_bullish, 2)}</td>
      <td><Pill tone={x.reliability === "adequate" ? "up" : x.reliability === "limited" ? "warn" : "muted"}>{x.reliability}</Pill></td>
    </tr>
  );
}

function SummTable({ title, rows }: { title: string; rows: Record<string, Summ> }) {
  const e = Object.entries(rows);
  return (
    <div>
      <h3 className="mb-1 text-[11px] font-semibold uppercase tracking-wider text-muted">{title}</h3>
      {e.length === 0 ? <Empty>No resolved calls yet – results appear after each call&apos;s horizon has passed.</Empty> : (
        <table className="w-full text-[12px]">
          <thead className="text-left text-[10px] uppercase text-muted"><tr><th>Group</th><th>Calls</th><th>Accuracy</th><th>95% range</th><th>False bull.</th><th>False bear.</th><th>Avg return (bull.)</th><th>Sample</th></tr></thead>
          <tbody>{e.map(([k, x]) => <SummRow key={k} k={k} x={x} />)}</tbody>
        </table>
      )}
    </div>
  );
}

function PerformanceTab({ names }: { names: Record<string, string> }) {
  const p = useApi<PerfResp>("/skills11/performance", 120000, 30000);
  if (p.error) return <ErrorBox error={p.error} onRetry={p.reload} />;
  if (!p.data) return <LoadingBlock />;
  const sk = p.data.skills;
  const bySkill = Object.fromEntries(Object.entries(sk.by_skill).map(([k, v]) => [k === "consensus" ? "Consensus engine" : names[k] ?? k, v]));
  const rules = p.data.rules;
  const cell = (v: RuleStat | string | null | undefined) => {
    if (!v || typeof v === "string") return <span className="text-muted">—</span>;
    return <span className="num" title={`n=${v.n}, mean ${fmtFrac(v.mean, 2)}, hit ${fmtFrac(v.hit_rate, 0, false)} vs ${fmtFrac(v.base_hit_rate, 0, false)}`}>{fmtFrac(v.excess_vs_all_days, 2)} <span className="text-[10px] text-muted">t {fmtNum(v.t, 1)} · n {v.n}</span></span>;
  };
  return (
    <div className="space-y-3">
      <Panel title="Skill & consensus accuracy (paper predictions)">
        <p className="mb-2 text-[11px] text-muted">{sk.recorded} calls recorded · {sk.resolved} resolved · {sk.open} still open. {sk.definitions.correct} {sk.definitions.rule}</p>
        <div className="grid gap-3 xl:grid-cols-2">
          <SummTable title="By skill" rows={bySkill} />
          <SummTable title="By market regime" rows={sk.by_regime} />
          <SummTable title="By asset category" rows={sk.by_category} />
          <SummTable title="By timeframe" rows={sk.by_timeframe} />
        </div>
      </Panel>
      <Panel title="Time Machine calibration (simulated odds vs what happened)">
        <p className="mb-1 text-[11px] text-muted">{p.data.timemachine.plans} plans stored · {p.data.timemachine.resolved} resolved · sample {p.data.timemachine.reliability}. {p.data.timemachine.note}</p>
        {p.data.timemachine.bins.length === 0 ? <Empty>No resolved plans yet.</Empty> : (
          <table className="text-[12px]"><thead className="text-left text-[10px] uppercase text-muted"><tr><th className="pr-3">Simulated range</th><th className="pr-3">Plans</th><th className="pr-3">Simulated</th><th>Observed</th></tr></thead>
            <tbody>{p.data.timemachine.bins.map((b) => <tr key={b.range[0]}><td className="pr-3">{fmtFrac(b.range[0], 0, false)}–{fmtFrac(b.range[1], 0, false)}</td><td className="num pr-3">{b.n}</td><td className="num pr-3">{fmtFrac(b.predicted_target_first, 0, false)}</td><td className="num">{fmtFrac(b.observed_target_first, 0, false)}</td></tr>)}</tbody></table>
        )}
      </Panel>
      <Panel title="Chart Scanner rules on unseen data (design vs hold-out)">
        {!rules ? <Empty>The rule validation runs once a day; not computed yet.</Empty> : (
          <>
            <p className="mb-1 text-[11px] text-muted">{rules.symbols} stocks · design period {rules.design}, hold-out {rules.holdout}. Values: average forward return minus the average of all days in the same period. {rules.method} {rules.rule}</p>
            <div className="overflow-x-auto"><table className="w-full text-[12px]">
              <thead className="text-left text-[10px] uppercase text-muted"><tr><th>Rule</th><th>Design 5d</th><th>Hold-out 5d</th><th>Verdict 5d</th><th>Design 20d</th><th>Hold-out 20d</th><th>Verdict 20d</th></tr></thead>
              <tbody>{rules.rules.map((r) => (
                <tr key={r.setup} className="border-t border-line/60">
                  <td className="py-0.5 pr-2 font-semibold">{r.setup}</td><td className="pr-2">{cell(r.design_5d)}</td><td className="pr-2">{cell(r.holdout_5d)}</td>
                  <td className="pr-2 text-[11px]">{String(r.verdict_5d ?? "—")}</td><td className="pr-2">{cell(r.design_20d)}</td><td className="pr-2">{cell(r.holdout_20d)}</td>
                  <td className="text-[11px]">{String(r.verdict_20d ?? "—")}</td>
                </tr>))}</tbody>
            </table></div>
          </>
        )}
      </Panel>
    </div>
  );
}

function AlertsTab({ onPick }: { onPick: (s: string, h: "day" | "long") => void }) {
  const a = useApi<{ alerts: AlertItem[] }>("/skills11/alerts", 60000);
  if (a.error) return <ErrorBox error={a.error} onRetry={a.reload} />;
  if (!a.data) return <LoadingBlock />;
  if (!a.data.alerts.length) return <Empty>No 11SKILL alerts yet. Alerts are raised only when the consensus rates an asset at least a potential opportunity.</Empty>;
  return (
    <ul className="space-y-1">
      {a.data.alerts.map((x) => (
        <li key={x.id} className="flex flex-wrap items-center gap-2 rounded border border-line bg-panel px-2 py-1 text-[12px]">
          <StatusPill status={x.level} label={x.level_label} />
          <button type="button" className="font-semibold text-accent hover:underline" onClick={() => onPick(x.symbol, x.horizon === "day_trading" ? "day" : "long")}>{x.symbol}</button>
          <HorizonBadge h={x.horizon} />
          <span className="text-muted">{x.title}</span>
          <span className="ml-auto text-[10px] text-muted">seen {x.seen_count}× · {fmtTime(x.updated_at)}</span>
        </li>
      ))}
    </ul>
  );
}

function TopTab({ names }: { names: Record<string, string> }) {
  const t = useApi<{ day: AssetView[]; long: AssetView[]; message: string | null; note: string; generated_at?: string }>("/skills11/top", 300000, 30000);
  if (t.error) return <ErrorBox error={t.error} onRetry={t.reload} />;
  if (!t.data) return <LoadingBlock />;
  return (
    <div className="space-y-3">
      <p className="text-[11px] text-muted">{t.data.note} Classes: Strong research candidate · Potential opportunity · Watchlist · Insufficient evidence · Avoid / high risk.</p>
      {t.data.message && <NoTrade text={t.data.message} />}
      {(["day", "long"] as const).map((h) => (
        <section key={h} className="space-y-2">
          <h2 className="flex items-center gap-2 text-[11px] font-semibold uppercase tracking-wider text-muted">
            <HorizonBadge h={h === "day" ? "day_trading" : "long_term"} /> Top AI-discovered opportunities
          </h2>
          {t.data![h].length === 0 ? <NoTrade text="NO SUFFICIENTLY STRONG OPPORTUNITIES IDENTIFIED." /> :
            t.data![h].map((a) => <AssetViewCard key={a.symbol + h} a={a} names={names} />)}
        </section>
      ))}
    </div>
  );
}

function ConsensusTab({ sel, setSel, names, options }: { sel: string; setSel: (s: string) => void; names: Record<string, string>; options: string[] }) {
  const d = useApi<AssetDetail>(sel ? `/skills11/asset/${encodeURIComponent(sel)}` : null, 0, 20000);
  return (
    <div className="space-y-2">
      <label className="flex items-center gap-2 text-[12px]">Asset
        <select className={inputCls + " w-48"} value={sel} onChange={(e) => setSel(e.target.value)} aria-label="Asset">
          <option value="">Choose…</option>
          {options.map((o) => <option key={o} value={o}>{o}</option>)}
        </select>
      </label>
      {!sel ? <Empty>Pick an asset (or click a ticker anywhere on this page) to see how every skill voted and why.</Empty>
        : d.error ? <ErrorBox error={d.error} onRetry={d.reload} />
          : !d.data ? <LoadingBlock />
            : d.data.views.map((v) => <AssetViewCard key={v.horizon} a={v} names={names} />)}
    </div>
  );
}

export default function ElevenSkillPage() {
  const [tab, setTab] = useState<Tab>("overview");
  const [sel, setSel] = useState("");
  const [hz, setHz] = useState<"all" | "day" | "long">("all");
  const [cls, setCls] = useState<"all" | "stock" | "etf" | "fund">("all");
  const [cat, setCat] = useState("");
  const [msg, setMsg] = useState<string>();
  const ov = useApi<Overview>("/skills11/overview", 60000, 20000);
  const as = useApi<AssetsResp>("/skills11/assets", 120000, 20000);

  useEffect(() => {
    const q = new URLSearchParams(window.location.search).get("asset");
    if (q) { setSel(q.toUpperCase()); setTab("consensus"); }
  }, []);

  const names = useMemo(() => {
    const m: Record<string, string> = { fund: "QTI fund research", qti_daytrading: "QTI day-trading checklist", qti_reversal: "QTI reversal engine",
      qti_health: "QTI financial health", qti_valuation: "QTI valuation", qti_regime: "QTI market regime" };
    for (const s of ov.data?.skills ?? []) m[s.key] = s.name;
    return m;
  }, [ov.data]);
  const rows = as.data?.assets ?? [];
  const pick = (s: string) => { setSel(s); setTab("consensus"); window.scrollTo({ top: 0 }); };
  const filtered = rows.filter((a) => (hz === "all" || a.horizon === hz) && (cls === "all" || a.asset_class === cls)
    && (!cat || a.category === cat || a.subcategories.includes(cat)));
  const symbols = [...new Set(rows.map((r) => r.symbol))].sort();
  const rk = ov.data?.rankings;

  async function refresh() {
    try {
      const r = await post<{ started: boolean; message: string }>("/skills11/refresh");
      setMsg(r.message);
      ov.reload();
    } catch (e) { setMsg((e as Error).message); }
  }

  return (
    <div className="space-y-3 p-3">
      <header className="flex flex-wrap items-end justify-between gap-2">
        <div>
          <h1 className="text-lg font-semibold tracking-wide">11SKILL Intelligence Center</h1>
          <p className="max-w-4xl text-[12px] text-muted">
            Eleven trading skills analyse stocks, ETFs and funds independently; a central consensus engine weighs their findings,
            counts correlated evidence once and can veto any opportunity with a critical risk. No single skill can create a buy
            candidate. Research and paper trading only – nothing is ever traded.
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          {ov.data?.regime && <Pill tone="warn">{ov.data.regime.label}</Pill>}
          <Pill tone="sim">PAPER TRADING ONLY</Pill>
          <Button onClick={refresh} disabled={ov.data?.refreshing} title="Re-run every skill on every asset (several minutes)">
            {ov.data?.refreshing ? "Scanning…" : "Re-scan now"}
          </Button>
        </div>
      </header>
      {msg && <div role="status" className="text-[11px] text-muted">{msg}</div>}
      {ov.data?.data_labels && (
        <div className="flex flex-wrap gap-1 text-[10px]">
          {Object.entries(ov.data.data_labels).map(([k, v]) => <Pill key={k} tone={k === "simulated" ? "sim" : k === "intraday" ? "warn" : "muted"}>{k}: {v}</Pill>)}
        </div>
      )}
      <div className="overflow-x-auto"><Segmented value={tab} options={TABS as unknown as { v: Tab; l: string }[]} onChange={setTab} label="11SKILL sections" /></div>

      {ov.error && <ErrorBox error={ov.error} onRetry={ov.reload} />}
      {!ov.data && !ov.error && <LoadingBlock rows={6} />}
      {ov.data && !ov.data.generated_at && tab !== "overview" && <Empty>The first scan has not finished yet. It runs automatically, or press “Re-scan now”.</Empty>}

      {ov.data && tab === "overview" && (
        <>
          <div className="flex flex-wrap gap-3 text-[12px]">
            <span>Last scan: <b>{ov.data.generated_at ? fmtTime(ov.data.generated_at) : "not yet"}</b></span>
            {ov.data.counts && <span className="text-muted">{ov.data.counts.day} day-trading instruments · {ov.data.counts.stocks} stocks · {ov.data.counts.etfs} ETFs · {ov.data.counts.funds} funds</span>}
          </div>
          <div className="grid gap-2 sm:grid-cols-2 xl:grid-cols-3 2xl:grid-cols-4">
            {ov.data.skills.map((s) => <SkillCard key={s.key} info={s} st={ov.data!.status.find((x) => x.key === s.key)} />)}
          </div>
          <Panel title="How the consensus engine decides">
            <ul className="list-disc space-y-0.5 pl-4 text-[12px]">
              <li>Each skill reports a stance (supports / contradicts / neutral / context only), a strength, the reliability of its data and what is missing.</li>
              <li>Correlated skills share an evidence family (for example the Chart Scanner and Entry Timer both read price action) and the family counts once.</li>
              <li>Relevance depends on the timeframe: the Entry Timer and Time Machine vote only for day trading, the Earnings Analyst only for long-term research.</li>
              <li>A critical risk – a Risk Manager block, a refused plan, a bankruptcy / delisting / restatement filing, a trading halt or financial distress – rejects the opportunity whatever the other skills say.</li>
              <li>A day-trading setup is never a strong candidate without a real closed-bar trigger and a Risk Manager pass. A high score alone is never a buy.</li>
              <li>QTI&apos;s own research (market regime, financial health, valuation, reversal engine, fund analysis) is included and labelled as such – it is not one of the eleven skills.</li>
            </ul>
            <p className="mt-2 text-[10px] text-muted">Skills adapted from <a className="text-accent hover:underline" href={ov.data.source.repo} target="_blank" rel="noopener noreferrer">day-trader-skill</a> (commit {ov.data.source.commit.slice(0, 7)}, {ov.data.source.licence}).
              {ov.data.pdf_parsing === false && " House disclosure PDFs cannot be read on this server (pdftotext missing); the filing list is still shown."}</p>
          </Panel>
        </>
      )}

      {ov.data?.generated_at && tab === "scanner" && (
        <Panel title="Asset discovery scanner" right={<span className="text-[10px] text-muted">{as.data?.note}</span>}>
          <div className="mb-2 flex flex-wrap items-center gap-2">
            <Segmented value={hz} onChange={setHz} label="Timeframe" options={[{ v: "all", l: "All timeframes" }, { v: "day", l: "Day trading" }, { v: "long", l: "Long-term" }]} />
            <Segmented value={cls} onChange={setCls} label="Asset class" options={[{ v: "all", l: "All" }, { v: "stock", l: "Stocks" }, { v: "etf", l: "ETFs" }, { v: "fund", l: "Funds" }]} />
            <select aria-label="Category" className={inputCls + " w-60"} value={cat} onChange={(e) => setCat(e.target.value)}>
              <option value="">All categories</option>
              {(as.data?.categories ?? []).map((c) => <option key={c} value={c}>{c}</option>)}
            </select>
          </div>
          {as.error ? <ErrorBox error={as.error} onRetry={as.reload} /> : !as.data ? <LoadingBlock /> : <AssetTable rows={filtered} onPick={pick} />}
          {ov.data.excluded.length > 0 && <p className="mt-2 text-[10px] text-muted">Excluded for unreliable data: {ov.data.excluded.map((e) => `${e.symbol} (${e.reason})`).join("; ")}</p>}
        </Panel>
      )}

      {ov.data?.generated_at && rk && tab === "day" && (
        <div className="grid gap-3 xl:grid-cols-[1fr_2fr]">
          <Panel title="Day-trading ranking"><RankingList r={rk.day_trading} onPick={pick} /></Panel>
          <Panel title="All day-trading instruments" right={<span className="text-[10px] text-muted">An interesting stock is not a confirmed setup.</span>}>
            <AssetTable rows={rows.filter((r) => r.horizon === "day")} onPick={pick} />
          </Panel>
        </div>
      )}

      {ov.data?.generated_at && rk && tab === "long" && (
        <div className="space-y-3">
          <div className="grid gap-3 lg:grid-cols-2 2xl:grid-cols-4">
            {(["long_term_stocks", "undervalued", "reversal", "emerging_catalysts"] as const).map((k) => <Panel key={k} title={rk[k].title}><RankingList r={rk[k]} onPick={pick} /></Panel>)}
          </div>
          <Panel title="Long-term stocks"><AssetTable rows={rows.filter((r) => r.horizon === "long" && r.asset_class === "stock")} onPick={pick} /></Panel>
        </div>
      )}

      {ov.data?.generated_at && rk && tab === "funds" && (
        <div className="space-y-3">
          <div className="grid gap-3 lg:grid-cols-2">
            <Panel title={rk.etfs.title}><RankingList r={rk.etfs} onPick={pick} /></Panel>
            <Panel title={rk.funds.title}><RankingList r={rk.funds} onPick={pick} /></Panel>
          </div>
          <Panel title="ETFs and funds" right={<span className="text-[10px] text-muted">Mutual funds price once a day at NAV.</span>}>
            <AssetTable rows={rows.filter((r) => r.asset_class !== "stock")} onPick={pick} />
          </Panel>
        </div>
      )}

      {ov.data?.generated_at && tab === "top" && <TopTab names={names} />}
      {ov.data?.generated_at && tab === "consensus" && <ConsensusTab sel={sel} setSel={setSel} names={names} options={symbols} />}
      {tab === "performance" && <PerformanceTab names={names} />}
      {tab === "alerts" && <AlertsTab onPick={pick} />}

      <SnapshotNote at={ov.data?.generated_at} extra={ov.data?.disclaimer} />
    </div>
  );
}
