export interface MarketStatus {
  exchange: string; name: string; timezone: string; local_time: string; state: "pre" | "regular" | "post" | "closed";
  is_open: boolean; reason: string | null; early_close_today: string | null; next_open: string; next_close: string | null;
  seconds_to_next_open: number; upcoming_closures: { date: string; name: string; type: string }[]; note: string;
}

export interface Limits {
  cash_reserve_pct: number; max_position_pct: number; max_exposure_pct: number; max_positions: number;
  risk_per_trade_pct: number; min_score: number; fee_bps: number; slippage_bps: number; max_positions_per_sector: number;
  daily_loss_limit_pct: number; stop_atr_multiple: number; target_r_multiple: number; trailing_atr_multiple: number;
  max_new_positions_per_cycle: number;
  engine_version?: string; earnings_blackout_days?: number;
  exit_rules?: { name: string; trail_trigger_atr: number; trail_atr: number; trend_exit: boolean; time_stop: number | null };
  quality_gates?: { key: string; label: string; why: string }[];
}

export interface AgentRun {
  id: number; ts: string; mode: string; market_state: string; analysis_only: boolean; evaluated: number; actions: number;
  duration_s: number; summary: string; context: Record<string, unknown>; errors: string[];
}

export interface AgentStatus {
  mode: string; simulated: boolean; enabled: boolean; paused: boolean; live_trading_enabled: boolean; live_trading_note: string;
  trading_active: boolean; market: MarketStatus; interval_seconds: number; last_run: AgentRun | null; limits: Limits;
}

export interface Factor { name: string; weight: number; sub_score: number | null; value: unknown; explanation: string; contribution?: number }

export interface Decision {
  id: number; ts: string; run_id: number | null; symbol: string; name: string; action: "BUY" | "SELL" | "HOLD" | "SKIP" | "REDUCE";
  price: number | null; score: number | null; confidence: number | null; stop_loss: number | null; take_profit: number | null;
  risk_reward: number | null; quantity: number | null; summary: string;
  factors: { score?: { score: number; factors: Factor[]; method: string }; metrics?: Record<string, unknown>; context?: Record<string, unknown>; min_score?: number };
  sizing: { explanation?: string; binding_limit?: string; caps?: Record<string, number>; risk_at_stop?: number; pct_of_equity?: number };
  blockers: string[]; outcome: "no_order" | "order_filled" | "order_rejected"; order_id: number | null; position_id: number | null;
}

export interface Position {
  id: number; symbol: string; name: string; sector: string | null; side: string; quantity: number; entry_price: number;
  entry_fee: number; current_price: number | null; market_value: number; cost_basis: number; unrealized_pnl: number | null;
  unrealized_pct: number | null; stop_loss: number; initial_stop: number; take_profit: number; risk_reward: number | null;
  r_multiple: number | null; confidence: number; entry_reason: string; sizing: Decision["sizing"]; status: "open" | "closed";
  opened_at: string; closed_at: string | null; exit_price: number | null; exit_fee: number | null; exit_reason: string | null;
  realized_pnl: number | null; realized_pct: number | null; last_marked_at: string | null; simulated: boolean;
}

export interface Order {
  id: number; client_order_id: string; mode: string; broker: string; symbol: string; side: "buy" | "sell"; intent: string;
  quantity: number; reference_price: number | null; status: "pending" | "submitted" | "filled" | "rejected" | "cancelled";
  created_at: string; submitted_at: string | null; filled_at: string | null; fill_price: number | null; fee: number | null;
  reject_reason: string | null; broker_ref: string | null; decision_id: number | null; position_id: number | null;
  price_source: string | null; simulated: boolean;
}

export interface Portfolio {
  account: string; mode: string; simulated: boolean; starting_balance: number; equity: number; cash: number; invested: number;
  reserved_cash: number; available_cash: number; exposure_pct: number; realized_pnl: number; unrealized_pnl: number;
  total_return: number; total_return_pct: number | null; positions: Position[]; open_count: number; closed_count: number;
  win_rate: number | null; allocation: { symbol: string; value: number; pct: number }[];
  sector_allocation: { sector: string; value: number; pct: number }[];
  performance: Record<"daily" | "weekly" | "monthly", { change: number; pct: number; since: string } | null>;
  limits: Limits;
}

export interface Notice { id: number; ts: string; kind: string; title: string; body: string; link: string | null; read: boolean }

export interface AnalysisPoint { n: number; title: string; kind: "fact" | "estimate" | "interpretation" | "unavailable"; items: string[] }
export interface Analysis {
  symbol: string; generated_at: string; score: number; price: number; as_of: string; points: AnalysisPoint[];
  levels: { entry_low: number; entry_high: number; stop: number; target_1: number; target_2: number; risk_reward_t1: number | null };
  catalysts: { headline: string; source: string; url: string; published_at: string }[]; risks: string[];
  company: { name?: string; exchange?: string; sector?: string | null; industry?: string | null; market_cap?: number | null };
  disclaimer: string;
}

export interface ScanItem {
  symbol: string; name: string | null; exchange: string | null; sector: string | null; industry: string | null; price: number;
  market_cap: number | null; score: number | null; as_of: string; scanned_at: string; ret_1d: number | null; ret_5d: number | null;
  ret_20d: number | null; ret_60d: number | null; rvol: number | null; vol_20d_ann: number | null; avg_volume_20: number | null;
  avg_dollar_volume_20: number | null; rsi14: number | null; trend: string | null; sma50: number | null; sma200: number | null;
  dist_from_high_52w: number | null; atr_pct: number | null;
}
export interface Coverage { universe: number; scanned: number; scanned_last_48h: number; errors: number; last_scan: string | null; source: string; note: string }
