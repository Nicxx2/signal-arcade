"""Descriptive current-season arithmetic. Never an input to risk, execution or learning."""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
from typing import Any

from ..models import FillReceipt, PortfolioSnapshot, Side
from .economics import LEGACY_MODEL, MODEL

_COMPONENTS = ("lp_fee", "creator_fee", "protocol_fee")


def _components(fill: FillReceipt) -> dict[str, int] | None:
    recipe = fill.execution_fee_provenance or {}
    legs = recipe.get("legs")
    if (
        fill.execution_model_version != MODEL
        or type(recipe.get("version")) is not int
        or recipe["version"] != 2
        or not isinstance(legs, list)
        or not 1 <= len(legs) <= 2
    ):
        return None
    totals = dict.fromkeys(_COMPONENTS, 0)
    for leg in legs:
        if not isinstance(leg, dict):
            return None
        for key in _COMPONENTS:
            amount = leg.get(key)
            if type(amount) is not int or amount < 0:
                return None
            totals[key] += amount
    return totals if sum(totals.values()) == fill.protocol_fee_lamports else None


@dataclass(slots=True)
class ReceiptTotals:
    """Fold each immutable fill once in commit order during the existing Results read."""

    models: dict[str, Counter[str]] = field(default_factory=dict)
    cash_change: int = 0
    closed_gross: int = 0
    closed_fees: int = 0
    streak: int = 0
    longest: int = 0
    losses: int = 0
    gains: int = 0
    buys: int = 0
    sells: int = 0
    issues: int = 0

    def observe(self, fill: FillReceipt, currency: str, decimals: int) -> None:
        model = fill.execution_model_version
        key = model if model in {MODEL, LEGACY_MODEL} else "unknown"
        if key not in self.models:
            self.models[key] = Counter()
        group = self.models[key]
        group["fills"] += 1
        if fill.account_currency != currency or fill.account_decimals != decimals:
            self.issues += 1
            return
        sign = -1 if fill.side == Side.BUY else 1
        self.buys += int(sign < 0)
        self.sells += int(sign > 0)
        self.cash_change += sign * fill.account_net_minor
        fees = fill.account_protocol_fee_minor + fill.account_network_fee_minor
        if sign * (fill.account_gross_minor - fill.account_net_minor) != fees:
            self.issues += 1
        group["cash_change_minor"] += sign * fill.account_net_minor
        group["venue_fees_minor"] += fill.account_protocol_fee_minor
        group["network_including_priority_minor"] += fill.account_network_fee_minor
        group["network_including_priority_lamports"] += fill.network_fee_lamports
        group["venue_fees_lamports"] += fill.protocol_fee_lamports
        group["latency_ms_sum"] += fill.latency_ms
        group["impact_ppm_sum"] += round(fill.price_impact_fraction * 1_000_000)
        split = _components(fill)
        if split is None:
            group["unsplit_fills"] += 1
            group["unsplit_lamports"] += fill.protocol_fee_lamports
        else:
            for component, amount in split.items():
                group[component + "_lamports"] += amount

    def close(self, buy: FillReceipt | None, sell: FillReceipt, valid: bool) -> None:
        if (
            buy is None
            or not valid
            or buy.side != Side.BUY
            or buy.mint != sell.mint
            or buy.token_units != sell.token_units
            or buy.account_currency != sell.account_currency
            or buy.account_decimals != sell.account_decimals
            or (sell.position_opened_at is not None and sell.position_opened_at != buy.filled_at)
        ):
            self.issues += 1
            return
        pnl = sell.account_net_minor - buy.account_net_minor
        self.closed_gross += sell.account_gross_minor - buy.account_gross_minor
        self.closed_fees += (
            sell.account_network_fee_minor
            + sell.account_protocol_fee_minor
            + buy.account_network_fee_minor
            + buy.account_protocol_fee_minor
        )
        self.gains += max(0, pnl)
        self.losses += min(0, pnl)
        self.streak = self.streak + 1 if pnl < 0 else 0
        self.longest = max(self.longest, self.streak)

    def report(self, portfolio: PortfolioSnapshot) -> dict[str, Any]:
        starting = portfolio.starting_lamports
        net = portfolio.equity_lamports - starting
        realized = portfolio.realized_pnl_lamports
        cash_gap = portfolio.cash_lamports - starting - self.cash_change
        exposure = sum(p.entry_cost_lamports for p in portfolio.positions)
        excluded = sum(
            p.entry_cost_lamports for p in portfolio.positions if not p.mark_is_executable
        )
        marked = portfolio.invested_value_lamports - (exposure - excluded)
        reconciled = (
            not self.issues
            and not cash_gap
            and self.buys == self.sells + len(portfolio.positions)
            and self.gains + self.losses == realized == self.closed_gross - self.closed_fees
            and portfolio.unrealized_pnl_lamports == marked - excluded
            and net == realized + marked - excluded
        )
        return {
            "state": "reconciled" if reconciled else "unreconciled",
            "quote_currency": portfolio.quote_currency.value,
            "quote_decimals": portfolio.quote_decimals,
            "starting_minor": starting,
            "cash_minor": portfolio.cash_lamports,
            "cash_difference_minor": cash_gap,
            "receipt_issues": self.issues,
            "realized_difference_minor": realized - self.gains - self.losses,
            "equity_difference_minor": net - realized - marked + excluded,
            "equity_minor": portfolio.equity_lamports,
            "peak_minor": portfolio.peak_equity_lamports,
            "drawdown_minor": portfolio.peak_equity_lamports - portfolio.equity_lamports,
            "net_minor": net,
            "realized_minor": realized,
            "closed_gross_minor": self.closed_gross if reconciled else None,
            "closed_fees_minor": self.closed_fees if reconciled else None,
            "gains_minor": self.gains if reconciled else None,
            "losses_minor": self.losses if reconciled else None,
            "open_cost_minor": exposure,
            "executable_inventory_minor": portfolio.invested_value_lamports,
            "marked_change_minor": marked,
            "unavailable_marks": portfolio.excluded_position_count,
            "excluded_cost_minor": excluded,
            "last_excluded_marks_minor": portfolio.excluded_invested_value_lamports,
            "stale_marks": portfolio.stale_position_count,
            "blocked_marks": portfolio.route_blocked_position_count,
            "current_losing_streak": self.streak if reconciled else None,
            "longest_losing_streak": self.longest if reconciled else None,
            "by_model": {name: dict(values) for name, values in self.models.items()},
        }
