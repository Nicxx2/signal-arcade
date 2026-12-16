"""Cross-check the live calculation contract against independent integer examples."""

from dataclasses import replace
from fractions import Fraction
from math import ceil, floor

import pump_wire as w
import pytest
from signal_arcade.paper.economics import Market, Terms
from signal_arcade.providers.pump import U64_MAX, creation_tax
from test_pump_economics import BASE, QUOTE, SWAP_RATES, component_fees, exact_input


def market(swap, rates, *, adjustment=0, pending=(0, 0), **kwargs):
    terms = Terms(
        source="verified_accounts",
        creator_rate="schedule",
        lp=rates[0],
        protocol=rates[1],
        creator=rates[2],
        raw_quote=QUOTE - adjustment if swap else None,
        adjustment=adjustment if swap else None,
        pending_protocol=pending[0],
        pending_creator=pending[1],
        creation="not_applicable" if swap else "later_slot",
        **kwargs,
    )
    return Market(
        "pump_swap" if swap else "pump_curve",
        BASE,
        QUOTE,
        BASE if swap else BASE // 2,
        QUOTE - adjustment - sum(pending) if swap else QUOTE,
        terms,
    )


@pytest.mark.parametrize(
    "swap,rates",
    [
        (True, SWAP_RATES),
        (True, (0, 0, 0)),
        (False, (0, 5, 7)),
        (False, (0, 0, 0)),
        (True, (6, 20, 75)),
        (False, (0, 42, 7)),
    ],
)
def test_exact_input_and_sell(swap, rates):
    venue = market(swap, rates)
    for budget in [*range(9), 99, 1000, 1251, 1429, 1431, 2004, 9999, 10000]:
        tokens = exact_input(budget, rates)
        if not tokens:
            with pytest.raises(ValueError):
                venue.buy(budget, 5)
            continue
        result = venue.buy(budget, 5)
        initial = floor(Fraction(budget * 10_000, 10_000 + sum(rates)))
        split = component_fees(initial, rates)
        net = min(initial, budget - sum(split))
        fees = split if swap else component_fees(net, rates)
        assert result.token_units == tokens
        assert result.legs[0].fees == fees
        assert result.wallet_sol_lamports == net + sum(fees) + 5
        assert result.unspent == budget - net - sum(fees) >= 0
        with pytest.raises(ValueError):
            venue.buy(budget, 5, minimum=tokens + 1)
    for units in [1, 99, 10_000, 100_000, BASE]:
        gross = floor(Fraction(QUOTE * units, BASE + units))
        fees = component_fees(gross, rates)
        proceeds = gross - sum(fees)
        if proceeds <= 5:
            with pytest.raises(ValueError):
                venue.sell(units, 5)
        else:
            sale = venue.sell(units, 5, minimum=proceeds)
            assert sale.legs[0].fees == fees
            assert sale.wallet_sol_lamports == proceeds - 5
            with pytest.raises(ValueError):
                venue.sell(units, 5, minimum=proceeds + 1)


