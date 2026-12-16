"""Native Pump quotes. See docs/PUMP_COMPATIBILITY.md for the pinned contracts.

Amounts are lamports and base units. Fees are ordered LP, protocol, creator.
Only the descriptive impact fraction uses floating point.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from time import perf_counter_ns, thread_time_ns
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from ..intelligence.features import NATIVE_SOL_MINT, WRAPPED_SOL_MINT, TokenState
from ..intelligence.reserve_refresh import route_identity
from ..investigation import Investigation
from ..models import Side
from ..providers.pump import PUMP_AMM_PROGRAM, PUMP_PROGRAM, U64_MAX, pool_reserves
from .curve_math import CurveQuote, ceil_div, quote_buy, quote_sell

MODEL = "pump-native-v2"
LEGACY_MODEL = "constant-product-v1"
Unsigned = Annotated[int, Field(ge=0, le=U64_MAX)]
Rate = Annotated[int, Field(ge=0, le=10_000)]


class ObservationUnavailable(ValueError):
    """Missing proof can recover before an existing order's expiry."""


def trade_budget(sol: float, multiplier: float = 1.0) -> int:
    """Truncate the selected decimal SOL amount once, at the base-unit boundary."""
    return int(Decimal(str(sol)) * Decimal(str(multiplier)) * 1_000_000_000)


def _amount(value: int) -> int:
    if type(value) is not int or not 0 <= value <= U64_MAX:
        raise ValueError("amount outside u64")
    return value


class Terms(BaseModel):
    """Side-independent inputs frozen alongside the original reserve snapshot."""

    model_config = ConfigDict(frozen=True, strict=True, extra="forbid")
    source: Literal["observed_event", "verified_accounts"]
    creator_rate: Literal["observed", "configured", "schedule", "absent"]
    lp: Rate
    protocol: Rate
    creator: Rate
    buyback: Rate | None = None
    raw_quote: Unsigned | None = None
    adjustment: int | None = None
    pending_protocol: Unsigned | None = None
    pending_creator: Unsigned | None = None
    curve_balance: Unsigned | None = None
    migration_fee: Unsigned | None = None
    mayhem: bool | None = None
    cashback: bool | None = None
    buys_disabled: bool = False
    creation: Literal["historical", "later_slot", "zero_rate", "not_applicable"]

    @property
    def total(self) -> int:
        return self.lp + self.protocol + self.creator

    def fees(self, volume: int) -> tuple[int, int, int]:
        return (
            ceil_div(volume * self.lp, 10_000),
            ceil_div(volume * self.protocol, 10_000),
            ceil_div(volume * self.creator, 10_000),
        )


@dataclass(frozen=True, slots=True)
class Leg:
    units: int
    quote: int
    fees: tuple[int, int, int]

    @property
    def cost(self) -> int:
        return self.quote + sum(self.fees)


@dataclass(frozen=True, slots=True)
class NativeQuote(CurveQuote):
    terms: Terms
    legs: tuple[Leg, ...]
    unspent: int

    def recipe(self) -> dict[str, Any]:
        return {
            "version": 2,
            "terms": self.terms.model_dump(),
            "unspent": self.unspent,
            "legs": [
                {
                    "units": leg.units,
                    "quote": leg.quote,
                    "lp_fee": leg.fees[0],
                    "protocol_fee": leg.fees[1],
                    "creator_fee": leg.fees[2],
                    # Distribution within the protocol charge, never a fourth fee.
                    "buyback": (
                        leg.fees[1] * self.terms.buyback // 10_000
                        if self.terms.buyback is not None
                        else None
                    ),
                }
                for leg in self.legs
            ],
        }


def _exact_input(budget: int, base: int, quote: int, terms: Terms, *, swap: bool) -> Leg:
    initial = budget * 10_000 // (10_000 + terms.total)
    fees = terms.fees(initial)
    net = min(initial, budget - sum(fees))
    if net <= 1:
        return Leg(0, 0, (0, 0, 0))
    # AMM exact_quote_in_fees retains the original split. Pump computes its
    # actual debit on the reduced net, including on the synthetic second leg.
    units = (net - 1) * base // (quote + net - 1)
    return Leg(units, net, fees if swap else terms.fees(net))


def _exact_output(units: int, base: int, quote: int, terms: Terms, *, swap: bool) -> Leg:
    if not 0 < units < base:
        raise ValueError("buy exhausts pricing reserves")
    numerator = quote * units
    denominator = base - units
    # Even on exact divisibility Pump adds one. PumpSwap uses a ceiling.
    net = ceil_div(numerator, denominator) if swap else numerator // denominator + 1
    return Leg(units, _amount(net), terms.fees(net))


