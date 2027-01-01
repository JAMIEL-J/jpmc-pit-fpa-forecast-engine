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

    requestAnimationFrame(() => {
      const el = scrollRef.current?.querySelector(
        `[data-coord="${parsed.startCoord}"]`
      );
      if (el instanceof HTMLElement) {
        el.scrollIntoView({
          block: 'center',
          inline: 'center',
          behavior: 'smooth',
        });
      }
    });
  }

  if (loading) {
    return (
      <section className="rounded-xl border border-[#EAEAEA] bg-[#FFFFFF] p-10 text-[13px] text-[#787774]">
        Loading workbook preview...
      </section>
    );
  }

  if (error || !preview || !sheetData) {
    return (
      <section className="rounded-xl border border-[#EAEAEA] bg-[#FDEBEC] p-10 text-[13px] text-[#9F2F2D]">
        {error ?? 'Preview JSON unavailable.'}
      </section>
    );
  }

  return (
    <section className="overflow-hidden rounded-xl border border-[#EAEAEA] bg-[#FFFFFF]">
      {/* Section Header */}
      <div className="flex flex-wrap items-center justify-between gap-3 border-b border-[#EAEAEA] px-6 py-4">
        <div className="flex items-center gap-2.5">
          <Table2 className="h-4 w-4 text-[#787774]" strokeWidth={1.75} />
          <h2 className="text-[14px] font-semibold tracking-[-0.01em] text-[#111111]">
            Live Workbook Grid Preview
          </h2>
          <span className="rounded bg-[#F7F6F3] px-2 py-0.5 text-[11px] font-medium text-[#787774] border border-[#EAEAEA]">
            {preview.workbook_filename}
          </span>
        </div>
        <span className="text-[11px] text-[#787774]">
          Click any formula cell to trace same-sheet &amp; cross-sheet precedents
        </span>
      </div>

      {/* Sheet Tabs */}
      <div className="flex overflow-x-auto border-b border-[#EAEAEA] bg-[#FBFBFA] px-4">
        {preview.sheets.map((sname) => {
          const active = sname === activeSheet;
          return (
            <button
              key={sname}
              type="button"
              onClick={() => handleTabClick(sname)}
              className={`relative whitespace-nowrap px-4 py-2.5 text-[12px] transition-colors ${
                active
                  ? 'font-semibold text-[#111111]'
                  : 'font-medium text-[#787774] hover:text-[#111111]'
              }`}
            >
              {sname}
              {active && (
                <span className="absolute bottom-0 left-3 right-3 h-[2px] bg-[#111111]" />
              )}
            </button>
          );
        })}
      </div>

      {/* Formula Bar */}
      <div className="border-b border-[#EAEAEA] bg-[#FFFFFF] px-5 py-3">
        <div className="flex flex-col gap-2 md:flex-row md:items-center">
          <div className="flex shrink-0 items-center gap-2">
            <span className="rounded border border-[#EAEAEA] bg-[#F7F6F3] px-2.5 py-1 text-[12px] font-semibold text-[#111111] tabular-nums">
              {activeSheet}!{selectedCoord}
            </span>
            <FunctionSquare
              className="h-4 w-4 text-[#9B9A97]"
              strokeWidth={1.75}
            />
          </div>
          <div className="min-w-0 flex-1 overflow-x-auto rounded border border-[#EAEAEA] bg-[#FBFBFA] px-3 py-1.5 text-[12px] text-[#2F3437]">
            {selectedCell?.f ? (
              <span className="whitespace-nowrap font-medium">
                {selectedCell.f}
              </span>
            ) : selectedCell?.v !== undefined && selectedCell?.v !== null ? (
              <span className="whitespace-nowrap text-[#787774]">
                {String(selectedCell.v)}{' '}
                <span className="text-[11px] text-[#9B9A97]">
                  (static input / label)
                </span>
              </span>
            ) : (
              <span className="text-[#9B9A97]">(empty cell)</span>
            )}
          </div>
        </div>

        {/* Clickable Precedent Chips */}
        {selectedCell?.refs && selectedCell.refs.length > 0 && (
          <div className="mt-2.5 flex flex-wrap items-center gap-1.5">
            <span className="mr-1 text-[11px] font-medium text-[#787774]">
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
                  className={`inline-flex items-center gap-1 rounded-full px-2.5 py-0.5 text-[11px] font-medium transition-opacity hover:opacity-80 ${
                    crossSheet
                      ? 'bg-[#EDF3EC] text-[#346538]'
                      : 'bg-[#FBF3DB] text-[#956400]'
                  }`}
                >
                  <span>{ref}</span>
                  {crossSheet && (
                    <ArrowUpRight className="h-3 w-3" strokeWidth={2} />
                  )}
                </button>
              );
            })}
          </div>
        )}
      </div>

      {/* Scrollable Spreadsheet Grid */}
      <div ref={scrollRef} className="max-h-[520px] overflow-auto bg-[#FFFFFF]">
        <table className="border-collapse text-[12px] tabular-nums">
          <thead>
            <tr>
              <th className="sticky left-0 top-0 z-30 h-8 w-11 min-w-[44px] border-b border-r border-[#EAEAEA] bg-[#F7F6F3] text-center text-[11px] font-medium text-[#9B9A97]">
                #
              </th>
              {columns.map((col) => {
                const rawW = sheetData.col_widths[col] ?? 12;
                const pxW = Math.min(Math.max(Math.round(rawW * 7.6), 80), 290);
                return (
                  <th
                    key={col}
                    style={{ minWidth: pxW, width: pxW }}
                    className="sticky top-0 z-20 h-8 border-b border-r border-[#EAEAEA] bg-[#F7F6F3] px-2.5 text-center text-[11px] font-medium text-[#787774]"
                  >
                    {col}
                  </th>
                );
              })}
            </tr>
          </thead>
          <tbody>
            {rows.map((r) => (
              <tr key={r} className="hover:bg-[#FBFBFA]">
                <th className="sticky left-0 z-10 h-7 border-b border-r border-[#EAEAEA] bg-[#F7F6F3] px-2 text-center text-[11px] font-normal text-[#9B9A97]">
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
                    'h-7 cursor-pointer whitespace-nowrap border-b border-r border-[#F0EFEA] px-2.5 py-0.5 text-[12px] transition-colors ';
                  if (isSelected) {
                    cellClasses +=
                      'outline outline-2 -outline-offset-2 outline-[#1F6C9F] bg-[#E1F3FE]/60 ';
                  } else if (isPrecedent) {
                    cellClasses +=
                      'outline outline-1 -outline-offset-1 outline-[#D4B44C] bg-[#FBF3DB] ';
                  }

                  if (isPass) {
                    cellClasses +=
                      'bg-[#EDF3EC]/70 text-[#346538] font-semibold text-center ';
                  } else if (isFail) {
                    cellClasses +=
                      'bg-[#FDEBEC]/80 text-[#9F2F2D] font-semibold text-center ';
                  } else if (isCrossLink) {
                    cellClasses += 'text-[#346538] font-medium ';
                  } else if (numeric && !hasFormula) {
                    cellClasses += 'text-[#1F6C9F] ';
                  } else {
                    cellClasses += 'text-[#2F3437] ';
                  }

                  cellClasses +=
                    numeric && !isPass && !isFail ? 'text-right' : 'text-left';

                  return (
                    <td
                      key={coord}
                      data-coord={coord}
                      onClick={() => setSelectedCoord(coord)}
                      className={cellClasses}
                      title={cell?.f ? `${coord}: ${cell.f}` : display}
                    >
                      <span className="inline-block max-w-[268px] truncate align-middle">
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

      {/* Subtle Legend */}
      <div className="flex flex-wrap items-center gap-5 border-t border-[#EAEAEA] bg-[#FBFBFA] px-6 py-2.5 text-[11px] text-[#787774]">
        <span className="inline-flex items-center gap-1.5">
          <span className="h-2.5 w-2.5 rounded-sm bg-[#E1F3FE] border border-[#1F6C9F]/30" />
          Static Input
        </span>
        <span className="inline-flex items-center gap-1.5">
          <span className="h-2.5 w-2.5 rounded-sm bg-[#FFFFFF] border border-[#D8D6D0]" />
          Same-Sheet Formula / Label
        </span>
        <span className="inline-flex items-center gap-1.5">
          <span className="h-2.5 w-2.5 rounded-sm bg-[#EDF3EC] border border-[#346538]/30" />
          Cross-Sheet Link
        </span>
        <span className="inline-flex items-center gap-1.5">
          <span className="h-2.5 w-2.5 rounded-sm bg-[#FBF3DB] border border-[#956400]/30" />
          Same-Sheet Precedent
        </span>
        <span className="ml-auto text-[#9B9A97] tabular-nums">
          Cached {preview.generated_at_utc}
        </span>
      </div>
    </section>
  );
}
