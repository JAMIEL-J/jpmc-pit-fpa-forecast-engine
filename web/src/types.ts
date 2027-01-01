export type EntityId = 'JPM' | 'BAC' | 'C' | 'WFC' | 'GS' | 'MS';

export type CellFmt = 'currency' | 'pct' | 'int' | 'text';

export interface PreviewCell {
  v: string | number | boolean | null;
  f: string | null;
  fmt: CellFmt;
  refs: string[];
}

export interface ChartSeries {
  name: string;
  values: Array<number | null>;
}

export interface SheetChart {
  title: string;
  type: 'bar' | 'column' | 'line';
  categories: string[];
  series: ChartSeries[];
}

export interface SheetData {
  max_row: number;
  max_col: number;
  col_widths: Record<string, number>;
  cells: Record<string, PreviewCell>;
  charts?: SheetChart[];
}

export interface WorkbookPreview {
  entity_id: EntityId;
  workbook_filename: string;
  generated_at_utc: string;
  sheets: string[];
  data: Record<string, SheetData>;
}

export interface ExcludedPeer {
  entity_id: string;
  name: string;
  reason: string;
}

export interface PeerRow {
  entity_id: EntityId;
  accounting_std: string;
  credit_standard: string;
  ingestion_mode: string;
  latest_period_end: string;
  latest_filing_date: string;
  fy25_net_rev_m: number | null;
  efficiency_ratio: number | null;
  comp_ratio: number | null;
  credit_cost_ratio: number | null;
  unscreened_periods: string[];
}

export interface PeersSummary {
  generated_at_utc: string;
  comparison_warning: string | null;
  excluded_peers: ExcludedPeer[];
  peers: PeerRow[];
}

export interface BacktestRecord {
  entity_id: EntityId;
  run_id: 'FY24_ROLLING_ORIGIN' | 'FY25_PSEUDO_OOS';
  fiscal_year: number;
  cutoff_date: string;
  base_core_fcst_ni_m: number;
  naive_persistence_ni_m: number;
  reported_actual_ni_m: number;
  base_err_pct: number;
  naive_err_pct: number;
  beat_naive: boolean;
}

export interface BacktestLeaderboard {
  generated_at_utc: string;
  excluded_peers: ExcludedPeer[];
  records: BacktestRecord[];
}

export interface VarianceBridgeRecord {
  entity_id: EntityId;
  run_id: string;
  scenario: string;
  period_end: string;
  total_bridge_m: number;
  NII_VAR: number;
  NIR_VAR: number;
  NIE_COMP_VAR: number;
  NIE_OTHER_VAR: number;
  PCL_VAR: number;
  TAX_VAR: number;
  ONE_OFF_VAR: number;
}

export interface VarianceBridges {
  generated_at_utc: string;
  excluded_peers: ExcludedPeer[];
  annual: VarianceBridgeRecord[];
  quarterly: VarianceBridgeRecord[];
}

export interface SignificantItem {
  entity_id: EntityId;
  period_end: string;
  metric_id: string;
  description: string;
  amount_usd_m: number;
  filing_date: string;
  source_url: string;
}

export interface SignificantItemsData {
  generated_at_utc: string;
  excluded_peers: ExcludedPeer[];
  items: SignificantItem[];
}

export interface ComparePeriodSnapshot {
  period_end: string;
  NII: number | null;
  NIR: number | null;
  NET_REV: number | null;
  NIE: number | null;
  NIE_COMP: number | null;
  PPNR: number | null;
  PCL: number | null;
  OTHER_IMPAIRMENT: number | null;
  ASSOCIATES_JV: number | null;
  PTI: number | null;
  TAX: number | null;
  NET_INC: number | null;
  nii_mix_pct: number | null;
  nir_mix_pct: number | null;
  efficiency_ratio: number | null;
  credit_cost_pct: number | null;
  effective_tax_rate: number | null;
  comp_ratio: number | null;
  net_rev_idx?: number | null;
  net_inc_idx?: number | null;
}

export interface CompareBankRecord {
  entity_id: string;
  name: string;
  accounting_std: string;
  reporting_ccy: string;
  business_model: 'Universal' | 'IB & Wealth';
  latest_period_end: string;
  latest_qtr: ComparePeriodSnapshot;
  ltm: ComparePeriodSnapshot;
  fy25_actual_ni_m: number;
  scenarios_fy25: {
    BEAR: number | null;
    BASE: number | null;
    BULL: number | null;
    NAIVE: number | null;
    ACTUAL: number | null;
    bear_downside_pct: number | null;
    bull_upside_pct: number | null;
  };
  backtest: {
    mae_m: number | null;
    rmse_m: number | null;
    mape_pct: number | null;
    naive_mae_m: number | null;
    naive_rmse_m: number | null;
    naive_mape_pct: number | null;
    runs: number;
  };
  quarterly: ComparePeriodSnapshot[];
}

export interface BankCompareData {
  generated_at_utc: string;
  excluded_peers: ExcludedPeer[];
  methodology_notes: {
    formulas: Record<string, string>;
    regime_caveat: string;
    business_model_caveat: string;
    not_ingested_ratios: string[];
  };
  banks: CompareBankRecord[];
}