@dataclass(frozen=True, slots=True)
class Market:
    venue: str
    base: int
    quote: int
    inventory: int
    cover: int
    terms: Terms
    swap_buy_blocked: bool = False
    swap_sell_blocked: bool = False

    @property
    def swap(self) -> bool:
        return self.venue == "pump_swap"

    def __post_init__(self) -> None:
        t = self.terms
        if self.venue not in {"pump_curve", "pump_swap"} or t.total >= 10_000:
            raise ValueError("unsupported venue or fees")
        if not _amount(self.base) or not _amount(self.quote):
            raise ValueError("empty pricing reserves")
        if _amount(self.inventory) > self.base or _amount(self.cover) > self.quote:
            raise ValueError("contradictory real reserves")
        if (t.source == "observed_event") != (t.creator_rate == "observed"):
            raise ValueError("contradictory fee provenance")
        if (t.creator_rate == "absent" and t.creator) or (
            t.creator_rate == "configured" and not t.creator
        ):
            raise ValueError("inconsistent creator rate")
        if self.swap:
            if self.inventory != self.base or t.creation != "not_applicable":
                raise ValueError("invalid pool inventory or tax")
            if t.curve_balance is not None or t.migration_fee is not None:
                raise ValueError("unexpected curve balances")
            if not t.raw_quote or t.adjustment is None:
                raise ValueError("missing pool balances")
            if t.source == "verified_accounts":
                if t.pending_protocol is None or t.pending_creator is None:
                    raise ValueError("unknown pending fees")
                if pool_reserves(
                    t.raw_quote, t.adjustment, t.pending_protocol, t.pending_creator
                ) != (self.quote, self.cover):
                    raise ValueError("pool balances disagree")
            elif (
                t.adjustment > 0
                or t.raw_quote + t.adjustment != self.quote
                or self.cover != self.quote
            ):
                raise ValueError("unknown event cover")
        elif t.raw_quote is not None or t.adjustment is not None:
            raise ValueError("unexpected pool balances")
        elif t.lp or t.creation == "not_applicable" or not self.inventory:
            raise ValueError("invalid or completed curve")
        elif t.curve_balance is not None and t.curve_balance < self.inventory:
            raise ValueError("insufficient curve inventory")

    def buy(
        self,
        budget: int,
        network: int,
        *,
        exact_units: int | None = None,
        minimum: int = 0,
        partial: bool = False,
    ) -> NativeQuote:
        """Exact input by default. Partial completion requires explicit consent."""
        t = self.terms
        _amount(minimum)
        if (
            not _amount(budget)
            or t.buys_disabled
            or (self.swap and self.swap_buy_blocked)
            or not self.inventory
        ):
            raise ValueError("buy unavailable")
        if exact_units is None:
            first = _exact_input(budget, self.base, self.quote, t, swap=self.swap)
            target = first.units
        else:
            target = _amount(exact_units)
            first = _exact_output(
                min(target, self.inventory), self.base, self.quote, t, swap=self.swap
            )
        if not target:
            raise ValueError("quote produced no token output")
        if target > self.inventory:
            first = _exact_output(self.inventory, self.base, self.quote, t, swap=False)
        if first.cost > budget:
            raise ValueError("buy exceeds budget")
        _amount(self.quote + first.quote + first.fees[0])
        _amount(self.cover + first.quote + first.fees[0])
        if self.swap and t.raw_quote is not None:
            _amount(t.raw_quote + first.cost - self._buyback(first))
        legs: tuple[Leg, ...] = (first,)
        if target > self.inventory:
            if t.mayhem or t.cashback:
                if not partial:
                    raise ValueError("partial fill not authorised")
            else:
                extra = self._migration_leg(first, budget, exact_units)
                if extra is not None:
                    if self.swap_buy_blocked:
                        raise ObservationUnavailable("pool_buys_disabled")
                    legs += (extra,)
        tokens = _amount(sum(leg.units for leg in legs))
        net = sum(leg.quote for leg in legs)
        cost = sum(leg.cost for leg in legs)
        if tokens < minimum or cost > budget:
            raise ValueError("buy outside order limits")
        self._check_accruals(legs)
        return NativeQuote(
            tokens,
            net,
            cost - net,
            _amount(network),
            _amount(cost + network),
            min(1.0, max(0.0, net * self.base / (tokens * self.quote) - 1)),
            t,
            legs,
            budget - cost,
        )

    def _migration_leg(self, first: Leg, budget: int, exact_units: int | None) -> Leg | None:
        t = self.terms
        if (
            t.source != "verified_accounts"
            or t.mayhem is not False
            or t.cashback is not False
            or t.curve_balance is None
            or t.migration_fee is None
        ):
            raise ObservationUnavailable("migration evidence unavailable")
        base = t.curve_balance - first.units
        quote = self.cover + first.quote - t.migration_fee
        if base <= 0 or quote <= 0:
            raise ValueError("empty migration reserves")
        if exact_units is not None:
            leg = _exact_output(exact_units - first.units, base, quote, t, swap=True)
        else:
            leg = _exact_input(budget - first.cost, base, quote, t, swap=False)
        if not leg.units:
            return None
        _amount(quote + leg.quote)
        _amount(self.cover + first.quote + leg.quote)
        return leg

    def _buyback(self, leg: Leg) -> int:
        return leg.fees[1] * (self.terms.buyback or 0) // 10_000

    def _check_accruals(self, legs: tuple[Leg, ...]) -> None:
        t = self.terms
        if not self.swap and t.cashback:
            return  # v2 curve fees paid immediately
        if t.pending_creator is not None:
            _amount(t.pending_creator + sum(leg.fees[2] for leg in legs))
        if t.pending_protocol is not None:
            _amount(t.pending_protocol + sum(leg.fees[1] - self._buyback(leg) for leg in legs))

    def sell(self, units: int, network: int, *, minimum: int = 0) -> NativeQuote:
        if self.swap and self.swap_sell_blocked:
            raise ObservationUnavailable("pool_sells_disabled")
        _amount(minimum)
        _amount(self.base + _amount(units))
        t = self.terms
        gross = units * self.quote // (self.base + units)
        if not gross:
            raise ValueError("quote produced no SOL output")
        leg = Leg(units, gross, t.fees(gross))
        if gross - leg.fees[0] > self.cover:
            raise ValueError("sell output exceeds real quote reserves")
        proceeds = gross - sum(leg.fees)
        if proceeds <= _amount(network):
            # Also the stored reason used by fitted coverage to identify fee losses.
            raise ValueError("fees exceed sell proceeds")
        if proceeds < minimum:
            raise ValueError("sell below minimum output")
        self._check_accruals((leg,))
        return NativeQuote(
            units,
            gross,
            sum(leg.fees),
            network,
            proceeds - network,
            max(0.0, 1 - gross * self.base / (units * self.quote)),
            t,
            (leg,),
            0,
        )


