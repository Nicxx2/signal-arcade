"""Integer protocol examples independent of the historical paper quote implementation.

Small synthetic amounts expose single-unit rounding. No provider, wallet, floating
point, trading identity or historical market data is needed to reproduce them.
"""

from datetime import UTC, datetime
from fractions import Fraction
from math import ceil, floor

import pump_wire as w
import pytest
from signal_arcade.models import FillReceipt, PaperOrder, Side
from signal_arcade.paper.curve_math import quote_buy, quote_sell
from signal_arcade.paper.receipt_audit import fee_quote_replay_status

BASE = 1_000_000
QUOTE = 10_000
SWAP_RATES = (4, 6, 8)
CURVE_RATES = (5, 7)


def component_fees(amount, rates):
    return tuple(ceil(Fraction(amount * rate, 10_000)) for rate in rates)


def exact_input(budget, rates, base=BASE, quote=QUOTE):
    """Native quote, one leg. Pump v3 and AMM v2 use the same pricing input."""
    initial = floor(Fraction(budget * 10_000, 10_000 + sum(rates)))
    split = component_fees(initial, rates)
    charged = min(initial, budget - sum(split))
    if charged <= 1:
        return 0
    return floor(Fraction(base * (charged - 1), quote + charged - 1))


@pytest.mark.parametrize(
    "budget,rates,units",
    [
        (4, SWAP_RATES, 0),
        (5, SWAP_RATES, 99),
        (5, CURVE_RATES, 199),
        (1000, SWAP_RATES, 90578),
        (1000, CURVE_RATES, 90661),
        (1000, (0, 0, 0), 90826),
        (10_000, SWAP_RATES, 499524),
    ],
)
def test_exact_input_reference(budget, rates, units):
    assert exact_input(budget, rates) == units


@pytest.mark.parametrize(
    "rates,paper,protocol",
    [(SWAP_RATES, 90743, 90578), (CURVE_RATES, 90743, 90661), ((0, 0, 0), 90909, 90826)],
    ids=["swap-v2", "curve-v3", "no-fees"],
)
def test_historical_buy_diverges_from_protocol_exact_input(rates, paper, protocol):
    # Keep both answers pinned. A new execution model must not change v1 receipt replay.
    historical = quote_buy(
        virtual_token_reserves=BASE,
        virtual_sol_reserves=QUOTE,
        real_token_reserves=BASE,
        wallet_trade_budget_lamports=1000,
        fee_bps=sum(rates),
        network_fee_lamports=5,
    )
    assert historical.token_units == paper
    assert exact_input(1000, rates) == protocol
    assert paper != protocol


def liquidity(vault, adjustment, protocol, creator):
    pending = protocol + creator
    effective = vault + adjustment
    spendable = vault - pending
    if not (0 <= effective < 2**64 and 0 <= spendable <= effective):
        raise ValueError("inconsistent reserves")
    return effective, spendable


def test_accrual_excludes_the_immediate_buyback_slice():
    # A v2 buy with 10,000 net input, followed by a sell with 10,000 gross output.
    lp, protocol, creator = component_fees(10_000, SWAP_RATES)
    buyback = floor(Fraction(protocol * 2500, 10_000))
    assert (lp, protocol, creator, buyback) == (4, 6, 8, 1)
    retained = protocol - buyback + creator
    paid = 10_000 + lp + protocol + creator
    raw = 30_000 + paid - buyback
    assert (paid, raw, retained) == (10_018, 40_017, 13)
    assert liquidity(raw, -retained, protocol - buyback, creator) == (40_004, 40_004)
    received = 10_000 - lp - protocol - creator
    raw -= received + buyback
    assert (received, raw) == (9982, 30_034)
    assert liquidity(raw, -2 * retained, 2 * (protocol - buyback), 2 * creator) == (30_008, 30_008)
    assert paid - received == 2 * (lp + buyback + retained)


@pytest.mark.parametrize("boost", [0, 10, 28, 100])
@pytest.mark.parametrize("first", ["protocol", "creator"])
def test_accrual_and_sweep_invariance(boost, first):
    # The fee buckets remain inside the vault. Each sweep undoes one offset.
    raw, adj, protocol, creator = 10_028, boost - 28, 17, 11
    expected = (10_000 + boost, 10_000)
    assert liquidity(raw, adj, protocol, creator) == expected
    for bucket in [first, "protocol", "creator", first]:
        if bucket == "protocol":
            paid, protocol = protocol, 0
        else:
            paid, creator = creator, 0
        raw -= paid
        adj += paid
        assert liquidity(raw, adj, protocol, creator) == expected
    assert (raw, adj) == (10_000, boost)


@pytest.mark.parametrize(
    "values",
    [
        (10, -11, 5, 5),
        (10, 0, 6, 5),
        (10, -2, 1, 0),
        (2**64 - 1, 1, 0, 0),
    ],
)
def test_impossible_pool_states(values):
    with pytest.raises(ValueError, match="inconsistent reserves"):
        liquidity(*values)
    assert liquidity(10, -10, 5, 5) == (0, 0)


def sell(spendable):
    return quote_sell(
        virtual_token_reserves=BASE,
        virtual_sol_reserves=QUOTE,
        real_quote_reserves=spendable,
        token_units=100_000,
        fee_bps=sum(SWAP_RATES),
        fee_components=SWAP_RATES,
        lp_fee_bps=4,
        network_fee_lamports=5,
    )


