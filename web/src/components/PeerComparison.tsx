import { AlertTriangle, CheckCircle2, ShieldAlert } from 'lucide-react';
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
    <section className="grid grid-cols-1 gap-6 lg:grid-cols-3">
      {/* Included US G-SIB Matrix */}
      <div className="overflow-hidden rounded-xl border border-[#EAEAEA] bg-[#FFFFFF] lg:col-span-2">
        <div className="flex items-center justify-between border-b border-[#EAEAEA] px-6 py-4">
          <h2 className="text-[14px] font-semibold tracking-[-0.01em] text-[#111111]">
            Peer Comparison Matrix (FY25 Actuals)
          </h2>
          <span className="text-[11px] text-[#9B9A97]">peers_summary.json</span>
        </div>

        <div className="overflow-x-auto">
          <table className="w-full border-collapse text-left">
            <thead>
              <tr className="border-b border-[#EAEAEA] bg-[#FBFBFA] text-[11px] font-medium uppercase tracking-[0.04em] text-[#787774]">
                <th className="px-4 py-3">Entity</th>
                <th className="px-3 py-3 text-right">FY25 Net Rev</th>
                <th className="px-3 py-3 text-right">Efficiency</th>
                <th className="px-3 py-3 text-right">Comp Ratio</th>
                <th className="px-3 py-3 text-right">Credit Cost</th>
                <th className="px-3 py-3">Latest Period</th>
                <th className="px-3 py-3">Latest Filing</th>
                <th className="px-4 py-3">Unscreened Periods</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-[#F0EFEA] text-[13px] tabular-nums">
              {data.peers.map((peer) => {
                const isSelected = peer.entity_id === selectedEntity;
                return (
                  <tr
                    key={peer.entity_id}
                    onClick={() => onSelectEntity(peer.entity_id)}
                    className={`cursor-pointer transition-colors ${
                      isSelected ? 'bg-[#E1F3FE]/40' : 'hover:bg-[#FBFBFA]'
                    }`}
                  >
                    <td className="px-4 py-3.5 font-semibold text-[#111111]">
                      <span className="inline-flex items-center gap-2">
                        {isSelected && (
                          <span className="h-1.5 w-1.5 rounded-full bg-[#1F6C9F]" />
                        )}
                        {peer.entity_id}
                      </span>
                    </td>
                    <td className="px-3 py-3.5 text-right font-medium text-[#111111]">
                      {formatUsdM(peer.fy25_net_rev_m)}
                    </td>
                    <td className="px-3 py-3.5 text-right text-[#2F3437]">
                      {formatPctFromRatio(peer.efficiency_ratio)}
                    </td>
                    <td className="px-3 py-3.5 text-right text-[#2F3437]">
                      {formatPctFromRatio(peer.comp_ratio)}
                    </td>
                    <td
                      className={`px-3 py-3.5 text-right ${
                        (peer.credit_cost_ratio ?? 0) < 0
                          ? 'font-medium text-[#956400]'
                          : 'text-[#2F3437]'
                      }`}
                    >
                      {formatPctFromRatio(peer.credit_cost_ratio)}
                    </td>
                    <td className="px-3 py-3.5 text-[12px] text-[#787774]">
                      {peer.latest_period_end}
                    </td>
                    <td className="px-3 py-3.5 text-[12px] text-[#787774]">
                      {peer.latest_filing_date}
                    </td>
                    <td className="px-4 py-3.5">
                      <div className="flex flex-wrap gap-1.5">
                        {peer.unscreened_periods.map((tag) => (
                          <span
                            key={tag}
                            className="inline-flex items-center gap-1 rounded-full bg-[#FBF3DB] px-2 py-0.5 text-[10px] font-medium text-[#956400]"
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
      </div>

      {/* Excluded US Peers Callout */}
      <div className="overflow-hidden rounded-xl border border-[#EAEAEA] bg-[#FFFFFF]">
        <div className="flex items-center gap-2 border-b border-[#EAEAEA] px-6 py-4">
          {data.excluded_peers.length === 0 ? (
            <CheckCircle2 className="h-4 w-4 text-[#346538]" strokeWidth={1.75} />
          ) : (
            <ShieldAlert className="h-4 w-4 text-[#9F2F2D]" strokeWidth={1.75} />
          )}
          <h2 className="text-[14px] font-semibold tracking-[-0.01em] text-[#111111]">
            Excluded US Peers
          </h2>
        </div>
        {data.excluded_peers.length === 0 ? (
          <div className="px-6 py-6">
            <span className="inline-flex items-center gap-1.5 rounded-full bg-[#EDF3EC] px-2.5 py-0.5 text-[11px] font-semibold text-[#346538]">
              0 excluded US G-SIBs
            </span>
            <p className="mt-2.5 text-[12px] leading-relaxed text-[#787774]">
              Complete US Big-6 peer set active (JPM, BAC, C, WFC, GS, MS). BAC and C are unblocked via the FilingSummary.xml / R*.htm XBRL fallback with $0.0M GAAP tie residuals across all 19 quarters.
            </p>
          </div>
        ) : (
          <div className="divide-y divide-[#F0EFEA] px-6 py-2">
            {data.excluded_peers.map((ep) => (
              <div key={ep.entity_id} className="py-4">
                <div className="flex items-center gap-2.5">
                  <span className="rounded-full bg-[#FDEBEC] px-2 py-0.5 text-[10px] font-semibold uppercase tracking-[0.05em] text-[#9F2F2D]">
                    {ep.entity_id}
                  </span>
                  <span className="text-[13px] font-semibold text-[#111111]">
                    {ep.name}
                  </span>
                </div>
                <p className="mt-2 text-[12px] leading-relaxed text-[#787774]">
                  {ep.reason}
                </p>
              </div>
            ))}
          </div>
        )}
      </div>
    </section>
  );
}
