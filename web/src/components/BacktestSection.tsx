import { useMemo, useState } from 'react';
import { ExternalLink, FileText } from 'lucide-react';
import type {
  BacktestLeaderboard,
  EntityId,
  SignificantItemsData,
  VarianceBridgeRecord,
  VarianceBridges,
} from '../types';
import {
  formatSignedPct,
  formatSignedUsdM,
  formatUsdM,
} from '../utils/format';

interface BacktestSectionProps {
  leaderboard: BacktestLeaderboard | null;
  bridges: VarianceBridges | null;
  sigItems: SignificantItemsData | null;
  region: 'US' | 'UK';
  selectedEntity: EntityId;
  onSelectAnyEntity?: (entityId: string) => void;
  section?: 'all' | 'backtest' | 'audit';
}

const ALL_BRIDGE_ENTITIES = [
  'JPM',
  'BAC',
  'C',
  'WFC',
  'GS',
  'MS',
  'HSBC',
  'STAN',
  'BCS',
  'NWG',
  'LYG',
];

const UK_ENTITY_SET = new Set(['HSBC', 'STAN', 'BCS', 'NWG', 'LYG']);

type CutoffFilter = 'ALL' | 'FY24_ROLLING_ORIGIN' | 'FY25_PSEUDO_OOS';

const BRIDGE_COMPONENTS: Array<{
  key: keyof Pick<
    VarianceBridgeRecord,
    | 'NII_VAR'
    | 'NIR_VAR'
    | 'NIE_COMP_VAR'
    | 'NIE_OTHER_VAR'
    | 'PCL_VAR'
    | 'TAX_VAR'
    | 'ONE_OFF_VAR'
  >;
  label: string;
}> = [
  { key: 'NII_VAR', label: 'NII_VAR' },
  { key: 'NIR_VAR', label: 'NIR_VAR' },
  { key: 'NIE_COMP_VAR', label: 'NIE_COMP_VAR' },
  { key: 'NIE_OTHER_VAR', label: 'NIE_OTHER_VAR' },
  { key: 'PCL_VAR', label: 'PCL_VAR' },
  { key: 'TAX_VAR', label: 'TAX_VAR' },
  { key: 'ONE_OFF_VAR', label: 'ONE_OFF_VAR' },
];

