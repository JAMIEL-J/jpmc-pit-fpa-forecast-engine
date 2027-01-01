"""Export per-bank Excel workbooks (formulas + LibreOffice cached values) to preview JSON."""

from __future__ import annotations

import argparse
import json
import math
import re
import sys
from datetime import date, datetime, timezone
from pathlib import Path

import openpyxl
from openpyxl.utils import column_index_from_string, get_column_letter

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from src.model_engine import ENTITIES

OUTPUT_DIR = Path(__file__).resolve().parent.parent / "output"
PREVIEW_DIR = Path(__file__).resolve().parent.parent / "web" / "public" / "data" / "preview"

_STR_LITERAL_RE = re.compile(r'"[^"]*"')
_CELL_REF_RE = re.compile(
    r"(?:(?:'([^']+)'|([A-Za-z0-9_]+))!)?"
    r"\$?([A-Z]{1,3})\$?(\d+)"
    r"(?::\$?([A-Z]{1,3})\$?(\d+))?"
    r"(?![A-Za-z0-9_(])"
)


def parse_formula_refs(formula: str | None) -> list[str]:
    """Extract deduplicated precedent cell/range references from an Excel formula."""
    if not formula or not isinstance(formula, str) or not formula.startswith("="):
        return []
    cleaned = _STR_LITERAL_RE.sub("", formula[1:])
    refs: list[str] = []
    seen: set[str] = set()
    for match in _CELL_REF_RE.finditer(cleaned):
        q_sheet, u_sheet, c1, r1, c2, r2 = match.groups()
        sheet = q_sheet or u_sheet
        ref = f"{c1}{r1}:{c2}{r2}" if c2 and r2 else f"{c1}{r1}"
        full = f"{sheet}!{ref}" if sheet else ref
        if full not in seen:
            seen.add(full)
            refs.append(full)
    return refs


def _sanitize_value(val: object) -> str | int | float | bool | None:
    """Convert openpyxl cell values into strict JSON-safe primitives (no NaN/Inf)."""
    if val is None:
        return None
    if isinstance(val, bool):
        return val
    if isinstance(val, int):
        return val
    if isinstance(val, float):
        if math.isnan(val) or math.isinf(val):
            return None
        return round(val, 6)
    if isinstance(val, datetime):
        return val.strftime("%Y-%m-%d")
    if isinstance(val, date):
        return val.isoformat()
    return str(val)


_RANGE_REF_RE = re.compile(
    r"^(?:(?:'([^']+)'|([A-Za-z0-9_]+))!)?"
    r"\$?([A-Z]{1,3})\$?(\d+)"
    r"(?::\$?([A-Z]{1,3})\$?(\d+))?$"
)


def _resolve_range_values(wb_v: openpyxl.Workbook, default_sheet: str, ref: str | None) -> list[object]:
    """Read cached values from an Excel sheet/range reference into a flat list."""
    if not ref:
        return []
    m = _RANGE_REF_RE.match(ref.strip())
    if not m:
        return []
    q_sheet, u_sheet, c1, r1, c2, r2 = m.groups()
    sname = q_sheet or u_sheet or default_sheet
    if sname not in wb_v.sheetnames:
        return []
    ws = wb_v[sname]
    col_start = column_index_from_string(c1)
    row_start = int(r1)
    col_end = column_index_from_string(c2) if c2 else col_start
    row_end = int(r2) if r2 else row_start
    vals: list[object] = []
    for r in range(row_start, row_end + 1):
        for c in range(col_start, col_end + 1):
            vals.append(_sanitize_value(ws.cell(row=r, column=c).value))
    return vals


def _extract_chart_title(chart: object) -> str:
    """Extract plain text title from an openpyxl chart object if present."""
    title_obj = getattr(chart, "title", None)
    if title_obj is None:
        return ""
    tx = getattr(title_obj, "tx", None)
    rich = getattr(tx, "rich", None) if tx is not None else None
    if rich is not None:
        parts: list[str] = []
        for para in getattr(rich, "p", None) or []:
            for run in getattr(para, "r", None) or []:
                t = getattr(run, "t", None)
                if t:
                    parts.append(str(t))
        return "".join(parts).strip()
    str_ref = getattr(tx, "strRef", None) if tx is not None else None
    if str_ref is not None and getattr(str_ref, "f", None):
        return str(str_ref.f)
    return ""


def _extract_sheet_charts(ws_f: openpyxl.worksheet.worksheet.Worksheet, wb_v: openpyxl.Workbook, sname: str) -> list[dict[str, object]]:
    """Extract lightweight chart descriptors + cached series values from ws._charts."""
    out: list[dict[str, object]] = []
    for ch in getattr(ws_f, "_charts", None) or []:
        cls_name = type(ch).__name__
        ch_type_attr = getattr(ch, "type", None)
        if "Line" in cls_name:
            ctype = "line"
        elif ch_type_attr == "bar":
            ctype = "bar"
        else:
            ctype = "column"

        title = _extract_chart_title(ch)
        categories: list[str] = []
        series_list: list[dict[str, object]] = []
        for idx, s in enumerate(getattr(ch, "series", None) or []):
            if not categories:
                cat_obj = getattr(s, "cat", None)
                cat_ref = (
                    getattr(cat_obj, "strRef", None)
                    or getattr(cat_obj, "numRef", None)
                ) if cat_obj is not None else None
                if cat_ref is not None and getattr(cat_ref, "f", None):
                    categories = [
                        "" if v is None else str(v)
                        for v in _resolve_range_values(wb_v, sname, cat_ref.f)
                    ]

            tx_obj = getattr(s, "tx", None)
            s_name = getattr(tx_obj, "v", None) if tx_obj is not None else None
            if not s_name and tx_obj is not None:
                tx_ref = getattr(tx_obj, "strRef", None)
                if tx_ref is not None and getattr(tx_ref, "f", None):
                    resolved_tx = _resolve_range_values(wb_v, sname, tx_ref.f)
                    s_name = str(resolved_tx[0]) if resolved_tx and resolved_tx[0] is not None else None
            if not s_name:
                s_name = f"Series {idx + 1}"

            val_obj = getattr(s, "val", None)
            val_ref = getattr(val_obj, "numRef", None) if val_obj is not None else None
            raw_vals = _resolve_range_values(wb_v, sname, val_ref.f) if (val_ref is not None and getattr(val_ref, "f", None)) else []
            num_vals = [float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else None for v in raw_vals]

            series_list.append({"name": s_name, "values": num_vals})

        if series_list:
            out.append({
                "title": title,
                "type": ctype,
                "categories": categories,
                "series": series_list,
            })
    return out


