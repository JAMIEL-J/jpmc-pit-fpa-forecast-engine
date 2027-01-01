import { AlertTriangle, CheckCircle2 } from 'lucide-react';
import type { EntityId, PeersSummary } from '../types';
import { formatPctFromRatio, formatUsdM } from '../utils/format';

interface PeerComparisonProps {
  data: PeersSummary | null;
  selectedEntity: EntityId;
  onSelectEntity: (entity: EntityId) => void;
}

export function PeerComparison({
  data,
  selectedEntity,
  onSelectEntity,
}: PeerComparisonProps) {
  if (!data) return null;

  return (
    <section className="overflow-hidden rounded-xl border border-[#EAEAEA] bg-[#FFFFFF]">
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-[#EAEAEA] px-5 py-3.5 sm:px-6">
        <div className="flex flex-wrap items-center gap-2.5">
          <h2 className="text-[14px] font-semibold tracking-[-0.01em] text-[#111111]">
            Peer Comparison Matrix (FY25 Actuals)
          </h2>
          {data.excluded_peers.length === 0 && (
            <span className="inline-flex items-center gap-1 rounded-full bg-[#EDF3EC] px-2.5 py-0.5 text-[10px] font-semibold text-[#346538]">
              <CheckCircle2 className="h-3 w-3" strokeWidth={2} />
              All {data.peers.length} US G-SIBs · 0 excluded
            </span>
          )}
        </div>
        <span className="text-[11px] text-[#9B9A97]">peers_summary.json</span>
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
              <th className="px-3 py-2.5 text-right whitespace-nowrap">
                Comp Ratio
              </th>
              <th className="px-3 py-2.5 text-right whitespace-nowrap">
                Credit Cost
              </th>
              <th className="px-3 py-2.5 whitespace-nowrap">Latest Period</th>
              <th className="px-3 py-2.5 whitespace-nowrap">Latest Filing</th>
              <th className="px-4 py-2.5 whitespace-nowrap">
                Unscreened Periods
              </th>
            </tr>
          </thead>
          <tbody className="divide-y divide-[#F0EFEA] text-[12px] tabular-nums">
            {data.peers.map((peer) => {
              const isSelected = peer.entity_id === selectedEntity;
              return (
                <tr
                  key={peer.entity_id}
                  onClick={() => onSelectEntity(peer.entity_id)}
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
                      {peer.entity_id}
                    </span>
                  </td>
                  <td className="px-3 py-2.5 text-right font-medium text-[#111111] whitespace-nowrap">
                    {formatUsdM(peer.fy25_net_rev_m)}
                  </td>
                  <td className="px-3 py-2.5 text-right text-[#2F3437] whitespace-nowrap">
                    {formatPctFromRatio(peer.efficiency_ratio)}
                  </td>
                  <td className="px-3 py-2.5 text-right text-[#2F3437] whitespace-nowrap">
                    {formatPctFromRatio(peer.comp_ratio)}
                  </td>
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
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>

      {data.excluded_peers.length > 0 && (
        <div className="border-t border-[#EAEAEA] bg-[#FDEBEC]/40 px-5 py-3 text-[11px] text-[#9F2F2D] sm:px-6">
          <span className="font-semibold">Excluded peers:</span>{' '}
          {data.excluded_peers
            .map((ep) => `${ep.entity_id} (${ep.name})`)
            .join(', ')}
        </div>
      )}
    </section>
  );
}
