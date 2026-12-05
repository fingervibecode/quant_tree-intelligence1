export interface Freshness { age_seconds: number; seconds_since_fetch: number; status: "fresh" | "stale" | "market_closed" }

export interface Quote {
  symbol: string;
  price?: number;
  source?: string;
  quality: string;
  as_of?: string;
  retrieved_at?: string;
  bid?: number | null;
  ask?: number | null;
  spread_bps?: number | null;
  change_24h_pct?: number | null;
  change_basis?: string;
  volume_24h?: number | null;
  high_24h?: number | null;
  low_24h?: number | null;
  freshness?: Freshness;
  extra?: Record<string, unknown>;
  provider_errors?: string[];
  error?: string;
  kind?: string;
}

export interface Bar { t: number; o: number; h: number; l: number; c: number; v: number }

export interface CandleResp {
  symbol: string;
  interval: string;
  source: string;
  quality: string;
  validation: { invalid: number; duplicates: number; missing_bars: number; kept: number };
  bars: Bar[];
  indicators: Record<string, (number | null)[]> | null;
  signals: Record<string, number | string | boolean | null> | null;
  note?: string;
  avg_volume_20?: number;
}

export interface ModelContribution { label: string; p_up: number; weight: number; weighted: number }
export interface Metrics { n: number; brier: number; log_loss: number; roc_auc: number | null; ece: number; accuracy: number | null; base_rate?: number; brier_skill_vs_base_rate?: number | null }

export interface Prediction {
  asset: string;
  model_version: string;
  trained_at: string;
  decision_time: string;
  settlement_time: string;
  minutes_to_settlement: number;
  reference_price: number;
  price_at_decision: number;
  contract: string;
  p_up: number;
  p_down: number;
  disagreement_std: number;
  range: number;
  uncertain: boolean;
  models: Record<string, ModelContribution>;
  historical_reliability: Record<string, { brier: number; log_loss: number; roc_auc: number | null; ece: number }>;
  ensemble_validation: Metrics;
  calibration_curve: { bin_mid: number; mean_pred: number; observed: number; n: number }[];
  regime: { regime: string | null; flags?: Record<string, unknown>; stats?: Record<string, number>; reason?: string };
  order_book: { available: boolean; spread_bps?: number; imbalance?: number; note?: string; as_of?: string; liquidity?: Record<string, unknown> };
  data_age_seconds: number;
  data_status: "fresh" | "stale" | "window_closed";
  status_note?: string;
  disclaimer: string;
}

export interface NewsItem {
  id: number;
  headline: string;
  source: string;
  url: string;
  published_at: string;
  retrieved_at: string;
  region: string;
  categories: string[];
  assets: string[];
  tickers: string[];
  summary: string;
  summary_method: string;
  analysis: { reported: string[]; inferred: string[]; uncertain: string[]; method: string } | null;
  story_type: string;
  event_tags: string[];
  sentiment: { label: string; compound: number; by_asset?: Record<string, number | null>; ai?: Record<string, unknown> };
  relevance: number;
  volatility_relevance: number;
  time_sensitivity: string;
  confidence: number;
  is_breaking: boolean;
  duplicate_count: number;
  bookmarked: boolean;
}

export interface EconEvent {
  id: number;
  name: string;
  country: string;
  scheduled_at: string;
  time_known: boolean;
  importance: string;
  source: string;
  source_url: string;
  previous_value: string | null;
  expected_value: string | null;
  actual_value: string | null;
}

export interface ModelVersion {
  family: string;
  version: string;
  status: string;
  created_at: string;
  n_samples: number;
  data_start: string;
  data_end: string;
  metrics: Record<string, unknown> & { ensemble: Metrics; per_model: Record<string, Metrics> };
  weights: Record<string, number>;
  notes: string;
}