def test_one_lamport_fee_discontinuity_and_divisible_output():
    curve = market(False, (0, 5, 7))
    swap = market(True, (0, 5, 7))
    assert curve.buy(1431, 0).legs[0].fees == (0, 1, 1)
    assert swap.buy(1431, 0).legs[0].fees == (0, 1, 2)
    assert curve.buy(1431, 0).unspent == 1
    assert swap.buy(1431, 0).unspent == 0
    assert curve.buy(11_000, 0, exact_units=BASE // 2).curve_sol_lamports == 10_001
    assert swap.buy(11_000, 0, exact_units=BASE // 2).curve_sol_lamports == 10_000
    for units in (1, 123, 123_456):
        cost = ceil(Fraction(QUOTE * units, BASE - units))
        assert swap.buy(11_000, 0, exact_units=units).curve_sol_lamports == cost


def test_retention_and_sweeps_on_a_boosted_pool():
    # 909 gross, 1 LP remains. Spendable 908 covers the exit, 907 cannot.
    for p, c in ((17, 11), (0, 11), (17, 0), (0, 0)):
        venue = market(True, SWAP_RATES, adjustment=9092 - p - c, pending=(p, c), buyback=2500)
        assert venue.cover == 908
        sell = venue.sell(100_000, 5)
        assert sell.wallet_sol_lamports == 901
        assert venue.buy(10_018, 0).recipe()["legs"][0]["buyback"] == 1
        with pytest.raises(ValueError, match="exceeds real quote"):
            market(True, SWAP_RATES, adjustment=9093 - p - c, pending=(p, c)).sell(100_000, 5)
    for p, c in ((17, 11), (0, 11), (17, 0), (0, 0)):
        venue = market(True, SWAP_RATES, adjustment=-p - c, pending=(p, c))
        assert venue.cover == venue.quote == 10_000
        assert venue.sell(100_000, 5).wallet_sol_lamports == 901


def crossing(**overrides):
    options = dict(curve_balance=500, migration_fee=1, mayhem=False, cashback=False)
    options.update(overrides)
    p, c = options.pop("pending", (0, 0))
    terms = Terms(
        source="verified_accounts",
        creator_rate="schedule",
        lp=0,
        protocol=5,
        creator=7,
        pending_protocol=p,
        pending_creator=c,
        creation="later_slot",
        **options,
    )
    return Market("pump_curve", 1000, 9000, 100, 2000, terms)


def test_crossing_charges_curve_fees_twice_and_network_once():
    venue = crossing()
    fixed = venue.buy(2005, 5, exact_units=200)
    assert [(leg.units, leg.quote, leg.fees) for leg in fixed.legs] == [
        (100, 1001, (0, 1, 1)),
        (100, 1000, (0, 1, 1)),
    ]
    assert fixed.wallet_sol_lamports == 2010
    spend = venue.buy(2006, 5, minimum=200)
    assert (spend.token_units, spend.wallet_sol_lamports) == (200, 2011)
    assert spend.legs[1].quote == 1001
    for budget, amount in [(2004, 200), (10**12, 500)]:
        with pytest.raises(ValueError):
            venue.buy(budget, 5, exact_units=amount)
    assert venue.buy(10**12, 5).token_units == 499
    with pytest.raises(ValueError):
        venue.buy(2006, 5, minimum=201)


def test_dust_missing_inventory_and_explicit_partial_only():
    # A steeper synthetic second leg makes its minimum out unreachable with the remainder.
    venue = crossing(curve_balance=101)
    dust = venue.buy(1020, 5)
    assert (dust.token_units, dust.unspent, dust.wallet_sol_lamports) == (100, 17, 1008)
    for incomplete in (
        crossing(curve_balance=None),
        crossing(migration_fee=None),
        crossing(mayhem=None),
        crossing(cashback=None),
        crossing(curve_balance=100),
        crossing(migration_fee=3001),
    ):
        with pytest.raises(ValueError):
            incomplete.buy(2006, 5)
        assert incomplete.buy(1003, 5, exact_units=100).wallet_sol_lamports == 1008
    for option in ("mayhem", "cashback"):
        capped = crossing(**{option: True})
        with pytest.raises(ValueError, match="partial fill"):
            capped.buy(2006, 5)
        partial = capped.buy(2006, 5, partial=True)
        assert partial.token_units == 100 and partial.unspent == 1003
        assert partial.wallet_sol_lamports == 1008


@pytest.mark.parametrize("value", [-1, True, 1.0, U64_MAX + 1, 0, U64_MAX])
def test_invalid_amount_or_overflow(value):
    venue = market(True, (0, 0, 0))
    with pytest.raises(ValueError):
        venue.sell(value, 0)
    with pytest.raises(ValueError):
        venue.buy(value, 0)
    with pytest.raises(ValueError):
        venue.buy(1000, 0, exact_units=value)
    # A maximum budget with a small exact-output request is valid.
    assert venue.buy(U64_MAX, 0, exact_units=1).wallet_sol_lamports == 1
    with pytest.raises(ValueError):
        venue.buy(1000, U64_MAX)


def test_inconsistent_reserves_and_buckets():
    venue = market(True, SWAP_RATES)
    with pytest.raises(ValueError):
        replace(venue, cover=100)
    with pytest.raises(ValueError):
        replace(venue, inventory=1)
    with pytest.raises(ValueError):
        crossing(pending=(U64_MAX, 0)).buy(2006, 0)
    with pytest.raises(ValueError):
        crossing(pending=(0, U64_MAX)).sell(100, 0)
    with pytest.raises(ValueError):
        market(False, (1, 1, 1))
    with pytest.raises(ValueError):
        market(True, (False, 0, 0))


@pytest.mark.parametrize(
    "slot,created,tax,user,exempt,expected",
    [
        (101, 101, 0, None, None, 0),
        (101, 0, None, None, None, 0),
        (102, 101, None, None, None, 0),
        (101, 101, 37, w.USER, w.USER, 0),
        (101, 101, 37, w.CREATOR, w.USER, 37),
        (100, 101, 37, w.CREATOR, w.USER, 37),
        (None, 101, 37, w.CREATOR, w.USER, None),
        (101, None, 37, w.CREATOR, w.USER, None),
        (101, 101, 37, None, w.USER, None),
        (101, 101, 37, w.USER, None, None),
        (101, 101, None, w.CREATOR, w.USER, None),
    ],
)
def test_tax_on_both_sides(slot, created, tax, user, exempt, expected):
    inputs = dict(
        slot=slot,
        created=created,
        tax=tax,
        user=w.key(user) if user else None,
        exempt=w.key(exempt) if exempt else None,
    )
    if expected is None:
        with pytest.raises(ValueError, match="creation_tax_unresolved"):
            creation_tax(**inputs)
        return
    extra = creation_tax(**inputs)
    assert extra == expected
    venue = market(False, (0, 5 + extra, 7))
    assert venue.buy(1000, 5).token_units == (90330 if expected else 90661)
    assert venue.sell(100_000, 5).wallet_sol_lamports == (899 if expected else 902)


def test_unfunded_exit_reasons_preserve_fitted_coverage_attribution():
    from signal_arcade.intelligence.coverage import QUOTE_BUCKETS

    for route, units, network, bucket in [
        (market(True, SWAP_RATES), 1, 0, "quote_other"),
        (market(True, SWAP_RATES), 100_000, 906, "quote_fees"),
        (market(False, (0, 5, 7)), 100_000, 907, "quote_fees"),
        (market(True, SWAP_RATES, adjustment=9093), 100_000, 0, "quote_liquidity"),
    ]:
        with pytest.raises(ValueError) as failure:
            route.sell(units, network)
        assert QUOTE_BUCKETS.get(str(failure.value), "quote_other") == bucket
