import type { CellFmt, PreviewCell } from '../types';

export function colIndexToLetter(index: number): string {
  let n = index;
  let s = '';
  while (n > 0) {
    const r = (n - 1) % 26;
    s = String.fromCharCode(65 + r) + s;
    n = Math.floor((n - 1) / 26);
  }
  return s;
}

export function letterToColIndex(letters: string): number {
  let n = 0;
  for (let i = 0; i < letters.length; i += 1) {
    n = n * 26 + (letters.charCodeAt(i) - 64);
  }
  return n;
}

export interface ParsedRef {
  raw: string;
  sheet: string | null;
  startCoord: string;
  endCoord: string | null;
}

export function parseRef(raw: string): ParsedRef | null {
  const bangIdx = raw.lastIndexOf('!');
  const sheet = bangIdx >= 0 ? raw.slice(0, bangIdx) : null;
  const addr = bangIdx >= 0 ? raw.slice(bangIdx + 1) : raw;
  const parts = addr.split(':');
  if (parts.length === 1 && /^[A-Z]{1,3}\d+$/.test(parts[0])) {
    return { raw, sheet, startCoord: parts[0], endCoord: null };
  }
  if (
    parts.length === 2 &&
    /^[A-Z]{1,3}\d+$/.test(parts[0]) &&
    /^[A-Z]{1,3}\d+$/.test(parts[1])
  ) {
    return { raw, sheet, startCoord: parts[0], endCoord: parts[1] };
  }
  return null;
}

export function expandSameSheetPrecedents(
  refs: string[],
  activeSheet: string
): Set<string> {
  const highlighted = new Set<string>();
  for (const raw of refs) {
    const parsed = parseRef(raw);
    if (!parsed) continue;
    const isSameSheet = parsed.sheet === null || parsed.sheet === activeSheet;
    if (!isSameSheet) continue;
    if (!parsed.endCoord) {
      highlighted.add(parsed.startCoord);
      continue;
    }
    const m1 = /^([A-Z]+)(\d+)$/.exec(parsed.startCoord);
    const m2 = /^([A-Z]+)(\d+)$/.exec(parsed.endCoord);
    if (!m1 || !m2) continue;
    const c1 = Math.min(letterToColIndex(m1[1]), letterToColIndex(m2[1]));
    const c2 = Math.max(letterToColIndex(m1[1]), letterToColIndex(m2[1]));
    const r1 = Math.min(Number(m1[2]), Number(m2[2]));
    const r2 = Math.max(Number(m1[2]), Number(m2[2]));
    // Cap expansion to prevent accidental giant range highlights
    if ((c2 - c1 + 1) * (r2 - r1 + 1) > 400) continue;
    for (let r = r1; r <= r2; r += 1) {
      for (let c = c1; c <= c2; c += 1) {
        highlighted.add(`${colIndexToLetter(c)}${r}`);
      }
    }
  }
  return highlighted;
}

const numFormatter1 = new Intl.NumberFormat('en-US', {
  minimumFractionDigits: 1,
  maximumFractionDigits: 1,
});
const numFormatter0 = new Intl.NumberFormat('en-US', {
  minimumFractionDigits: 0,
  maximumFractionDigits: 0,
});

export function formatCellDisplay(cell: PreviewCell | undefined): string {
  if (!cell || cell.v === null || cell.v === undefined) return '';
  const { v, fmt } = cell;
  if (typeof v === 'boolean') return v ? 'TRUE' : 'FALSE';
  if (typeof v === 'string') return v;
  if (fmt === 'pct') {
    return `${(v * 100).toFixed(1)}%`;
  }
  if (fmt === 'currency') {
    if (v === 0) return '-';
    const abs = numFormatter1.format(Math.abs(v));
    return v < 0 ? `(${abs})` : abs;
  }
  if (fmt === 'int') {
    return Number.isInteger(v) ? numFormatter0.format(v) : v.toFixed(3);
  }
  return String(v);
}

export function formatUsdM(val: number | null | undefined): string {
  if (val === null || val === undefined) return '—';
  if (val === 0) return '$0.0M';
  const abs = numFormatter1.format(Math.abs(val));
  return val < 0 ? `($${abs}M)` : `$${abs}M`;
}

export function formatSignedUsdM(val: number | null | undefined): string {
  if (val === null || val === undefined) return '—';
  const abs = numFormatter1.format(Math.abs(val));
  if (val > 0) return `+$${abs}M`;
  if (val < 0) return `-$${abs}M`;
  return '$0.0M';
}

export function formatPctFromRatio(val: number | null | undefined): string {
  if (val === null || val === undefined) return '—';
  return `${(val * 100).toFixed(1)}%`;
}

export function formatSignedPct(val: number | null | undefined): string {
  if (val === null || val === undefined) return '—';
  const sign = val > 0 ? '+' : '';
  return `${sign}${val.toFixed(2)}%`;
}

export function isNumericFmt(fmt: CellFmt): boolean {
  return fmt === 'currency' || fmt === 'pct' || fmt === 'int';
}