def native_market(state: TokenState) -> Market:
    """Bind the rate source, account balances and route from one observation."""
    swap = state.venue == "pump_swap"
    rates = state.reserve_fee_components
    if (
        state.reserve_blocker
        or not _amount(state.last_reserve_slot)
        or state.real_quote_reserves is None
        or not state.last_reserve_at
        or state.last_reserve_slot < state.last_slot
        or rates is None
        or len(rates) != 3
        or any(type(rate) is not int for rate in rates)
        or rates[0] != state.reserve_lp_fee_bps
        or sum(rates) != state.fee_bps
        or (swap and (not state.route_verified or state.quote_mint != WRAPPED_SOL_MINT))
        or (
            not swap
            and (state.complete or state.quote_mint not in {NATIVE_SOL_MINT, WRAPPED_SOL_MINT})
        )
    ):
        raise ObservationUnavailable("incomplete protocol observation")
    audit = state.reserve_audit
    lp, protocol, creator = rates
    if audit is not None:
        if (
            "creator_rate" not in audit
            or audit.get("commitment") != "confirmed"
            or audit.get("economic_state") != "reserves_present"
            or audit.get("slot") != state.last_reserve_slot
            or audit.get("observed_at") != state.last_reserve_at.isoformat()
            or audit.get("fee_components_bps") != list(rates)
            or audit.get("creator") != state.creator
            or audit.get("route_identity") != list(route_identity(state))
            or any(
                audit.get(k) != getattr(state, k)
                for k in (
                    "virtual_token_reserves",
                    "virtual_quote_reserves",
                    "real_token_reserves",
                    "real_quote_reserves",
                )
            )
        ):
            raise ObservationUnavailable("inconsistent reserve proof")
        terms = Terms(
            source="verified_accounts",
            creator_rate=audit["creator_rate"],
            lp=lp,
            protocol=protocol,
            creator=creator,
            buyback=audit.get("buyback_bps"),
            raw_quote=audit.get("raw_quote_vault"),
            adjustment=audit.get("signed_adjustment"),
            pending_protocol=audit.get("protocol_fees", 0),
            pending_creator=audit.get("creator_fees" if swap else "creator_fee", 0),
            mayhem=audit.get("is_mayhem_mode"),
            cashback=audit.get("is_cashback_coin"),
            buys_disabled=audit.get("buys_disabled", False),
            curve_balance=audit.get("curve_balance"),
            migration_fee=audit.get("migration_fee"),
            creation=audit.get("creation", "not_applicable"),
        )
    else:
        expected = PUMP_AMM_PROGRAM if swap else PUMP_PROGRAM
        if state.reserve_source != f"solana:{expected}":
            raise ObservationUnavailable("missing protocol fee source")
        raw = state.event_raw_quote
        terms = Terms(
            source="observed_event",
            creator_rate="observed",
            lp=lp,
            protocol=protocol,
            creator=creator,
            raw_quote=raw,
            adjustment=state.virtual_quote_reserves - raw if raw is not None else None,
            creation="not_applicable"
            if swap
            else (
                "later_slot"
                if state.first_curve_slot and state.last_reserve_slot > state.first_curve_slot
                else "historical"
            ),
        )
    return Market(
        state.venue,
        state.virtual_token_reserves,
        state.virtual_quote_reserves,
        state.real_token_reserves,
        state.real_quote_reserves,
        terms,
        swap_buy_blocked=bool(
            state.swap_permissions
            and state.swap_permissions.blocked(Side.BUY, state.last_reserve_slot)
        ),
        swap_sell_blocked=state.swap_blocked(Side.SELL),
    )


