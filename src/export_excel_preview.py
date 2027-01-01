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
from openpyxl.utils import get_column_letter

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


ALL_PREVIEW_ENTITIES = (*ENTITIES, "HSBC", "STAN")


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
