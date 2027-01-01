import { useState } from 'react';
import { BarChart3, ChevronDown, ChevronUp } from 'lucide-react';
import {
  Bar,
  BarChart,
  CartesianGrid,
  Cell,
  Line,
  LineChart,
  ReferenceLine,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts';
import type { SheetChart } from '../types';
import { formatSignedUsdM } from '../utils/format';

interface WorkbookChartsProps {
  charts: SheetChart[];
  sheetName: string;
}

const SERIES_COLORS = ['#1F6C9F', '#346538', '#956400', '#787774'];

function formatAxisM(val: number): string {
  const abs = Math.abs(val);
  if (abs >= 1000) return `${(val / 1000).toFixed(1)}B`;
  return `${Math.round(val)}M`;
}

export function WorkbookCharts({ charts, sheetName }: WorkbookChartsProps) {
  const [open, setOpen] = useState(true);

  if (!charts || charts.length === 0) return null;

  return (
    <div className="border-t border-[#EAEAEA] bg-[#FFFFFF]">
      <button
        type="button"
        onClick={() => setOpen((v) => !v)}
        className="flex w-full items-center justify-between px-4 py-2.5 text-left transition-colors hover:bg-[#FBFBFA] sm:px-6"
      >
        <div className="flex items-center gap-2">
          <BarChart3 className="h-3.5 w-3.5 text-[#1F6C9F]" strokeWidth={2} />
          <span className="text-[12px] font-semibold text-[#111111]">
            Embedded Workbook Charts ({charts.length})
          </span>
          <span className="text-[11px] text-[#9B9A97]">{sheetName}</span>
        </div>
        {open ? (
          <ChevronUp className="h-3.5 w-3.5 text-[#787774]" />
        ) : (
          <ChevronDown className="h-3.5 w-3.5 text-[#787774]" />
        )}
      </button>

      {open && (
        <div className="grid grid-cols-1 gap-4 px-4 pb-4 pt-1 sm:px-6">
          {charts.map((chart, cIdx) => {
            const rows = chart.categories.map((cat, idx) => {
              const point: Record<string, string | number | null> = {
                name: cat,
              };
              chart.series.forEach((s) => {
                point[s.name] = s.values[idx] ?? null;
              });
              return point;
            });
            const primarySeries = chart.series[0];
            const isSingleSeries = chart.series.length === 1;

            return (
              <div
                key={`${chart.title}-${cIdx}`}
                className="rounded-lg border border-[#EAEAEA] bg-[#FBFBFA] p-4"
              >
                <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
                  <h3 className="text-[12.5px] font-semibold tracking-[-0.01em] text-[#111111]">
                    {chart.title || `Chart ${cIdx + 1}`}
                  </h3>
                  <span className="text-[10.5px] uppercase tracking-[0.05em] text-[#9B9A97]">
                    Excel {chart.type} · cached values
                  </span>
                </div>

                <div className="h-[240px] w-full">
                  <ResponsiveContainer width="100%" height="100%">
                    {chart.type === 'line' ? (
                      <LineChart
                        data={rows}
                        margin={{ top: 8, right: 16, left: 4, bottom: 20 }}
                      >
                        <CartesianGrid
                          stroke="#EAEAEA"
                          strokeDasharray="3 3"
                          vertical={false}
                        />
                        <XAxis
                          dataKey="name"
                          tick={{ fill: '#787774', fontSize: 10 }}
                          axisLine={{ stroke: '#D8D6D0' }}
                          tickLine={false}
                          angle={-15}
                          textAnchor="end"
                          height={40}
                        />
                        <YAxis
                          tickFormatter={formatAxisM}
                          tick={{ fill: '#787774', fontSize: 10 }}
                          axisLine={false}
                          tickLine={false}
                          width={52}
                        />
                        <ReferenceLine y={0} stroke="#D8D6D0" />
                        <Tooltip
                          contentStyle={{
                            backgroundColor: '#FFFFFF',
                            border: '1px solid #EAEAEA',
                            borderRadius: '8px',
                            fontSize: '12px',
                            boxShadow: 'none',
                          }}
                          formatter={(val: unknown) => [
                            typeof val === 'number'
                              ? formatSignedUsdM(val)
                              : String(val ?? '—'),
                          ]}
                        />
                        {chart.series.map((s, sIdx) => (
                          <Line
                            key={s.name}
                            type="monotone"
                            dataKey={s.name}
                            stroke={SERIES_COLORS[sIdx % SERIES_COLORS.length]}
                            strokeWidth={2}
                            dot={{ r: 3 }}
                          />
                        ))}
                      </LineChart>
                    ) : (
                      <BarChart
                        data={rows}
                        layout={chart.type === 'bar' ? 'vertical' : 'horizontal'}
                        margin={{ top: 8, right: 16, left: 4, bottom: 20 }}
                      >
                        <CartesianGrid
                          stroke="#EAEAEA"
                          strokeDasharray="3 3"
                          vertical={chart.type === 'bar'}
                          horizontal={chart.type !== 'bar'}
                        />
                        {chart.type === 'bar' ? (
                          <>
                            <XAxis
                              type="number"
                              tickFormatter={formatAxisM}
                              tick={{ fill: '#787774', fontSize: 10 }}
                              axisLine={{ stroke: '#D8D6D0' }}
                              tickLine={false}
                            />
                            <YAxis
                              type="category"
                              dataKey="name"
                              tick={{ fill: '#787774', fontSize: 10 }}
                              axisLine={false}
                              tickLine={false}
                              width={110}
                            />
                            <ReferenceLine x={0} stroke="#D8D6D0" />
                          </>
                        ) : (
                          <>
                            <XAxis
                              dataKey="name"
                              tick={{ fill: '#787774', fontSize: 10 }}
                              axisLine={{ stroke: '#D8D6D0' }}
                              tickLine={false}
                              angle={-15}
                              textAnchor="end"
                              height={42}
                            />
                            <YAxis
                              tickFormatter={formatAxisM}
                              tick={{ fill: '#787774', fontSize: 10 }}
                              axisLine={false}
                              tickLine={false}
                              width={52}
                            />
                            <ReferenceLine y={0} stroke="#D8D6D0" />
                          </>
                        )}
                        <Tooltip
                          cursor={{ fill: '#F0EFEA' }}
                          contentStyle={{
                            backgroundColor: '#FFFFFF',
                            border: '1px solid #EAEAEA',
                            borderRadius: '8px',
                            fontSize: '12px',
                            boxShadow: 'none',
                          }}
                          formatter={(val: unknown) => [
                            typeof val === 'number'
                              ? formatSignedUsdM(val)
                              : String(val ?? '—'),
                          ]}
                        />
                        {isSingleSeries && primarySeries ? (
                          <Bar
                            dataKey={primarySeries.name}
                            radius={
                              chart.type === 'bar'
                                ? [0, 3, 3, 0]
                                : [3, 3, 0, 0]
                            }
                            maxBarSize={44}
                          >
                            {rows.map((entry, idx) => {
                              const v = entry[primarySeries.name];
                              const pos = typeof v === 'number' && v >= 0;
                              return (
                                <Cell
                                  key={`cell-${idx}`}
                                  fill={pos ? '#346538' : '#9F2F2D'}
                                  fillOpacity={0.82}
                                />
                              );
                            })}
                          </Bar>
                        ) : (
                          chart.series.map((s, sIdx) => (
                            <Bar
                              key={s.name}
                              dataKey={s.name}
                              fill={SERIES_COLORS[sIdx % SERIES_COLORS.length]}
                              radius={[3, 3, 0, 0]}
                              maxBarSize={36}
                            />
                          ))
                        )}
                      </BarChart>
                    )}
                  </ResponsiveContainer>
                </div>
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
}