def completed_curve(state: TokenState, quote: CurveQuote) -> bool:
    return (
        isinstance(quote, NativeQuote)
        and state.venue == "pump_curve"
        and quote.token_units >= state.real_token_reserves
    )


def quote_state(
    state: TokenState,
    side: Side,
    amount: int,
    fee_bps: int,
    network: int,
    *,
    now: datetime,
    stale_after: float,
    requires_pool: bool = False,
    monitor: Investigation | None = None,
    consumer: str = "other",
) -> CurveQuote:
    """Common pricing boundary for paper, valuation, trials and AI outcomes."""
    if monitor is None:
        return _quote_state(
            state,
            side,
            amount,
            fee_bps,
            network,
            now=now,
            stale_after=stale_after,
            requires_pool=requires_pool,
        )
    started, cpu = perf_counter_ns(), thread_time_ns()
    error = None
    try:
        return _quote_state(
            state,
            side,
            amount,
            fee_bps,
            network,
            now=now,
            stale_after=stale_after,
            requires_pool=requires_pool,
        )
    except Exception as exc:
        error = exc
        raise
    finally:
        monitor.quote(
            consumer,
            state,
            side,
            amount,
            network,
            now,
            stale_after,
            perf_counter_ns() - started,
            thread_time_ns() - cpu,
            error,
        )


def _quote_state(
    state: TokenState,
    side: Side,
    amount: int,
    fee_bps: int,
    network: int,
    *,
    now: datetime,
    stale_after: float,
    requires_pool: bool = False,
) -> CurveQuote:
    if state.swap_blocked(side):
        raise ObservationUnavailable(
            "buy unavailable: pool_buys_disabled" if side == Side.BUY else "pool_sells_disabled"
        )
    if state.reserve_blocker:
        raise ObservationUnavailable(state.reserve_blocker)
    if requires_pool and (
        state.venue != "pump_swap" or not state.route_verified or not state.protocol_observation
    ):
        raise ObservationUnavailable("migration_route_unconfirmed")
    if (
        state.protocol_observation
        or state.reserve_audit is not None
        or state.reserve_source
        in {
            f"solana:{PUMP_PROGRAM}",
            f"solana:{PUMP_AMM_PROGRAM}",
        }
    ):
        if (
            not state.last_reserve_at
            or not 0 <= (now - state.last_reserve_at).total_seconds() <= stale_after
        ):
            raise ObservationUnavailable("stale or future protocol observation")
        market = native_market(state)
        return market.buy(amount, network) if side == Side.BUY else market.sell(amount, network)
    # Demo and non-chain integrations have no Pump instruction or account proof.
    if side == Side.BUY:
        return quote_buy(
            virtual_token_reserves=state.virtual_token_reserves,
            virtual_sol_reserves=state.virtual_quote_reserves,
            real_token_reserves=state.real_token_reserves,
            wallet_trade_budget_lamports=amount,
            fee_bps=fee_bps,
            network_fee_lamports=network,
        )
    return quote_sell(
        virtual_token_reserves=state.virtual_token_reserves,
        virtual_sol_reserves=state.virtual_quote_reserves,
        token_units=amount,
        fee_bps=fee_bps,
        network_fee_lamports=network,
        real_quote_reserves=state.real_quote_reserves,
        fee_components=state.reserve_fee_components,
        lp_fee_bps=state.reserve_lp_fee_bps,
    )
