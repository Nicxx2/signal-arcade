"""Pure quote replay from immutable receipts and orders; never trading authority."""

from __future__ import annotations

import json
from typing import Literal

from ..intelligence.features import NATIVE_SOL_MINT, WRAPPED_SOL_MINT
from ..models import FillReceipt, PaperOrder, Side
from .curve_math import CurveQuote, quote_buy, quote_sell
from .economics import LEGACY_MODEL, MODEL, Market, Terms


def fee_quote_replay_status(
    fill: FillReceipt, order: PaperOrder | None
) -> Literal["unavailable", "invalid_inputs", "matched", "mismatch"]:
    """Check quote arithmetic only, independently of chronology and ledger audits.

    Unknown legacy provenance is not an accounting failure. No current settings,
    market prices, database reads or inferred historical fee splits are used.
    """
    recipe = fill.execution_fee_provenance
    reserve = fill.reserve_snapshot
    if recipe is None or reserve is None or order is None:
        return "unavailable"
    if type(recipe.get("version")) is not int:
        return "unavailable"
    quote: CurveQuote
    if fill.execution_model_version == MODEL and recipe["version"] == 2:
        if (
            reserve.venue != fill.venue
            or not reserve.slot
            or reserve.observed_at.tzinfo is None
            or fill.filled_at.tzinfo is None
            or reserve.observed_at > fill.filled_at
            or reserve.real_quote_reserves is None
            or reserve.quote_mint not in {NATIVE_SOL_MINT, WRAPPED_SOL_MINT}
            or (reserve.venue == "pump_swap" and reserve.quote_mint != WRAPPED_SOL_MINT)
            or order.order_id != fill.order_id
            or order.mint != fill.mint
            or order.side != fill.side
            or (
                order.side == Side.SELL and order.requested_token_units not in (0, fill.token_units)
            )
        ):
            return "invalid_inputs"
        try:
            terms = Terms.model_validate(recipe.get("terms"))
            if terms.total != reserve.fee_bps or (
                (terms.source == "verified_accounts")
                != (reserve.source in {"solana-rpc-learning", "solana_rpc:position_watchdog"})
            ):
                return "invalid_inputs"
            market = Market(
                reserve.venue,
                reserve.virtual_token_reserves,
                reserve.virtual_quote_reserves,
                reserve.real_token_reserves,
                reserve.real_quote_reserves,
                terms,
            )
            native = (
                market.buy(order.requested_sol_lamports, fill.network_fee_lamports)
                if fill.side == Side.BUY
                else market.sell(fill.token_units, fill.network_fee_lamports)
            )
            # Strict JSON also distinguishes booleans and floats from integer amounts.
            if native.price_impact_fraction != fill.price_impact_fraction or json.dumps(
                native.recipe(), sort_keys=True
            ) != json.dumps(recipe, sort_keys=True):
                return "mismatch"
        except (ValueError, TypeError, RecursionError):
            return "invalid_inputs"
        return _compare(fill, native)
    if fill.execution_model_version != LEGACY_MODEL or recipe["version"] != 1:
        return "unavailable"
    if (
        set(recipe) != {"version", "rounding", "fee_components", "lp_fee_bps", "source"}
        or recipe["source"] not in ("observed_event", "configured_fallback")
        or order.order_id != fill.order_id
        or order.mint != fill.mint
        or order.side != fill.side
    ):
        return "invalid_inputs"
    parts = recipe["fee_components"]
    lp = recipe["lp_fee_bps"]
    if type(lp) is not int or not 0 <= lp <= 10_000:
        return "invalid_inputs"
    if parts is None:
        if recipe["rounding"] != "aggregate" or lp != 0:
            return "invalid_inputs"
    elif (
        fill.side != Side.SELL
        or recipe["rounding"] != "components"
        or not isinstance(parts, list)
        or len(parts) > 16
        or any(type(part) is not int or not 0 <= part <= 10_000 for part in parts)
    ):
        return "invalid_inputs"
    try:
        if fill.side == Side.BUY:
            quote = quote_buy(
                virtual_token_reserves=reserve.virtual_token_reserves,
                virtual_sol_reserves=reserve.virtual_quote_reserves,
                real_token_reserves=reserve.real_token_reserves,
                wallet_trade_budget_lamports=order.requested_sol_lamports,
                fee_bps=reserve.fee_bps,
                network_fee_lamports=fill.network_fee_lamports,
            )
        else:
            quote = quote_sell(
                virtual_token_reserves=reserve.virtual_token_reserves,
                virtual_sol_reserves=reserve.virtual_quote_reserves,
                real_quote_reserves=reserve.real_quote_reserves,
                token_units=fill.token_units,
                fee_bps=reserve.fee_bps,
                network_fee_lamports=fill.network_fee_lamports,
                fee_components=tuple(parts) if parts is not None else None,
                lp_fee_bps=lp,
            )
    except ValueError:
        return "invalid_inputs"
    return _compare(fill, quote)


def _compare(fill: FillReceipt, quote: CurveQuote) -> Literal["matched", "mismatch"]:
    return (
        "matched"
        if (
            quote.token_units == fill.token_units
            and quote.curve_sol_lamports == fill.gross_sol_lamports
            and quote.protocol_fee_lamports == fill.protocol_fee_lamports
            and quote.network_fee_lamports == fill.network_fee_lamports
            and quote.wallet_sol_lamports == fill.net_sol_lamports
        )
        else "mismatch"
    )
