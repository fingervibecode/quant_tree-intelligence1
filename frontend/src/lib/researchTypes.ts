/** Types for the /api/research endpoints (only the fields the UI uses). */

export interface Snapshot { _snapshot?: { id: number; created_at: string; engine_version: string } }

export interface Regime { key: string; label: string; description: string; reasons: string[]; adaptation: string; long_bias: string; secondary?: Record<string, string> }
export interface Suitability { family: string; verdict: "favourable" | "neutral" | "unfavourable" | "insufficient"; why: string }
export interface TrendState { close: number; sma50: number; sma200: number; label: string; ret_20d: number; ret_60d: number }
export interface RegimeResp extends Snapshot {
  regime: Regime; spy?: TrendState; qqq?: TrendState;
  volatility?: { vix: number | null; vix3m: number | null; term_ratio: number | null; spy_realized_vol_20d: number | null; realized_vol_percentile_5y: number | null; vix_bucket: string };
  breadth?: { pct_above_sma50: number | null; pct_above_sma200: number | null; sample: number; sample_note: string };
  rates?: { ten_year: number | null; change_20d_pts: number | null; note: string };
  sectors?: { symbol: string; sector: string; ret_20d: number | null; ret_60d: number | null; above_sma50: boolean | null }[];
  sector_summary?: { leaders: string[]; laggards: string[] };
  macro_next_7d?: CalEvent[];
  strategy_suitability?: Suitability[]; strategy_suitability_intraday?: Suitability[]; suitability_note?: string; method?: string; data_quality?: string;
}

export interface Check { key: string; label: string; passed: boolean | null; value?: string; required?: boolean; family?: string; why?: string }
export interface Prob { available: boolean; probability?: number | null; ci95?: [number, number] | null; observations?: number; basis?: string; source?: string; text?: string; reason?: string }

export interface CalEvent {
  kind: string; title: string; date: string; importance?: string; confirmed?: boolean; status?: string; source?: string; url?: string | null;
  symbol?: string; time?: string | null; impact?: string; previous?: string | null; days_until?: number; horizon_note?: string;
}

export interface Liquidity {
  status: string; label: string; avg_dollar_volume_20d: number | null; spread_assumed_bps: number; slippage_estimate_bps: number;
  round_trip_cost_bps: number; spread_note: string; order_book: { available: boolean; text: string }; large_orders: { available: boolean; text: string }; method: string;
}
export interface DayOpp {
  symbol: string; price: number; status: string; status_label: string; setup_quality: number; independent_confirmations: number;
  checks: Check[]; missing: string[]; multi_timeframe: { trends: Record<string, string>; agreement: string; conflict: boolean; text: string };
  levels: Record<string, number | string | boolean | null>; indicators: Record<string, number | null | Record<string, number | string>>;
  rvol_time_of_day: number | null; rvol_daily: number | null; liquidity: Liquidity;
  plan: { entry: string; confirmation: string; invalidation: string; stop: number | null; target_1: number | null; target_2: number | null; risk_reward: number | null; room_to_resistance_r: number | null; estimated_costs_bps: number; cost_in_r: number | null };
  patterns: { name: string; bias: string; status: string; bars_ago: number; explanation: string }[]; structure_5m: string | null; opening_range: string | null;
  statistical_probability: Prob; data: string;
}
export interface DayResp extends Snapshot {
  generated_at: string; session: { state: string; seconds_to_close: number | null; next_open: string | null; reason: string | null };
  market: { SPY?: { price: number; vwap: number | null; above_vwap: boolean; change: number | null }; QQQ?: { price: number; vwap: number | null; above_vwap: boolean; change: number | null }; market_ok: boolean; market_text: string; regime: Regime; macro_today: CalEvent[]; suitability_intraday: Suitability[] };
  opportunities: DayOpp[]; errors: string[]; message: string | null; evidence_note: string; universe_rule: string;
}

export interface Component { label: string; group: string; score: number | null; why: string; evidence?: string[] }
export interface Narrative { why_interesting: string[]; why_now: string[]; not_yet: string[]; catalysts: string[]; risks: string[]; invalidation: string[] }
export interface ConvItem {
  symbol: string; company: string | null; horizon: string; price: number | null; components: Record<string, Component>;
  total: { score: number; raw_score: number; caps: string[]; coverage: number; supportive_groups: string[]; red_flags: string[]; high_conviction: boolean; label: string; note: string };
  narrative: Narrative; risk_reward: { price: number; stop: number | null; target: number | null; rr: number | null; basis: string } | null;
  gates?: { checks: Check[]; failed: string[]; passed: boolean } | null;
  reversal?: { conclusion?: { key: string; label: string; why: string } } | null;
  research_summary?: { next_earnings?: CalEvent | null; developments?: string; smart_money?: { overall?: string; summary?: string } };
  long_term?: LongTerm | null; generated_at: string;
}
export interface LongTerm {
  classification: string; label: string; valuation_metrics: Record<string, number | null>;
  valuation_vs_history: Record<string, { label: string; percentile: number | null; current: number | null }>;
  unavailable: Record<string, string>; thesis: string[]; label_basis: string;
}
export interface ConvResp extends Snapshot {
  horizon: string; generated_at: string; regime: Regime; high_conviction: ConvItem[]; ranked: ConvItem[]; message: string | null; errors: string[];
  rules: { high_conviction: string; weights: Record<string, number>; caps: string[] }; universe: string;
}

