"use client";

import clsx from "clsx";
import { useState } from "react";
import { CartesianGrid, ComposedChart, Line, ResponsiveContainer, Scatter, Tooltip, XAxis, YAxis } from "recharts";
import { Button, Empty, ErrorBox, Freshness, LoadingBlock, Panel, Pill, Segmented, Stat } from "@/components/ui";
import { ContributionBars, PredictionSummary } from "@/components/widgets";
import { post } from "@/lib/api";
import { fmtNum, fmtProb, fmtTime } from "@/lib/format";
import { useSettings } from "@/lib/settings";
import type { Metrics, ModelVersion, Prediction } from "@/lib/types";
import { useApi } from "@/lib/useApi";

interface HealthResp {
  status: string; version?: string; trained_at?: string; data_end?: string; model_age_hours?: number;
  validation?: Metrics; live?: Partial<Metrics> & { note?: string };
  performance_drift?: { degraded: boolean; live_brier: number; validation_brier: number } | null;
  feature_drift?: { status: string; max_psi?: number; psi?: Record<string, number>; error?: string };
}
interface Versions { family: string; versions: ModelVersion[]; promotion_rules: { description: string } }

const ASSETS = ["BTC", "ETH", "SOL"] as const;

export default function Models() {
  const { settings } = useSettings();
  const [asset, setAsset] = useState<(typeof ASSETS)[number]>("BTC");
  const pred = useApi<Prediction>(`/models/${asset}/prediction`, 60000);
  const health = useApi<HealthResp>(`/models/${asset}/health`, 120000, 60000);
  const versions = useApi<Versions>(`/models/${asset}/versions`);
  const [busy, setBusy] = useState<string | null>(null);
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null);

  const act = versions.data?.versions.find((v) => v.status === "active");
  const metrics = act?.metrics as (ModelVersion["metrics"] & {
    per_model_same_folds?: Record<string, Metrics>; by_regime?: Record<string, { ensemble: Metrics; statistical: Metrics }>;
    feature_importance?: Record<string, Record<string, number>>; validation?: { scheme: string };
  }) | undefined;

  const action = async (label: string, fn: () => Promise<unknown>, ok: string) => {
    setBusy(label);
    setMsg(null);
    try {
      await fn();
      setMsg({ ok: true, text: ok });
      versions.reload();
      health.reload();
      pred.reload();
    } catch (e) {
      setMsg({ ok: false, text: (e as Error).message });
    } finally {
      setBusy(null);
    }
  };

  const perModel = metrics?.per_model_same_folds ?? metrics?.per_model;
  const calib = pred.data?.calibration_curve ?? [];

  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h1 className="text-sm font-semibold uppercase tracking-[0.2em] text-muted">AI Models · Ensemble Intelligence</h1>
        <Segmented value={asset} options={ASSETS} onChange={setAsset} label="Asset" />
      </div>

      <div className="grid grid-cols-1 gap-3 xl:grid-cols-3">
        <Panel title="Current ensemble estimate" className="xl:col-span-2" right={<Freshness at={pred.updatedAt} stale={pred.stale} budgetS={120} />}>
          {pred.error && <ErrorBox error={pred.error} onRetry={pred.reload} />}
          {!pred.data && !pred.error && <LoadingBlock />}
          {pred.data && (
            <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
              <div>
                {pred.data.data_status === "window_closed" && (
                  <div className="mb-2 rounded border border-warn/40 bg-warn/10 p-2 text-[11px] text-warn">{(pred.data as Prediction & { status_note?: string }).status_note}</div>
                )}
                <PredictionSummary p={pred.data} />
              </div>
              <div>
                <div className="mb-2 text-[10px] uppercase tracking-wider text-muted">Model contributions (P(UP), validation weight)</div>
                <ContributionBars p={pred.data} />
                <div className="mt-3 text-[10px] text-muted">
                  Gradient boosting learns the additive log-odds model ln(P_UP/P_DOWN) = F₀ + η Σ fₘ(x). Weights are fitted on
                  out-of-sample walk-forward predictions (not arbitrary) and shrunk 20% toward equal.
                </div>
              </div>
            </div>
          )}
        </Panel>

        <Panel title="Model health" right={health.data && <Pill tone={health.data.status === "healthy" ? "up" : health.data.status === "no_model" ? "muted" : "warn"}>{health.data.status}</Pill>}>
          {health.error && <ErrorBox error={health.error} onRetry={health.reload} />}
          {!health.data && !health.error && <LoadingBlock />}
          {health.data && health.data.status !== "no_model" && (
            <div className="space-y-3 text-[12px]">
              <div className="grid grid-cols-2 gap-3">
                <Stat label="Active version" value={<span className="text-xs">{health.data.version?.split("-").slice(1, 2).join("")}</span>} sub={health.data.version} />
                <Stat label="Last trained" value={<span className="text-xs">{fmtTime(health.data.trained_at, settings.timezone)}</span>} sub={`${fmtNum(health.data.model_age_hours, 1)} h ago`} />
                <Stat label="Val. Brier" value={fmtNum(health.data.validation?.brier, 4)} sub={`AUC ${fmtNum(health.data.validation?.roc_auc ?? null, 3)}`} />
                <Stat label="Val. ECE" value={fmtNum(health.data.validation?.ece, 4)} sub="calibration error" />
              </div>
              <div>
                <div className="text-[10px] uppercase tracking-wider text-muted">Live (resolved predictions)</div>
                {health.data.live && "brier" in health.data.live && health.data.live.brier !== undefined ? (
                  <div className="num">n={health.data.live.n} · Brier {fmtNum(health.data.live.brier, 4)} · {health.data.performance_drift?.degraded ? <span className="text-warn">degraded vs validation</span> : <span className="text-up">in line with validation</span>}</div>
                ) : (
                  <div className="text-muted">{health.data.live?.note ?? "—"} (n={health.data.live?.n ?? 0})</div>
                )}
              </div>
              <div>
                <div className="text-[10px] uppercase tracking-wider text-muted">Feature drift (PSI, last 24h vs training)</div>
                <div className="mb-1">Status: <b className={clsx(health.data.feature_drift?.status === "stable" ? "text-up" : "text-warn")}>{health.data.feature_drift?.status}</b> · max PSI {fmtNum(health.data.feature_drift?.max_psi, 3)}</div>
                {health.data.feature_drift?.psi && (
                  <div className="space-y-0.5">
                    {Object.entries(health.data.feature_drift.psi).sort((a, b) => b[1] - a[1]).slice(0, 8).map(([f, v]) => (
                      <div key={f} className="grid grid-cols-[100px_1fr_40px] items-center gap-2 text-[10px]">
                        <span className="truncate">{f}</span>
                        <div className="h-1.5 rounded bg-panel2"><div className={clsx("h-full rounded", v > 0.25 ? "bg-down" : v > 0.1 ? "bg-warn" : "bg-up")} style={{ width: `${Math.min(100, v * 200)}%` }} /></div>
                        <span className="num text-right">{v.toFixed(3)}</span>
                      </div>
                    ))}
                  </div>
                )}
              </div>
            </div>
          )}
          {health.data?.status === "no_model" && <Empty>No model trained yet for {asset}.</Empty>}
        </Panel>
      </div>

      <div className="grid grid-cols-1 gap-3 lg:grid-cols-3">
        <Panel title="Historical calibration (out-of-sample)" tip="Mean predicted probability vs observed frequency per bin. Points on the diagonal = well calibrated.">
          {calib.length ? (
            <ResponsiveContainer width="100%" height={220}>
              <ComposedChart margin={{ top: 4, right: 8, left: -12, bottom: 0 }}>
                <CartesianGrid stroke="var(--line)" strokeDasharray="2 4" />
                <XAxis type="number" dataKey="mean_pred" domain={[0, 1]} stroke="var(--muted)" fontSize={10} name="predicted" />
                <YAxis type="number" dataKey="observed" domain={[0, 1]} stroke="var(--muted)" fontSize={10} name="observed" />
                <Tooltip contentStyle={{ background: "var(--panel)", border: "1px solid var(--line)", fontSize: 11 }} formatter={(v: number) => v.toFixed(3)} />
                <Line data={[{ mean_pred: 0, observed: 0 }, { mean_pred: 1, observed: 1 }]} dataKey="observed" stroke="var(--muted)" strokeDasharray="4 4" dot={false} isAnimationActive={false} />
                <Scatter data={calib} fill="var(--accent)" isAnimationActive={false} />
              </ComposedChart>
            </ResponsiveContainer>
          ) : <Empty>No calibration data.</Empty>}
        </Panel>

        <Panel title="Model reliability (same validation folds)" className="lg:col-span-2" tip={metrics?.validation?.scheme}>
          {perModel ? (
            <div className="overflow-x-auto">
              <table className="w-full min-w-[520px] text-[12px]">
                <thead className="text-[10px] uppercase tracking-wider text-muted">
                  <tr className="border-b border-line text-left"><th className="py-1">Model</th><th>Brier ↓</th><th>Log loss ↓</th><th>ROC-AUC ↑</th><th>ECE ↓</th><th>Accuracy</th><th>Weight</th></tr>
                </thead>
                <tbody className="num">
                  {Object.entries(perModel).map(([k, m]) => (
                    <tr key={k} className="border-b border-line">
                      <td className="py-1 font-sans">{k}</td><td>{fmtNum(m.brier, 4)}</td><td>{fmtNum(m.log_loss, 4)}</td>
                      <td>{fmtNum(m.roc_auc, 3)}</td><td>{fmtNum(m.ece, 4)}</td><td>{fmtProb(m.accuracy)}</td>
                      <td>{fmtProb(act?.weights[k])}</td>
                    </tr>
                  ))}
                  {metrics && (
                    <tr className="font-semibold text-accent">
                      <td className="py-1 font-sans">ensemble</td><td>{fmtNum(metrics.ensemble.brier, 4)}</td><td>{fmtNum(metrics.ensemble.log_loss, 4)}</td>
                      <td>{fmtNum(metrics.ensemble.roc_auc, 3)}</td><td>{fmtNum(metrics.ensemble.ece, 4)}</td><td>{fmtProb(metrics.ensemble.accuracy)}</td><td>—</td>
                    </tr>
                  )}
                </tbody>
              </table>
              {metrics && (
                <p className="mt-2 text-[10px] text-muted">
                  Brier skill vs driftless random-walk baseline:{" "}
                  <b className="num text-fg">{fmtNum(((metrics.ensemble as Metrics & { brier_skill_vs_statistical_baseline?: number }).brier_skill_vs_statistical_baseline ?? NaN) * 100, 2)}%</b>.
                  High AUC is expected because distance from the reference price is highly informative near settlement; the baseline comparison is the meaningful one.
                </p>
              )}
            </div>
          ) : versions.error ? <ErrorBox error={versions.error} /> : <LoadingBlock />}
        </Panel>
      </div>

      <div className="grid grid-cols-1 gap-3 lg:grid-cols-2">
        <Panel title="Performance by market regime" tip="Out-of-sample ensemble vs statistical baseline per regime">
          {metrics?.by_regime ? (
            <table className="w-full text-[12px]">
              <thead className="text-[10px] uppercase tracking-wider text-muted"><tr className="border-b border-line text-left"><th className="py-1">Regime</th><th>n</th><th>Ensemble Brier</th><th>Baseline Brier</th><th>Δ</th></tr></thead>
              <tbody className="num">
                {Object.entries(metrics.by_regime).map(([r, v]) => {
                  const d = v.statistical.brier - v.ensemble.brier;
                  return (
                    <tr key={r} className="border-b border-line">
                      <td className="py-1 font-sans">{r.replaceAll("_", " ")}</td><td>{v.ensemble.n}</td><td>{fmtNum(v.ensemble.brier, 4)}</td>
                      <td>{fmtNum(v.statistical.brier, 4)}</td><td className={d > 0 ? "text-up" : "text-down"}>{d > 0 ? "+" : ""}{fmtNum(d, 4)}</td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          ) : <Empty>No regime breakdown.</Empty>}
        </Panel>
        <Panel title="Feature importance (XGBoost, gain share)">
          {metrics?.feature_importance?.xgboost ? (
            <div className="space-y-1">
              {Object.entries(metrics.feature_importance.xgboost).slice(0, 12).map(([f, v]) => (
                <div key={f} className="grid grid-cols-[130px_1fr_48px] items-center gap-2 text-[11px]">
                  <span className="truncate">{f}</span>
                  <div className="h-2 rounded bg-panel2"><div className="h-full rounded bg-accent/70" style={{ width: `${(v / Object.values(metrics.feature_importance!.xgboost)[0]) * 100}%` }} /></div>
                  <span className="num text-right text-muted">{(v * 100).toFixed(1)}%</span>
                </div>
              ))}
            </div>
          ) : <Empty>No importance data.</Empty>}
        </Panel>
      </div>

      <Panel
        title="Model versions · adaptive learning"
        tip={versions.data?.promotion_rules.description}
        right={<Button variant="primary" disabled={!!busy} onClick={() => action("train", () => post(`/models/${asset}/train`, undefined, 600000), "Training finished — new version saved as candidate (or active if first).")}>{busy === "train" ? "Training… (1–3 min)" : "Train new candidate"}</Button>}
      >
        {msg && <div role="status" className={clsx("mb-2 rounded border p-2 text-xs", msg.ok ? "border-up/40 text-up" : "border-down/40 text-down")}>{msg.text}</div>}
        <p className="mb-2 text-[11px] text-muted">{versions.data?.promotion_rules.description}</p>
        {versions.data && versions.data.versions.length === 0 && <Empty>No versions yet — training starts automatically once enough history is stored.</Empty>}
        {versions.data && versions.data.versions.length > 0 && (
          <div className="overflow-x-auto">
            <table className="w-full min-w-[760px] text-[12px]">
              <thead className="text-[10px] uppercase tracking-wider text-muted">
                <tr className="border-b border-line text-left"><th className="py-1">Version</th><th>Status</th><th>Created</th><th>Samples</th><th>Data range</th><th>Val. Brier</th><th>ECE</th><th>Actions</th></tr>
              </thead>
              <tbody>
                {versions.data.versions.map((v) => (
                  <tr key={v.version} className="border-b border-line">
                    <td className="num py-1 text-[11px]">{v.version}</td>
                    <td><Pill tone={v.status === "active" ? "up" : v.status === "candidate" ? "accent" : v.status === "rejected" ? "down" : "muted"}>{v.status}</Pill></td>
                    <td className="num">{fmtTime(v.created_at, settings.timezone)}</td>
                    <td className="num">{v.n_samples.toLocaleString()}</td>
                    <td className="num text-[10px]">{v.data_start.slice(0, 10)} → {v.data_end.slice(0, 10)}</td>
                    <td className="num">{fmtNum(v.metrics.ensemble.brier, 4)}</td>
                    <td className="num">{fmtNum(v.metrics.ensemble.ece, 4)}</td>
                    <td className="space-x-1 whitespace-nowrap">
                      {v.status === "candidate" && (
                        <>
                          <Button disabled={!!busy} onClick={() => action(v.version, () => post(`/models/${asset}/promote/${v.version}`), "Promoted after validation check.")}>Validate & promote</Button>
                          <Button variant="danger" disabled={!!busy} onClick={() => action(v.version, () => post(`/models/${asset}/reject/${v.version}`), "Candidate rejected.")}>Reject</Button>
                        </>
                      )}
                      {v.status === "retired" && (
                        <Button disabled={!!busy} onClick={() => action(v.version, () => post(`/models/${asset}/rollback/${v.version}`), "Rolled back.")}>Roll back to this</Button>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Panel>
    </div>
  );
}
