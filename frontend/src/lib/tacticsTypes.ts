export interface Metrics {
  n: number; win_rate?: number; avg_win?: number; avg_loss?: number; profit_factor?: number; expectancy?: number; expectancy_r?: number;
  gross_expectancy?: number; total_return?: number; max_drawdown?: number; sharpe?: number | null; avg_bars?: number; reward_risk?: number | null;
  max_consec_wins?: number; max_consec_losses?: number; trades_per_year?: number; cost_drag?: number; exit_reasons?: Record<string, number>;
}
export interface CondRow { value: string; n: number; win_rate: number; expectancy: number; profit_factor: number | null }
export interface Fold { fold: number; start: string; end: string; variant: Record<string, number>; n: number; expectancy: number | null }
export interface Example { side: string; entry_t: string; exit_t: string; entry: number; exit: number; net: number; r: number; bars: number; reason: string }
export interface ResultRow {
  strategy: string; version: string; asset: string; asset_class: string; name: string; group: string; timeframe: string; side: string; n: number;
  reliability: "insufficient" | "limited" | "adequate"; rank_score: number | null; period_start: string; period_end: string; data_source: string;
  payload: { oos: Metrics; positive_folds?: number; fold_count?: number; oos_start?: string; folds?: Fold[]; conditions?: Record<string, CondRow[]>;
    full_default?: Metrics; examples?: Example[]; equity?: { t: string; net: number }[] };
}
export interface Best {
  asset: string; name: string; timeframe: string; side: string; n: number; reliability: string; period_start: string; period_end: string;
  data_source: string; oos: Metrics; positive_folds: number | null; fold_count: number | null; oos_start: string | null;
}
export interface StrategyInfo {
  key: string; name: string; category: string; version: string; what: string; why: string; fails: string; recognize: string; confirm: string;
  entry: string; exit: string; sides: string[]; intraday_only: boolean; timeframes: string[]; variants: Record<string, number>[];
  stop_atr: number; target_atr: number | null; max_bars: number; tests: number; adequate_tests: number; positive_tests: number; sampled_tests: number;
  best: Best | null; by_group: ({ group: string; timeframe: string; side: string; reliability: string } & Metrics)[];
  by_timeframe: Record<string, { mean_expectancy: number; tests: number }>;
}
export interface RunInfo { id?: number; started_at?: string; finished_at?: string | null; status?: string; engine_version?: string; notes?: Record<string, unknown>; running?: boolean }
export interface VersionRow { strategy: string; version: string; status: string; params: Record<string, unknown>; parent: string | null; reason: string; evaluation: Record<string, unknown>; created_at: string }
export interface Overview {
  run: RunInfo | null; strategies: StrategyInfo[]; datasets: { asset: string; name: string; cls: string; group: string; tfs: string[] }[];
  groups: string[]; cost_note: string; method: string; versions: VersionRow[];
}
export interface SignalRow {
  key: string; strategy: string; version: string; asset: string; timeframe: string; side: string; signal_t: string; reference_price: number; status: string;
  outcome: { entry?: number; exit?: number; net?: number; r?: number; bars?: number; reason?: string; exit_t?: string }; context: Record<string, unknown>;
}
export interface StrategyDetail extends StrategyInfo { results: ResultRow[]; versions: VersionRow[]; signals: SignalRow[] }
export interface CondLive { name: string; kind: "setup" | "trigger"; met: boolean; detail: string }
export interface TacticCard {
  key: string; strategy: string; strategy_name: string; category: string; version: string; asset: string; asset_name: string; asset_class: string;
  timeframe: string; side: string; bias: string; price: number; as_of: string; data_source: string; session: string;
  status: "confirmed" | "waiting" | "forming" | "invalidated" | "none"; action: string; quality: number; conditions: CondLive[];
  present: string[]; missing: string[]; bars_since_signal: number | null; rsi14: number | null; rvol: number | null; volume_confirmation: boolean; atr: number;
  levels: { reference: number; invalidation: number; target: number | null; risk_reward: number | null };
  market_condition: Record<string, string>; suitable: string[]; unsuitable: string[]; vix_environment: string | null;
  evidence: (Metrics & { reliability?: string; basis?: string; positive_folds?: number; fold_count?: number }) | null;
  evidence_quality: "positive" | "weak" | "negative" | "untested"; steps: string[]; caution: string[]; what: string; exit_rule: string;
  since?: string; updated_at?: string;
}
export interface OppResp { items: TacticCard[]; evaluated: number; counts: Record<string, number>; note: string }
