/** Types for the opportunity, valuation, pattern and liquidity intelligence endpoints. */

export interface Level { label: string; price: number }

export interface PatternItem {
  id: string; type: string; name: string; category: "candlestick" | "chart" | "structure"; bias: "bullish" | "bearish" | "neutral";
  status: "developing" | "awaiting_confirmation" | "confirmed" | "failed" | "objective_reached"; timeframe: string; t: number;
  detected_at: string; t_start: number | null; bars_ago: number; confidence: number; price: number; levels: Level[];
  invalidation: number | null; explanation: string; confirmation: string; basis: string; topic: string;
}

export interface Interpretation {
  label: "strongly_bullish" | "moderately_bullish" | "neutral" | "moderately_bearish" | "strongly_bearish";
  net: number; bullish_weight: number; bearish_weight: number; summary: string; conflict: string | null;
  bullish: string[]; bearish: string[]; method: string;
}

export interface LiqZone {
  id: string; layer: string; label: string; side: "buy" | "sell"; level: number; low: number; high: number; t: number;
  touches: number; timeframe: string; basis: string; status: "untapped" | "swept" | "broken"; swept_t: number | null;
  strength: number; explanation: string; confluence: string[];
}

export interface LiqTarget {
  id: string; label: string; level: number; low: number; high: number; side: "buy" | "sell"; strength: number;
  distance_atr: number; distance_pct: number; confluence: string[];
}

export interface LiqTargets {
  primary: LiqTarget | null; best_above: LiqTarget | null; best_below: LiqTarget | null;
  nearest_above: LiqTarget | null; nearest_below: LiqTarget | null; reasons: string[]; why_it_matters: string; method: string;
}

export interface LiquidityMap {
  zones: LiqZone[]; targets: LiqTargets; price: number; atr: number; layers: Record<string, string>;
  warnings: string[]; note: string;
  sweeps?: { t: number; type: string; price: number; explanation?: string; basis?: string; timeframe?: string }[];
}

export interface ValMetric {
  label: string; current: number | null; history_points: number; status: "ok" | "unavailable" | "insufficient_history";
  percentile?: number; expensiveness?: number; median?: number; p20?: number; p80?: number; low?: number; high?: number;
  since?: string; vs_median?: number | null; sector_median?: number; sector_n?: number; vs_sector?: number; topic: string;
  reason?: string;
}

export interface Valuation {
  available: boolean; reason?: string; as_of?: string; symbol?: string; company?: string; sector?: string | null;
  metrics?: Record<string, ValMetric>; price?: number; market_cap?: number; score?: number | null; label?: string;
  label_text?: string; metrics_used?: number; growth?: { revenue_ttm_yoy?: number | null; net_income_ttm_yoy?: number | null };
  explanation?: string[]; justification?: string[]; fundamental_risks?: string[];
  forward_pe?: { available: boolean; reason: string }; chart?: Record<string, number | null>[]; method?: string;
  sources?: Record<string, string>; price_as_of?: string; generated_at?: string;
}

export interface Component {
  key: string; label: string; value: number; weight: number; contribution: number; detail: string; topic: string;
}

export interface Evaluation {
  score: number; raw_score: number; class: string; class_text: string; class_reason: string; components: Component[];
  missing_components: string[]; completeness: number; extension_flags: string[]; risk_flags: string[]; disclaimer: string;
}

export interface WhyItem { n: number; question: string; kind: string; answer: string[]; topic: string }

export interface Horizon { verdict: string; score: number | null; basis: string }

export interface FinalAssessment {
  overall: string; class: string; class_text: string; score: number; direction: string; main_reasons: string[];
  supporting_patterns: string[]; liquidity: string[]; relative_valuation: string; entry_area: string;
  invalidation: number | null; risk_reward: string; main_risks: string[]; confirmation_needed: string[];
  short_term: Horizon; long_term: Horizon; horizon_note: string;
}

export interface Environment {
  assessment: string; assessment_text: string; score: number; outlook: string;
  strategy: { key: string; name: string; explanation: string }; why: string[];
}

export interface OpportunityAssessment {
  symbol: string; generated_at: string; as_of: string; price: number;
  company: { name?: string; exchange?: string; sector?: string | null; industry?: string | null; market_cap?: number | null };
  metrics: Record<string, number | string | null>; evaluation: Evaluation; why_now: WhyItem[]; final: FinalAssessment;
  valuation: Valuation; environment: Environment | null;
  chart_summary: { interpretation: Interpretation | null; patterns: PatternItem[]; liquidity_targets: LiqTargets | null;
    structure: { trend?: string; explanation?: string } };
  fundamentals: string[]; news: { id: number; headline: string; source: string; url: string; published_at: string; tone: number | null }[];
  catalyst: { kind: string; date?: string; text: string };
  levels: { entry_low: number; entry_high: number; stop: number; target_1: number; target_2: number; risk_reward_t1: number | null };
  technical: string[]; data_quality: { prices: string; fundamentals: string; price_as_of: string; warnings: string[] };
  disclaimer: string;
}

export interface SnapshotRow {
  created_at: string; price: number | null; score: number | null; recommendation: string | null; class_text: string | null;
  valuation_label: string | null; summary: Record<string, unknown> | null;
}

export const CLASS_TONE: Record<string, "up" | "accent" | "muted" | "warn" | "down" | "sim"> = {
  strong: "up", moderate: "accent", neutral: "muted", overvalued: "warn", high_risk: "sim", avoid: "down",
};

export const INTERP_TEXT: Record<string, string> = {
  strongly_bullish: "Strongly bullish", moderately_bullish: "Moderately bullish", neutral: "Neutral",
  moderately_bearish: "Moderately bearish", strongly_bearish: "Strongly bearish",
};
