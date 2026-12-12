"use client";

import clsx from "clsx";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useMemo, useState } from "react";
import { LinesChart } from "@/components/charts";
import { ConditionTable, HeatCell, MetricsGrid, Reliability, TacticCardView } from "@/components/tactics";
import { Button, Empty, ErrorBox, LoadingBlock, Panel, Pill, Segmented, SimTag } from "@/components/ui";
import { post } from "@/lib/api";
import { fmtFrac, fmtPrice } from "@/lib/format";
import type { OppResp, Overview, ResultRow, StrategyDetail, StrategyInfo } from "@/lib/tacticsTypes";
import { useApi } from "@/lib/useApi";

type Tab = "opportunities" | "library" | "results" | "forward";
const d = (iso?: string | null) => (iso ? iso.slice(0, 10) : "—");
const pf = (v?: number | null) => (v === undefined || v === null ? "—" : v >= 99 ? "∞" : v.toFixed(2));

function RunBar({ ov, onDone }: { ov: Overview; onDone: () => void }) {
  const [busy, setBusy] = useState<string>();
  const [msg, setMsg] = useState<string>();
  const go = async (what: "scan" | "research") => {
    setBusy(what);
    setMsg(undefined);
    try {
      await post(what === "scan" ? "/tactics/scan" : "/tactics/research?force=true", undefined, 600000);
      setMsg(what === "scan" ? "Live scan finished." : "Research run finished.");
      onDone();
    } catch (e) {
      setMsg((e as Error).message);
    } finally {
      setBusy(undefined);
    }
  };
  const r = ov.run;
  return (
    <div className="flex flex-wrap items-center gap-2 text-[11px] text-muted">
      {r?.id ? <span>Research run #{r.id} · engine v{r.engine_version} · finished {r.finished_at ? new Date(r.finished_at).toLocaleString() : "—"}</span> : <span>No research run yet.</span>}
      {r?.running && <Pill tone="warn">running…</Pill>}
      <Button onClick={() => go("scan")} disabled={!!busy}>{busy === "scan" ? "Scanning…" : "Rescan setups"}</Button>
      <Button onClick={() => go("research")} disabled={!!busy}>{busy === "research" ? "Backtesting (~1 min)…" : "Re-run research"}</Button>
      {msg && <span>{msg}</span>}
    </div>
  );
}

function Opportunities() {
  const o = useApi<OppResp>("/tactics/opportunities", 120000, 20000);
  const [status, setStatus] = useState<"active" | "confirmed" | "waiting" | "forming" | "invalidated">("active");
  const [cls, setCls] = useState<"all" | "equity" | "etf" | "gold" | "crypto">("all");
  const [tf, setTf] = useState<"all" | "1d" | "1h" | "15m">("all");
  const [onlyEvidence, setOnlyEvidence] = useState(true);
  const items = useMemo(() => (o.data?.items ?? []).filter((c) =>
    (status === "active" ? c.status !== "none" : c.status === status) && (cls === "all" || c.asset_class === cls) &&
    (tf === "all" || c.timeframe === tf) && (!onlyEvidence || c.evidence_quality === "positive" || c.status === "invalidated")), [o.data, status, cls, tf, onlyEvidence]);
  if (o.error && !o.data) return <ErrorBox error={o.error} onRetry={o.reload} />;
  if (!o.data) return <LoadingBlock rows={6} />;
  const k = o.data.counts;
  return (
    <div className="space-y-3">
      <Panel title="Current tactic opportunities" right={<SimTag text="Research · no orders" />}
        tip="Every strategy is checked on the last closed bar of each market. Statuses: forming → waiting for confirmation → confirmed. A confirmed setup with weak or negative evidence is shown as WAIT.">
        <div className="mb-2 flex flex-wrap gap-3 text-xs">
          <span><b className="num text-up">{k.confirmed ?? 0}</b> confirmed</span>
          <span><b className="num text-accent">{k.waiting ?? 0}</b> waiting for confirmation</span>
          <span><b className="num text-warn">{k.forming ?? 0}</b> forming</span>
          <span><b className="num text-down">{k.invalidated ?? 0}</b> invalidated (24h)</span>
          <span className="text-muted">{o.data.evaluated} strategy/market combinations tracked</span>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <Segmented label="Status" value={status} onChange={setStatus} options={[{ v: "active", l: "All active" }, { v: "confirmed", l: "Confirmed" }, { v: "waiting", l: "Waiting" }, { v: "forming", l: "Forming" }, { v: "invalidated", l: "Invalidated" }]} />
          <Segmented label="Market" value={cls} onChange={setCls} options={[{ v: "all", l: "All" }, { v: "equity", l: "Stocks" }, { v: "etf", l: "Indices" }, { v: "gold", l: "Gold" }, { v: "crypto", l: "Crypto" }]} />
          <Segmented label="Timeframe" value={tf} onChange={setTf} options={["all", "1d", "1h", "15m"] as const} />
          <label className="flex items-center gap-1 text-xs text-muted">
            <input type="checkbox" checked={onlyEvidence} onChange={(e) => setOnlyEvidence(e.target.checked)} /> only strategies with positive out-of-sample evidence
          </label>
        </div>
        <p className="mt-2 text-[11px] text-muted">{o.data.note}</p>
      </Panel>
      {items.length === 0 ? (
        <Empty>No setup matches these filters right now. That is a valid result: the system does not create trades to stay active.</Empty>
      ) : (
        <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-3">{items.slice(0, 90).map((c) => <TacticCardView key={c.key} c={c} />)}</div>
      )}
      {items.length > 90 && <p className="text-xs text-muted">Showing the top 90 of {items.length} by status and quality.</p>}
    </div>
  );
}

function Library({ ov }: { ov: Overview }) {
  const cats = Array.from(new Set(ov.strategies.map((s) => s.category)));
  return (
    <div className="space-y-4">
      {cats.map((c) => (
        <Panel key={c} title={c}>
          <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-3">
            {ov.strategies.filter((s) => s.category === c).map((s) => <StrategyCard key={s.key} s={s} />)}
          </div>
        </Panel>
      ))}
    </div>
  );
}

function StrategyCard({ s }: { s: StrategyInfo }) {
  const b = s.best;
  return (
    <Link href={`/tactics?s=${s.key}`} className="block rounded border border-line bg-bg/30 p-3 hover:border-accent/60" data-testid="strategy-card">
      <div className="flex items-center justify-between gap-2">
        <span className="font-semibold">{s.name}</span><span className="text-[10px] text-muted">v{s.version}</span>
      </div>
      <p className="mt-1 line-clamp-2 text-xs text-muted">{s.what}</p>
      <div className="mt-2 text-[11px]">
        {b ? (
          <>
            <div>Best tested: <b>{b.asset}</b> {b.timeframe} {b.side} · WR {fmtFrac(b.oos.win_rate, 0, false)} · PF {pf(b.oos.profit_factor)}</div>
            <div className="mt-0.5 flex flex-wrap items-center gap-1"><Reliability r={b.reliability} n={b.n} /><span className="text-muted">{d(b.oos_start)} → {d(b.period_end)}</span></div>
          </>
        ) : <span className="text-muted">No market with ≥ 30 out-of-sample trades yet.</span>}
        <div className="mt-1 text-muted">{s.positive_tests}/{s.sampled_tests} sufficiently sampled tests positive after costs · {s.tests} tests total</div>
      </div>
    </Link>
  );
}

function ResultsTable({ ov }: { ov: Overview }) {
  const [sort, setSort] = useState<"rank" | "pf" | "wr">("rank");
  const rows = ov.strategies.filter((s) => s.best).sort((a, b) => sort === "pf" ? (b.best!.oos.profit_factor ?? 0) - (a.best!.oos.profit_factor ?? 0)
    : sort === "wr" ? (b.best!.oos.win_rate ?? 0) - (a.best!.oos.win_rate ?? 0) : (b.best!.oos.expectancy_r ?? 0) - (a.best!.oos.expectancy_r ?? 0));
  const untested = ov.strategies.filter((s) => !s.best);
  const groupCols = ov.groups;
  return (
    <div className="space-y-3">
      <Panel title="Best market per strategy (out-of-sample, after costs)" right={<Segmented label="Sort" value={sort} onChange={setSort} options={[{ v: "rank", l: "Expectancy" }, { v: "pf", l: "Profit factor" }, { v: "wr", l: "Win rate" }]} />}
        tip="Only results with at least 30 out-of-sample trades are ranked. A high win rate alone is not the goal: compare expectancy, profit factor and drawdown.">
        <div className="overflow-x-auto">
          <table className="w-full text-xs" data-testid="results-table">
            <thead className="text-muted"><tr className="text-left">
              <th className="py-1 font-normal">Strategy</th><th className="font-normal">Best asset</th><th className="font-normal">Timeframe</th><th className="font-normal">Side</th>
              <th className="font-normal">Win rate</th><th className="font-normal">Profit factor</th><th className="font-normal">Exp./trade</th><th className="font-normal">Max DD</th>
              <th className="font-normal">Sample</th><th className="font-normal">Test period (OOS)</th><th className="font-normal">Folds +</th>
            </tr></thead>
            <tbody>
              {rows.map((s) => {
                const b = s.best!;
                return (
                  <tr key={s.key} className="border-t border-line/50">
                    <td className="py-1"><Link className="text-accent hover:underline" href={`/tactics?s=${s.key}`}>{s.name}</Link></td>
                    <td>{b.asset} <span className="text-muted">{b.name}</span></td><td>{b.timeframe}</td><td>{b.side}</td>
                    <td className="num">{fmtFrac(b.oos.win_rate, 1, false)}</td><td className="num">{pf(b.oos.profit_factor)}</td>
                    <td className={clsx("num", (b.oos.expectancy ?? 0) > 0 ? "text-up" : "text-down")}>{fmtFrac(b.oos.expectancy, 2)}</td>
                    <td className="num text-down">{fmtFrac(b.oos.max_drawdown, 1)}</td>
                    <td><Reliability r={b.reliability} n={b.n} /></td>
                    <td className="text-muted">{d(b.oos_start)} → {d(b.period_end)}</td>
                    <td className="num">{b.positive_folds ?? "—"}/{b.fold_count ?? "—"}</td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
        <p className="mt-2 text-[11px] text-warn">Selection bias: each strategy was tested on up to ~70 market/timeframe/side combinations, and the best one is shown. The best of many tests looks better than its true edge; most rows here have limited samples. Treat them as hypotheses that the forward test must confirm.</p>
        {untested.length > 0 && <p className="mt-2 text-[11px] text-muted">Not ranked (no market with ≥ 30 out-of-sample trades): {untested.map((s) => s.name).join(", ")}.</p>}
      </Panel>
      <Panel title="Heatmap: expectancy per trade by market group (pooled out-of-sample, long side)" tip="Faded cells have fewer than 30 trades and are not reliable.">
        <div className="overflow-x-auto">
          <table className="w-full text-xs">
            <thead className="text-muted"><tr><th className="py-1 text-left font-normal">Strategy</th>
              {groupCols.flatMap((g) => ["1d", "1h", "15m"].map((t) => <th key={g + t} className="px-1 font-normal">{g}<span className="block text-[9px]">{t}</span></th>))}
            </tr></thead>
            <tbody>
              {ov.strategies.map((s) => (
                <tr key={s.key} className="border-t border-line/40">
                  <td className="py-0.5 pr-2">{s.name}</td>
                  {groupCols.flatMap((g) => ["1d", "1h", "15m"].map((t) => {
                    const c = s.by_group.find((x) => x.group === g && x.timeframe === t && x.side === "long");
                    return <HeatCell key={g + t} exp={c?.expectancy} n={c?.n} />;
                  }))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </Panel>
    </div>
  );
}

function Forward() {
  const sig = useApi<{ items: { key: string; strategy: string; asset: string; timeframe: string; side: string; signal_t: string; reference_price: number; status: string; outcome: { net?: number; r?: number; reason?: string; exit_t?: string } }[] }>("/tactics/signals?limit=300", 300000);
  if (sig.error && !sig.data) return <ErrorBox error={sig.error} onRetry={sig.reload} />;
  if (!sig.data) return <LoadingBlock />;
  const done = sig.data.items.filter((x) => x.status !== "open" && x.status !== "expired");
  const wins = done.filter((x) => (x.outcome.net ?? 0) > 0).length;
  return (
    <Panel title="Forward test: confirmed setups followed on new bars" right={<SimTag />}
      tip="Each confirmed setup is tracked with the strategy's tested stop, target and exit rule from the next bar's open. This is live out-of-sample evidence that builds up over time.">
      <p className="mb-2 text-xs text-muted">{sig.data.items.length} signals logged · {done.length} resolved · {done.length ? `${wins}/${done.length} profitable` : "none resolved yet"}
        {done.length < 30 && " · fewer than 30 resolved signals: not yet meaningful"}.</p>
      {sig.data.items.length === 0 ? <Empty>No confirmed setups logged yet.</Empty> : (
        <div className="max-h-[520px] overflow-auto">
          <table className="w-full text-xs">
            <thead className="sticky top-0 bg-panel text-muted"><tr className="text-left"><th className="py-1 font-normal">Signal (bar)</th><th className="font-normal">Strategy</th><th className="font-normal">Market</th><th className="font-normal">Side</th><th className="font-normal">Ref. price</th><th className="font-normal">Status</th><th className="font-normal">Result</th><th className="font-normal">Exit</th></tr></thead>
            <tbody>
              {sig.data.items.map((x) => (
                <tr key={x.key + x.signal_t} className="border-t border-line/40">
                  <td className="py-0.5">{new Date(x.signal_t).toLocaleString()}</td>
                  <td><Link className="text-accent hover:underline" href={`/tactics?s=${x.strategy}`}>{x.strategy}</Link></td>
                  <td>{x.asset} {x.timeframe}</td><td>{x.side}</td><td className="num">{fmtPrice(x.reference_price)}</td>
                  <td><Pill tone={x.status === "win" ? "up" : x.status === "loss" ? "down" : "muted"}>{x.status}</Pill></td>
                  <td className={clsx("num", (x.outcome.net ?? 0) > 0 ? "text-up" : (x.outcome.net ?? 0) < 0 ? "text-down" : "")}>{x.outcome.net !== undefined ? `${fmtFrac(x.outcome.net, 2)} (${x.outcome.r?.toFixed(2)}R)` : "—"}</td>
                  <td className="text-muted">{x.outcome.reason ?? ""}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </Panel>
  );
}

function Detail({ k }: { k: string }) {
  const s = useApi<StrategyDetail>(`/tactics/strategy/${k}`, undefined, 30000);
  const [sel, setSel] = useState<string>();
  if (s.error && !s.data) return <ErrorBox error={s.error} onRetry={s.reload} />;
  if (!s.data) return <LoadingBlock rows={8} />;
  const x = s.data;
  const rows = [...x.results].filter((r) => r.asset_class !== "pooled").sort((a, b) => (b.rank_score ?? -99) - (a.rank_score ?? -99) || b.n - a.n);
  const cur: ResultRow | undefined = rows.find((r) => `${r.asset}|${r.timeframe}|${r.side}` === sel) ?? rows.find((r) => r.reliability !== "insufficient") ?? rows[0];
  let cum = 0;
  const eq = (cur?.payload.equity ?? []).map((e) => { cum += e.net; return { t: Date.parse(e.t) / 1000, cum: cum * 100 }; });
  const sec = (h: string, t: string) => (
    <div><h3 className="text-[10px] font-semibold uppercase tracking-wider text-muted">{h}</h3><p className="text-xs leading-relaxed">{t}</p></div>
  );
  return (
    <div className="space-y-3">
      <Link href="/tactics?tab=library" className="text-xs text-accent hover:underline">← Strategy library</Link>
      <Panel title={`${x.name} · ${x.category} · v${x.version}`} right={<span className="text-[11px] text-muted">{x.sides.join(" / ")} · timeframes {x.timeframes.join(", ")}</span>}>
        <div className="grid gap-3 md:grid-cols-2">
          {sec("What is this strategy?", x.what)}
          {sec("Why can it work?", x.why)}
          {sec("When does it fail?", x.fails)}
          {sec("How to recognise the setup", x.recognize)}
          {sec("What confirmation is required?", x.confirm)}
          {sec("Entry", x.entry)}
          {sec("Exit", x.exit)}
          {sec("Risk rules (tested)", `Stop ${x.stop_atr} ATR from entry${x.target_atr ? `, target ${x.target_atr} ATR` : ", no fixed target"}, time limit ${x.max_bars} bars${x.intraday_only ? ", flat by the session close" : ""}. Parameter variants tested: ${x.variants.map((v) => Object.entries(v).map(([a, b]) => `${a}=${b}`).join(" ")).join(" | ")}.`)}
        </div>
      </Panel>
      <Panel title="Results per market (out-of-sample, after costs)" tip="Click a row to see its equity curve, condition breakdown and example trades.">
        <div className="max-h-[360px] overflow-auto">
          <table className="w-full text-xs">
            <thead className="sticky top-0 bg-panel text-muted"><tr className="text-left"><th className="py-1 font-normal">Market</th><th className="font-normal">TF</th><th className="font-normal">Side</th><th className="font-normal">Win rate</th><th className="font-normal">PF</th><th className="font-normal">Exp.</th><th className="font-normal">Max DD</th><th className="font-normal">Sample</th><th className="font-normal">OOS period</th><th className="font-normal">Source</th></tr></thead>
            <tbody>
              {rows.map((r) => {
                const id = `${r.asset}|${r.timeframe}|${r.side}`;
                const m = r.payload.oos;
                return (
                  <tr key={id} onClick={() => setSel(id)} className={clsx("cursor-pointer border-t border-line/40 hover:bg-bg/40", cur && id === `${cur.asset}|${cur.timeframe}|${cur.side}` && "bg-accent/10")}>
                    <td className="py-0.5">{r.asset}</td><td>{r.timeframe}</td><td>{r.side}</td>
                    <td className="num">{m.n ? fmtFrac(m.win_rate, 0, false) : "—"}</td><td className="num">{m.n ? pf(m.profit_factor) : "—"}</td>
                    <td className={clsx("num", (m.expectancy ?? 0) > 0 ? "text-up" : "text-down")}>{m.n ? fmtFrac(m.expectancy, 2) : "—"}</td>
                    <td className="num">{m.n ? fmtFrac(m.max_drawdown, 1) : "—"}</td>
                    <td><Reliability r={r.reliability} n={r.n} /></td>
                    <td className="text-muted">{d(r.payload.oos_start)} → {d(r.period_end)}</td>
                    <td className="max-w-[200px] truncate text-muted" title={r.data_source}>{r.data_source}</td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      </Panel>
      {cur && (
        <>
          <Panel title={`${cur.asset} ${cur.timeframe} ${cur.side}: performance`} right={<Reliability r={cur.reliability} n={cur.n} />}>
            {cur.payload.oos.n ? <MetricsGrid m={cur.payload.oos} /> : <Empty>No out-of-sample trades on this market.</Empty>}
            {eq.length > 1 && (
              <div className="mt-3">
                <h4 className="mb-1 text-[10px] uppercase tracking-wider text-muted">Cumulative return of out-of-sample trades (%, simple sum, after costs)</h4>
                <LinesChart data={eq} x="t" series={[{ key: "cum", color: "var(--accent)", name: "cumulative %" }]} height={180}
                  xFmt={(v) => new Date(Number(v) * 1000).toISOString().slice(0, 10)} yFmt={(v) => `${v.toFixed(1)}%`} refY={[0]} />
              </div>
            )}
            {cur.payload.folds && cur.payload.folds.length > 0 && (
              <div className="mt-3">
                <h4 className="mb-1 text-[10px] uppercase tracking-wider text-muted">Walk-forward blocks (parameters chosen on earlier data only)</h4>
                <table className="w-full text-xs"><tbody>
                  {cur.payload.folds.map((f) => (
                    <tr key={f.fold} className="border-t border-line/40"><td className="py-0.5">Block {f.fold + 1}</td><td className="text-muted">{d(f.start)} → {d(f.end)}</td>
                      <td className="text-muted">{Object.entries(f.variant).map(([a, b]) => `${a}=${b}`).join(" ")}</td><td className="num">n={f.n}</td>
                      <td className={clsx("num", (f.expectancy ?? 0) > 0 ? "text-up" : "text-down")}>{f.expectancy === null ? "—" : fmtFrac(f.expectancy, 2)}</td></tr>
                  ))}
                </tbody></table>
              </div>
            )}
            {cur.payload.full_default && cur.payload.full_default.n > 0 && (
              <p className="mt-2 text-[11px] text-muted">For comparison, default parameters over the whole history (in-sample included): n={cur.payload.full_default.n}, win rate {fmtFrac(cur.payload.full_default.win_rate, 0, false)}, PF {pf(cur.payload.full_default.profit_factor)}.</p>
            )}
          </Panel>
          <Panel title="When it works and when it fails (out-of-sample trades by condition at entry)" tip="News-driven days cannot be tagged historically, so they are not included.">
            <ConditionTable conds={cur.payload.conditions ?? {}} />
          </Panel>
          <Panel title="Historical trade examples (most recent out-of-sample)">
            {cur.payload.examples?.length ? (
              <table className="w-full text-xs"><thead className="text-muted"><tr className="text-left"><th className="font-normal">Entry</th><th className="font-normal">Exit</th><th className="font-normal">Entry px</th><th className="font-normal">Exit px</th><th className="font-normal">Result</th><th className="font-normal">Bars</th><th className="font-normal">Exit reason</th></tr></thead>
                <tbody>{cur.payload.examples.map((e) => (
                  <tr key={e.entry_t} className="border-t border-line/40"><td className="py-0.5">{e.entry_t.slice(0, 16).replace("T", " ")}</td><td>{e.exit_t.slice(0, 16).replace("T", " ")}</td>
                    <td className="num">{fmtPrice(e.entry)}</td><td className="num">{fmtPrice(e.exit)}</td>
                    <td className={clsx("num", e.net > 0 ? "text-up" : "text-down")}>{fmtFrac(e.net, 2)} ({e.r.toFixed(2)}R)</td><td className="num">{e.bars}</td><td className="text-muted">{e.reason}</td></tr>
                ))}</tbody></table>
            ) : <Empty>No examples.</Empty>}
          </Panel>
        </>
      )}
      <Panel title="Version history" tip="Rules are never edited in place. Proposed changes are new versions, validated on unseen data against the original and never adopted automatically.">
        <table className="w-full text-xs"><tbody>
          {x.versions.map((v) => (
            <tr key={v.version} className="border-t border-line/40"><td className="py-0.5 font-semibold">{v.version}</td>
              <td><Pill tone={v.status === "active" ? "up" : v.status === "candidate" ? "accent" : "muted"}>{v.status}</Pill></td>
              <td className="text-muted">{v.reason}</td><td className="text-muted">{d(v.created_at)}</td></tr>
          ))}
        </tbody></table>
      </Panel>
    </div>
  );
}

function TacticsInner() {
  const sp = useSearchParams();
  const router = useRouter();
  const key = sp.get("s");
  const tab = (sp.get("tab") as Tab) || "opportunities";
  const ov = useApi<Overview>("/tactics/overview", 600000, 30000);
  const setTab = (t: Tab) => router.replace(`/tactics?tab=${t}`);
  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-end justify-between gap-2">
        <div>
          <h1 className="text-lg font-semibold">Tactics: strategy research engine</h1>
          <p className="text-xs text-muted">23 rule-based strategies backtested with walk-forward validation on stocks, indices, gold, Solana and other crypto. Paper trading only.</p>
        </div>
        {ov.data && <RunBar ov={ov.data} onDone={ov.reload} />}
      </div>
      {ov.error && !ov.data && <ErrorBox error={ov.error} onRetry={ov.reload} />}
      {key ? <Detail k={key} /> : (
        <>
          <Segmented label="View" value={tab} onChange={setTab} options={[{ v: "opportunities", l: "Current opportunities" }, { v: "library", l: "Strategy library" }, { v: "results", l: "Results & heatmap" }, { v: "forward", l: "Forward test" }]} />
          {tab === "opportunities" && <Opportunities />}
          {tab === "library" && (ov.data ? <Library ov={ov.data} /> : <LoadingBlock rows={6} />)}
          {tab === "results" && (ov.data ? <ResultsTable ov={ov.data} /> : <LoadingBlock rows={6} />)}
          {tab === "forward" && <Forward />}
        </>
      )}
      {ov.data && (
        <details className="rounded border border-line bg-panel p-3 text-xs">
          <summary className="cursor-pointer text-muted">Method, costs and limitations</summary>
          <p className="mt-2 leading-relaxed">{ov.data.method}</p>
          <p className="mt-1 leading-relaxed">{ov.data.cost_note}</p>
          <p className="mt-1 text-muted">Datasets: {ov.data.datasets.map((x) => `${x.asset} (${x.tfs.join("/")})`).join(", ")}.</p>
        </details>
      )}
    </div>
  );
}

export default function TacticsPage() {
  return <Suspense fallback={<LoadingBlock rows={6} />}><TacticsInner /></Suspense>;
}
