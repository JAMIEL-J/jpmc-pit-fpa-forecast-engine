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
  selectedEntity: EntityId;
}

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
  selectedEntity,
}: BacktestSectionProps) {
  const [cutoff, setCutoff] = useState<CutoffFilter>('ALL');

  const filteredRecords = useMemo(() => {
    if (!leaderboard) return [];
    if (cutoff === 'ALL') return leaderboard.records;
    return leaderboard.records.filter((r) => r.run_id === cutoff);
  }, [leaderboard, cutoff]);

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
      ...BRIDGE_COMPONENTS.map((c) => Math.abs(entityBridge[c.key])),
      Math.abs(entityBridge.total_bridge_m),
    ];
    return Math.max(...vals, 1);
  }, [entityBridge]);

  const filteredSigItems = useMemo(() => {
    if (!sigItems) return [];
    return sigItems.items;
  }, [sigItems]);

  return (
    <section className="space-y-4">
      {/* Backtest Leaderboard */}
      <div className="border border-[#27272A] bg-[#111114]">
        <div className="flex flex-wrap items-center justify-between gap-3 border-b border-[#27272A] px-4 py-2.5">
          <div>
            <h2 className="text-xs font-semibold uppercase tracking-[0.12em] text-[#E5E7EB]">
              Out-of-Sample Backtest Leaderboard (BASE vs. Naive Persistence)
            </h2>
            <p className="mt-0.5 font-mono text-[10px] text-[#9CA3AF]">
              backtest_leaderboard.json · Values pre-computed in DuckDB
            </p>
          </div>
          <div className="flex border border-[#27272A] bg-[#0A0A0B] font-mono text-[10px]">
            {(['FY24_ROLLING_ORIGIN', 'FY25_PSEUDO_OOS', 'ALL'] as CutoffFilter[]).map(
              (opt) => (
                <button
                  key={opt}
                  type="button"
                  onClick={() => setCutoff(opt)}
                  className={`border-r border-[#27272A] px-2.5 py-1.5 last:border-r-0 transition-colors ${
                    cutoff === opt
                      ? 'bg-[#16161B] font-semibold text-[#38BDF8]'
                      : 'text-[#9CA3AF] hover:text-[#E5E7EB]'
                  }`}
                >
                  {opt}
                </button>
              )
            )}
          </div>
        </div>

        <div className="overflow-x-auto">
          <table className="w-full border-collapse text-left">
            <thead>
              <tr className="border-b border-[#27272A] bg-[#0D0D10] font-mono text-[10px] uppercase tracking-wider text-[#9CA3AF]">
                <th className="px-3 py-2">Entity</th>
                <th className="px-3 py-2">Run ID</th>
                <th className="px-3 py-2">Cutoff</th>
                <th className="px-3 py-2 text-right">BASE Core Fcst</th>
                <th className="px-3 py-2 text-right">Naive 4Q</th>
                <th className="px-3 py-2 text-right">Actual NI</th>
                <th className="px-3 py-2 text-right">BASE Err %</th>
                <th className="px-3 py-2 text-right">Naive Err %</th>
                <th className="px-3 py-2 text-center">Outcome</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-[#1F1F23] font-mono text-xs tabular-nums">
              {filteredRecords.map((rec) => (
                <tr
                  key={`${rec.entity_id}-${rec.run_id}`}
                  className={
                    rec.entity_id === selectedEntity
                      ? 'bg-[#38BDF8]/5'
                      : 'hover:bg-[#16161B]'
                  }
                >
                  <td className="px-3 py-2 font-semibold text-[#E5E7EB]">
                    {rec.entity_id}
                  </td>
                  <td className="px-3 py-2 text-[#9CA3AF]">{rec.run_id}</td>
                  <td className="px-3 py-2 text-[#9CA3AF]">{rec.cutoff_date}</td>
                  <td className="px-3 py-2 text-right text-[#E5E7EB]">
                    {formatUsdM(rec.base_core_fcst_ni_m)}
                  </td>
                  <td className="px-3 py-2 text-right text-[#9CA3AF]">
                    {formatUsdM(rec.naive_persistence_ni_m)}
                  </td>
                  <td className="px-3 py-2 text-right text-[#E5E7EB]">
                    {formatUsdM(rec.reported_actual_ni_m)}
                  </td>
                  <td className="px-3 py-2 text-right text-[#E5E7EB]">
                    {formatSignedPct(rec.base_err_pct)}
                  </td>
                  <td className="px-3 py-2 text-right text-[#9CA3AF]">
                    {formatSignedPct(rec.naive_err_pct)}
                  </td>
                  <td className="px-3 py-2 text-center">
                    {rec.beat_naive ? (
                      <span className="inline-block border border-emerald-500/40 bg-emerald-500/10 px-2 py-0.5 text-[10px] font-semibold tracking-wider text-emerald-300">
                        BEAT NAIVE
                      </span>
                    ) : (
                      <span className="inline-block border border-rose-500/40 bg-rose-500/10 px-2 py-0.5 text-[10px] font-semibold tracking-wider text-rose-300">
                        LOST TO NAIVE
                      </span>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>

      {/* Additive NI Variance Bridge + Significant Items Audit Log */}
      <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
        {/* Additive NI Bridge Chart */}
        <div className="border border-[#27272A] bg-[#111114]">
          <div className="flex items-center justify-between border-b border-[#27272A] px-4 py-2.5">
            <div>
              <h2 className="text-xs font-semibold uppercase tracking-[0.12em] text-[#E5E7EB]">
                FY25 Additive NI Variance Bridge — {selectedEntity}
              </h2>
              <p className="mt-0.5 font-mono text-[10px] text-[#9CA3AF]">
                variance_bridges.json · Reported Actual minus Core BASE Forecast
              </p>
            </div>
            {entityBridge && (
              <span className="border border-[#27272A] bg-[#0A0A0B] px-2 py-1 font-mono text-xs font-semibold text-[#E5E7EB] tabular-nums">
                Total: {formatSignedUsdM(entityBridge.total_bridge_m)}
              </span>
            )}
          </div>

          {entityBridge ? (
            <div className="p-4">
              <div className="space-y-2.5">
                {[
                  ...BRIDGE_COMPONENTS.map((c) => ({
                    label: c.label,
                    value: entityBridge[c.key],
                    isTotal: false,
                  })),
                  {
                    label: 'TOTAL_BRIDGE',
                    value: entityBridge.total_bridge_m,
                    isTotal: true,
                  },
                ].map((item) => {
                  const pctWidth = (Math.abs(item.value) / maxAbsBridge) * 50;
                  const isPos = item.value >= 0;
                  return (
                    <div
                      key={item.label}
                      className={`grid grid-cols-[120px_1fr_92px] items-center gap-3 font-mono text-[11px] tabular-nums ${
                        item.isTotal
                          ? 'border-t border-[#27272A] pt-2.5 font-semibold'
                          : ''
                      }`}
                    >
                      <span
                        className={
                          item.isTotal ? 'text-[#E5E7EB]' : 'text-[#9CA3AF]'
                        }
                      >
                        {item.label}
                      </span>
                      <div className="relative h-5 border border-[#1F1F23] bg-[#0A0A0B]">
                        <div className="absolute bottom-0 left-1/2 top-0 w-px bg-[#3F3F46]" />
                        {item.value !== 0 && (
                          <div
                            style={{
                              width: `${Math.max(pctWidth, 0.5)}%`,
                              left: isPos ? '50%' : `${50 - Math.max(pctWidth, 0.5)}%`,
                            }}
                            className={`absolute bottom-1 top-1 ${
                              item.isTotal
                                ? 'bg-[#38BDF8]'
                                : isPos
                                  ? 'bg-emerald-500/80'
                                  : 'bg-rose-500/80'
                            }`}
                          />
                        )}
                      </div>
                      <span
                        className={`text-right ${
                          item.isTotal
                            ? 'text-[#38BDF8]'
                            : item.value > 0
                              ? 'text-emerald-400'
                              : item.value < 0
                                ? 'text-rose-400'
                                : 'text-[#6B7280]'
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
            <div className="p-6 font-mono text-xs text-[#9CA3AF]">
              No variance bridge record found.
            </div>
          )}
        </div>

        {/* Significant Items Audit Log */}
        <div className="border border-[#27272A] bg-[#111114]">
          <div className="flex items-center justify-between border-b border-[#27272A] px-4 py-2.5">
            <div className="flex items-center gap-2">
              <FileText className="h-4 w-4 text-[#9CA3AF]" />
              <h2 className="text-xs font-semibold uppercase tracking-[0.12em] text-[#E5E7EB]">
                Significant Items Audit Log
              </h2>
            </div>
            <span className="font-mono text-[10px] text-[#9CA3AF]">
              {filteredSigItems.length} disclosed items
            </span>
          </div>

          <div className="max-h-[300px] overflow-auto">
            <table className="w-full border-collapse text-left">
              <thead>
                <tr className="sticky top-0 border-b border-[#27272A] bg-[#0D0D10] font-mono text-[10px] uppercase tracking-wider text-[#9CA3AF]">
                  <th className="px-3 py-2">Entity</th>
                  <th className="px-3 py-2">Period</th>
                  <th className="px-3 py-2">Line</th>
                  <th className="px-3 py-2">Item</th>
                  <th className="px-3 py-2 text-right">Amount</th>
                  <th className="px-3 py-2 text-right">Filing</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-[#1F1F23] font-mono text-[11px] tabular-nums">
                {filteredSigItems.map((item, idx) => (
                  <tr
                    key={`${item.entity_id}-${item.period_end}-${item.metric_id}-${idx}`}
                    className={
                      item.entity_id === selectedEntity
                        ? 'bg-[#38BDF8]/5'
                        : 'hover:bg-[#16161B]'
                    }
                  >
                    <td className="px-3 py-2 font-semibold text-[#E5E7EB]">
                      {item.entity_id}
                    </td>
                    <td className="px-3 py-2 text-[#9CA3AF]">
                      {item.period_end}
                    </td>
                    <td className="px-3 py-2 text-[#9CA3AF]">
                      {item.metric_id}
                    </td>
                    <td className="px-3 py-2 font-sans text-[11px] text-[#E5E7EB]">
                      {item.description}
                    </td>
                    <td className="px-3 py-2 text-right text-[#E5E7EB]">
                      {formatUsdM(item.amount_usd_m)}
                    </td>
                    <td className="px-3 py-2 text-right">
                      <a
                        href={item.source_url}
                        target="_blank"
                        rel="noopener noreferrer"
                        className="inline-flex items-center gap-1 text-[#38BDF8] hover:underline"
                        title={`SEC EDGAR filing index (${item.filing_date})`}
                      >
                        {item.filing_date}
                        <ExternalLink className="h-2.5 w-2.5" />
                      </a>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      </div>
    </section>
  );
}