def test_sell_cover_is_gross_less_retained_lp_not_wallet_net():
    gross = floor(Fraction(100_000 * QUOTE, BASE + 100_000))
    assert gross == 909
    assert component_fees(gross, SWAP_RATES) == (1, 1, 1)
    effective, spendable = liquidity(936, 9064, 17, 11)
    assert (effective, spendable) == (QUOTE, 908)
    result = sell(spendable)
    assert (
        result.curve_sol_lamports,
        result.protocol_fee_lamports,
        result.wallet_sol_lamports,
    ) == (909, 3, 901)
    assert sell(908) == sell(936)
    with pytest.raises(ValueError, match="exceeds real quote reserves"):
        sell(907)


def curve_rates(*, slot, created, tax, user, exempt):
    """Unknown identity matters only when the creation-slot charge could apply."""
    if not tax or created == 0 or (created is not None and slot is not None and slot > created):
        return CURVE_RATES
    if None in (slot, created, user, exempt):
        return None
    return (5 if user == exempt else 5 + tax, 7)


@pytest.mark.parametrize(
    "slot,created,tax,user,exempt,rates",
    [
        (101, 101, 0, None, None, CURVE_RATES),
        (101, 101, 37, w.USER, w.USER, CURVE_RATES),
        (101, 101, 37, w.CREATOR, w.USER, (42, 7)),
        (100, 101, 37, w.CREATOR, w.USER, (42, 7)),
        (102, 101, 37, None, None, CURVE_RATES),
        (101, 0, 37, None, None, CURVE_RATES),
        (101, 101, 37, None, w.USER, None),
        (101, 101, 37, w.USER, None, None),
        (None, 101, 37, w.USER, w.CREATOR, None),
        (101, None, 37, w.USER, w.CREATOR, None),
    ],
)
def test_creation_slot_uses_immutable_exemption(slot, created, tax, user, exempt, rates):
    actual = curve_rates(slot=slot, created=created, tax=tax, user=user, exempt=exempt)
    assert actual == rates
    if actual is not None:
        taxed = actual == (42, 7)
        assert exact_input(1000, actual) == (90330 if taxed else 90661)
        # Gross 909. Tax is part of the protocol fee. Separate ceilings would overcharge.
        assert component_fees(909, actual) == ((4, 1) if taxed else (1, 1))
        assert 909 - sum(component_fees(909, actual)) - 5 == (899 if taxed else 902)


def test_synthetic_completion_uses_two_curve_fee_legs():
    # Corresponds to TradeEvent, CompleteEvent and PostCompleteBuyEvent in the wire tests.
    remaining, extra, base_balance = 100, 100, 500
    curve_cost = floor(Fraction(9000 * remaining, 1000 - remaining)) + 1
    pool_base = base_balance - remaining
    pool_quote = 2000 + curve_cost - 1  # native migration fee
    assert (curve_cost, pool_base, pool_quote) == (1001, 400, 3000)
    pool_cost = ceil(Fraction(pool_quote * extra, pool_base - extra))
    assert pool_cost == 1000
    assert (pool_base - extra, pool_quote + pool_cost) == (300, 4000)
    assert component_fees(curve_cost, CURVE_RATES) == (1, 1)
    assert component_fees(pool_cost, CURVE_RATES) == (1, 1)
    assert curve_cost + pool_cost + 4 == 2005
    assert exact_input(1003, CURVE_RATES, pool_base, pool_quote) == 100
    assert exact_input(3, CURVE_RATES, pool_base, pool_quote) == 0
    assert exact_input(10**12, CURVE_RATES, pool_base, pool_quote) < pool_base


@pytest.mark.parametrize(
    "side,units,gross,fee,net",
    [
        (Side.BUY, 90743, 998, 2, 1005),
        (Side.SELL, 100000, 909, 3, 901),
    ],
)
def test_historical_v1_quotes_are_immutable(side, units, gross, fee, net):
    # Literal, independent inputs and results. Never regenerate with today's broker.
    at = datetime(2026, 1, 1, tzinfo=UTC)
    buy = side == Side.BUY
    common = dict(order_id="order", mint=w.key(w.MINT), symbol="TEST", side=side)
    order = PaperOrder(
        **common,
        created_at=at,
        fill_after=at,
        requested_sol_lamports=1000 if buy else 0,
        requested_token_units=0 if buy else units,
    )
    fill = FillReceipt.model_validate(
        dict(
            **common,
            fill_id="fill",
            filled_at=at,
            token_units=units,
            gross_sol_lamports=gross,
            protocol_fee_lamports=fee,
            network_fee_lamports=5,
            net_sol_lamports=net,
            price_impact_fraction=0.1,
            latency_ms=0,
            source_event_id="trade",
            venue="pump_swap",
            execution_model_version="constant-product-v1",
            reserve_snapshot=dict(
                observed_at=at,
                source="synthetic",
                venue="pump_swap",
                quote_mint=w.key(w.WSOL),
                virtual_token_reserves=BASE,
                virtual_quote_reserves=QUOTE,
                real_token_reserves=BASE,
                real_quote_reserves=QUOTE if buy else 908,
                fee_bps=18,
            ),
            execution_fee_provenance=dict(
                version=1,
                rounding="aggregate" if buy else "components",
                fee_components=None if buy else [4, 6, 8],
                lp_fee_bps=0 if buy else 4,
                source="observed_event",
            ),
        )
    )
    saved = fill.model_dump_json()
    assert fee_quote_replay_status(FillReceipt.model_validate_json(saved), order) == "matched"
    changed = fill.model_copy(update={"net_sol_lamports": net + 1})
    assert fee_quote_replay_status(changed, order) == "mismatch"
    for unknown in (None, {"version": 99}):
        legacy = fill.model_copy(update={"execution_fee_provenance": unknown})
        assert fee_quote_replay_status(legacy, order) == "unavailable"
    assert fill.model_dump_json() == saved
