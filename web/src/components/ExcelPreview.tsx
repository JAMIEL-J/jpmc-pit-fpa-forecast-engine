import {
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
  type KeyboardEvent as ReactKeyboardEvent,
} from 'react';
import { createPortal } from 'react-dom';
import {
  ArrowLeft,
  ArrowUpRight,
  Crosshair,
  FunctionSquare,
  Keyboard,
  Maximize2,
  Minimize2,
  ShieldCheck,
  Table2,
} from 'lucide-react';
import type { WorkbookPreview } from '../types';
import { WorkbookCharts } from './WorkbookCharts';
import {
  colIndexToLetter,
  expandSameSheetPrecedents,
  formatCellDisplay,
  isNumericFmt,
  letterToColIndex,
  parseRef,
} from '../utils/format';

interface ExcelPreviewProps {
  preview: WorkbookPreview | null;
  loading: boolean;
  error: string | null;
}

interface NavLocation {
  sheet: string;
  coord: string;
}

const DEFAULT_SELECTED: Record<string, string> = {
  '01_Exec_Summary': 'B14',
  '02_Historical_Actuals': 'S15',
  '03_Drivers_Assumptions': 'C29',
  '04_Model_Forecast': 'K12',
  '05_Variance_Bridge': 'G24',
  '06_Checks': 'D18',
};

const ERROR_TOKENS = ['#REF!', '#DIV/0!', '#VALUE!', '#NAME?', '#N/A', '#NUM!'];

function parseCoord(coord: string): { col: number; row: number } | null {
  const m = /^([A-Z]+)(\d+)$/.exec(coord);
  if (!m) return null;
  return { col: letterToColIndex(m[1]), row: Number(m[2]) };
}

function isErrorValue(val: unknown): boolean {
  if (typeof val !== 'string') return false;
  return ERROR_TOKENS.some((tok) => val.includes(tok));
}

