"""Best-effort, non-blocking auto-fetcher for HSBC, STAN, BCS, and NWG IFRS 9 IR Data Packs.

(Note: LYG auto-refreshes directly from SEC EDGAR Form 6-K via `src/ingest_lyg_sec.py`.)

Checks official IR pages for newer quarterly Excel Data Packs than recorded in
`data/ifrs/latest_sources.json`. Downloads to a temp file in `data/ifrs/raw/`,
merges newly published quarter(s) into the existing CSV history, validates all
$1.5M arithmetic ties (`REV_DIFF`, bridged `PTI_DIFF`, `NI_DIFF`), and replaces
the verified CSV + `latest_sources.json` only on full pass.

Never overwrites verified CSVs on download failure, 403, timeout, HTML change,
or tie-out failure. With `--non-blocking`, always exits 0 after logging warnings.
"""

from __future__ import annotations

import argparse
import csv
import json
import re
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urljoin

import requests

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from src.parse_gbp_ifrs import (
    _parse_bcs_condensed_bs,
    _parse_bcs_pack,
    _parse_nwg_pack,
)
from src.parse_ifrs_datapack import (
    CSV_COLUMNS,
    IFRS_DIR,
    RAW_DIR,
    TOL_M,
    _parse_hsbc_pack,
    _parse_stan_q326,
)

LATEST_SOURCES_PATH = IFRS_DIR / "latest_sources.json"
HSBC_IR_URL = "https://www.hsbc.com/investors/results-and-announcements/all-reporting"
STAN_IR_URL = "https://www.sc.com/en/investors/financial-results/"
BCS_IR_URL = "https://home.barclays/investor-relations/reports-and-events/financial-results/"
NWG_IR_URL = "https://investors.natwestgroup.com/results-centre"

BROWSER_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
}

_HSBC_LINK_RE = re.compile(
    r"""href=["']([^"']*data-pack-excel(?:-file)?\.xlsx[^"']*)["']""",
    re.IGNORECASE,
)
_STAN_LINK_RE = re.compile(
    r"""href=["']([^"']*standard-chartered-plc-[^"']*-data-pack\.xlsx[^"']*)["']""",
    re.IGNORECASE,
)
_BCS_LINK_RE = re.compile(
    r"""href=["']([^"']*ResultAnnouncements/[^"']*BPLC-Results-(?:Tables|Excel)\.xlsx[^"']*)["']""",
    re.IGNORECASE,
)
_NWG_LINK_RE = re.compile(
    r"""href=["']([^"']*nwg[^"']*financial-supplement\.xlsx[^"']*)["']""",
    re.IGNORECASE,
)


def _parse_year_quarter(url: str) -> tuple[int, int] | None:
    """Extract sortable (year, quarter) from HSBC, STAN, BCS, or NWG Data Pack URLs."""
    name = url.rsplit("/", 1)[-1].split("?")[0].lower()
    # e.g., q326-bplc-results-tables.xlsx or fy25-bplc-results-excel.xlsx
    m = re.search(r"(?:^|[-_/])q([1-4])(\d{2})(?:[-_.]|$)", name)
    if m:
        return 2000 + int(m.group(2)), int(m.group(1))
    m = re.search(r"(?:^|[-_/])fy(\d{2})(?:[-_.]|$)", name)
    if m:
        return 2000 + int(m.group(1)), 4
    m = re.search(r"(?:^|[-_/])(?:h1|hy)(\d{2})(?:[-_.]|$)", name)
    if m:
        return 2000 + int(m.group(1)), 2
    # e.g., 261027-3q-2026-data-pack-excel-file.xlsx or 4q-2025
    m = re.search(r"([1-4])q[-_]?(\d{4})", name)
    if m:
        return int(m.group(2)), int(m.group(1))
    # e.g., standard-chartered-plc-q3-2026-data-pack.xlsx
    m = re.search(r"q([1-4])[-_]?(\d{4})", name)
    if m:
        return int(m.group(2)), int(m.group(1))
    # e.g., standard-chartered-plc-full-year-2026-data-pack.xlsx
    m = re.search(r"(?:full[-_]?year|fy)[-_]?(\d{4})", name)
    if m:
        return int(m.group(1)), 4
    # e.g., hy-2026 / half-year-2026
    m = re.search(r"(?:half[-_]?year|hy|1h)[-_]?(\d{4})", name)
    if m:
        return int(m.group(1)), 2
    return None


