import { CheckCircle2, ShieldAlert, ShieldCheck } from 'lucide-react';
import type { WorkbookPreview } from '../types';

interface ChecksSummaryProps {
  preview: WorkbookPreview | null;
}

interface CheckRow {
  row: number;
  label: string;
  scope: string;
  status: string;
}

export function ChecksSummary({ preview }: ChecksSummaryProps) {
  const sheet = preview?.data['06_Checks'];
  if (!sheet) return null;

  const rows: CheckRow[] = [];
  for (let r = 5; r <= 16; r += 1) {
    const label = sheet.cells[`A${r}`]?.v;
    const scope = sheet.cells[`B${r}`]?.v;
    const status = sheet.cells[`D${r}`]?.v;
    if (label != null || status != null) {
      rows.push({
        row: r,
        label: String(label ?? `Check ${r}`),
        scope: String(scope ?? ''),
        status: String(status ?? '—'),
      });
    }
  }

  const overall = String(sheet.cells['D18']?.v ?? '—');
  const passCount = rows.filter((r) => r.status === 'PASS').length;
  const isAllPass = overall === 'PASS';

  return (
    <section className="overflow-hidden rounded-xl border border-[#EAEAEA] bg-[#FFFFFF]">
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-[#EAEAEA] px-6 py-4">
        <div className="flex items-center gap-2">
          {isAllPass ? (
            <ShieldCheck className="h-4 w-4 text-[#346538]" strokeWidth={2} />
          ) : (
            <ShieldAlert className="h-4 w-4 text-[#9F2F2D]" strokeWidth={2} />
          )}
          <div>
            <h2 className="text-[14px] font-semibold tracking-[-0.01em] text-[#111111]">
              06_Checks Status Summary — {preview?.entity_id}
            </h2>
            <p className="mt-0.5 text-[11px] text-[#787774]">
              Read directly from cached LibreOffice formula evaluations
            </p>
          </div>
        </div>
        <span
          className={`inline-flex items-center gap-1.5 rounded-full px-3 py-1 text-[11px] font-semibold tabular-nums ${
            isAllPass
              ? 'bg-[#EDF3EC] text-[#346538]'
              : 'bg-[#FDEBEC] text-[#9F2F2D]'
          }`}
        >
          <CheckCircle2 className="h-3.5 w-3.5" strokeWidth={2} />
          {passCount}/{rows.length} PASS · {overall}
        </span>
      </div>

      <div className="grid grid-cols-1 divide-y divide-[#F0EFEA] sm:grid-cols-2 sm:divide-y-0 lg:grid-cols-3">
        {rows.map((item) => {
          const ok = item.status === 'PASS';
          return (
            <div
              key={item.row}
              className="flex items-start justify-between gap-3 border-b border-[#F0EFEA] px-5 py-3 text-[12px]"
            >
              <div className="min-w-0">
                <p className="font-medium text-[#111111]">{item.label}</p>
                {item.scope && (
                  <p className="mt-0.5 truncate text-[11px] text-[#9B9A97]">
                    {item.scope}
                  </p>
                )}
              </div>
              <span
                className={`shrink-0 rounded-full px-2 py-0.5 text-[10px] font-semibold uppercase tracking-[0.04em] ${
                  ok
                    ? 'bg-[#EDF3EC] text-[#346538]'
                    : 'bg-[#FDEBEC] text-[#9F2F2D]'
                }`}
              >
                {item.status}
              </span>
            </div>
          );
        })}
      </div>
    </section>
  );
}
