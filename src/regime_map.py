"""Cross-regime accounting normalization and comparability warnings (US GAAP CECL vs. IFRS 9)."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class RegimeSpec:
    """Metadata describing an accounting and credit-loss regime."""

    accounting_std: str
    credit_framework: str
    credit_metric_label: str
    provisioning_basis: str


REGIME_SPECS: dict[str, RegimeSpec] = {
    "US_GAAP": RegimeSpec(
        accounting_std="US_GAAP",
        credit_framework="CECL (ASC 326)",
        credit_metric_label="PCL (Provision for Credit Losses)",
        provisioning_basis="Lifetime expected credit loss recognized upfront at origination.",
    ),
    "IFRS": RegimeSpec(
        accounting_std="IFRS",
        credit_framework="IFRS 9",
        credit_metric_label="ECL_TOTAL (Stage 1 + Stage 2 + Stage 3)",
        provisioning_basis="12-month ECL for Stage 1; lifetime ECL only upon significant credit deterioration (Stages 2/3).",
    ),
}


def get_regime_spec(accounting_std: str) -> RegimeSpec:
    """Return normalized metadata for US_GAAP or IFRS."""
    key = accounting_std.strip().upper()
    if key == "IFRS_9":
        key = "IFRS"
    if key not in REGIME_SPECS:
        raise KeyError(f"Unsupported accounting_std: {accounting_std!r}")
    return REGIME_SPECS[key]


def comparison_warning(
    regime_a: str, regime_b: str, fx_translation_note: str | None = None
) -> str | None:
    """Return an explicit comparability warning when mixing CECL and IFRS 9 or FX notes."""
    spec_a = get_regime_spec(regime_a)
    spec_b = get_regime_spec(regime_b)

    warnings: list[str] = []
    if spec_a.accounting_std != spec_b.accounting_std:
        warnings.append(
            f"CROSS-REGIME WARNING: Comparing {spec_a.accounting_std} ({spec_a.credit_framework}) "
            f"against {spec_b.accounting_std} ({spec_b.credit_framework}). "
            "CECL recognizes lifetime expected credit losses upfront at origination, whereas "
            "IFRS 9 recognizes 12-month ECL in Stage 1 and lifetime ECL only in Stages 2/3; "
            "credit cost ratios (PCL/NET_REV vs. ECL_TOTAL/NET_REV) are not directly apples-to-apples."
        )
    if fx_translation_note:
        warnings.append(f"FX Translation Note: {fx_translation_note}")

    return " | ".join(warnings) if warnings else None