def _infer_fmt(num_fmt: str | None, value: object) -> str:
    """Map an Excel number_format string into a compact preview hint."""
    if value is None or isinstance(value, (str, bool)):
        return "text"
    fmt = (num_fmt or "").strip()
    if "%" in fmt:
        return "pct"
    if "#" in fmt or "," in fmt or ".0" in fmt:
        return "currency"
    if isinstance(value, (int, float)):
        return "int"
    return "text"


def export_workbook_preview(
    entity_id: str,
    xlsx_path: Path | None = None,
    out_dir: Path = PREVIEW_DIR,
) -> Path:
    """Export one entity's workbook formulas, cached values, and precedents to JSON."""
    wb_path = xlsx_path or (OUTPUT_DIR / f"{entity_id}_FY25_FY26_FPA_Model.xlsx")
    if not wb_path.exists():
        raise FileNotFoundError(f"Workbook not found: {wb_path}")

    wb_f = openpyxl.load_workbook(wb_path, data_only=False)
    wb_v = openpyxl.load_workbook(wb_path, data_only=True)

    sheet_names = list(wb_f.sheetnames)
    sheets_payload: dict[str, dict[str, object]] = {}

    for sname in sheet_names:
        ws_f = wb_f[sname]
        ws_v = wb_v[sname]

        max_row = ws_f.max_row or 1
        max_col = ws_f.max_column or 1

        col_widths: dict[str, float] = {}
        for c_idx in range(1, max_col + 1):
            cl = get_column_letter(c_idx)
            dim = ws_f.column_dimensions.get(cl)
            w = float(dim.width) if (dim is not None and dim.width is not None) else 12.0
            col_widths[cl] = round(w, 1)

        cells: dict[str, dict[str, object]] = {}
        for r_idx in range(1, max_row + 1):
            for c_idx in range(1, max_col + 1):
                cf = ws_f.cell(row=r_idx, column=c_idx)
                cv = ws_v.cell(row=r_idx, column=c_idx)
                raw_f = cf.value
                is_formula = isinstance(raw_f, str) and raw_f.startswith("=")
                f_str = raw_f if is_formula else None
                v_clean = _sanitize_value(cv.value if is_formula else raw_f)

                if v_clean is None and f_str is None:
                    continue

                coord = f"{get_column_letter(c_idx)}{r_idx}"
                cells[coord] = {
                    "v": v_clean,
                    "f": f_str,
                    "fmt": _infer_fmt(cf.number_format, v_clean),
                    "refs": parse_formula_refs(f_str),
                }

        sheets_payload[sname] = {
            "max_row": max_row,
            "max_col": max_col,
            "col_widths": col_widths,
            "cells": cells,
            "charts": _extract_sheet_charts(ws_f, wb_v, sname),
        }

    wb_f.close()
    wb_v.close()

    payload = {
        "entity_id": entity_id,
        "workbook_filename": wb_path.name,
        "generated_at_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "sheets": sheet_names,
        "data": sheets_payload,
    }

    out_dir.mkdir(parents=True, exist_ok=True)
    out_file = out_dir / f"{entity_id}.json"
    out_file.write_text(json.dumps(payload, separators=(",", ":"), allow_nan=False) + "\n", encoding="utf-8")
    return out_file


ALL_PREVIEW_ENTITIES = (*ENTITIES, "HSBC", "STAN", "BCS", "NWG", "LYG")


def export_previews(entities: list[str] | tuple[str, ...] = ALL_PREVIEW_ENTITIES) -> dict[str, int]:
    """Export preview JSON files for multiple entities and return byte sizes."""
    stats: dict[str, int] = {}
    for eid in entities:
        out_file = export_workbook_preview(eid)
        stats[eid] = out_file.stat().st_size
    return stats


def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Export Excel preview JSONs for web dashboard.")
    parser.add_argument(
        "--entity",
        choices=(*ALL_PREVIEW_ENTITIES, "ALL"),
        default="ALL",
        help="Target entity preview to export (default: ALL).",
    )
    return parser.parse_args(argv)


if __name__ == "__main__":
    args = _parse_args()
    targets = list(ALL_PREVIEW_ENTITIES) if args.entity == "ALL" else [args.entity]
    stats = export_previews(targets)
    print(f"Exported Excel preview JSONs to {PREVIEW_DIR}:")
    for eid, size_b in stats.items():
        print(f"  {eid}.json: {size_b:,} bytes")
