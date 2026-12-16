"""Reproduce the canonical native SDK vector stream described in PUMP_COMPATIBILITY.md."""

import hashlib
import json

import pytest
from signal_arcade.paper.economics import Market, Terms


def test_published_sdk_reference_digest():
    digest = hashlib.sha256()
    digest.update(b"[")
    count = crossings = unfunded = 0
    schedules = [(0, 0, 0), (0, 5, 7), (0, 42, 7), (0, 6, 75), (4, 6, 8), (6, 19, 75)]
    for amm in (False, True):
        for fees in schedules if amm else schedules[:4]:
            terms = Terms(
                source="verified_accounts",
                creator_rate="schedule",
                lp=fees[0],
                protocol=fees[1],
                creator=fees[2],
                buyback=2500,
                creation="not_applicable" if amm else "later_slot",
                pending_protocol=17,
                pending_creator=11,
                raw_quote=10028 if amm else None,
                adjustment=-28 if amm else None,
                curve_balance=None if amm else 500000,
                migration_fee=None if amm else 1,
                mayhem=False,
                cashback=False,
            )
            market = Market(
                "pump_swap" if amm else "pump_curve",
                1000000,
                10000,
                1000000 if amm else 100000,
                10000 if amm else 9000,
                terms,
            )
            for value in [
                *range(6, 2356),
                5000,
                10000,
                50001,
                99099,
                100000,
                100001,
                111000,
                200000,
                300000,
            ]:
                buy = market.buy(value, 0)
                fixed = market.buy(10**12, 0, exact_units=value)
                assert fixed.token_units == value
                units = value * 85
                gross = units * 10_000 // (1_000_000 + units)
                if gross > market.cover:
                    with pytest.raises(ValueError, match="exceeds real quote"):
                        market.sell(units, 0)
                    # Published price-only arithmetic does not check this curve's cover.
                    sale = gross - sum((gross * rate + 9999) // 10000 for rate in fees)
                    unfunded += 1
                else:
                    sale = market.sell(units, 0).wallet_sol_lamports
                split = [buy.curve_sol_lamports, *buy.legs[0].fees] if amm else None
                vector = [amm, fees, value, buy.token_units, fixed.wallet_sol_lamports, sale, split]
                if count:
                    digest.update(b",")
                digest.update(json.dumps(vector, separators=(",", ":")).encode())
                count += 1
                crossings += int(len(buy.legs) == 2)
    digest.update(b"]\n")
    assert (count, crossings, unfunded) == (23590, 4980, 12)
    assert digest.hexdigest() == "a997fd513971cd453b49bdbf3f1a2a5099b3bc731e5469ad086aab8b72a01f00"