export interface Evidence { key: string; label: string; text: string }
export interface ReversalResult {
  symbol: string; available: boolean; horizon: string;
  lows: { price: number; history_years: number; low_52w: number | null; dist_52w: number | null; low_3y: number | null; dist_3y: number | null; low_5y: number | null; dist_5y: number | null; available_history_note?: string; drawdown_from_52w_high: number | null };
  technical: { early: Evidence[]; confirmations: Evidence[]; bearish: string[]; confirmation_required: string[]; rsi: number | null; volume: { up_down_volume_ratio_20d: number | null; rvol: number | null } };
  conclusion: { key: string; label: string; why: string; disclaimer: string };
  valuation?: { label_text: string; score: number | null } | null; financial_condition?: { classification: string; why: string; score: number | null } | null;
}
export interface ReversalScan extends Snapshot { generated_at: string; candidates_checked: number; results: ReversalResult[]; method: string; counts: Record<string, number> }

export interface Filing {
  item: string; category: string; title: string; materiality: string; binding: boolean | null; explanation: string; confirmed: boolean; source: string;
  date: string; url: string; days_ago: number; excerpt?: string; what?: string; who?: string; when?: string; officially_confirmed?: boolean;
  financially_significant?: string; amounts_mentioned?: string[]; impact?: string;
}
export interface NewsClass { types: { key: string; label: string }[]; importance: string; reliability: string; speculative: boolean; preliminary: boolean; amounts: string[]; business_impact: string; note: string }
export interface CoNews { headline: string; source: string; url?: string; published_at: string; classification: NewsClass; reaction?: { since_publication?: number | null; text?: string } | null }
export interface InsiderTx { insider: string; role: string; code: string; meaning: string; acquired: boolean; shares: number | null; price: number | null; value: number | null; transaction_date: string; filed: string; plan_10b5_1: boolean; discretionary: boolean; url: string }
export interface CompanyResp extends Snapshot {
  symbol: string; available: boolean; company?: string; reason?: string; profile?: { sicDescription?: string; exchanges?: string[]; category?: string }; edgar_url?: string; price?: number | null;
  financial_health?: { available: boolean; classification?: string; why?: string; score?: number | null; signals?: { name: string; status: string; text: string }[]; metrics?: Record<string, number | null>; guidance?: string; as_of?: string; source?: string };
  valuation?: { available: boolean; label_text?: string; score?: number | null; explanation?: string[]; metrics?: Record<string, { label: string; current: number | null; percentile: number | null; median: number | null; topic: string }>; forward_pe?: { available: boolean; reason?: string } };
  management?: { status: string; why: string; changes: Filing[]; governance_flags: string[]; officers_seen_in_form4: { name: string; role: string }[]; track_record: { verified: boolean; text: string; proxy_url?: string | null } };
  developments?: { filed: Filing[]; reported_in_news: CoNews[]; summary: string; rule: string };
  news?: CoNews[];
  smart_money?: {
    overall: string;
    insider: { transactions: InsiderTx[]; signal: string; summary: string; open_market_buys: number; discretionary_sells: number; buy_value: number; sell_value: number; note: string };
    large_holders: { name: string; percent: number | null; form: string; filed: string; url: string }[];
    holder_changes: { name: string; from_pct: number | null; to_pct: number | null; from_filed: string; to_filed: string; direction: string; note?: string }[];
    institutional_trend: { label: string; text: string }; activists: { name: string; percent?: number | null; filed: string; url: string }[]; delays: Record<string, string>; caveat: string;
  };
  filings_timeline?: Filing[];
  events?: { upcoming: CalEvent[]; historical_reaction?: { n: number; median_abs_move: number | null; typical_daily_move: number | null; ratio: number | null; method: string } | null; next_earnings?: CalEvent | null; not_available?: Record<string, string> };
  errors?: string[];
}

export interface AlertItem {
  id: number; key: string; symbol: string; horizon: string; source: string; level: string; level_label: string; title: string; created_at: string; updated_at: string;
  seen_count: number; active: boolean;
  payload: { what_happened?: string; passed?: string[]; why_interesting?: string | string[]; missing?: string[]; invalidation?: string | string[]; horizon_label?: string; indicators_changed?: string[] };
  history: { t: string; level: string; event: string; from?: string }[];
}
export interface AlertsResp { alerts: AlertItem[]; counts: Record<string, number>; changed_24h: number; levels: Record<string, string>; rule: string }