def _extract_newest_url(html: str, base_url: str, pattern: re.Pattern[str]) -> tuple[str, tuple[int, int]] | None:
    """Find all matching Excel URLs and return the newest by parsed (year, quarter)."""
    candidates: list[tuple[tuple[int, int], str]] = []
    seen: set[str] = set()
    for raw_href in pattern.findall(html):
        full = urljoin(base_url, raw_href).split("#")[0]
        if full in seen:
            continue
        seen.add(full)
        yq = _parse_year_quarter(full)
        if yq is not None:
            candidates.append((yq, full))
    if not candidates:
        return None
    candidates.sort(key=lambda item: (item[0], item[1]))
    yq, best_url = candidates[-1]
    return best_url, yq


def _load_latest_sources() -> dict[str, dict[str, str]]:
    if not LATEST_SOURCES_PATH.exists():
        return {}
    return json.loads(LATEST_SOURCES_PATH.read_text(encoding="utf-8"))


def _save_latest_sources(sources: dict[str, dict[str, str]]) -> None:
    LATEST_SOURCES_PATH.parent.mkdir(parents=True, exist_ok=True)
    LATEST_SOURCES_PATH.write_text(json.dumps(sources, indent=2) + "\n", encoding="utf-8")


def _load_csv_map(path: Path) -> dict[tuple[str, str], dict[str, object]]:
    out: dict[tuple[str, str], dict[str, object]] = {}
    if not path.exists():
        return out
    with path.open("r", encoding="utf-8", newline="") as f:
        for row in csv.DictReader(f):
            out[(row["period_end"], row["metric_id"])] = dict(row)
    return out


def _validate_ties(entity_id: str, merged: dict[tuple[str, str], dict[str, object]]) -> str:
    """Enforce $1.5M arithmetic ties across every quarter; return max period_end."""
    by_p: dict[str, dict[str, float]] = {}
    for (p_end, mid), row in merged.items():
        by_p.setdefault(p_end, {})[mid] = float(row["value_m"])
    if not by_p:
        raise ValueError(f"[{entity_id}] No rows after merge")

    for p_end, m in sorted(by_p.items()):
        rev_diff = abs((m["NII"] + m["NIR"]) - m["NET_REV"])
        if rev_diff > TOL_M:
            raise ValueError(f"[{entity_id}] {p_end} REV_DIFF=${rev_diff:.2f}M > ${TOL_M}M")
        bridged = (
            m["NET_REV"]
            - m["NIE"]
            - m["PCL"]
            - m.get("OTHER_IMPAIRMENT", 0.0)
            + m.get("ASSOCIATES_JV", 0.0)
        )
        pti_diff = abs(bridged - m["PTI"])
        if pti_diff > TOL_M:
            raise ValueError(f"[{entity_id}] {p_end} PTI_DIFF=${pti_diff:.2f}M > ${TOL_M}M")
        ni_diff = abs((m["PTI"] - m["TAX"]) - m["NET_INC"])
        if ni_diff > TOL_M:
            raise ValueError(f"[{entity_id}] {p_end} NI_DIFF=${ni_diff:.2f}M > ${TOL_M}M")

    return max(by_p)