export function ExcelPreview({ preview, loading, error }: ExcelPreviewProps) {
  const [activeSheet, setActiveSheet] = useState<string>('04_Model_Forecast');
  const [selectedCoord, setSelectedCoord] = useState<string>('K12');
  const [isFullscreen, setIsFullscreen] = useState<boolean>(false);
  const [highlighterOn, setHighlighterOn] = useState<boolean>(true);
  const [verifyMode, setVerifyMode] = useState<boolean>(false);
  const [showShortcuts, setShowShortcuts] = useState<boolean>(false);
  const [navHistory, setNavHistory] = useState<NavLocation[]>([]);
  const [refCycleIdx, setRefCycleIdx] = useState<number>(0);
  const [pendingScroll, setPendingScroll] = useState<{
    sheet: string;
    coord: string;
    center: boolean;
  } | null>(null);
  const [flashCoord, setFlashCoord] = useState<string | null>(null);

  const containerRef = useRef<HTMLElement | null>(null);
  const scrollRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    if (!preview) return;
    const sheet = preview.sheets.includes(activeSheet)
      ? activeSheet
      : preview.sheets[0];
    setActiveSheet(sheet);
    setNavHistory([]);
    setRefCycleIdx(0);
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

  // Lock background scroll in fullscreen overlay mode
  useEffect(() => {
    if (!isFullscreen) return;
    const prev = document.body.style.overflow;
    document.body.style.overflow = 'hidden';
    containerRef.current?.focus();
    return () => {
      document.body.style.overflow = prev;
    };
  }, [isFullscreen]);

  const sheetData = preview?.data[activeSheet] ?? null;
  const selectedCell = sheetData?.cells[selectedCoord];
  const selectedPos = useMemo(() => parseCoord(selectedCoord), [selectedCoord]);

  const precedentHighlights = useMemo(() => {
    if (!selectedCell?.refs?.length) return new Set<string>();
    return expandSameSheetPrecedents(selectedCell.refs, activeSheet);
  }, [selectedCell, activeSheet]);

  const sheetVerificationStats = useMemo(() => {
    if (!sheetData) {
      return { formulas: 0, crossLinks: 0, inputs: 0, errors: 0 };
    }
    let formulas = 0;
    let crossLinks = 0;
    let inputs = 0;
    let errors = 0;
    for (const cell of Object.values(sheetData.cells)) {
      if (isErrorValue(cell.v)) errors += 1;
      if (cell.f) {
        formulas += 1;
        if (cell.refs?.some((r) => r.includes('!'))) crossLinks += 1;
      } else if (typeof cell.v === 'number') {
        inputs += 1;
      }
    }
    return { formulas, crossLinks, inputs, errors };
  }, [sheetData]);

  const formulaCoords = useMemo(() => {
    if (!sheetData) return [];
    const list: Array<{ coord: string; row: number; col: number }> = [];
    for (const [coord, cell] of Object.entries(sheetData.cells)) {
      if (!cell.f) continue;
      const pos = parseCoord(coord);
      if (pos) list.push({ coord, ...pos });
    }
    list.sort((a, b) => (a.row !== b.row ? a.row - b.row : a.col - b.col));
    return list.map((x) => x.coord);
  }, [sheetData]);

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

  const scrollToCoord = useCallback(
    (coord: string, sheetName?: string, center = false) => {
      setPendingScroll({
        sheet: sheetName ?? activeSheet,
        coord,
        center,
      });
    },
    [activeSheet]
  );

  // Execute exact scroll AFTER React commits the active sheet's table DOM
  useEffect(() => {
    if (!pendingScroll || pendingScroll.sheet !== activeSheet) return;
    const { coord, center } = pendingScroll;

    const rafId = requestAnimationFrame(() => {
      const container = scrollRef.current;
      const cellEl = container?.querySelector(
        `[data-coord="${coord}"]`
      ) as HTMLElement | null;
      if (container && cellEl) {
        const stickyTop = 36;
        const stickyLeft = 48;
        const cRect = container.getBoundingClientRect();
        const eRect = cellEl.getBoundingClientRect();

        if (center) {
          const targetTop =
            container.scrollTop +
            (eRect.top - cRect.top) -
            (container.clientHeight - stickyTop) / 2 -
            stickyTop +
            eRect.height / 2;
          const targetLeft =
            container.scrollLeft +
            (eRect.left - cRect.left) -
            (container.clientWidth - stickyLeft) / 2 -
            stickyLeft +
            eRect.width / 2;
          container.scrollTo({
            top: Math.max(0, targetTop),
            left: Math.max(0, targetLeft),
            behavior: 'smooth',
          });
          setFlashCoord(coord);
        } else {
          let nextTop = container.scrollTop;
          let nextLeft = container.scrollLeft;
          if (eRect.top < cRect.top + stickyTop) {
            nextTop += eRect.top - (cRect.top + stickyTop) - 4;
          } else if (eRect.bottom > cRect.bottom) {
            nextTop += eRect.bottom - cRect.bottom + 4;
          }
          if (eRect.left < cRect.left + stickyLeft) {
            nextLeft += eRect.left - (cRect.left + stickyLeft) - 4;
          } else if (eRect.right > cRect.right) {
            nextLeft += eRect.right - cRect.right + 4;
          }
          if (nextTop !== container.scrollTop || nextLeft !== container.scrollLeft) {
            container.scrollTo({
              top: Math.max(0, nextTop),
              left: Math.max(0, nextLeft),
              behavior: 'auto',
            });
          }
        }
      }
      setPendingScroll(null);
    });

    return () => cancelAnimationFrame(rafId);
  }, [pendingScroll, activeSheet, sheetData]);

  // Clear temporary pulse highlight after jump
  useEffect(() => {
    if (!flashCoord) return;
    const t = window.setTimeout(() => setFlashCoord(null), 1200);
    return () => window.clearTimeout(t);
  }, [flashCoord]);

  const handleTabClick = useCallback(
    (sheetName: string, recordHistory = false) => {
      if (recordHistory && sheetName !== activeSheet) {
        setNavHistory((prev) => [
          ...prev.slice(-24),
          { sheet: activeSheet, coord: selectedCoord },
        ]);
      }
      setActiveSheet(sheetName);
      setRefCycleIdx(0);
      const targetSheet = preview?.data[sheetName];
      const preferred = DEFAULT_SELECTED[sheetName];
      const nextCoord =
        targetSheet && preferred && targetSheet.cells[preferred]
          ? preferred
          : targetSheet
            ? Object.keys(targetSheet.cells)[0] ?? 'A1'
            : 'A1';
      setSelectedCoord(nextCoord);
      scrollToCoord(nextCoord, sheetName, false);
    },
    [activeSheet, selectedCoord, preview, scrollToCoord]
  );

  const handleJumpToRef = useCallback(
    (rawRef: string) => {
      if (!preview) return;
      const parsed = parseRef(rawRef);
      if (!parsed) return;
      const targetSheet = parsed.sheet ?? activeSheet;
      if (!preview.data[targetSheet]) return;

      setNavHistory((prev) => [
        ...prev.slice(-24),
        { sheet: activeSheet, coord: selectedCoord },
      ]);
      setActiveSheet(targetSheet);
      setSelectedCoord(parsed.startCoord);
      setRefCycleIdx(0);
      scrollToCoord(parsed.startCoord, targetSheet, true);
    },
    [preview, activeSheet, selectedCoord, scrollToCoord]
  );

  const handleJumpBack = useCallback(() => {
    setNavHistory((prev) => {
      if (prev.length === 0) return prev;
      const last = prev[prev.length - 1];
      setActiveSheet(last.sheet);
      setSelectedCoord(last.coord);
      setRefCycleIdx(0);
      scrollToCoord(last.coord, last.sheet, true);
      return prev.slice(0, -1);
    });
  }, [scrollToCoord]);

  const handleStepFormula = useCallback(
    (direction: 1 | -1) => {
      if (formulaCoords.length === 0) return;
      const curIdx = formulaCoords.indexOf(selectedCoord);
      const nextIdx =
        curIdx === -1
          ? direction === 1
            ? 0
            : formulaCoords.length - 1
          : (curIdx + direction + formulaCoords.length) % formulaCoords.length;
      const nextCoord = formulaCoords[nextIdx];
      setSelectedCoord(nextCoord);
      setRefCycleIdx(0);
      scrollToCoord(nextCoord, activeSheet, true);
    },
    [formulaCoords, selectedCoord, activeSheet, scrollToCoord]
  );

  const handleCyclePrecedent = useCallback(() => {
    const refs = selectedCell?.refs;
    if (!refs || refs.length === 0) return;
    const idx = refCycleIdx % refs.length;
    setRefCycleIdx((idx + 1) % refs.length);
    handleJumpToRef(refs[idx]);
  }, [selectedCell, refCycleIdx, handleJumpToRef]);

  const handleKeyDown = useCallback(
    (e: ReactKeyboardEvent<HTMLElement>) => {
      if (!sheetData || !preview) return;
      const target = e.target as HTMLElement | null;
      const tag = target?.tagName;
      if (tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT') return;

      const key = e.key;

      // Fullscreen exit
      if (key === 'Escape') {
        if (isFullscreen) {
          e.preventDefault();
          setIsFullscreen(false);
        } else if (showShortcuts) {
          e.preventDefault();
          setShowShortcuts(false);
        }
        return;
      }

      // Excel-style precedent jump (Ctrl+[ or Enter)
      if ((e.ctrlKey || e.metaKey) && key === '[') {
        e.preventDefault();
        handleCyclePrecedent();
        return;
      }

      // Navigate back in reference history (Alt+ArrowLeft or Backspace)
      if ((e.altKey && key === 'ArrowLeft') || key === 'Backspace') {
        if (navHistory.length > 0) {
          e.preventDefault();
          handleJumpBack();
        }
        return;
      }

      // Ignore remaining combos with Ctrl/Meta/Alt
      if (e.ctrlKey || e.metaKey || e.altKey) return;

      // Feature toggles
      if (key === 'f' || key === 'F') {
        e.preventDefault();
        setIsFullscreen((v) => !v);
        return;
      }
      if (key === 'h' || key === 'H') {
        e.preventDefault();
        setHighlighterOn((v) => !v);
        return;
      }
      if (key === 'v' || key === 'V') {
        e.preventDefault();
        setVerifyMode((v) => !v);
        return;
      }
      if (key === '?') {
        e.preventDefault();
        setShowShortcuts((v) => !v);
        return;
      }

      // Direct sheet switching (1-6)
      if (/^[1-9]$/.test(key)) {
        const idx = Number(key) - 1;
        if (idx >= 0 && idx < preview.sheets.length) {
          e.preventDefault();
          handleTabClick(preview.sheets[idx], true);
        }
        return;
      }

      // Cycle sheet tabs ([ / ])
      if (key === '[' || key === ']') {
        const curIdx = preview.sheets.indexOf(activeSheet);
        if (curIdx >= 0) {
          e.preventDefault();
          const delta = key === ']' ? 1 : -1;
          const nextIdx =
            (curIdx + delta + preview.sheets.length) % preview.sheets.length;
          handleTabClick(preview.sheets[nextIdx], true);
        }
        return;
      }

      // Step through formula cells (n / p)
      if (key === 'n' || key === 'N') {
        e.preventDefault();
        handleStepFormula(1);
        return;
      }
      if (key === 'p' || key === 'P') {
        e.preventDefault();
        handleStepFormula(-1);
        return;
      }

      // Enter jumps to precedent
      if (key === 'Enter' && tag !== 'BUTTON' && tag !== 'A') {
        if (selectedCell?.refs?.length) {
          e.preventDefault();
          handleCyclePrecedent();
        }
        return;
      }

      // Arrow keys move active cell
      if (
        key === 'ArrowUp' ||
        key === 'ArrowDown' ||
        key === 'ArrowLeft' ||
        key === 'ArrowRight'
      ) {
        const pos = parseCoord(selectedCoord) ?? { col: 1, row: 1 };
        let nextCol = pos.col;
        let nextRow = pos.row;
        if (key === 'ArrowUp') nextRow = Math.max(1, pos.row - 1);
        if (key === 'ArrowDown') nextRow = Math.min(sheetData.max_row, pos.row + 1);
        if (key === 'ArrowLeft') nextCol = Math.max(1, pos.col - 1);
        if (key === 'ArrowRight') nextCol = Math.min(sheetData.max_col, pos.col + 1);
        const nextCoord = `${colIndexToLetter(nextCol)}${nextRow}`;
        if (nextCoord !== selectedCoord) {
          e.preventDefault();
          setSelectedCoord(nextCoord);
          setRefCycleIdx(0);
          scrollToCoord(nextCoord);
        }
      }
    },
    [
      sheetData,
      preview,
      isFullscreen,
      showShortcuts,
      navHistory.length,
      activeSheet,
      selectedCoord,
      selectedCell,
      handleCyclePrecedent,
      handleJumpBack,
      handleTabClick,
      handleStepFormula,
      scrollToCoord,
    ]
  );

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

  const lastHistory =
    navHistory.length > 0 ? navHistory[navHistory.length - 1] : null;

  const previewNode = (
    <section
      ref={containerRef}
      tabIndex={0}
      onKeyDown={handleKeyDown}
      aria-label="Live Workbook Grid Preview"
      className={`flex flex-col overflow-hidden bg-[#FFFFFF] outline-none ${
        isFullscreen
          ? 'fixed inset-0 z-[9999] h-[100dvh] w-screen rounded-none border-0'
          : 'rounded-xl border border-[#EAEAEA] focus-visible:ring-2 focus-visible:ring-[#1F6C9F]/30'
      }`}
    >
      {/* Section Header & Controls */}
      <div className="flex flex-wrap items-center justify-between gap-2.5 border-b border-[#EAEAEA] px-4 py-3 sm:px-6 sm:py-3.5">
        <div className="flex min-w-0 flex-wrap items-center gap-2">
          <Table2 className="h-4 w-4 shrink-0 text-[#787774]" strokeWidth={1.75} />
          <h2 className="text-[14px] font-semibold tracking-[-0.01em] text-[#111111]">
            Live Workbook Grid Preview
          </h2>
          <span className="hidden rounded border border-[#EAEAEA] bg-[#F7F6F3] px-2 py-0.5 text-[11px] font-medium text-[#787774] sm:inline-block">
            {preview.workbook_filename}
          </span>
        </div>

        {/* Interactive Toolbar */}
        <div className="flex flex-wrap items-center gap-1.5">
          <button
            type="button"
            onClick={() => setHighlighterOn((v) => !v)}
            title="Toggle crosshair & precedent highlighter (H)"
            className={`inline-flex items-center gap-1.5 rounded-md border px-2.5 py-1.5 text-[11px] font-medium transition-colors ${
              highlighterOn
                ? 'border-[#D4B44C] bg-[#FBF3DB] text-[#956400]'
                : 'border-[#EAEAEA] bg-[#FFFFFF] text-[#787774] hover:text-[#111111]'
            }`}
          >
            <Crosshair className="h-3.5 w-3.5" strokeWidth={1.85} />
            <span className="hidden sm:inline">Highlight</span>
          </button>

          <button
            type="button"
            onClick={() => setVerifyMode((v) => !v)}
            title="Toggle formula verification overlay (V)"
            className={`inline-flex items-center gap-1.5 rounded-md border px-2.5 py-1.5 text-[11px] font-medium transition-colors ${
              verifyMode
                ? 'border-[#346538]/40 bg-[#EDF3EC] text-[#346538]'
                : 'border-[#EAEAEA] bg-[#FFFFFF] text-[#787774] hover:text-[#111111]'
            }`}
          >
            <ShieldCheck className="h-3.5 w-3.5" strokeWidth={1.85} />
            <span className="hidden sm:inline">Verify</span>
          </button>

          <button
            type="button"
            onClick={() => setShowShortcuts((v) => !v)}
            title="Show keyboard controls (?)"
            className={`inline-flex items-center gap-1.5 rounded-md border px-2.5 py-1.5 text-[11px] font-medium transition-colors ${
              showShortcuts
                ? 'border-[#111111] bg-[#111111] text-[#FFFFFF]'
                : 'border-[#EAEAEA] bg-[#FFFFFF] text-[#787774] hover:text-[#111111]'
            }`}
          >
            <Keyboard className="h-3.5 w-3.5" strokeWidth={1.85} />
            <span className="hidden md:inline">Keys</span>
          </button>

          <button
            type="button"
            onClick={() => setIsFullscreen((v) => !v)}
            title={isFullscreen ? 'Exit full screen (Esc / F)' : 'Full screen (F)'}
            className="inline-flex items-center gap-1.5 rounded-md bg-[#111111] px-2.5 py-1.5 text-[11px] font-medium text-[#FFFFFF] transition-all hover:bg-[#333333] active:scale-[0.98]"
          >
            {isFullscreen ? (
              <>
                <Minimize2 className="h-3.5 w-3.5" strokeWidth={1.85} />
                <span>Exit</span>
              </>
            ) : (
              <>
                <Maximize2 className="h-3.5 w-3.5" strokeWidth={1.85} />
                <span className="hidden sm:inline">Full Screen</span>
              </>
            )}
          </button>
        </div>
      </div>

      {/* Collapsible Keyboard Shortcuts Strip */}
      {showShortcuts && (
        <div className="flex flex-wrap items-center gap-x-4 gap-y-2 border-b border-[#EAEAEA] bg-[#F7F6F3] px-4 py-2 text-[11px] text-[#787774] sm:px-6">
          <span className="inline-flex items-center gap-1.5">
            <kbd className="rounded border border-[#EAEAEA] bg-[#FFFFFF] px-1.5 py-0.5 text-[10px] font-medium text-[#111111]">
              ↑ ↓ ← →
            </kbd>
            Move cell
          </span>
          <span className="inline-flex items-center gap-1.5">
            <kbd className="rounded border border-[#EAEAEA] bg-[#FFFFFF] px-1.5 py-0.5 text-[10px] font-medium text-[#111111]">
              Enter
            </kbd>
            /
            <kbd className="rounded border border-[#EAEAEA] bg-[#FFFFFF] px-1.5 py-0.5 text-[10px] font-medium text-[#111111]">
              Ctrl+[
            </kbd>
            Jump to precedent
          </span>
          <span className="inline-flex items-center gap-1.5">
            <kbd className="rounded border border-[#EAEAEA] bg-[#FFFFFF] px-1.5 py-0.5 text-[10px] font-medium text-[#111111]">
              Backspace
            </kbd>
            Back
          </span>
          <span className="inline-flex items-center gap-1.5">
            <kbd className="rounded border border-[#EAEAEA] bg-[#FFFFFF] px-1.5 py-0.5 text-[10px] font-medium text-[#111111]">
              [ / ]
            </kbd>
            or
            <kbd className="rounded border border-[#EAEAEA] bg-[#FFFFFF] px-1.5 py-0.5 text-[10px] font-medium text-[#111111]">
              1–6
            </kbd>
            Switch tab
          </span>
          <span className="inline-flex items-center gap-1.5">
            <kbd className="rounded border border-[#EAEAEA] bg-[#FFFFFF] px-1.5 py-0.5 text-[10px] font-medium text-[#111111]">
              N / P
            </kbd>
            Next/Prev formula
          </span>
          <span className="inline-flex items-center gap-1.5">
            <kbd className="rounded border border-[#EAEAEA] bg-[#FFFFFF] px-1.5 py-0.5 text-[10px] font-medium text-[#111111]">
              H
            </kbd>
            Highlight
          </span>
          <span className="inline-flex items-center gap-1.5">
            <kbd className="rounded border border-[#EAEAEA] bg-[#FFFFFF] px-1.5 py-0.5 text-[10px] font-medium text-[#111111]">
              V
            </kbd>
            Verify
          </span>
          <span className="inline-flex items-center gap-1.5">
            <kbd className="rounded border border-[#EAEAEA] bg-[#FFFFFF] px-1.5 py-0.5 text-[10px] font-medium text-[#111111]">
              F / Esc
            </kbd>
            Full screen
          </span>
        </div>
      )}

      {/* Sheet Tabs */}
      <div className="flex overflow-x-auto border-b border-[#EAEAEA] bg-[#FBFBFA] px-2 sm:px-4">
        {preview.sheets.map((sname, idx) => {
          const active = sname === activeSheet;
          return (
            <button
              key={sname}
              type="button"
              onClick={() => handleTabClick(sname, false)}
              className={`relative whitespace-nowrap px-3 py-2.5 text-[12px] transition-colors sm:px-4 ${
                active
                  ? 'font-semibold text-[#111111]'
                  : 'font-medium text-[#787774] hover:text-[#111111]'
              }`}
            >
              <span className="mr-1 hidden text-[10px] text-[#9B9A97] sm:inline">
                {idx + 1}
              </span>
              {sname}
              {active && (
                <span className="absolute bottom-0 left-3 right-3 h-[2px] bg-[#111111]" />
              )}
            </button>
          );
        })}
      </div>

      {/* Formula Bar */}
      <div className="border-b border-[#EAEAEA] bg-[#FFFFFF] px-3 py-2.5 sm:px-5 sm:py-3">
        <div className="flex flex-col gap-2 md:flex-row md:items-center">
          <div className="flex flex-wrap items-center gap-1.5">
            {lastHistory && (
              <button
                type="button"
                onClick={handleJumpBack}
                title="Back to previous reference (Backspace / Alt+←)"
                className="inline-flex items-center gap-1 rounded border border-[#EAEAEA] bg-[#FFFFFF] px-2 py-1 text-[11px] font-medium text-[#2F3437] transition-colors hover:bg-[#F7F6F3]"
              >
                <ArrowLeft className="h-3 w-3" strokeWidth={2} />
                <span className="max-w-[110px] truncate tabular-nums">
                  {lastHistory.coord}
                </span>
              </button>
            )}
            <span className="rounded border border-[#EAEAEA] bg-[#F7F6F3] px-2.5 py-1 text-[12px] font-semibold text-[#111111] tabular-nums">
              {activeSheet}!{selectedCoord}
            </span>
            <FunctionSquare
              className="h-4 w-4 shrink-0 text-[#9B9A97]"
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

        {/* Formula Verification Bar */}
        {verifyMode && (
          <div className="mt-2.5 flex flex-wrap items-center justify-between gap-2 rounded-md border border-[#EAEAEA] bg-[#FBFBFA] px-3 py-1.5 text-[11px] tabular-nums">
            <div className="flex flex-wrap items-center gap-3">
              <span className="text-[#2F3437]">
                Formulas:{' '}
                <strong className="text-[#111111]">
                  {sheetVerificationStats.formulas}
                </strong>
              </span>
              <span className="text-[#346538]">
                Cross-sheet links:{' '}
                <strong>{sheetVerificationStats.crossLinks}</strong>
              </span>
              <span className="text-[#1F6C9F]">
                Numeric inputs:{' '}
                <strong>{sheetVerificationStats.inputs}</strong>
              </span>
              <span
                className={
                  sheetVerificationStats.errors > 0
                    ? 'font-semibold text-[#9F2F2D]'
                    : 'text-[#346538]'
                }
              >
                Errors: <strong>{sheetVerificationStats.errors}</strong>
              </span>
            </div>
            <div className="flex items-center gap-1">
              <button
                type="button"
                onClick={() => handleStepFormula(-1)}
                className="rounded border border-[#EAEAEA] bg-[#FFFFFF] px-2 py-0.5 font-medium text-[#2F3437] hover:bg-[#F7F6F3]"
                title="Previous formula cell (P)"
              >
                Prev (P)
              </button>
              <button
                type="button"
                onClick={() => handleStepFormula(1)}
                className="rounded border border-[#EAEAEA] bg-[#FFFFFF] px-2 py-0.5 font-medium text-[#2F3437] hover:bg-[#F7F6F3]"
                title="Next formula cell (N)"
              >
                Next (N)
              </button>
            </div>
          </div>
        )}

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
      <div
        ref={scrollRef}
        className={`overflow-auto bg-[#FFFFFF] ${
          isFullscreen ? 'min-h-0 flex-1' : 'max-h-[480px] sm:max-h-[540px]'
        }`}
      >
        <table className="border-collapse text-[12px] tabular-nums">
          <thead>
            <tr>
              <th className="sticky left-0 top-0 z-30 h-8 w-10 min-w-[40px] border-b border-r border-[#EAEAEA] bg-[#F7F6F3] text-center text-[11px] font-medium text-[#9B9A97] sm:w-11 sm:min-w-[44px]">
                #
              </th>
              {columns.map((col, cIdx) => {
                const rawW = sheetData.col_widths[col] ?? 12;
                const pxW = Math.min(Math.max(Math.round(rawW * 7.6), 78), 290);
                const isColActive =
                  highlighterOn && selectedPos?.col === cIdx + 1;
                return (
                  <th
                    key={col}
                    style={{ minWidth: pxW, width: pxW }}
                    className={`sticky top-0 z-20 h-8 border-b border-r border-[#EAEAEA] px-2.5 text-center text-[11px] font-medium transition-colors ${
                      isColActive
                        ? 'bg-[#E1F3FE] text-[#1F6C9F]'
                        : 'bg-[#F7F6F3] text-[#787774]'
                    }`}
                  >
                    {col}
                  </th>
                );
              })}
            </tr>
          </thead>
          <tbody>
            {rows.map((r) => {
              const isRowActive = highlighterOn && selectedPos?.row === r;
              return (
                <tr key={r}>
                  <th
                    className={`sticky left-0 z-10 h-8 border-b border-r border-[#EAEAEA] px-1.5 text-center text-[11px] font-normal transition-colors sm:h-7 sm:px-2 ${
                      isRowActive
                        ? 'bg-[#E1F3FE] font-medium text-[#1F6C9F]'
                        : 'bg-[#F7F6F3] text-[#9B9A97]'
                    }`}
                  >
                    {r}
                  </th>
                  {columns.map((col, cIdx) => {
                    const coord = `${col}${r}`;
                    const cell = sheetData.cells[coord];
                    const isSelected = coord === selectedCoord;
                    const isPrecedent =
                      highlighterOn && precedentHighlights.has(coord);
                    const isCrosshair =
                      highlighterOn &&
                      !isSelected &&
                      !isPrecedent &&
                      (selectedPos?.row === r || selectedPos?.col === cIdx + 1);
                    const display = formatCellDisplay(cell);
                    const numeric = cell ? isNumericFmt(cell.fmt) : false;
                    const isPass = display === 'PASS';
                    const isFail = display === 'FAIL' || isErrorValue(cell?.v);
                    const hasFormula = Boolean(cell?.f);
                    const isCrossLink =
                      hasFormula &&
                      Boolean(cell?.refs?.some((ref) => ref.includes('!')));

                    let cellClasses =
                      'h-8 cursor-pointer whitespace-nowrap border-b border-r border-[#F0EFEA] px-2.5 py-0.5 text-[12px] transition-colors sm:h-7 ';

                    if (isSelected) {
                      cellClasses +=
                        flashCoord === coord
                          ? 'outline outline-2 -outline-offset-2 outline-[#1F6C9F] bg-[#CFEAFE] ring-2 ring-[#1F6C9F]/40 '
                          : 'outline outline-2 -outline-offset-2 outline-[#1F6C9F] bg-[#E1F3FE]/70 ';
                    } else if (isPrecedent) {
                      cellClasses +=
                        'outline outline-1 -outline-offset-1 outline-[#D4B44C] bg-[#FBF3DB] ';
                    } else if (verifyMode) {
                      if (isFail) {
                        cellClasses += 'bg-[#FDEBEC] ';
                      } else if (isCrossLink) {
                        cellClasses += 'bg-[#EDF3EC]/70 ';
                      } else if (numeric && !hasFormula) {
                        cellClasses += 'bg-[#E1F3FE]/45 ';
                      } else if (hasFormula) {
                        cellClasses += 'bg-[#F7F6F3]/90 ';
                      }
                    } else if (isCrosshair) {
                      cellClasses += 'bg-[#F7F6F3]/75 ';
                    }

                    if (isPass) {
                      cellClasses +=
                        'bg-[#EDF3EC]/75 text-[#346538] font-semibold text-center ';
                    } else if (isFail) {
                      cellClasses +=
                        'bg-[#FDEBEC]/85 text-[#9F2F2D] font-semibold text-center ';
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
                        onClick={() => {
                          setSelectedCoord(coord);
                          setRefCycleIdx(0);
                        }}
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
              );
            })}
          </tbody>
        </table>
      </div>

      {/* Embedded Excel Charts (collapsible, rendered from preview cached values) */}
      {!isFullscreen && sheetData?.charts && sheetData.charts.length > 0 && (
        <WorkbookCharts charts={sheetData.charts} sheetName={activeSheet} />
      )}

      {/* Subtle Legend */}
      <div className="flex flex-wrap items-center gap-x-4 gap-y-1.5 border-t border-[#EAEAEA] bg-[#FBFBFA] px-4 py-2 text-[11px] text-[#787774] sm:px-6 sm:py-2.5">
        <span className="inline-flex items-center gap-1.5">
          <span className="h-2.5 w-2.5 rounded-sm border border-[#1F6C9F]/30 bg-[#E1F3FE]" />
          Static Input
        </span>
        <span className="inline-flex items-center gap-1.5">
          <span className="h-2.5 w-2.5 rounded-sm border border-[#D8D6D0] bg-[#FFFFFF]" />
          Formula / Label
        </span>
        <span className="inline-flex items-center gap-1.5">
          <span className="h-2.5 w-2.5 rounded-sm border border-[#346538]/30 bg-[#EDF3EC]" />
          Cross-Sheet Link
        </span>
        <span className="inline-flex items-center gap-1.5">
          <span className="h-2.5 w-2.5 rounded-sm border border-[#956400]/30 bg-[#FBF3DB]" />
          Precedent
        </span>
        <span className="ml-auto hidden text-[#9B9A97] tabular-nums sm:inline">
          Cached {preview.generated_at_utc}
        </span>
      </div>
    </section>
  );

  if (isFullscreen) {
    return (
      <>
        <div className="rounded-xl border border-[#EAEAEA] bg-[#FFFFFF] p-8 text-center text-[13px] text-[#787774]">
          Workbook preview is open in full screen. Press <kbd className="rounded border border-[#EAEAEA] bg-[#F7F6F3] px-1.5 py-0.5 text-[11px] text-[#111111]">Esc</kbd> to return.
        </div>
        {createPortal(previewNode, document.body)}
      </>
    );
  }

  return previewNode;
}
