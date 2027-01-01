import { useEffect, useMemo, useRef, useState } from 'react';
import { ArrowUpRight, FunctionSquare, Table2 } from 'lucide-react';
import type { WorkbookPreview } from '../types';
import {
  colIndexToLetter,
  expandSameSheetPrecedents,
  formatCellDisplay,
  isNumericFmt,
  parseRef,
} from '../utils/format';

interface ExcelPreviewProps {
  preview: WorkbookPreview | null;
  loading: boolean;
  error: string | null;
}

const DEFAULT_SELECTED: Record<string, string> = {
  '01_Exec_Summary': 'B14',
  '02_Historical_Actuals': 'S15',
  '03_Drivers_Assumptions': 'C29',
  '04_Model_Forecast': 'K12',
  '05_Variance_Bridge': 'G24',
  '06_Checks': 'D18',
};

export function ExcelPreview({ preview, loading, error }: ExcelPreviewProps) {
  const [activeSheet, setActiveSheet] = useState<string>('04_Model_Forecast');
  const [selectedCoord, setSelectedCoord] = useState<string>('K12');
  const scrollRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    if (!preview) return;
    const sheet = preview.sheets.includes(activeSheet)
      ? activeSheet
      : preview.sheets[0];
    setActiveSheet(sheet);
    const sheetObj = preview.data[sheet];
    if (sheetObj && !sheetObj.cells[selectedCoord]) {
      const preferred = DEFAULT_SELECTED[sheet];
      const fallback =
        preferred && sheetObj.cells[preferred]
          ? preferred
          : Object.keys(sheetObj.cells)[0] ?? 'A1';
      setSelectedCoord(fallback);
    }
  }, [preview?.entity_id]);

  const sheetData = preview?.data[activeSheet] ?? null;
  const selectedCell = sheetData?.cells[selectedCoord];

  const precedentHighlights = useMemo(() => {
    if (!selectedCell?.refs?.length) return new Set<string>();
    return expandSameSheetPrecedents(selectedCell.refs, activeSheet);
  }, [selectedCell, activeSheet]);

  const columns = useMemo(() => {
    if (!sheetData) return [];
    const cols: string[] = [];
    for (let c = 1; c <= sheetData.max_col; c += 1) {
      cols.push(colIndexToLetter(c));
    }
    return cols;
  }, [sheetData]);

  const rows = useMemo(() => {
    if (!sheetData) return [];
    const out: number[] = [];
    for (let r = 1; r <= sheetData.max_row; r += 1) {
      out.push(r);
    }
    return out;
  }, [sheetData]);

  function handleTabClick(sheetName: string) {
    setActiveSheet(sheetName);
    const targetSheet = preview?.data[sheetName];
    const preferred = DEFAULT_SELECTED[sheetName];
    if (targetSheet && preferred && targetSheet.cells[preferred]) {
      setSelectedCoord(preferred);
    } else if (targetSheet) {
      setSelectedCoord(Object.keys(targetSheet.cells)[0] ?? 'A1');
    } else {
      setSelectedCoord('A1');
    }
  }

  function handleJumpToRef(rawRef: string) {
    if (!preview) return;
    const parsed = parseRef(rawRef);
    if (!parsed) return;
    const targetSheet = parsed.sheet ?? activeSheet;
    if (!preview.data[targetSheet]) return;
    setActiveSheet(targetSheet);
    setSelectedCoord(parsed.startCoord);

    // Wait one tick so the target cell renders before scrolling it into view
    requestAnimationFrame(() => {
      const el = scrollRef.current?.querySelector(
        `[data-coord="${parsed.startCoord}"]`
      );
      if (el instanceof HTMLElement) {
        el.scrollIntoView({ block: 'center', inline: 'center', behavior: 'smooth' });
      }
    });
  }

  if (loading) {
    return (
      <section className="border border-[#27272A] bg-[#111114] p-8 font-mono text-xs text-[#9CA3AF]">
        Loading workbook preview...
      </section>
    );
  }

  if (error || !preview || !sheetData) {
    return (
      <section className="border border-[#27272A] bg-[#111114] p-8 font-mono text-xs text-rose-400">
        {error ?? 'Preview JSON unavailable.'}
      </section>
    );
  }

  return (
    <section className="border border-[#27272A] bg-[#111114]">
      {/* Section Header & Sheet Tabs */}
      <div className="flex flex-wrap items-center justify-between gap-3 border-b border-[#27272A] px-4 py-2.5">
        <div className="flex items-center gap-2">
          <Table2 className="h-4 w-4 text-[#9CA3AF]" />
          <h2 className="text-xs font-semibold uppercase tracking-[0.12em] text-[#E5E7EB]">
            Live Workbook Grid Preview
          </h2>
          <span className="font-mono text-[11px] text-[#9CA3AF]">
            {preview.workbook_filename}
          </span>
        </div>
        <span className="font-mono text-[10px] uppercase tracking-wider text-[#9CA3AF]">
          Read-only cached values · Click any formula cell to trace precedents
        </span>
      </div>

      {/* Sheet Tabs */}
      <div className="flex overflow-x-auto border-b border-[#27272A] bg-[#0A0A0B]">
        {preview.sheets.map((sname) => {
          const active = sname === activeSheet;
          return (
            <button
              key={sname}
              type="button"
              onClick={() => handleTabClick(sname)}
              className={`whitespace-nowrap border-r border-[#27272A] px-3.5 py-2 font-mono text-[11px] transition-colors ${
                active
                  ? 'border-b-2 border-b-[#38BDF8] bg-[#111114] font-medium text-[#E5E7EB]'
                  : 'text-[#9CA3AF] hover:bg-[#16161B] hover:text-[#E5E7EB]'
              }`}
            >
              {sname}
            </button>
          );
        })}
      </div>

      {/* Formula Bar */}
      <div className="border-b border-[#27272A] bg-[#0D0D10] px-3 py-2">
        <div className="flex flex-col gap-2 md:flex-row md:items-center">
          <div className="flex shrink-0 items-center gap-2">
            <span className="border border-[#27272A] bg-[#16161B] px-2.5 py-1 font-mono text-[11px] font-medium text-[#38BDF8] tabular-nums">
              {activeSheet}!{selectedCoord}
            </span>
            <FunctionSquare className="h-3.5 w-3.5 text-[#9CA3AF]" />
          </div>
          <div className="min-w-0 flex-1 overflow-x-auto border border-[#27272A] bg-[#0A0A0B] px-2.5 py-1 font-mono text-[11px] text-[#E5E7EB]">
            {selectedCell?.f ? (
              <span className="whitespace-nowrap">{selectedCell.f}</span>
            ) : selectedCell?.v !== undefined && selectedCell?.v !== null ? (
              <span className="whitespace-nowrap text-[#9CA3AF]">
                {String(selectedCell.v)}{' '}
                <span className="text-[10px] text-[#6B7280]">(static input / label)</span>
              </span>
            ) : (
              <span className="text-[#6B7280]">(empty cell)</span>
            )}
          </div>
        </div>

        {/* Clickable Precedent Chips */}
        {selectedCell?.refs && selectedCell.refs.length > 0 && (
          <div className="mt-2 flex flex-wrap items-center gap-1.5">
            <span className="font-mono text-[10px] uppercase tracking-wider text-[#9CA3AF]">
              Precedents ({selectedCell.refs.length}):
            </span>
            {selectedCell.refs.map((ref) => {
              const parsed = parseRef(ref);
              const crossSheet = parsed?.sheet && parsed.sheet !== activeSheet;
              return (
                <button
                  key={ref}
                  type="button"
                  onClick={() => handleJumpToRef(ref)}
                  className={`inline-flex items-center gap-1 border px-1.5 py-0.5 font-mono text-[10px] transition-colors ${
                    crossSheet
                      ? 'border-emerald-500/40 bg-emerald-500/10 text-emerald-300 hover:bg-emerald-500/20'
                      : 'border-amber-500/40 bg-amber-500/10 text-amber-200 hover:bg-amber-500/20'
                  }`}
                >
                  <span>{ref}</span>
                  {crossSheet && <ArrowUpRight className="h-2.5 w-2.5" />}
                </button>
              );
            })}
          </div>
        )}
      </div>

      {/* Scrollable Spreadsheet Grid */}
      <div ref={scrollRef} className="max-h-[520px] overflow-auto bg-[#0A0A0B]">
        <table className="border-collapse font-mono text-[11px] tabular-nums">
          <thead>
            <tr>
              <th className="sticky left-0 top-0 z-30 h-7 w-10 min-w-[40px] border-b border-r border-[#27272A] bg-[#16161B] text-center text-[10px] font-medium text-[#6B7280]">
                #
              </th>
              {columns.map((col) => {
                const rawW = sheetData.col_widths[col] ?? 12;
                const pxW = Math.min(Math.max(Math.round(rawW * 7.2), 76), 280);
                return (
                  <th
                    key={col}
                    style={{ minWidth: pxW, width: pxW }}
                    className="sticky top-0 z-20 h-7 border-b border-r border-[#27272A] bg-[#16161B] px-2 text-center text-[10px] font-medium text-[#9CA3AF]"
                  >
                    {col}
                  </th>
                );
              })}
            </tr>
          </thead>
          <tbody>
            {rows.map((r) => (
              <tr key={r} className="hover:bg-[#141418]">
                <th className="sticky left-0 z-10 h-6 border-b border-r border-[#27272A] bg-[#16161B] px-1.5 text-center text-[10px] font-normal text-[#6B7280]">
                  {r}
                </th>
                {columns.map((col) => {
                  const coord = `${col}${r}`;
                  const cell = sheetData.cells[coord];
                  const isSelected = coord === selectedCoord;
                  const isPrecedent = precedentHighlights.has(coord);
                  const display = formatCellDisplay(cell);
                  const numeric = cell ? isNumericFmt(cell.fmt) : false;
                  const isPass = display === 'PASS';
                  const isFail = display === 'FAIL';
                  const hasFormula = Boolean(cell?.f);
                  const isCrossLink =
                    hasFormula &&
                    Boolean(cell?.refs?.some((ref) => ref.includes('!')));

                  let cellClasses =
                    'h-6 cursor-pointer whitespace-nowrap border-b border-r border-[#1F1F23] px-2 py-0.5 text-[11px] transition-colors ';
                  if (isSelected) {
                    cellClasses +=
                      'outline outline-2 -outline-offset-2 outline-[#38BDF8] bg-[#38BDF8]/15 ';
                  } else if (isPrecedent) {
                    cellClasses +=
                      'outline outline-1 -outline-offset-1 outline-amber-400/80 bg-amber-500/15 ';
                  }

                  if (isPass) {
                    cellClasses += 'text-emerald-400 font-semibold text-center ';
                  } else if (isFail) {
                    cellClasses += 'text-rose-400 font-semibold text-center ';
                  } else if (isCrossLink) {
                    cellClasses += 'text-emerald-300 ';
                  } else if (numeric && !hasFormula) {
                    cellClasses += 'text-sky-300 ';
                  } else {
                    cellClasses += 'text-[#E5E7EB] ';
                  }

                  cellClasses += numeric && !isPass && !isFail ? 'text-right' : 'text-left';

                  return (
                    <td
                      key={coord}
                      data-coord={coord}
                      onClick={() => setSelectedCoord(coord)}
                      className={cellClasses}
                      title={cell?.f ? `${coord}: ${cell.f}` : display}
                    >
                      <span className="inline-block max-w-[260px] truncate align-middle">
                        {display}
                      </span>
                    </td>
                  );
                })}
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      {/* Color Legend Footer */}
      <div className="flex flex-wrap items-center gap-4 border-t border-[#27272A] bg-[#0D0D10] px-4 py-2 font-mono text-[10px] text-[#9CA3AF]">
        <span className="inline-flex items-center gap-1.5">
          <span className="h-2 w-2 bg-sky-300" /> Static Input
        </span>
        <span className="inline-flex items-center gap-1.5">
          <span className="h-2 w-2 bg-[#E5E7EB]" /> Same-Sheet Formula / Label
        </span>
        <span className="inline-flex items-center gap-1.5">
          <span className="h-2 w-2 bg-emerald-300" /> Cross-Sheet Link
        </span>
        <span className="inline-flex items-center gap-1.5">
          <span className="h-2 w-2 border border-amber-400 bg-amber-500/20" /> Same-Sheet Precedent
        </span>
        <span className="ml-auto text-[#6B7280]">
          Preview generated {preview.generated_at_utc}
        </span>
      </div>
    </section>
  );
}