def _write_csv_atomic(path: Path, merged: dict[tuple[str, str], dict[str, object]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(
        "w", encoding="utf-8", newline="", dir=path.parent, suffix=".tmp", delete=False
    ) as tmp:
        tmp_path = Path(tmp.name)
        writer = csv.DictWriter(tmp, fieldnames=CSV_COLUMNS)
        writer.writeheader()
        for k in sorted(merged):
            writer.writerow({col: merged[k][col] for col in CSV_COLUMNS})
    tmp_path.replace(path)


def _check_entity(
    entity_id: str,
    ir_url: str,
    pattern: re.Pattern[str],
    csv_path: Path,
    sources: dict[str, dict[str, str]],
) -> bool:
    """Check one IFRS entity; returns True if updated, False if unchanged or skipped."""
    resp = requests.get(ir_url, headers=BROWSER_HEADERS, timeout=25)
    if resp.status_code != 200:
        print(f"[{entity_id}] WARNING: IR page returned HTTP {resp.status_code} ({ir_url}); keeping existing CSV.")
        return False

    found = _extract_newest_url(resp.text, ir_url, pattern)
    if found is None:
        print(f"[{entity_id}] WARNING: No matching Data Pack .xlsx link found on {ir_url}; keeping existing CSV.")
        return False

    newest_url, (yr, qtr) = found
    known = sources.get(entity_id, {})
    if known.get("url") == newest_url:
        print(f"[{entity_id}] Up to date ({yr} Q{qtr}, period_end={known.get('period_end', 'unknown')}).")
        return False

    # Compare against known latest URL's (year, quarter) to avoid downgrading.
    known_yq = _parse_year_quarter(known.get("url", "")) if known.get("url") else None
    if known_yq is not None and (yr, qtr) < known_yq:
        print(f"[{entity_id}] Up to date (found {yr} Q{qtr} < recorded {known_yq[0]} Q{known_yq[1]}).")
        return False

    print(f"[{entity_id}] Newer pack detected ({yr} Q{qtr}): {newest_url}")
    RAW_DIR.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=RAW_DIR, prefix=f"{entity_id.lower()}_", suffix=".xlsx", delete=False) as tf:
        tmp_xlsx = Path(tf.name)

    try:
        dl = requests.get(newest_url, headers=BROWSER_HEADERS, timeout=60)
        if dl.status_code != 200:
            print(f"[{entity_id}] WARNING: Download returned HTTP {dl.status_code}; keeping existing CSV.")
            return False
        tmp_xlsx.write_bytes(dl.content)

        today_iso = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        if entity_id == "HSBC":
            new_rows = _parse_hsbc_pack(tmp_xlsx, today_iso, newest_url)
        elif entity_id == "STAN":
            new_rows = _parse_stan_q326(tmp_xlsx)
            for r in new_rows.values():
                r["filing_date"] = today_iso
                r["source_url"] = newest_url
        elif entity_id == "BCS":
            new_rows = _parse_bcs_pack(tmp_xlsx, today_iso, newest_url)
            for k, row in _parse_bcs_condensed_bs(tmp_xlsx, today_iso, newest_url).items():
                if k not in new_rows or (k[1] == "TOTAL_ASSETS" and "Group Qrtly" in str(new_rows[k]["ecl_stage_note"])):
                    new_rows[k] = row
        elif entity_id == "NWG":
            new_rows = _parse_nwg_pack(tmp_xlsx, today_iso, newest_url)
        else:
            new_rows = {}

        if not new_rows:
            print(f"[{entity_id}] WARNING: Parsed 0 rows from {newest_url}; keeping existing CSV.")
            return False

        merged = _load_csv_map(csv_path)
        for key, row in new_rows.items():
            # Merge only newly published / updated quarters; never drop existing history.
            if key[0] > known.get("period_end", "") or key not in merged:
                merged[key] = row

        max_period = _validate_ties(entity_id, merged)
        _write_csv_atomic(csv_path, merged)
        sources[entity_id] = {"url": newest_url, "period_end": max_period}
        _save_latest_sources(sources)
        print(f"[{entity_id}] Merged & tied cleanly through {max_period} ({len(merged)} rows).")
        return True
    finally:
        if tmp_xlsx.exists():
            tmp_xlsx.unlink(missing_ok=True)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Best-effort IFRS 9 IR Data Pack auto-fetcher.")
    parser.add_argument(
        "--non-blocking",
        action="store_true",
        help="Log warnings and exit 0 on HTTP 403/timeout/layout/tie errors.",
    )
    args = parser.parse_args(argv)

    sources = _load_latest_sources()
    specs = [
        ("HSBC", HSBC_IR_URL, _HSBC_LINK_RE, IFRS_DIR / "hsbc_quarterly.csv"),
        ("STAN", STAN_IR_URL, _STAN_LINK_RE, IFRS_DIR / "stan_quarterly.csv"),
        ("BCS", BCS_IR_URL, _BCS_LINK_RE, IFRS_DIR / "bcs_quarterly.csv"),
        ("NWG", NWG_IR_URL, _NWG_LINK_RE, IFRS_DIR / "nwg_quarterly.csv"),
    ]

    had_error = False
    for entity_id, ir_url, pattern, csv_path in specs:
        try:
            _check_entity(entity_id, ir_url, pattern, csv_path, sources)
        except Exception as exc:
            had_error = True
            print(f"[{entity_id}] WARNING: Auto-fetch skipped ({type(exc).__name__}: {exc}). Existing CSV preserved.")

    return 0 if (args.non_blocking or not had_error) else 1


if __name__ == "__main__":
    raise SystemExit(main())
