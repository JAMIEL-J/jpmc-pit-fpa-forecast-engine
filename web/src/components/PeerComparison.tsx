import { useMemo, useState } from 'react';
import { AlertTriangle, CheckCircle2 } from 'lucide-react';
import type { EntityId, PeersSummary } from '../types';
import { formatPctFromRatio, formatUsdM } from '../utils/format';

interface PeerComparisonProps {
  data: PeersSummary | null;
  selectedEntity: EntityId;
  onSelectEntity: (entity: EntityId) => void;
}

type RegionTab = 'US' | 'UK';

export function PeerComparison({
  data,
  selectedEntity,
  onSelectEntity,
}: PeerComparisonProps) {
  const [region, setRegion] = useState<RegionTab>('US');

  const usPeers = useMemo(
    () => (data?.peers ?? []).filter((p) => p.accounting_std === 'US_GAAP'),
    [data]
  );
  const ukPeers = useMemo(
    () => (data?.peers ?? []).filter((p) => p.accounting_std !== 'US_GAAP'),
    [data]
  );

  if (!data) return null;

  const isUk = region === 'UK';
  const visiblePeers = isUk ? ukPeers : usPeers;

  return (
    <section className="overflow-hidden rounded-xl border border-[#EAEAEA] bg-[#FFFFFF]">
      {/* Header with US / UK Slicer */}
      <div className="flex flex-wrap items-center justify-between gap-3 border-b border-[#EAEAEA] px-5 py-3.5 sm:px-6">
        <div className="flex flex-wrap items-center gap-2.5">
          <h2 className="text-[14px] font-semibold tracking-[-0.01em] text-[#111111]">
            Peer Comparison Matrix (FY25 Actuals)
          </h2>
          {isUk ? (
            <span className="inline-flex items-center gap-1 rounded-full bg-[#E1F3FE] px-2.5 py-0.5 text-[10px] font-semibold text-[#1F6C9F]">
              IFRS 9 · IR Data Packs
            </span>
          ) : (
            <span className="inline-flex items-center gap-1 rounded-full bg-[#EDF3EC] px-2.5 py-0.5 text-[10px] font-semibold text-[#346538]">
              <CheckCircle2 className="h-3 w-3" strokeWidth={2} />
              US GAAP · CECL ({usPeers.length})
            </span>
          )}
        </div>

        <div className="flex items-center gap-3">
          {/* US / UK Slicer */}
          <div className="flex rounded-md border border-[#EAEAEA] bg-[#F7F6F3] p-0.5">
            <button
              type="button"
              onClick={() => setRegion('US')}
              className={`rounded-[5px] px-3 py-1 text-[11px] font-medium transition-colors whitespace-nowrap ${
                region === 'US'
                  ? 'border border-[#EAEAEA] bg-[#FFFFFF] text-[#111111]'
                  : 'border border-transparent text-[#787774] hover:text-[#111111]'
              }`}
            >
              US Banks ({usPeers.length})
            </button>
            <button
              type="button"
              onClick={() => setRegion('UK')}
              className={`rounded-[5px] px-3 py-1 text-[11px] font-medium transition-colors whitespace-nowrap ${
                region === 'UK'
                  ? 'border border-[#EAEAEA] bg-[#FFFFFF] text-[#111111]'
                  : 'border border-transparent text-[#787774] hover:text-[#111111]'
              }`}
            >
              UK Banks ({ukPeers.length})
            </button>
          </div>
          <span className="hidden text-[11px] text-[#9B9A97] sm:inline">
            peers_summary.json
          </span>
        </div>
      </div>

      {/* Show regime note cleanly only on UK tab */}
      {isUk && data.comparison_warning && (
        <div className="flex items-start gap-2 border-b border-[#EAEAEA] bg-[#FBF3DB]/70 px-5 py-2.5 text-[11px] leading-relaxed text-[#956400] sm:px-6">
          <AlertTriangle
            className="mt-0.5 h-3.5 w-3.5 shrink-0"
            strokeWidth={2}
          />
          <span>
            {data.comparison_warning} Note: IFRS 9 banks are ingested for
            historical peer benchmarking (`2022–Q3&apos;26`, `$0.00M` bridged
            ties); forecast workbooks currently cover the 6 US G-SIBs.
          </span>
        </div>
      )}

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
              <th className="px-4 py-2.5 whitespace-nowrap">
                {isUk ? 'Source' : 'Unscreened Periods'}
              </th>
            </tr>
          </thead>
          <tbody className="divide-y divide-[#F0EFEA] text-[12px] tabular-nums">
            {visiblePeers.map((peer) => {
              const isSelected = !isUk && peer.entity_id === selectedEntity;
              return (
                <tr
                  key={peer.entity_id}
                  onClick={() => {
                    if (!isUk) onSelectEntity(peer.entity_id);
                  }}
                  className={`transition-colors ${
                    isUk
                      ? 'hover:bg-[#FBFBFA]'
                      : isSelected
                        ? 'cursor-pointer bg-[#E1F3FE]/45'
                        : 'cursor-pointer hover:bg-[#FBFBFA]'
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
                      {peer.entity_id}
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
                      <span className="inline-flex items-center rounded-full bg-[#F7F6F3] px-2.5 py-0.5 text-[10px] font-medium text-[#787774] border border-[#EAEAEA] whitespace-nowrap">
                        IR Data Pack · 19 qtrs
                      </span>
                    ) : (
                      <div className="flex flex-wrap gap-1">
                        {peer.unscreened_periods.map((tag) => (
                          <span
                            key={tag}
                            className="inline-flex items-center gap-1 rounded-full bg-[#FBF3DB] px-2 py-0.5 text-[10px] font-medium text-[#956400] whitespace-nowrap"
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
    </section>
  );
}
