import { useMemo, useState } from 'react';
import {
  AlertTriangle,
  ArrowLeftRight,
  ArrowUpDown,
  Info,
} from 'lucide-react';
import {
  Bar,
  BarChart,
  CartesianGrid,
  Legend,
  Line,
  LineChart,
  ReferenceLine,
  ResponsiveContainer,
  Scatter,
  ScatterChart,
  Tooltip,
  XAxis,
  YAxis,
  ZAxis,
} from 'recharts';
import type { BankCompareData, CompareBankRecord } from '../types';
import {
  formatPctFromRatio,
  formatSignedUsdM,
  formatUsdM,
} from '../utils/format';

interface CompareBanksPageProps {
  data: BankCompareData | null;
}

type SubPage = 'drivers' | 'h2h';
type RegimeFilter = 'ALL' | 'US_GAAP' | 'IFRS_9';
type ModelFilter = 'ALL' | 'Universal' | 'IB & Wealth';
type PeriodMode = 'ltm' | 'latest_qtr';
type H2HPeriod = 'latest_qtr' | 'ltm' | 'fy25_base';

type SortKey =
  | 'entity_id'
  | 'nii_mix_pct'
  | 'nir_mix_pct'
  | 'efficiency_ratio'
  | 'comp_ratio'
  | 'PPNR'
  | 'credit_cost_pct'
  | 'effective_tax_rate'
  | 'fy25_base'
  | 'bear_downside_pct'
  | 'mae_m';

function pctLabel(ratio: number | null | undefined, digits = 1): string {
  if (ratio === null || ratio === undefined || !Number.isFinite(ratio)) {
    return '—';
  }
  return `${(ratio * 100).toFixed(digits)}%`;
}

function getMetricValue(
  b: CompareBankRecord,
  mode: PeriodMode,
  key: SortKey
): number | string | null {
  const snap = mode === 'ltm' ? b.ltm : b.latest_qtr;
  switch (key) {
    case 'entity_id':
      return b.entity_id;
    case 'nii_mix_pct':
      return snap.nii_mix_pct;
    case 'nir_mix_pct':
      return snap.nir_mix_pct;
    case 'efficiency_ratio':
      return snap.efficiency_ratio;
    case 'comp_ratio':
      return snap.comp_ratio;
    case 'PPNR':
      return snap.PPNR;
    case 'credit_cost_pct':
      return snap.credit_cost_pct;
    case 'effective_tax_rate':
      return snap.effective_tax_rate;
    case 'fy25_base':
      return b.scenarios_fy25.BASE;
    case 'bear_downside_pct':
      return b.scenarios_fy25.bear_downside_pct;
    case 'mae_m':
      return b.backtest.mae_m;
  }
}