export function BacktestSection({
  leaderboard,
  bridges,
  sigItems,
  region,
  selectedEntity,
  onSelectAnyEntity,
  section = 'all',
}: BacktestSectionProps) {
  const isUk = region === 'UK';
  const showBacktest = section === 'all' || section === 'backtest';
  const showAudit = section === 'all' || section === 'audit';
  const [cutoff, setCutoff] = useState<CutoffFilter>('FY25_PSEUDO_OOS');

  const filteredRecords = useMemo(() => {
    if (!leaderboard) return [];
    // On Backtest & Bridge tab, show all 8 banks (dropdown picks any bank for the bridge chart).
    const base =
      section === 'backtest'
        ? leaderboard.records
        : leaderboard.records.filter((r) =>
            isUk ? UK_ENTITY_SET.has(r.entity_id) : !UK_ENTITY_SET.has(r.entity_id)
          );
    if (cutoff === 'ALL') return base;
    return base.filter((r) => r.run_id === cutoff);
  }, [leaderboard, cutoff, isUk, section]);

  const entityBridge = useMemo(() => {
    if (!bridges) return null;
    return (
      bridges.annual.find((b) => b.entity_id === selectedEntity) ??
      bridges.annual[0] ??
      null
    );
  }, [bridges, selectedEntity]);

  const maxAbsBridge = useMemo(() => {
    if (!entityBridge) return 1;
    const vals = [
      ...BRIDGE_COMPONENTS.map((c) => Math.abs(entityBridge[c.key] ?? 0)),
      Math.abs(entityBridge.total_bridge_m ?? 0),
    ];
    return Math.max(...vals, 1);
  }, [entityBridge]);

  const filteredSigItems = useMemo(() => {
    if (!sigItems) return [];
    return sigItems.items.filter((i) =>
      isUk ? UK_ENTITY_SET.has(i.entity_id) : !UK_ENTITY_SET.has(i.entity_id)
    );
  }, [sigItems, isUk]);

  return (
    <section className="space-y-6">
      {/* Backtest Leaderboard */}
      {showBacktest && (
      <div className="overflow-hidden rounded-xl border border-[#EAEAEA] bg-[#FFFFFF]">
        <div className="flex flex-wrap items-center justify-between gap-4 border-b border-[#EAEAEA] px-6 py-4">
          <div>
            <h2 className="text-[14px] font-semibold tracking-[-0.01em] text-[#111111]">
              Out-of-Sample Backtest Leaderboard (BASE vs. Naive Persistence)
            </h2>
            <p className="mt-0.5 text-[11px] text-[#787774]">
              Out-of-sample core forecasts vs. trailing-4Q naive persistence
            </p>
          </div>
          <div className="flex flex-wrap rounded-md border border-[#EAEAEA] bg-[#F7F6F3] p-0.5">
            {(
              ['FY24_ROLLING_ORIGIN', 'FY25_PSEUDO_OOS', 'ALL'] as CutoffFilter[]
            ).map((opt) => (
              <button
                key={opt}
                type="button"
                onClick={() => setCutoff(opt)}
                className={`rounded-[5px] px-3 py-1.5 text-[11px] font-medium transition-colors ${
                  cutoff === opt
                    ? 'border border-[#EAEAEA] bg-[#FFFFFF] text-[#111111]'
                    : 'border border-transparent text-[#787774] hover:text-[#111111]'
                }`}
              >
                {opt}
              </button>
            ))}
          </div>
        </div>

        <div className="overflow-x-auto">
          <table className="w-full border-collapse text-left">
            <thead>
              <tr className="border-b border-[#EAEAEA] bg-[#FBFBFA] text-[10px] font-medium uppercase tracking-[0.05em] text-[#787774]">
                <th className="sticky left-0 z-10 bg-[#FBFBFA] px-4 py-2.5 whitespace-nowrap">
                  Entity
                </th>
                <th className="px-3 py-2.5 whitespace-nowrap">Run ID</th>
                <th className="px-3 py-2.5 whitespace-nowrap">Cutoff</th>
                <th className="px-3 py-2.5 text-right whitespace-nowrap">
                  BASE Core Fcst
                </th>
                <th className="px-3 py-2.5 text-right whitespace-nowrap">
                  Naive 4Q
                </th>
                <th className="px-3 py-2.5 text-right whitespace-nowrap">
                  Actual NI
                </th>
                <th className="px-3 py-2.5 text-right whitespace-nowrap">
                  BASE Err %
                </th>
                <th className="px-3 py-2.5 text-right whitespace-nowrap">
                  Naive Err %
                </th>
                <th className="px-4 py-2.5 text-center whitespace-nowrap">
                  Outcome
                </th>
              </tr>
            </thead>
            <tbody className="divide-y divide-[#F0EFEA] text-[12px] tabular-nums">
              {filteredRecords.map((rec, idx) => {
                const isSelected = rec.entity_id === selectedEntity;
                const showRunDivider =
                  cutoff === 'ALL' &&
                  idx > 0 &&
                  filteredRecords[idx - 1].run_id !== rec.run_id;
                return (
                  <tr
                    key={`${rec.entity_id}-${rec.run_id}`}
                    className={`${
                      showRunDivider ? 'border-t-2 border-t-[#EAEAEA]' : ''
                    } ${isSelected ? 'bg-[#E1F3FE]/40' : 'hover:bg-[#FBFBFA]'}`}
                  >
                    <td
                      className={`sticky left-0 z-10 px-4 py-2 font-semibold text-[#111111] whitespace-nowrap ${
                        isSelected ? 'bg-[#E1F3FE]/90' : 'bg-[#FFFFFF]'
                      }`}
                    >
                      {rec.entity_id}
                    </td>
                    <td className="px-3 py-2 text-[#787774] whitespace-nowrap">
                      {rec.run_id}
                    </td>
                    <td className="px-3 py-2 text-[#787774] whitespace-nowrap">
                      {rec.cutoff_date}
                    </td>
                    <td className="px-3 py-2 text-right font-medium text-[#111111] whitespace-nowrap">
                      {formatUsdM(rec.base_core_fcst_ni_m)}
                    </td>
                    <td className="px-3 py-2 text-right text-[#787774] whitespace-nowrap">
                      {formatUsdM(rec.naive_persistence_ni_m)}
                    </td>
                    <td className="px-3 py-2 text-right font-medium text-[#111111] whitespace-nowrap">
                      {formatUsdM(rec.reported_actual_ni_m)}
                    </td>
                    <td className="px-3 py-2 text-right text-[#2F3437] whitespace-nowrap">
                      {formatSignedPct(rec.base_err_pct)}
                    </td>
                    <td className="px-3 py-2 text-right text-[#787774] whitespace-nowrap">
                      {formatSignedPct(rec.naive_err_pct)}
                    </td>
                    <td className="px-4 py-2 text-center whitespace-nowrap">
                      {rec.beat_naive ? (
                        <span className="inline-block rounded-full bg-[#EDF3EC] px-2.5 py-0.5 text-[10px] font-semibold uppercase tracking-[0.05em] text-[#346538]">
                          BEAT NAIVE
                        </span>
                      ) : (
                        <span className="inline-block rounded-full bg-[#FDEBEC] px-2.5 py-0.5 text-[10px] font-semibold uppercase tracking-[0.05em] text-[#9F2F2D]">
                          LOST TO NAIVE
                        </span>
                      )}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      </div>
      )}

      {/* Additive NI Variance Bridge + Significant Items Audit Log */}
      <div
        className={`grid grid-cols-1 gap-6 ${
          section === 'all' ? 'lg:grid-cols-2' : ''
        }`}
      >
        {/* Additive NI Bridge Chart */}
        {showBacktest && (
        <div className="overflow-hidden rounded-xl border border-[#EAEAEA] bg-[#FFFFFF]">
          <div className="flex flex-wrap items-center justify-between gap-2 border-b border-[#EAEAEA] px-6 py-4">
            <div>
              <h2 className="text-[14px] font-semibold tracking-[-0.01em] text-[#111111]">
                FY25 Additive NI Variance Bridge — {selectedEntity}
              </h2>
              <p className="mt-0.5 text-[11px] text-[#787774]">
                Reported Actual minus Core BASE Forecast
              </p>
            </div>
            <div className="flex flex-wrap items-center gap-2.5">
              {onSelectAnyEntity && (
                <select
                  aria-label="Select bank for variance bridge"
                  value={selectedEntity}
                  onChange={(e) => onSelectAnyEntity(e.target.value)}
                  className="rounded-md border border-[#EAEAEA] bg-[#F7F6F3] px-2.5 py-1 text-[12px] font-medium text-[#111111]"
                >
                  {ALL_BRIDGE_ENTITIES.map((eid) => (
                    <option key={eid} value={eid}>
                      {eid}
                      {UK_ENTITY_SET.has(eid) ? ' (UK · IFRS 9)' : ' (US · GAAP)'}
                    </option>
                  ))}
                </select>
              )}
              {entityBridge && (
                <span className="rounded-full border border-[#EAEAEA] bg-[#F7F6F3] px-3 py-1 text-[12px] font-semibold text-[#111111] tabular-nums">
                  Total: {formatSignedUsdM(entityBridge.total_bridge_m)}
                </span>
              )}
            </div>
          </div>

          {entityBridge ? (
            <div className="p-6">
              <div className="space-y-3">
                {[
                  ...BRIDGE_COMPONENTS.map((c) => ({
                    label: c.label,
                    value: entityBridge[c.key] ?? 0,
                    isTotal: false,
                  })),
                  {
                    label: 'TOTAL_BRIDGE',
                    value: entityBridge.total_bridge_m ?? 0,
                    isTotal: true,
                  },
                ].map((item) => {
                  const pctWidth = (Math.abs(item.value) / maxAbsBridge) * 50;
                  const isPos = item.value >= 0;
                  return (
                    <div
                      key={item.label}
                      className={`grid grid-cols-[124px_1fr_98px] items-center gap-3 text-[12px] tabular-nums ${
                        item.isTotal
                          ? 'border-t border-[#EAEAEA] pt-3 font-semibold'
                          : ''
                      }`}
                    >
                      <span
                        className={
                          item.isTotal
                            ? 'text-[#111111]'
                            : 'font-medium text-[#787774]'
                        }
                      >
                        {item.label}
                      </span>
                      <div className="relative h-5 rounded-sm bg-[#F7F6F3]">
                        <div className="absolute bottom-0 left-1/2 top-0 w-px bg-[#D8D6D0]" />
                        {item.value !== 0 && (
                          <div
                            style={{
                              width: `${Math.max(pctWidth, 0.8)}%`,
                              left: isPos
                                ? '50%'
                                : `${50 - Math.max(pctWidth, 0.8)}%`,
                            }}
                            className={`absolute bottom-1 top-1 rounded-[2px] ${
                              item.isTotal
                                ? 'bg-[#1F6C9F]'
                                : isPos
                                  ? 'bg-[#346538]/75'
                                  : 'bg-[#9F2F2D]/75'
                            }`}
                          />
                        )}
                      </div>
                      <span
                        className={`text-right ${
                          item.isTotal
                            ? 'text-[#1F6C9F]'
                            : item.value > 0
                              ? 'text-[#346538]'
                              : item.value < 0
                                ? 'text-[#9F2F2D]'
                                : 'text-[#9B9A97]'
                        }`}
                      >
                        {formatSignedUsdM(item.value)}
                      </span>
                    </div>
                  );
                })}
              </div>
            </div>
          ) : (
            <div className="p-6 text-[12px] text-[#787774]">
              No variance bridge record found.
            </div>
          )}
        </div>
        )}

        {/* Significant Items Audit Log */}
        {showAudit && (
        <div className="overflow-hidden rounded-xl border border-[#EAEAEA] bg-[#FFFFFF]">
          <div className="flex items-center justify-between border-b border-[#EAEAEA] px-6 py-4">
            <div className="flex items-center gap-2">
              <FileText className="h-4 w-4 text-[#787774]" strokeWidth={1.75} />
              <h2 className="text-[14px] font-semibold tracking-[-0.01em] text-[#111111]">
                Significant Items Audit Log
              </h2>
            </div>
            <span className="text-[11px] text-[#9B9A97]">
              {filteredSigItems.length} disclosed items
            </span>
          </div>

          <div className="max-h-[320px] overflow-auto">
            {filteredSigItems.length === 0 ? (
              <div className="px-6 py-8 text-center text-[12px] text-[#787774]">
                <p className="font-medium text-[#2F3437]">
                  0 screened one-off items for{' '}
                  {isUk ? 'UK banks (HSBC / STAN / BCS / NWG / LYG)' : 'selected region'}
                </p>
                <p className="mx-auto mt-1 max-w-md leading-relaxed">
                  {isUk
                    ? 'IR Data Packs and Form 6-K releases do not tag non-recurring footnote items automatically. All UK IFRS 9 bank periods remain unscreened until manually reviewed from statutory reports.'
                    : 'No manually verified one-off disclosures logged for this selection.'}
                </p>
              </div>
            ) : (
            <table className="w-full border-collapse text-left">
              <thead>
                <tr className="sticky top-0 border-b border-[#EAEAEA] bg-[#FBFBFA] text-[11px] font-medium uppercase tracking-[0.04em] text-[#787774]">
                  <th className="px-4 py-2.5">Entity</th>
                  <th className="px-2.5 py-2.5">Period</th>
                  <th className="px-2.5 py-2.5">Line</th>
                  <th className="px-2.5 py-2.5">Item</th>
                  <th className="px-2.5 py-2.5 text-right">Amount</th>
                  <th className="px-4 py-2.5 text-right">Filing</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-[#F0EFEA] text-[12px] tabular-nums">
                {filteredSigItems.map((item, idx) => (
                  <tr
                    key={`${item.entity_id}-${item.period_end}-${item.metric_id}-${idx}`}
                    className={
                      item.entity_id === selectedEntity
                        ? 'bg-[#E1F3FE]/30'
                        : 'hover:bg-[#FBFBFA]'
                    }
                  >
                    <td className="px-4 py-2.5 font-semibold text-[#111111]">
                      {item.entity_id}
                    </td>
                    <td className="px-2.5 py-2.5 text-[#787774]">
                      {item.period_end}
                    </td>
                    <td className="px-2.5 py-2.5 text-[#787774]">
                      {item.metric_id}
                    </td>
                    <td className="px-2.5 py-2.5 text-[#2F3437]">
                      {item.description}
                    </td>
                    <td className="px-2.5 py-2.5 text-right font-medium text-[#111111]">
                      {formatUsdM(item.amount_usd_m)}
                    </td>
                    <td className="px-4 py-2.5 text-right">
                      <a
                        href={item.source_url}
                        target="_blank"
                        rel="noopener noreferrer"
                        className="inline-flex items-center gap-1 font-medium text-[#1F6C9F] hover:underline"
                        title={`SEC EDGAR filing index (${item.filing_date})`}
                      >
                        {item.filing_date}
                        <ExternalLink className="h-3 w-3" strokeWidth={1.75} />
                      </a>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
            )}
          </div>
        </div>
        )}
      </div>
    </section>
  );
}
