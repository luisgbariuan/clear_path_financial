"""Formatting helpers and deterministic revision templates.

Every suggestion is built from offer facts, never invented, so it is always
correct. These templates are also the guaranteed fallback for the
LLM-drafted rewrites planned for Stage 4.
"""

from __future__ import annotations

from decimal import Decimal

from clearpath.models import CheckResult, Outcome, Range, TransactionType, Unit

TX_LABEL = {
    TransactionType.PURCHASES: "purchase",
    TransactionType.BALANCE_TRANSFERS: "balance transfer",
    TransactionType.CASH_ADVANCES: "cash advance",
}
TX_PLURAL = {
    TransactionType.PURCHASES: "purchases",
    TransactionType.BALANCE_TRANSFERS: "balance transfers",
    TransactionType.CASH_ADVANCES: "cash advances",
}


def num(d: Decimal) -> str:
    """19.99 -> '19.99', 0 -> '0', 12.0 -> '12'."""
    return f"{d.normalize():f}"


def fmt_value(lo: Decimal, hi: Decimal, unit: Unit | None) -> str:
    one = lo == hi
    if unit is Unit.PERCENT:
        return f"{num(lo)}%" if one else f"{num(lo)}%–{num(hi)}%"
    if unit is Unit.USD:
        return f"${lo:,.0f}" if one else f"${lo:,.0f}–${hi:,.0f}"
    label = (unit or "").replace("_", " ") if unit else ""
    return f"{num(lo)} {label}".strip() if one else f"{num(lo)}–{num(hi)} {label}".strip()


def fmt_range(r: Range) -> str:
    return fmt_value(r.min, r.max, r.unit)


def fmt_txs(txs) -> str:
    names = [TX_PLURAL[t] for t in txs]
    return " and ".join(names) if names else "unspecified transactions"


def follow_on_sentence(apr: Range, tx: TransactionType, variable: bool) -> str:
    kind = "variable " if variable else ""
    return f"After that, a {fmt_range(apr)} {kind}{TX_LABEL[tx]} APR applies."


def revision_request(results: list[CheckResult]) -> str:
    """One message a reviewer can copy and send to the submitter."""
    items = [r for r in results if r.outcome is not Outcome.NO_ISSUE and r.suggestion]
    if not items:
        return "No changes requested on the checks that ran."
    lines = ["Please revise this asset before resubmitting:", ""]
    for i, r in enumerate(items, 1):
        where = f' ("{r.quote}")' if r.quote else ""
        tag = "Required change" if r.outcome is Outcome.FINDING else "Information needed"
        lines.append(f"{i}. {tag}{where}: {r.suggestion}")
    return "\n".join(lines)