export function CompareBanksPage({ data }: CompareBanksPageProps) {
  const [subPage, setSubPage] = useState<SubPage>('drivers');

  // Sub-page 1 state
  const [regimeFilter, setRegimeFilter] = useState<RegimeFilter>('ALL');
  const [modelFilter, setModelFilter] = useState<ModelFilter>('ALL');
  const [periodMode, setPeriodMode] = useState<PeriodMode>('ltm');
  const [sortKey, setSortKey] = useState<SortKey>('PPNR');
  const [sortDir, setSortDir] = useState<'asc' | 'desc'>('desc');

  // Sub-page 2 state
  const [bankAId, setBankAId] = useState<string>('JPM');
  const [bankBId, setBankBId] = useState<string>('HSBC');
  const [h2hPeriod, setH2HPeriod] = useState<H2HPeriod>('ltm');

  const filteredBanks = useMemo(() => {
    if (!data) return [];
    const list = data.banks.filter((b) => {
      if (regimeFilter !== 'ALL' && b.accounting_std !== regimeFilter) {
        return false;
      }
      if (modelFilter !== 'ALL' && b.business_model !== modelFilter) {
        return false;
      }
      return true;
    });
    return [...list].sort((a, b) => {
      const av = getMetricValue(a, periodMode, sortKey);
      const bv = getMetricValue(b, periodMode, sortKey);
      if (av === null && bv === null) return 0;
      if (av === null) return 1;
      if (bv === null) return -1;
      if (typeof av === 'string' && typeof bv === 'string') {
        return sortDir === 'asc' ? av.localeCompare(bv) : bv.localeCompare(av);
      }
      return sortDir === 'asc'
        ? Number(av) - Number(bv)
        : Number(bv) - Number(av);
    });
  }, [data, regimeFilter, modelFilter, periodMode, sortKey, sortDir]);

  const handleSort = (key: SortKey) => {
    if (sortKey === key) {
      setSortDir((d) => (d === 'asc' ? 'desc' : 'asc'));
    } else {
      setSortKey(key);
      setSortDir(key === 'entity_id' ? 'asc' : 'desc');
    }
  };

  // Visual 1: NII vs NIR Mix (%)
  const mixChartData = useMemo(
    () =>
      filteredBanks.map((b) => {
        const s = periodMode === 'ltm' ? b.ltm : b.latest_qtr;
        return {
          entity: b.entity_id,
          NII: s.nii_mix_pct !== null ? Number((s.nii_mix_pct * 100).toFixed(1)) : 0,
          NIR: s.nir_mix_pct !== null ? Number((s.nir_mix_pct * 100).toFixed(1)) : 0,
        };
      }),
    [filteredBanks, periodMode]
  );

  // Visual 2: Efficiency (X) vs Credit Cost (Y) split by Business Model
  const { universalScatter, ibScatter } = useMemo(() => {
    const univ: Array<{ entity: string; eff: number; credit: number }> = [];
    const ib: Array<{ entity: string; eff: number; credit: number }> = [];
    for (const b of filteredBanks) {
      const s = periodMode === 'ltm' ? b.ltm : b.latest_qtr;
      if (s.efficiency_ratio === null || s.credit_cost_pct === null) continue;
      const pt = {
        entity: b.entity_id,
        eff: Number((s.efficiency_ratio * 100).toFixed(1)),
        credit: Number((s.credit_cost_pct * 100).toFixed(1)),
      };
      if (b.business_model === 'Universal') univ.push(pt);
      else ib.push(pt);
    }
    return { universalScatter: univ, ibScatter: ib };
  }, [filteredBanks, periodMode]);

  // Visual 3: Bear-Case Downside %
  const downsideChartData = useMemo(
    () =>
      [...filteredBanks]
        .filter((b) => b.scenarios_fy25.bear_downside_pct !== null)
        .map((b) => ({
          entity: b.entity_id,
          downside: Number(((b.scenarios_fy25.bear_downside_pct ?? 0) * 100).toFixed(1)),
        }))
        .sort((a, b) => a.downside - b.downside),
    [filteredBanks]
  );

  // Head-to-Head Banks
  const bankA = useMemo(
    () => data?.banks.find((b) => b.entity_id === bankAId) ?? data?.banks[0] ?? null,
    [data, bankAId]
  );
  const bankB = useMemo(
    () => data?.banks.find((b) => b.entity_id === bankBId) ?? data?.banks[1] ?? null,
    [data, bankBId]
  );

  const crossRegime =
    bankA && bankB && bankA.accounting_std !== bankB.accounting_std;
  const crossModel =
    bankA && bankB && bankA.business_model !== bankB.business_model;

  const h2hTrendData = useMemo(() => {
    if (!bankA || !bankB) return [];
    const mapB = new Map(bankB.quarterly.map((q) => [q.period_end, q]));
    return bankA.quarterly.map((qa) => {
      const qb = mapB.get(qa.period_end);
      return {
        period: qa.period_end.slice(0, 7),
        [`${bankA.entity_id} Rev`]: qa.net_rev_idx ?? null,
        [`${bankB.entity_id} Rev`]: qb?.net_rev_idx ?? null,
        [`${bankA.entity_id} NI`]: qa.net_inc_idx ?? null,
        [`${bankB.entity_id} NI`]: qb?.net_inc_idx ?? null,
      };
    });
  }, [bankA, bankB]);

  const h2hScenarioData = useMemo(() => {
    if (!bankA || !bankB) return [];
    return (['BEAR', 'BASE', 'BULL'] as const).map((scen) => ({
      scenario: scen,
      [bankA.entity_id]: bankA.scenarios_fy25[scen] ?? 0,
      [bankB.entity_id]: bankB.scenarios_fy25[scen] ?? 0,
    }));
  }, [bankA, bankB]);

  if (!data) {
    return (
      <div className="rounded-xl border border-[#EAEAEA] bg-[#FFFFFF] p-8 text-center text-[13px] text-[#787774]">
        Loading comparison data (`bank_compare.json`)…
      </div>
    );
  }

  return (
    <section className="space-y-6">
      {/* Sub-navigation Pill */}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="inline-flex rounded-lg border border-[#EAEAEA] bg-[#FFFFFF] p-1">
          <button
            type="button"
            onClick={() => setSubPage('drivers')}
            className={`rounded-md px-3.5 py-1.5 text-[12px] font-medium transition-colors ${
              subPage === 'drivers'
                ? 'bg-[#111111] text-[#FFFFFF]'
                : 'text-[#787774] hover:text-[#111111]'
            }`}
          >
            Operating &amp; Earnings Drivers
          </button>
          <button
            type="button"
            onClick={() => setSubPage('h2h')}
            className={`rounded-md px-3.5 py-1.5 text-[12px] font-medium transition-colors ${
              subPage === 'h2h'
                ? 'bg-[#111111] text-[#FFFFFF]'
                : 'text-[#787774] hover:text-[#111111]'
            }`}
          >
            Head-to-Head
          </button>
        </div>
        <span className="text-[11px] text-[#9B9A97] tabular-nums">
          {subPage === 'drivers'
            ? periodMode === 'ltm'
              ? `Window: LTM ending ${data.banks[0]?.latest_period_end ?? '—'} (last 4 quarters)`
              : `Window: Latest Qtr (${data.banks[0]?.latest_period_end ?? '—'})`
            : h2hPeriod === 'fy25_base'
              ? 'Window: FY25 Core BASE vs. Naive'
              : h2hPeriod === 'ltm'
                ? `Window: LTM ending ${bankA?.latest_period_end ?? '—'}`
                : `Window: Latest Qtr (${bankA?.latest_period_end ?? '—'})`}{' '}
          · bank_compare.json
        </span>
      </div>

      {subPage === 'drivers' ? (
        <div className="space-y-6">
          {/* Slicers */}
          <div className="flex flex-wrap items-center gap-3 rounded-xl border border-[#EAEAEA] bg-[#FFFFFF] px-5 py-3.5">
            <div className="flex items-center gap-2">
              <span className="text-[11px] font-medium uppercase tracking-[0.04em] text-[#787774]">
                Regime
              </span>
              <div className="flex rounded-md border border-[#EAEAEA] bg-[#F7F6F3] p-0.5">
                {(
                  [
                    ['ALL', 'All'],
                    ['US_GAAP', 'US GAAP (CECL)'],
                    ['IFRS_9', 'IFRS 9'],
                  ] as const
                ).map(([val, lbl]) => (
                  <button
                    key={val}
                    type="button"
                    onClick={() => setRegimeFilter(val)}
                    className={`rounded-[5px] px-2.5 py-1 text-[11px] font-medium transition-colors ${
                      regimeFilter === val
                        ? 'border border-[#EAEAEA] bg-[#FFFFFF] text-[#111111]'
                        : 'border border-transparent text-[#787774] hover:text-[#111111]'
                    }`}
                  >
                    {lbl}
                  </button>
                ))}
              </div>
            </div>

            <div className="flex items-center gap-2">
              <span className="text-[11px] font-medium uppercase tracking-[0.04em] text-[#787774]">
                Model
              </span>
              <div className="flex rounded-md border border-[#EAEAEA] bg-[#F7F6F3] p-0.5">
                {(
                  [
                    ['ALL', 'All'],
                    ['Universal', 'Universal'],
                    ['IB & Wealth', 'IB & Wealth'],
                  ] as const
                ).map(([val, lbl]) => (
                  <button
                    key={val}
                    type="button"
                    onClick={() => setModelFilter(val)}
                    className={`rounded-[5px] px-2.5 py-1 text-[11px] font-medium transition-colors ${
                      modelFilter === val
                        ? 'border border-[#EAEAEA] bg-[#FFFFFF] text-[#111111]'
                        : 'border border-transparent text-[#787774] hover:text-[#111111]'
                    }`}
                  >
                    {lbl}
                  </button>
                ))}
              </div>
            </div>

            <div className="flex items-center gap-2 sm:ml-auto">
              <span className="text-[11px] font-medium uppercase tracking-[0.04em] text-[#787774]">
                Period
              </span>
              <div className="flex rounded-md border border-[#EAEAEA] bg-[#F7F6F3] p-0.5">
                {(
                  [
                    ['ltm', 'LTM'],
                    ['latest_qtr', 'Latest Qtr'],
                  ] as const
                ).map(([val, lbl]) => (
                  <button
                    key={val}
                    type="button"
                    onClick={() => setPeriodMode(val)}
                    className={`rounded-[5px] px-2.5 py-1 text-[11px] font-medium transition-colors ${
                      periodMode === val
                        ? 'border border-[#EAEAEA] bg-[#FFFFFF] text-[#111111]'
                        : 'border border-transparent text-[#787774] hover:text-[#111111]'
                    }`}
                  >
                    {lbl}
                  </button>
                ))}
              </div>
            </div>
          </div>

          {/* Sortable Comparison Matrix */}
          <div className="overflow-hidden rounded-xl border border-[#EAEAEA] bg-[#FFFFFF]">
            <div className="flex flex-wrap items-center justify-between gap-2 border-b border-[#EAEAEA] bg-[#FFFFFF] px-4 py-2.5 text-[11px] text-[#787774]">
              <span className="font-medium text-[#2F3437]">
                {periodMode === 'ltm'
                  ? `Showing LTM (trailing 4 quarters ending ${data.banks[0]?.latest_period_end ?? '—'})`
                  : `Showing Latest Quarter (${data.banks[0]?.latest_period_end ?? '—'})`}
              </span>
              <span>Peer Matrix shows full-year FY25 (Q1 &apos;25–Q4 &apos;25)</span>
            </div>
            <div className="overflow-x-auto">
              <table className="w-full border-collapse text-left">
                <thead>
                  <tr className="border-b border-[#EAEAEA] bg-[#FBFBFA] text-[10px] font-medium uppercase tracking-[0.05em] text-[#787774]">
                    {(
                      [
                        ['entity_id', 'Bank', 'left'],
                        [null, 'Model', 'left'],
                        [null, 'Regime', 'left'],
                        ['nii_mix_pct', 'NII Mix %', 'right'],
                        ['nir_mix_pct', 'NIR Mix %', 'right'],
                        ['efficiency_ratio', 'Eff. Ratio', 'right'],
                        ['comp_ratio', 'Comp Ratio', 'right'],
                        ['PPNR', 'PPNR', 'right'],
                        ['credit_cost_pct', 'PCL / Rev %', 'right'],
                        ['effective_tax_rate', 'Eff. Tax', 'right'],
                        ['fy25_base', 'FY25 Base NI', 'right'],
                        ['bear_downside_pct', 'Bear Down %', 'right'],
                        ['mae_m', 'BT MAE', 'right'],
                      ] as Array<[SortKey | null, string, 'left' | 'right']>
                    ).map(([key, label, align]) => (
                      <th
                        key={label}
                        className={`px-3 py-2.5 whitespace-nowrap ${
                          align === 'right' ? 'text-right' : 'text-left'
                        } ${key === 'entity_id' ? 'sticky left-0 z-10 bg-[#FBFBFA] px-4' : ''}`}
                      >
                        {key ? (
                          <button
                            type="button"
                            onClick={() => handleSort(key)}
                            className={`inline-flex items-center gap-1 hover:text-[#111111] ${
                              sortKey === key ? 'text-[#111111]' : ''
                            }`}
                          >
                            {label}
                            <ArrowUpDown className="h-2.5 w-2.5 opacity-60" />
                          </button>
                        ) : (
                          label
                        )}
                      </th>
                    ))}
                  </tr>
                </thead>
                <tbody className="divide-y divide-[#F0EFEA] text-[12px] tabular-nums">
                  {filteredBanks.map((b) => {
                    const s = periodMode === 'ltm' ? b.ltm : b.latest_qtr;
                    const isIfrs = b.accounting_std === 'IFRS_9';
                    return (
                      <tr key={b.entity_id} className="hover:bg-[#FBFBFA]">
                        <td className="sticky left-0 z-10 bg-[#FFFFFF] px-4 py-2.5 font-semibold text-[#111111] whitespace-nowrap">
                          {b.entity_id}
                        </td>
                        <td className="px-3 py-2.5 whitespace-nowrap">
                          <span
                            className={`inline-block rounded-full px-2 py-0.5 text-[10px] font-medium ${
                              b.business_model === 'Universal'
                                ? 'bg-[#E1F3FE] text-[#1F6C9F]'
                                : 'bg-[#FBF3DB] text-[#956400]'
                            }`}
                          >
                            {b.business_model}
                          </span>
                        </td>
                        <td className="px-3 py-2.5 text-[11px] text-[#787774] whitespace-nowrap">
                          {isIfrs ? 'IFRS 9' : 'US GAAP'}
                        </td>
                        <td className="px-3 py-2.5 text-right whitespace-nowrap">
                          {pctLabel(s.nii_mix_pct)}
                        </td>
                        <td className="px-3 py-2.5 text-right whitespace-nowrap">
                          {pctLabel(s.nir_mix_pct)}
                        </td>
                        <td className="px-3 py-2.5 text-right whitespace-nowrap">
                          {pctLabel(s.efficiency_ratio)}
                        </td>
                        <td className="px-3 py-2.5 text-right whitespace-nowrap">
                          {s.comp_ratio !== null ? (
                            pctLabel(s.comp_ratio)
                          ) : (
                            <span
                              title="N/A — NIE_COMP not disclosed quarterly for IFRS 9 banks"
                              className="rounded-full bg-[#F7F6F3] px-2 py-0.5 text-[10px] font-medium text-[#787774]"
                            >
                              N/A
                            </span>
                          )}
                        </td>
                        <td className="px-3 py-2.5 text-right font-medium text-[#111111] whitespace-nowrap">
                          {formatUsdM(s.PPNR)}
                        </td>
                        <td
                          className={`px-3 py-2.5 text-right whitespace-nowrap ${
                            (s.credit_cost_pct ?? 0) < 0
                              ? 'font-medium text-[#956400]'
                              : ''
                          }`}
                        >
                          {pctLabel(s.credit_cost_pct)}
                        </td>
                        <td className="px-3 py-2.5 text-right whitespace-nowrap">
                          {pctLabel(s.effective_tax_rate)}
                        </td>
                        <td className="px-3 py-2.5 text-right font-medium text-[#111111] whitespace-nowrap">
                          {formatUsdM(b.scenarios_fy25.BASE)}
                        </td>
                        <td className="px-3 py-2.5 text-right font-medium text-[#9F2F2D] whitespace-nowrap">
                          {pctLabel(b.scenarios_fy25.bear_downside_pct)}
                        </td>
                        <td className="px-3 py-2.5 text-right text-[#787774] whitespace-nowrap">
                          {formatUsdM(b.backtest.mae_m)}
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          </div>

          {/* 3 Recharts Visuals */}
          <div className="grid grid-cols-1 gap-6 lg:grid-cols-3">
            {/* 1. Stacked Bar: NII vs NIR Mix */}
            <div className="rounded-xl border border-[#EAEAEA] bg-[#FFFFFF] p-5">
              <h3 className="text-[13px] font-semibold text-[#111111]">
                Revenue Mix (NII vs. NIR %)
              </h3>
              <p className="mb-3 mt-0.5 text-[11px] text-[#787774]">
                {periodMode === 'ltm' ? 'Trailing 4Q sum' : 'Latest quarter'}
              </p>
              <div className="h-[240px]">
                <ResponsiveContainer width="100%" height="100%">
                  <BarChart data={mixChartData} margin={{ top: 8, right: 8, left: -12, bottom: 4 }}>
                    <CartesianGrid stroke="#EAEAEA" strokeDasharray="3 3" vertical={false} />
                    <XAxis dataKey="entity" tick={{ fill: '#787774', fontSize: 10.5 }} axisLine={{ stroke: '#D8D6D0' }} tickLine={false} interval={0} />
                    <YAxis domain={[0, 100]} tickFormatter={(v) => `${v}%`} tick={{ fill: '#787774', fontSize: 10 }} axisLine={false} tickLine={false} />
                    <Tooltip
                      contentStyle={{ backgroundColor: '#FFFFFF', border: '1px solid #EAEAEA', borderRadius: '8px', fontSize: '12px', boxShadow: 'none' }}
                      formatter={(val: unknown) => [`${val}%`]}
                    />
                    <Legend wrapperStyle={{ fontSize: '11px' }} />
                    <Bar dataKey="NII" stackId="rev" fill="#1F6C9F" maxBarSize={36} />
                    <Bar dataKey="NIR" stackId="rev" fill="#346538" fillOpacity={0.78} radius={[3, 3, 0, 0]} maxBarSize={36} />
                  </BarChart>
                </ResponsiveContainer>
              </div>
            </div>

            {/* 2. Scatter: Efficiency vs Credit Cost by Business Model */}
            <div className="rounded-xl border border-[#EAEAEA] bg-[#FFFFFF] p-5">
              <h3 className="text-[13px] font-semibold text-[#111111]">
                Efficiency vs. Credit Cost %
              </h3>
              <p className="mb-3 mt-0.5 text-[11px] text-[#787774]">
                Split by Business Model (Universal vs. IB &amp; Wealth)
              </p>
              <div className="h-[240px]">
                <ResponsiveContainer width="100%" height="100%">
                  <ScatterChart margin={{ top: 8, right: 12, left: -12, bottom: 4 }}>
                    <CartesianGrid stroke="#EAEAEA" strokeDasharray="3 3" />
                    <XAxis type="number" dataKey="eff" name="Efficiency" unit="%" domain={['auto', 'auto']} tick={{ fill: '#787774', fontSize: 10 }} axisLine={{ stroke: '#D8D6D0' }} tickLine={false} />
                    <YAxis type="number" dataKey="credit" name="PCL/Rev" unit="%" tick={{ fill: '#787774', fontSize: 10 }} axisLine={false} tickLine={false} />
                    <ZAxis range={[70, 70]} />
                    <ReferenceLine y={0} stroke="#D8D6D0" />
                    <Tooltip
                      cursor={{ strokeDasharray: '3 3' }}
                      contentStyle={{ backgroundColor: '#FFFFFF', border: '1px solid #EAEAEA', borderRadius: '8px', fontSize: '12px', boxShadow: 'none' }}
                      formatter={(val: unknown, name: unknown) => [`${val}%`, String(name)]}
                      labelFormatter={(_lbl, payload) => String(payload?.[0]?.payload?.entity ?? '')}
                    />
                    <Legend wrapperStyle={{ fontSize: '11px' }} />
                    <Scatter name="Universal" data={universalScatter} fill="#1F6C9F" />
                    <Scatter name="IB & Wealth" data={ibScatter} fill="#956400" />
                  </ScatterChart>
                </ResponsiveContainer>
              </div>
            </div>

            {/* 3. Horizontal Bar: Bear-Case Downside % */}
            <div className="rounded-xl border border-[#EAEAEA] bg-[#FFFFFF] p-5">
              <h3 className="text-[13px] font-semibold text-[#111111]">
                Bear-Case Downside % (FY25)
              </h3>
              <p className="mb-3 mt-0.5 text-[11px] text-[#787774]">
                (BEAR − BASE) / BASE on NET_INC
              </p>
              <div className="h-[240px]">
                <ResponsiveContainer width="100%" height="100%">
                  <BarChart data={downsideChartData} layout="vertical" margin={{ top: 8, right: 18, left: 0, bottom: 4 }}>
                    <CartesianGrid stroke="#EAEAEA" strokeDasharray="3 3" horizontal={false} />
                    <XAxis type="number" tickFormatter={(v) => `${v}%`} tick={{ fill: '#787774', fontSize: 10 }} axisLine={{ stroke: '#D8D6D0' }} tickLine={false} />
                    <YAxis type="category" dataKey="entity" width={46} tick={{ fill: '#2F3437', fontSize: 11, fontWeight: 600 }} axisLine={false} tickLine={false} />
                    <ReferenceLine x={0} stroke="#D8D6D0" />
                    <Tooltip
                      contentStyle={{ backgroundColor: '#FFFFFF', border: '1px solid #EAEAEA', borderRadius: '8px', fontSize: '12px', boxShadow: 'none' }}
                      formatter={(val: unknown) => [`${val}%`, 'Bear Downside']}
                    />
                    <Bar dataKey="downside" fill="#9F2F2D" fillOpacity={0.82} radius={[0, 3, 3, 0]} maxBarSize={20} />
                  </BarChart>
                </ResponsiveContainer>
              </div>
            </div>
          </div>

          {/* Methodology & Not-Ingested Ratios Footnote */}
          <div className="rounded-xl border border-[#EAEAEA] bg-[#FBFBFA] px-5 py-4 text-[11.5px] leading-relaxed text-[#787774]">
            <p className="flex items-start gap-2">
              <Info className="mt-0.5 h-3.5 w-3.5 shrink-0 text-[#1F6C9F]" />
              <span>
                <span className="font-semibold text-[#2F3437]">
                  Income-statement drivers only:
                </span>{' '}
                {data.methodology_notes.regime_caveat}{' '}
                {data.methodology_notes.business_model_caveat}
              </span>
            </p>
            <p className="mt-2 pl-5">
              <span className="font-medium text-[#2F3437]">
                Not ingested (`N/A — not ingested`):
              </span>{' '}
              {data.methodology_notes.not_ingested_ratios.join(', ')}.
            </p>
          </div>
        </div>
      ) : (
        /* Sub-page 2: Head-to-Head */
        <div className="space-y-6">
          {/* Controls */}
          <div className="flex flex-wrap items-center gap-3 rounded-xl border border-[#EAEAEA] bg-[#FFFFFF] px-5 py-3.5">
            <label className="flex items-center gap-2 text-[12px] text-[#787774]">
              <span className="text-[11px] font-medium uppercase tracking-[0.04em]">
                Bank A
              </span>
              <select
                value={bankAId}
                onChange={(e) => setBankAId(e.target.value)}
                className="rounded-md border border-[#EAEAEA] bg-[#F7F6F3] px-2.5 py-1.5 text-[12px] font-medium text-[#111111]"
              >
                {data.banks.map((b) => (
                  <option key={b.entity_id} value={b.entity_id}>
                    {b.entity_id} — {b.name}
                  </option>
                ))}
              </select>
            </label>

            <button
              type="button"
              onClick={() => {
                setBankAId(bankBId);
                setBankBId(bankAId);
              }}
              className="inline-flex items-center gap-1.5 rounded-md border border-[#EAEAEA] bg-[#FFFFFF] px-3 py-1.5 text-[12px] font-medium text-[#2F3437] transition-colors hover:bg-[#F7F6F3]"
            >
              <ArrowLeftRight className="h-3.5 w-3.5" />
              Swap
            </button>

            <label className="flex items-center gap-2 text-[12px] text-[#787774]">
              <span className="text-[11px] font-medium uppercase tracking-[0.04em]">
                Bank B
              </span>
              <select
                value={bankBId}
                onChange={(e) => setBankBId(e.target.value)}
                className="rounded-md border border-[#EAEAEA] bg-[#F7F6F3] px-2.5 py-1.5 text-[12px] font-medium text-[#111111]"
              >
                {data.banks.map((b) => (
                  <option key={b.entity_id} value={b.entity_id}>
                    {b.entity_id} — {b.name}
                  </option>
                ))}
              </select>
            </label>

            <div className="flex rounded-md border border-[#EAEAEA] bg-[#F7F6F3] p-0.5 sm:ml-auto">
              {(
                [
                  ['latest_qtr', 'Latest Qtr'],
                  ['ltm', 'LTM'],
                  ['fy25_base', 'FY25 Base'],
                ] as const
              ).map(([val, lbl]) => (
                <button
                  key={val}
                  type="button"
                  onClick={() => setH2HPeriod(val)}
                  className={`rounded-[5px] px-2.5 py-1 text-[11px] font-medium transition-colors ${
                    h2hPeriod === val
                      ? 'border border-[#EAEAEA] bg-[#FFFFFF] text-[#111111]'
                      : 'border border-transparent text-[#787774] hover:text-[#111111]'
                  }`}
                >
                  {lbl}
                </button>
              ))}
            </div>
          </div>

          {/* Auto Warning Banners */}
          {(crossRegime || crossModel) && (
            <div className="space-y-2.5">
              {crossRegime && (
                <div className="flex items-start gap-2.5 rounded-lg border border-[#956400]/25 bg-[#FBF3DB] px-4 py-2.5 text-[12px] text-[#7A5200]">
                  <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" />
                  <span>
                    <span className="font-semibold">
                      Cross-Regime Comparison (US GAAP vs. IFRS 9):
                    </span>{' '}
                    CECL recognizes lifetime expected credit losses upfront at
                    origination, whereas IFRS 9 recognizes 12-month ECL in Stage
                    1 and includes <code>ASSOCIATES_JV</code> /{' '}
                    <code>OTHER_IMPAIRMENT</code> before PTI. Prefer{' '}
                    <span className="font-semibold">PPNR</span> for operating
                    parity.
                  </span>
                </div>
              )}
              {crossModel && (
                <div className="flex items-start gap-2.5 rounded-lg border border-[#1F6C9F]/20 bg-[#E1F3FE] px-4 py-2.5 text-[12px] text-[#1F6C9F]">
                  <Info className="mt-0.5 h-4 w-4 shrink-0" />
                  <span>
                    <span className="font-semibold">
                      Cross-Model Comparison (Universal vs. IB &amp; Wealth):
                    </span>{' '}
                    GS / MS credit cost ratios reflect smaller traditional loan
                    books rather than superior underwriting.
                  </span>
                </div>
              )}
            </div>
          )}

          {/* Delta Scorecard Table */}
          {bankA && bankB && (
            <div className="overflow-hidden rounded-xl border border-[#EAEAEA] bg-[#FFFFFF]">
              <div className="border-b border-[#EAEAEA] px-5 py-3.5">
                <h3 className="text-[13.5px] font-semibold text-[#111111]">
                  Head-to-Head Scorecard — {bankA.entity_id} vs. {bankB.entity_id}
                </h3>
                <p className="mt-0.5 text-[11px] text-[#787774]">
                  {h2hPeriod === 'fy25_base'
                    ? 'FY25 Core BASE scenario vs. Trailing-4Q Naive'
                    : h2hPeriod === 'ltm'
                      ? `Trailing 4 quarters (${bankA.ltm.period_end})`
                      : `Latest quarter (${bankA.latest_period_end})`}
                </p>
              </div>
              <div className="overflow-x-auto">
                <table className="w-full border-collapse text-left text-[12px] tabular-nums">
                  <thead>
                    <tr className="border-b border-[#EAEAEA] bg-[#FBFBFA] text-[10px] font-medium uppercase tracking-[0.05em] text-[#787774]">
                      <th className="px-5 py-2.5">Metric</th>
                      <th className="px-4 py-2.5 text-right">{bankA.entity_id}</th>
                      <th className="px-4 py-2.5 text-right">{bankB.entity_id}</th>
                      <th className="px-4 py-2.5 text-right">Δ (A − B)</th>
                      <th className="px-5 py-2.5 text-center">Direction</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-[#F0EFEA]">
                    {(h2hPeriod === 'fy25_base'
                      ? [
                          { label: 'FY25 BEAR NI ($M)', a: bankA.scenarios_fy25.BEAR, b: bankB.scenarios_fy25.BEAR, fmt: 'usd' as const, higher: 'Higher' },
                          { label: 'FY25 BASE NI ($M)', a: bankA.scenarios_fy25.BASE, b: bankB.scenarios_fy25.BASE, fmt: 'usd' as const, higher: 'Higher' },
                          { label: 'FY25 BULL NI ($M)', a: bankA.scenarios_fy25.BULL, b: bankB.scenarios_fy25.BULL, fmt: 'usd' as const, higher: 'Higher' },
                          { label: 'FY25 Naive NI ($M)', a: bankA.scenarios_fy25.NAIVE, b: bankB.scenarios_fy25.NAIVE, fmt: 'usd' as const, higher: 'Context' },
                          { label: 'FY25 Actual NI ($M)', a: bankA.scenarios_fy25.ACTUAL, b: bankB.scenarios_fy25.ACTUAL, fmt: 'usd' as const, higher: 'Higher' },
                          { label: 'Bear Downside %', a: bankA.scenarios_fy25.bear_downside_pct, b: bankB.scenarios_fy25.bear_downside_pct, fmt: 'pct' as const, higher: 'Higher (less neg.)' },
                          { label: 'Backtest MAE ($M)', a: bankA.backtest.mae_m, b: bankB.backtest.mae_m, fmt: 'usd' as const, higher: 'Lower' },
                        ]
                      : (() => {
                          const sa = h2hPeriod === 'ltm' ? bankA.ltm : bankA.latest_qtr;
                          const sb = h2hPeriod === 'ltm' ? bankB.ltm : bankB.latest_qtr;
                          return [
                            { label: 'NET_REV ($M)', a: sa.NET_REV, b: sb.NET_REV, fmt: 'usd' as const, higher: 'Scale' },
                            { label: 'PPNR ($M)', a: sa.PPNR, b: sb.PPNR, fmt: 'usd' as const, higher: 'Higher' },
                            { label: 'PCL ($M)', a: sa.PCL, b: sb.PCL, fmt: 'usd' as const, higher: 'Lower' },
                            { label: 'NET_INC ($M)', a: sa.NET_INC, b: sb.NET_INC, fmt: 'usd' as const, higher: 'Higher' },
                            { label: 'NII Mix %', a: sa.nii_mix_pct, b: sb.nii_mix_pct, fmt: 'pct' as const, higher: 'Context' },
                            { label: 'Efficiency Ratio', a: sa.efficiency_ratio, b: sb.efficiency_ratio, fmt: 'pct' as const, higher: 'Lower' },
                            { label: 'Comp Ratio', a: sa.comp_ratio, b: sb.comp_ratio, fmt: 'pct' as const, higher: 'Lower' },
                            { label: 'PCL / NET_REV %', a: sa.credit_cost_pct, b: sb.credit_cost_pct, fmt: 'pct' as const, higher: 'Lower' },
                            { label: 'Eff. Tax Rate', a: sa.effective_tax_rate, b: sb.effective_tax_rate, fmt: 'pct' as const, higher: 'Lower' },
                          ];
                        })()
                    ).map((row) => {
                      const hasBoth = row.a !== null && row.b !== null;
                      const diff = hasBoth ? Number(row.a) - Number(row.b) : null;
                      return (
                        <tr key={row.label} className="hover:bg-[#FBFBFA]">
                          <td className="px-5 py-2.5 font-medium text-[#111111]">
                            {row.label}
                          </td>
                          <td className="px-4 py-2.5 text-right">
                            {row.a === null ? (
                              <span className="text-[11px] text-[#9B9A97]">N/A</span>
                            ) : row.fmt === 'usd' ? (
                              formatUsdM(row.a)
                            ) : (
                              formatPctFromRatio(row.a)
                            )}
                          </td>
                          <td className="px-4 py-2.5 text-right">
                            {row.b === null ? (
                              <span className="text-[11px] text-[#9B9A97]">N/A</span>
                            ) : row.fmt === 'usd' ? (
                              formatUsdM(row.b)
                            ) : (
                              formatPctFromRatio(row.b)
                            )}
                          </td>
                          <td className="px-4 py-2.5 text-right font-medium text-[#2F3437]">
                            {diff === null
                              ? '—'
                              : row.fmt === 'usd'
                                ? formatSignedUsdM(diff)
                                : `${diff >= 0 ? '+' : ''}${(diff * 100).toFixed(1)}pp`}
                          </td>
                          <td className="px-5 py-2.5 text-center text-[11px] text-[#787774]">
                            {row.higher}
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            </div>
          )}

          {/* 2 Head-to-Head Recharts Visuals */}
          {bankA && bankB && (
            <div className="grid grid-cols-1 gap-6 lg:grid-cols-2">
              <div className="rounded-xl border border-[#EAEAEA] bg-[#FFFFFF] p-5">
                <h3 className="text-[13px] font-semibold text-[#111111]">
                  Indexed Historical Trajectory (2022-03-31 = 100)
                </h3>
                <p className="mb-3 mt-0.5 text-[11px] text-[#787774]">
                  NET_REV (solid) &amp; NET_INC (dashed)
                </p>
                <div className="h-[260px]">
                  <ResponsiveContainer width="100%" height="100%">
                    <LineChart data={h2hTrendData} margin={{ top: 8, right: 12, left: -8, bottom: 4 }}>
                      <CartesianGrid stroke="#EAEAEA" strokeDasharray="3 3" vertical={false} />
                      <XAxis dataKey="period" tick={{ fill: '#787774', fontSize: 10 }} axisLine={{ stroke: '#D8D6D0' }} tickLine={false} minTickGap={24} />
                      <YAxis tick={{ fill: '#787774', fontSize: 10 }} axisLine={false} tickLine={false} />
                      <ReferenceLine y={100} stroke="#D8D6D0" strokeDasharray="4 4" />
                      <Tooltip contentStyle={{ backgroundColor: '#FFFFFF', border: '1px solid #EAEAEA', borderRadius: '8px', fontSize: '12px', boxShadow: 'none' }} />
                      <Legend wrapperStyle={{ fontSize: '11px' }} />
                      <Line type="monotone" dataKey={`${bankA.entity_id} Rev`} stroke="#1F6C9F" strokeWidth={2} dot={false} />
                      <Line type="monotone" dataKey={`${bankB.entity_id} Rev`} stroke="#346538" strokeWidth={2} dot={false} />
                      <Line type="monotone" dataKey={`${bankA.entity_id} NI`} stroke="#1F6C9F" strokeWidth={1.6} strokeDasharray="4 4" dot={false} />
                      <Line type="monotone" dataKey={`${bankB.entity_id} NI`} stroke="#346538" strokeWidth={1.6} strokeDasharray="4 4" dot={false} />
                    </LineChart>
                  </ResponsiveContainer>
                </div>
              </div>

              <div className="rounded-xl border border-[#EAEAEA] bg-[#FFFFFF] p-5">
                <h3 className="text-[13px] font-semibold text-[#111111]">
                  FY25 Scenario Comparison (NET_INC, $M)
                </h3>
                <p className="mb-3 mt-0.5 text-[11px] text-[#787774]">
                  BEAR / BASE / BULL forecast range
                </p>
                <div className="h-[260px]">
                  <ResponsiveContainer width="100%" height="100%">
                    <BarChart data={h2hScenarioData} margin={{ top: 8, right: 12, left: 4, bottom: 4 }}>
                      <CartesianGrid stroke="#EAEAEA" strokeDasharray="3 3" vertical={false} />
                      <XAxis dataKey="scenario" tick={{ fill: '#787774', fontSize: 11 }} axisLine={{ stroke: '#D8D6D0' }} tickLine={false} interval={0} />
                      <YAxis tickFormatter={(v) => `${(v / 1000).toFixed(0)}B`} tick={{ fill: '#787774', fontSize: 10 }} axisLine={false} tickLine={false} width={44} />
                      <ReferenceLine y={0} stroke="#D8D6D0" />
                      <Tooltip
                        contentStyle={{ backgroundColor: '#FFFFFF', border: '1px solid #EAEAEA', borderRadius: '8px', fontSize: '12px', boxShadow: 'none' }}
                        formatter={(val: unknown) => [typeof val === 'number' ? formatUsdM(val) : String(val ?? '—')]}
                      />
                      <Legend wrapperStyle={{ fontSize: '11px' }} />
                      <Bar dataKey={bankA.entity_id} fill="#1F6C9F" radius={[3, 3, 0, 0]} maxBarSize={42} />
                      <Bar dataKey={bankB.entity_id} fill="#346538" radius={[3, 3, 0, 0]} maxBarSize={42} />
                    </BarChart>
                  </ResponsiveContainer>
                </div>
              </div>
            </div>
          )}
        </div>
      )}
    </section>
  );
}
