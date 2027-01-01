import { useMemo } from 'react';
import { AlertTriangle, CheckCircle2 } from 'lucide-react';
import type { EntityId, PeersSummary } from '../types';
import { formatPctFromRatio, formatUsdM } from '../utils/format';

interface PeerComparisonProps {
  data: PeersSummary | null;
  region: 'US' | 'UK';
  selectedEntity: EntityId;
  selectedUkEntity: 'HSBC' | 'STAN';
  onSelectEntity: (entity: EntityId) => void;
  onSelectUkEntity: (entity: 'HSBC' | 'STAN') => void;
}

export function PeerComparison({
  data,
  region,
  selectedEntity,
  selectedUkEntity,
  onSelectEntity,
  onSelectUkEntity,
}: PeerComparisonProps) {
  const isUk = region === 'UK';

  const visiblePeers = useMemo(
    () =>
      (data?.peers ?? []).filter((p) =>
        isUk ? p.accounting_std !== 'US_GAAP' : p.accounting_std === 'US_GAAP'
      ),
    [data, isUk]
  );

  if (!data) return null;

  return (
    <section className="overflow-hidden rounded-xl border border-[#EAEAEA] bg-[#FFFFFF]">
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-[#EAEAEA] px-5 py-3.5 sm:px-6">
        <div className="flex flex-wrap items-center gap-2.5">
          <h2 className="text-[14px] font-semibold tracking-[-0.01em] text-[#111111]">
            {isUk
              ? 'UK Banks Peer Comparison (FY25 Actuals)'
              : 'US Banks Peer Comparison (FY25 Actuals)'}
          </h2>
          {isUk ? (
            <span className="inline-flex items-center rounded-full bg-[#E1F3FE] px-2.5 py-0.5 text-[10px] font-semibold text-[#1F6C9F]">
              IFRS 9 · {visiblePeers.length} banks
            </span>
          ) : (
            <span className="inline-flex items-center gap-1 rounded-full bg-[#EDF3EC] px-2.5 py-0.5 text-[10px] font-semibold text-[#346538]">
              <CheckCircle2 className="h-3 w-3" strokeWidth={2} />
              US GAAP · CECL ({visiblePeers.length})
            </span>
          )}
        </div>
        <span className="text-[11px] text-[#9B9A97] tabular-nums">
          Window: FY25 (Q1 &apos;25–Q4 &apos;25) · peers_summary.json
        </span>
      </div>

      <div className="overflow-x-auto">
        <table className="w-full border-collapse text-left">
          <thead>
            <tr className="border-b border-[#EAEAEA] bg-[#FBFBFA] text-[10px] font-medium uppercase tracking-[0.05em] text-[#787774]">
              <th className="sticky left-0 z-10 bg-[#FBFBFA] px-4 py-2.5 whitespace-nowrap">
                Entity
              </th>
              <th className="px-3 py-2.5 text-right whitespace-nowrap">
                FY25 Net Rev
              </th>
              <th className="px-3 py-2.5 text-right whitespace-nowrap">
                Efficiency
              </th>
              {!isUk && (
                <th className="px-3 py-2.5 text-right whitespace-nowrap">
                  Comp Ratio
                </th>
              )}
              <th className="px-3 py-2.5 text-right whitespace-nowrap">
                {isUk ? 'ECL / Net Rev' : 'Credit Cost'}
              </th>
              <th className="px-3 py-2.5 whitespace-nowrap">Latest Period</th>
              <th className="px-3 py-2.5 whitespace-nowrap">
                {isUk ? 'Data Pack Date' : 'Latest Filing'}
              </th>
              <th
                className="px-4 py-2.5 whitespace-nowrap"
                title={
                  isUk
                    ? 'Statutory IR Data Pack coverage (no automated footnote one-off screening yet)'
                    : 'Quarters not yet manually reviewed in 10-K/10-Q footnotes for one-off items (SEC XBRL has no standard non-recurring tag)'
                }
              >
                {isUk ? 'Source' : 'Unscreened Periods'}
              </th>
            </tr>
          </thead>
          <tbody className="divide-y divide-[#F0EFEA] text-[12px] tabular-nums">
            {visiblePeers.map((peer) => {
              const id = peer.entity_id as string;
              const isSelected = isUk
                ? id === selectedUkEntity
                : id === selectedEntity;
              return (
                <tr
                  key={id}
                  onClick={() => {
                    if (isUk) {
                      onSelectUkEntity(id as 'HSBC' | 'STAN');
                    } else {
                      onSelectEntity(peer.entity_id);
                    }
                  }}
                  className={`cursor-pointer transition-colors ${
                    isSelected ? 'bg-[#E1F3FE]/45' : 'hover:bg-[#FBFBFA]'
                  }`}
                >
                  <td
                    className={`sticky left-0 z-10 px-4 py-2.5 font-semibold text-[#111111] whitespace-nowrap ${
                      isSelected ? 'bg-[#E1F3FE]/90' : 'bg-[#FFFFFF]'
                    }`}
                  >
                    <span className="inline-flex items-center gap-1.5">
                      {isSelected && (
                        <span className="h-1.5 w-1.5 rounded-full bg-[#1F6C9F]" />
                      )}
                      {id}
                    </span>
                  </td>
                  <td className="px-3 py-2.5 text-right font-medium text-[#111111] whitespace-nowrap">
                    {formatUsdM(peer.fy25_net_rev_m)}
                  </td>
                  <td className="px-3 py-2.5 text-right text-[#2F3437] whitespace-nowrap">
                    {formatPctFromRatio(peer.efficiency_ratio)}
                  </td>
                  {!isUk && (
                    <td className="px-3 py-2.5 text-right text-[#2F3437] whitespace-nowrap">
                      {formatPctFromRatio(peer.comp_ratio)}
                    </td>
                  )}
                  <td
                    className={`px-3 py-2.5 text-right whitespace-nowrap ${
                      (peer.credit_cost_ratio ?? 0) < 0
                        ? 'font-medium text-[#956400]'
                        : 'text-[#2F3437]'
                    }`}
                  >
                    {formatPctFromRatio(peer.credit_cost_ratio)}
                  </td>
                  <td className="px-3 py-2.5 text-[#787774] whitespace-nowrap">
                    {peer.latest_period_end}
                  </td>
                  <td className="px-3 py-2.5 text-[#787774] whitespace-nowrap">
                    {peer.latest_filing_date}
                  </td>
                  <td className="px-4 py-2.5">
                    {isUk ? (
                      <span className="inline-flex items-center rounded-full border border-[#EAEAEA] bg-[#F7F6F3] px-2.5 py-0.5 text-[10px] font-medium text-[#787774] whitespace-nowrap">
                        IR Data Pack · 19 qtrs
                      </span>
                    ) : (
                      <div className="flex flex-wrap gap-1">
                        {peer.unscreened_periods.map((tag) => (
                          <span
                            key={tag}
                            title={
                              tag === 'manual_review_completed_not_exhaustive'
                                ? 'Major 2023-2026 footnotes were manually reviewed, though not guaranteed exhaustive.'
                                : `Not yet manually reviewed in ${peer.entity_id} 10-K/10-Q footnotes for one-off charges (SEC XBRL has no standard one-off tag), so Core vs. Reported may still include non-recurring items.`
                            }
                            className="inline-flex items-center gap-1 rounded-full bg-[#FBF3DB] px-2 py-0.5 text-[10px] font-medium text-[#956400] whitespace-nowrap cursor-help"
                          >
                            <AlertTriangle
                              className="h-2.5 w-2.5 shrink-0"
                              strokeWidth={2}
                            />
                            {tag}
                          </span>
                        ))}
                      </div>
                    )}
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>

      {!isUk && (
        <div className="border-t border-[#F0EFEA] bg-[#FBFBFA] px-5 py-2.5 text-[11px] leading-relaxed text-[#787774] sm:px-6">
          <span className="font-medium text-[#2F3437]">
            Why unscreened periods?
          </span>{' '}
          SEC XBRL has no standard machine-readable tag for one-off items (e.g.,
          restructuring, FDIC assessments, reserve releases). Badges mark
          quarters not yet manually checked in 10-K/10-Q footnotes — treat Core
          vs. Reported comparisons for those periods as unverified.
        </div>
      )}
    </section>
  );
}
