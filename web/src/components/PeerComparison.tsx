import { AlertTriangle, ShieldAlert } from 'lucide-react';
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
    <section className="grid grid-cols-1 gap-4 lg:grid-cols-3">
      {/* Included US G-SIB Matrix */}
      <div className="border border-[#27272A] bg-[#111114] lg:col-span-2">
        <div className="flex items-center justify-between border-b border-[#27272A] px-4 py-2.5">
          <h2 className="text-xs font-semibold uppercase tracking-[0.12em] text-[#E5E7EB]">
            Peer Comparison Matrix (FY25 Actuals)
          </h2>
          <span className="font-mono text-[10px] text-[#9CA3AF]">
            peers_summary.json
          </span>
        </div>

        <div className="overflow-x-auto">
          <table className="w-full border-collapse text-left">
            <thead>
              <tr className="border-b border-[#27272A] bg-[#0D0D10] font-mono text-[10px] uppercase tracking-wider text-[#9CA3AF]">
                <th className="px-3 py-2">Entity</th>
                <th className="px-3 py-2 text-right">FY25 Net Rev</th>
                <th className="px-3 py-2 text-right">Efficiency</th>
                <th className="px-3 py-2 text-right">Comp Ratio</th>
                <th className="px-3 py-2 text-right">Credit Cost</th>
                <th className="px-3 py-2">Latest Period</th>
                <th className="px-3 py-2">Latest Filing</th>
                <th className="px-3 py-2">Unscreened Periods</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-[#1F1F23] font-mono text-xs tabular-nums">
              {data.peers.map((peer) => {
                const isSelected = peer.entity_id === selectedEntity;
                return (
                  <tr
                    key={peer.entity_id}
                    onClick={() => onSelectEntity(peer.entity_id)}
                    className={`cursor-pointer transition-colors ${
                      isSelected ? 'bg-[#38BDF8]/10' : 'hover:bg-[#16161B]'
                    }`}
                  >
                    <td className="px-3 py-2.5 font-semibold text-[#E5E7EB]">
                      <span className="inline-flex items-center gap-1.5">
                        {isSelected && (
                          <span className="h-1.5 w-1.5 bg-[#38BDF8]" />
                        )}
                        {peer.entity_id}
                      </span>
                    </td>
                    <td className="px-3 py-2.5 text-right text-[#E5E7EB]">
                      {formatUsdM(peer.fy25_net_rev_m)}
                    </td>
                    <td className="px-3 py-2.5 text-right text-[#E5E7EB]">
                      {formatPctFromRatio(peer.efficiency_ratio)}
                    </td>
                    <td className="px-3 py-2.5 text-right text-[#E5E7EB]">
                      {formatPctFromRatio(peer.comp_ratio)}
                    </td>
                    <td
                      className={`px-3 py-2.5 text-right ${
                        (peer.credit_cost_ratio ?? 0) < 0
                          ? 'text-amber-300'
                          : 'text-[#E5E7EB]'
                      }`}
                    >
                      {formatPctFromRatio(peer.credit_cost_ratio)}
                    </td>
                    <td className="px-3 py-2.5 text-[#9CA3AF]">
                      {peer.latest_period_end}
                    </td>
                    <td className="px-3 py-2.5 text-[#9CA3AF]">
                      {peer.latest_filing_date}
                    </td>
                    <td className="px-3 py-2.5">
                      <div className="flex flex-wrap gap-1">
                        {peer.unscreened_periods.map((tag) => (
                          <span
                            key={tag}
                            className="inline-flex items-center gap-1 border border-amber-500/35 bg-amber-500/10 px-1.5 py-0.5 text-[10px] text-amber-200"
                          >
                            <AlertTriangle className="h-2.5 w-2.5 shrink-0" />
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
      <div className="border border-[#27272A] bg-[#111114]">
        <div className="flex items-center gap-2 border-b border-[#27272A] px-4 py-2.5">
          <ShieldAlert className="h-4 w-4 text-amber-400" />
          <h2 className="text-xs font-semibold uppercase tracking-[0.12em] text-[#E5E7EB]">
            Excluded US Peers
          </h2>
        </div>
        <div className="divide-y divide-[#1F1F23] p-4 pt-2">
          {data.excluded_peers.map((ep) => (
            <div key={ep.entity_id} className="py-3 first:pt-2 last:pb-0">
              <div className="flex items-center gap-2">
                <span className="border border-rose-500/35 bg-rose-500/10 px-1.5 py-0.5 font-mono text-[10px] font-semibold text-rose-300">
                  {ep.entity_id}
                </span>
                <span className="text-xs font-medium text-[#E5E7EB]">
                  {ep.name}
                </span>
              </div>
              <p className="mt-1.5 text-[11px] leading-relaxed text-[#9CA3AF]">
                {ep.reason}
              </p>
            </div>
          ))}
        </div>
      </div>
    </section>
  );
}
