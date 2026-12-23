/** Types for the 11SKILL intelligence center (/api/skills11). Research and paper trading only. */

export type Stance = "support" | "contradict" | "neutral" | "context";

export interface Finding {
  skill: string;
  status: "ok" | "not_applicable" | "unavailable" | string;
  stance: Stance;
  strength: number;
  summary: string;
  points: string[];
  missing: string[];
  reliability: "high" | "medium" | "low" | string;
  critical: string | null;
  data: Record<string, unknown>;
  source: string;
  as_of: string | null;
}

export interface SkillInfo {
  key: string;
  name: string;
  origin: string;
  file: string;
  analyzes: string;
  beginner: string;
  data: string;
  method: string;
  strengths: string;
  limitations: string;
  qti_adaptation: string;
  family: string;
  weight: { day: number; long: number };
  gate: boolean;
}

export interface SkillStatus {
  key: string;
  name: string;
  analyzes: string;
  status: string;
  last_run: string;
  assets_analyzed: number;
  supports: string[];
  contradicts: string[];
  critical: string[];
  important_findings: string[];
  votes: boolean;
  gate: boolean;
}

export interface RankItem {
  symbol: string;
  name: string;
  category: string;
  horizon: "day" | "long";
  score: number;
  classification: string;
  conclusion: string;
  reason: string;
  supporting: string[];
}

export interface Ranking { title: string; items: RankItem[]; message: string | null }

export interface Overview {
  skills: SkillInfo[];
  status: SkillStatus[];
  generated_at?: string;
  counts?: { day: number; stocks: number; etfs: number; funds: number };
  regime?: { key: string; label: string } | null;
  top?: { day: RankItem[]; long: RankItem[] };
  top_message?: string | null;
  rankings?: Record<string, Ranking>;
  data_labels?: Record<string, string>;
  disclaimer?: string;
  refreshing: boolean;
  excluded: { symbol: string; reason: string }[];
  source: { repo: string; commit: string; licence: string };
  pdf_parsing?: boolean;
}

export interface Price { value: number | null; time?: string | null; quality?: string | null; currency?: string | null; source?: string | null }

export interface AssetRow {
  symbol: string;
  name: string;
  asset_class: "stock" | "etf" | "fund";
  category: string;
  subcategories: string[];
  horizon: "day" | "long";
  horizon_label: string;
  price: Price | null;
  score: number;
  classification: string;
  classification_label: string;
  conclusion_label: string;
  coverage: number;
  supporting: string[];
  contradicting: string[];
  critical: boolean;
  why: string;
  entry_status?: string | null;
}

export interface AssetsResp { generated_at?: string; assets: AssetRow[]; categories: string[]; note: string }

export interface ConsensusItem { skill: string; key: string; family: string; summary: string }

export interface Consensus {
  horizon: string;
  score: number;
  score_note: string;
  classification: string;
  classification_label: string;
  conclusion: string;
  conclusion_label: string;
  conclusion_meaning: string;
  coverage: number;
  families: Record<string, number>;
  supporting_families: string[];
  against_families: string[];
  supporting: ConsensusItem[];
  contradicting: ConsensusItem[];
  neutral: ConsensusItem[];
  context_only: string[];
  critical: { skill: string; reason: string }[];
  timing_block: boolean;
  missing: string[];
  why: string[];
  held_in_paper: boolean;
  prior_thesis: boolean;
  disclaimer: string;
}

export interface Headline { title: string; url?: string; time?: string; source?: string; tags?: string[] }
export interface Filing { filed: string; form?: string; items: string[]; titles: string[]; url: string }
export interface Catalyst { date?: string | null; event?: string | null; url?: string }

export interface AssetView {
  symbol: string;
  name: string;
  asset_class: string;
  category: string;
  subcategories: string[];
  horizon: "day" | "long";
  horizon_label: string;
  price: Price;
  technical: Record<string, number | string | null>;
  findings: Finding[];
  consensus: Consensus;
  day?: { entry?: Record<string, unknown>; plan?: Record<string, unknown> | null; timemachine?: Record<string, unknown>;
          risk?: Record<string, unknown> | null; size?: Record<string, unknown> | null };
  fund?: { nport: Record<string, unknown>; prices: Record<string, number | string | null>; benchmark: string | null;
           expense_ratio: null; expense_ratio_note: string; edgar_url?: string };
  fundamentals?: { changes?: string[]; quarters?: Record<string, unknown>[]; ttm?: Record<string, unknown> | null };
  valuation?: Record<string, number | null>;
  news?: Headline[];
  filings?: Filing[];
  catalysts?: Catalyst[];
  risks?: string[];
  liquidity?: Record<string, unknown> | null;
  invalidation?: string;
  errors?: string[];
}

export interface AssetDetail { symbol: string; generated_at?: string; views: AssetView[] }

export interface Summ {
  calls: number; correct: number; accuracy: number | null; ci95: [number, number] | null;
  false_bullish: number; false_bearish: number; avg_return_bullish: number | null; reliability: string;
}

export interface RuleStat { n: number; mean: number; excess_vs_all_days: number; t: number | null; hit_rate: number; base_hit_rate: number }

export interface PerfResp {
  skills: {
    recorded: number; resolved: number; open: number; overall: Summ;
    by_skill: Record<string, Summ>; by_regime: Record<string, Summ>; by_category: Record<string, Summ>;
    by_timeframe: Record<string, Summ>; definitions: Record<string, string>;
  };
  timemachine: { plans: number; resolved: number; reliability: string; note: string;
                 bins: { range: [number, number]; n: number; predicted_target_first: number; observed_target_first: number }[] };
  rules: null | { symbols: number; design: string; holdout: string; method: string; rule: string;
                  rules: ({ setup: string } & Record<string, RuleStat | string | null>)[]; _snapshot?: { created_at: string } };
}

export interface AlertItem { id: number; symbol: string; horizon: string; level: string; level_label: string; title: string;
                             updated_at: string; active: boolean; seen_count: number; payload: Record<string, unknown> }
