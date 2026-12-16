"""Hand-packed event bodies, including dynamic fields before the appended values."""

from base64 import b64encode
from struct import pack

import pump_wire as w
import pytest
from signal_arcade.intelligence.features import TokenState
from signal_arcade.models import EventKind
from signal_arcade.providers.solana import SolanaLogProvider
from test_v1104_refresh import IDL_DIR

STAMP = 1_800_000_000


def event(name):
    return w.tag(name, "event")


def string(text):
    data = text.encode()
    return pack("<I", len(data)) + data


def swap_trade(name, quote=w.QUOTE, adjustment=-28, *, free=False):
    buy = name == "BuyEvent"
    fees = (0, 0, 0, 0) if free else (4, 4, 6, 6)
    creator = (0, 0) if free else (8, 8)
    volume = (pack("<B3QqQ", 1, 100, 200, 300, STAMP, 400) + string("buy_v2")) if buy else b""
    return (
        event(name)
        + pack(
            "<q13Q",
            STAMP,
            100,
            200,
            300,
            400,
            w.SUPPLY,
            quote,
            10_000,
            *fees,
            10_000 if free else (10_004 if buy else 9996),
            10_000 if free else (10_018 if buy else 9982),
        )
        + w.POOL
        + w.USER
        + w.BASE_VAULT
        + w.QUOTE_VAULT
        + w.USER
        + w.QUOTE_VAULT
        + w.CREATOR
        + pack("<QQ", *creator)
        + volume
        + pack("<4Q", 0, 0, 0, 0)
        + adjustment.to_bytes(16, "little", signed=True)
        + pack("<BQ", 0, w.SUPPLY)
    )


def curve_trade(*, protocol_rate=5, protocol_fee=1):
    # A nonempty shareholder vector and variable-length instruction precede the quote.
    return (
        event("TradeEvent")
        + w.MINT
        + pack("<QQB", 1001, 100, 1)
        + w.USER
        + pack("<q4Q", STAMP, 10001, 900, 3001, 0)
        + w.CREATOR
        + pack("<QQ", protocol_rate, protocol_fee)
        + w.CREATOR
        + pack("<QQB3Qq", 7, 1, 1, 10, 20, 30, STAMP)
        + string("buy_v3")
        + pack("<B4QI", 0, 0, 0, 0, 0, 1)
        + w.USER
        + pack("<H", 10_000)
        + w.ZERO
        + pack("<3Q", 1001, 10001, 3001)
    )


def creation():
    return (
        event("CreateEvent")
        + string("Test Δ")
        + string("FIX")
        + string("")
        + w.MINT
        + w.CURVE
        + w.USER
        + w.CREATOR
        + pack("<q4Q", STAMP, 1000, 9000, 100, 500)
        + bytes([9]) * 32
        + bytes(2)
        + w.ZERO
        + pack("<Q", 9000)
    )


def pool_creation():
    return (
        event("CreatePoolEvent")
        + pack("<qH", STAMP, 0)
        + w.AUTHORITY
        + w.MINT
        + w.WSOL
        + pack("<BB7QB", 6, 9, 300, 4000, 300, 4000, 1, 100, 99, w.BUMP)
        + w.POOL
        + w.LP_MINT
        + w.BASE_VAULT
        + w.QUOTE_VAULT
        + w.CREATOR
        + b"\x00"
    )


COMPLETE = event("CompleteEvent") + w.USER + w.MINT + w.CURVE + pack("<q", STAMP) + w.ZERO
POST = (
    event("PostCompleteBuyEvent")
    + w.USER
    + w.MINT
    + w.CURVE
    + w.ZERO
    + pack("<q12Q", STAMP, 100, 1000, 5, 1, 7, 1, 0, 400, 3000, 300, 4000, 0)
)
MIGRATE = (
    event("CompletePumpAmmMigrationEvent")
    + w.USER
    + w.MINT
    + pack("<3Q", 300, 4000, 1)
    + w.CURVE
    + pack("<q", STAMP + 1)
    + w.POOL
    + w.WSOL
)
HOLDER = pack("<3Q", 8, 8, 11)
TRADE = curve_trade() + pack("<5Q", 0, 0, 1, 0, 0)


@pytest.fixture
def provider():
    return SolanaLogProvider("wss://example.invalid", IDL_DIR)


def logs(provider, program, *bodies, slot=101):
    lines = [f"Program {program} invoke [1]"]
    lines.extend("Program data: " + b64encode(raw).decode() for raw in bodies)
    lines.append(f"Program {program} success")
    return provider.events_from_logs("synthetic", slot, lines)


@pytest.mark.parametrize("name", ["BuyEvent", "SellEvent"])
@pytest.mark.parametrize("adjustment", [-(2**127), -28, 0, 28, 2**127 - 1])
def test_signed_prefix_and_program_context(provider, name, adjustment):
    raw = swap_trade(name, adjustment=adjustment)
    assert not logs(provider, w.PUMP, raw)
    assert not logs(provider, w.SWAP, raw[:-1], bytes(8) + raw[8:], raw[:-9] + b"\x02" + raw[-8:])
    (trade,) = logs(provider, w.SWAP, raw)
    assert trade.kind == EventKind.TRADE
    assert trade.payload["virtual_quote_reserves"] == adjustment
    assert trade.payload["base_supply"] == w.SUPPLY
    assert trade.payload["_remaining_bytes"] == 0


@pytest.mark.parametrize("name", ["BuyEvent", "SellEvent"])
def test_mapping_and_signed_stream_price(provider, name):
    created, trade = logs(provider, w.SWAP, pool_creation(), swap_trade(name) + HOLDER)
    assert created.mint == trade.mint == w.key(w.MINT)
    assert trade.payload["quote_mint"] == w.key(w.WSOL)
    state = TokenState(mint=trade.mint)
    state.apply(created)
    state.apply(trade)
    assert state.virtual_quote_reserves == w.QUOTE - 28
    assert state.fee_bps == 18
    assert state.trades[-1].side.value == name[:-5].lower()
    assert state.last_reserve_event_id == trade.event_id


@pytest.mark.parametrize(
    "program,prefix,suffix,expected",
    [
        (
            w.PUMP,
            creation(),
            pack("<QBB", 75, 1, 2),
            dict(creator_fee_bps=75, is_holder_reward=True, depth=2),
        ),
        (
            w.PUMP,
            curve_trade(),
            pack("<5Q", 7, 1, 11, 13, 17),
            dict(
                holder_rewards_bps=7,
                holder_rewards=1,
                creator_fee_unclaimed=11,
                quote_transfer_fee=13,
                block0_fee=17,
            ),
        ),
        (
            w.SWAP,
            pool_creation(),
            pack("<QBB", 75, 0, 1),
            dict(creator_fee_bps=75, can_edit_creator_fee=False, is_holder_reward=True),
        ),
        *[
            (
                w.SWAP,
                swap_trade(name),
                HOLDER,
                dict(holder_rewards_bps=8, holder_rewards=8, creator_fee_unclaimed=11),
            )
            for name in ("BuyEvent", "SellEvent")
        ],
    ],
    ids=["create", "trade", "pool", "buy", "sell"],
)
def test_current_fields_without_losing_historical_decoding(
    provider, program, prefix, suffix, expected
):
    (old,) = logs(provider, program, prefix)
    (new,) = logs(provider, program, prefix + suffix)
    assert old.payload["_remaining_bytes"] == 0
    assert old.kind == new.kind
    assert new.payload["_remaining_bytes"] == 0
    assert {k: new.payload[k] for k in expected} == expected


def test_dynamic_fields_and_malformed_lengths(provider):
    raw = curve_trade()
    (trade,) = logs(provider, w.PUMP, raw)
    assert trade.payload["shareholders"] == [{"address": w.key(w.USER), "share_bps": 10000}]
    assert trade.payload["quote_amount"] == 1001
    assert trade.payload["ix_name"] == "buy_v3"
    assert not logs(
        provider, w.PUMP, creation()[:8] + bytes([255]) * 4, raw[:56] + b"\x02" + raw[57:]
    )
    assert not logs(provider, w.PUMP, raw[:-94] + bytes([255]) * 4 + raw[-90:])
    assert not provider.events_from_logs(
        "synthetic", 101, ["Program data: " + b64encode(raw).decode()]
    )


@pytest.mark.parametrize("quote,adjustment", [(28, -28), (27, -28), (2**64 - 1, 1), (0, 0)])
def test_never_refresh_unusable_depth(provider, quote, adjustment):
    created, trade = logs(
        provider, w.SWAP, pool_creation(), swap_trade("SellEvent", quote, adjustment)
    )
    state = TokenState(mint=created.mint)
    state.apply(created)
    state.apply(trade)
    assert state.last_reserve_event_id != trade.event_id
    assert state.reserve_blocker


@pytest.mark.parametrize("name", ["DepositEvent", "WithdrawEvent"])
def test_liquidity_event_cannot_prove_raw_quote_is_effective(provider, name):
    lp = (
        event(name)
        + pack("<q10Q", STAMP, 1, 2, 3, 4, 5, w.SUPPLY, w.QUOTE, 8, 9, 10)
        + w.POOL
        + w.USER * 4
    )
    created, trade, change = logs(
        provider, w.SWAP, pool_creation(), swap_trade("BuyEvent") + HOLDER, lp
    )
    state = TokenState(mint=created.mint)
    state.apply(created)
    state.apply(trade)
    assert state.virtual_quote_reserves == w.QUOTE - 28
    assert change.kind == EventKind.MARKET
    state.apply(change)
    assert state.last_reserve_event_id == trade.event_id
    assert state.virtual_quote_reserves == w.QUOTE - 28
    assert state.reserve_blocker == "missing_signed_adjustment"
    assert len(state.trades) == 1


def test_migration_and_late_curve_events_do_not_rewind_pool(provider):
    complete, migrated = logs(provider, w.PUMP, COMPLETE, MIGRATE)
    assert (complete.kind, migrated.kind) == (EventKind.COMPLETE, EventKind.MIGRATE)
    assert migrated.payload["pool_migration_fee"] == 1
    assert migrated.payload["sol_amount"] == 4000
    (trade,) = logs(provider, w.SWAP, swap_trade("SellEvent"), slot=102)
    assert trade.mint == migrated.mint
    state = TokenState(mint=migrated.mint)
    state.apply(migrated)
    state.apply(trade)
    state.route_verified = True
    (stale,) = logs(provider, w.PUMP, curve_trade(), slot=100)
    state.apply(stale)
    assert state.last_reserve_slot == 102
    assert state.virtual_quote_reserves == w.QUOTE - 28
    assert len(state.trades) == 1


def test_post_completion_evidence(provider):
    events = logs(provider, w.PUMP, TRADE, COMPLETE, POST)
    assert [e.kind for e in events[:2]] == [EventKind.TRADE, EventKind.COMPLETE]
    first, _, second = events
    assert first.payload["token_amount"] + second.payload["base_out"] == 200
    assert first.payload["quote_amount"] + second.payload["quote_in"] == 2001
    assert second.payload["pool_quote_reserves_after"] == 4000
    assert second.payload["pool_base_reserves_after"] == 300
    assert first.signature == second.signature and first.event_id != second.event_id


@pytest.mark.parametrize(
    "program,raw",
    [
        (
            w.PUMP,
            event("SweepBondingCurveFeeEvent")
            + pack("<q", STAMP)
            + w.MINT
            + w.CURVE
            + w.ZERO
            + w.USER
            + pack("<QB", 17, 0),
        ),
        (
            w.SWAP,
            event("SweepPoolFeeEvent")
            + pack("<q", STAMP)
            + w.POOL
            + w.MINT
            + w.WSOL
            + w.USER
            + w.CREATOR
            + pack("<QB", 11, 1),
        ),
        (
            w.PUMP,
            event("AdminCtoEvent")
            + pack("<q", STAMP)
            + w.USER
            + w.MINT
            + w.CURVE
            + w.CREATOR
            + w.USER
            + pack("<BBQQBQB", 0, 0, 75, 25, 1, 0, 1),
        ),
        (
            w.SWAP,
            event("AdminCtoPoolEvent")
            + pack("<q", STAMP)
            + w.MINT
            + w.POOL
            + w.CREATOR
            + w.USER
            + pack("<BBQQ", 0, 0, 75, 25),
        ),
        (
            w.PUMP,
            event("UpdateCreatorFeeConfigEvent")
            + pack("<q", STAMP)
            + w.USER
            + pack("<BQQ", 1, 100, 10),
        ),
        (
            w.SWAP,
            event("UpdateCreatorFeeConfigEvent") + pack("<q", STAMP) + w.USER + pack("<BQ", 1, 100),
        ),
    ],
    ids=["curve-sweep", "pool-sweep", "curve-cto", "pool-cto", "curve-config", "pool-config"],
)
def test_maintenance_is_never_an_executable_tick(provider, program, raw):
    events = logs(provider, program, raw)
    (maintenance,) = events
    assert maintenance.kind == EventKind.MARKET
    assert maintenance.payload["_remaining_bytes"] == 0


@pytest.mark.parametrize("name", ["BuyEvent", "SellEvent"])
def test_stream_preserves_observed_split(provider, name):
    created, trade = logs(provider, w.SWAP, pool_creation(), swap_trade(name) + HOLDER)
    state = TokenState(mint=created.mint)
    state.apply(created)
    state.apply(trade)
    assert state.reserve_fee_components == (4, 6, 8)
    assert state.reserve_lp_fee_bps == 4


def test_ignored_curve_cannot_erase_verified_pool_fees(provider):
    state = TokenState(
        mint=w.key(w.MINT),
        venue="pump_swap",
        route_verified=True,
        pool_address=w.key(w.POOL),
        reserve_fee_components=(4, 6, 8),
        reserve_lp_fee_bps=4,
        fee_bps=18,
        reserve_audit={"slot": 101},
        last_reserve_slot=101,
    )
    (trade,) = logs(provider, w.PUMP, curve_trade(), slot=102)
    state.apply(trade)
    assert state.venue == "pump_swap" and state.last_reserve_slot == 101
    assert state.reserve_audit == {"slot": 101}
    assert state.reserve_fee_components == (4, 6, 8) and state.reserve_lp_fee_bps == 4


@pytest.mark.parametrize(
    "program,raw",
    [
        (w.PUMP, creation() + pack("<QB", 75, 1)),
        (w.PUMP, curve_trade() + pack("<2Q", 7, 1)),
        (w.SWAP, swap_trade("BuyEvent") + pack("<2Q", 8, 8)),
        (w.SWAP, swap_trade("SellEvent") + pack("<2Q", 8, 8)),
    ],
    ids=["create", "trade", "buy", "sell"],
)
def test_holder_generation_remains_decodable(provider, program, raw):
    (record,) = logs(provider, program, raw)
    assert record.kind == (
        EventKind.CREATE if raw.startswith(event("CreateEvent")) else EventKind.TRADE
    )
    assert record.payload["event_name"] in {"CreateEvent", "TradeEvent", "BuyEvent", "SellEvent"}


@pytest.mark.parametrize("suffix", [HOLDER[:-1], HOLDER + b"\x01"], ids=["partial", "unknown"])
def test_unreviewed_suffix_does_not_authorise_a_trade(provider, suffix):
    _, *records = logs(provider, w.SWAP, pool_creation(), swap_trade("BuyEvent") + suffix)
    assert not records


def test_observed_all_zero_rates_supersede_previous_charges(provider):
    created, paid, free = logs(
        provider,
        w.SWAP,
        pool_creation(),
        swap_trade("BuyEvent"),
        swap_trade("SellEvent", free=True),
    )
    state = TokenState(mint=created.mint)
    state.apply(created)
    state.apply(paid)
    assert state.fee_bps == 18
    state.apply(free)
    assert state.fee_bps == 0 and state.reserve_fee_components == (0, 0, 0)


def test_signed_stream_cannot_certify_raw_vault_as_cover(provider):
    created, trade = logs(provider, w.SWAP, pool_creation(), swap_trade("SellEvent") + HOLDER)
    state = TokenState(mint=created.mint)
    state.apply(created)
    state.apply(trade)
    assert state.virtual_quote_reserves == w.QUOTE - 28
    assert state.real_quote_reserves == w.QUOTE - 28
    # Effective reserves include any boost, so real cover can never exceed them.
    assert (
        state.real_quote_reserves is None
        or 0 <= state.real_quote_reserves <= state.virtual_quote_reserves
    )


def test_taxed_trade_already_includes_the_creation_charge(provider):
    # For 1,001 quote units, ceil(42 bps) = 5, including 4 tax units.
    raw = curve_trade(protocol_rate=42, protocol_fee=5) + pack("<5Q", 0, 0, 1, 0, 4)
    (record,) = logs(provider, w.PUMP, raw)
    assert record.payload["fee"] == 5
    assert record.payload["creator_fee"] == 1
    state = TokenState(mint=record.mint)
    state.apply(record)
    assert state.fee_bps == 49
    assert len(state.trades) == 1


def test_boosted_price_cannot_authorise_execution_and_recovers(provider):
    from signal_arcade.intelligence.features import FeatureEngine
    from signal_arcade.intelligence.learning import _checkpoint_route_missing_reason

    body = swap_trade("BuyEvent", adjustment=-8)
    boosted = body[:-9] + b"\x01" + body[-8:]
    created, trade, recovered = logs(
        provider, w.SWAP, pool_creation(), boosted + HOLDER, swap_trade("SellEvent") + HOLDER
    )
    engine = FeatureEngine()
    state = engine.apply(created)
    engine.apply(trade)
    state.route_verified = True
    assert state.virtual_quote_reserves == w.QUOTE - 8
    assert state.real_quote_reserves is None
    assert "missing_curve_reserves" in engine.position_snapshot(state.mint).hard_flags
    assert (
        _checkpoint_route_missing_reason(
            state, trade.received_at, stale_after_seconds=20, require_timestamp=True
        )
        == "spendable_quote_unknown"
    )
    engine.apply(recovered)
    assert state.reserve_blocker is None
    assert state.real_quote_reserves == w.QUOTE - 28
    assert "missing_curve_reserves" not in engine.position_snapshot(state.mint).hard_flags


def test_partial_trade_preserves_pair_and_creator_change_invalidates_rates(provider):
    created, paid, partial, cto, free = logs(
        provider,
        w.SWAP,
        pool_creation(),
        swap_trade("BuyEvent"),
        swap_trade("SellEvent"),
        event("AdminCtoPoolEvent")
        + pack("<q", STAMP)
        + w.MINT
        + w.POOL
        + w.CREATOR
        + w.USER
        + pack("<BBQQ", 0, 0, 75, 25),
        swap_trade("BuyEvent", free=True),
    )
    state = TokenState(mint=created.mint)
    state.apply(created)
    state.apply(paid)
    state.apply(paid)
    assert len(state.trades) == 1
    del partial.payload["pool_base_token_reserves"]
    partial.payload["pool_quote_token_reserves"] = 100
    state.apply(partial)
    assert state.last_reserve_event_id == paid.event_id and state.reserve_blocker
    assert len(state.trades) == 2
    assert state.virtual_quote_reserves == w.QUOTE - 28
    assert state.virtual_token_reserves == w.SUPPLY
    state.apply(cto)
    assert state.creator == w.key(w.USER)
    assert state.reserve_fee_components is None
    assert state.reserve_blocker == "creator_terms_changed"
    state.apply(free)
    assert state.reserve_blocker is None and state.reserve_fee_components == (0, 0, 0)


def test_route_decoder_and_invocation_context_reject_unknown_data(provider):
    for body, decode in (
        (w.pool_data(), provider.decode_pump_swap_pool),
        (w.curve_data(), provider.decode_pump_bonding_curve),
    ):
        assert decode(body)["protocol_fees"] >= 0
        assert decode(body + b"\x01") is None
    invalid_flag = creation() + pack("<QBB", 75, 2, 1)
    assert not logs(provider, w.PUMP, invalid_flag, POST[:-1], POST + b"\x00")
    line = "Program data: " + b64encode(TRADE).decode()
    assert not provider.events_from_logs(
        "synthetic", 100, [f"Program {w.PUMP} invoke [1]", "Program log: " + line]
    )


def test_failed_inner_invocation_cannot_supply_a_pool_mapping(provider):
    outer = w.key(w.USER)
    inner = [
        f"Program {w.SWAP} invoke [2]",
        "Program data: " + b64encode(pool_creation()).decode(),
        f"Program {w.SWAP} success",
    ]
    good = [f"Program {outer} invoke [1]", *inner, f"Program {outer} success"]
    failed = good.copy()
    failed[-2] = f"Program {w.SWAP} failed: synthetic"
    for malformed in (good[:-1], inner, failed, [*good[:-1], f"Program {outer} failed: synthetic"]):
        assert not provider.events_from_logs("test", 101, malformed)
        assert not provider.pool_mints
    assert len(provider.events_from_logs("test", 101, good)) == 1
    assert provider.mint_for_pool(w.key(w.POOL)) == w.key(w.MINT)


def test_post_completion_and_sweeps_cannot_create_market_or_refresh_existing_state(provider):
    from signal_arcade.intelligence.features import FeatureEngine

    sweep = (
        event("SweepBondingCurveFeeEvent")
        + pack("<q", STAMP)
        + w.MINT
        + w.CURVE
        + w.ZERO
        + w.USER
        + pack("<QB", 17, 0)
    )
    engine = FeatureEngine()
    trade, completed, leg, payout = logs(provider, w.PUMP, TRADE, COMPLETE, POST, sweep)
    assert engine.apply(leg) is None and engine.apply(payout) is None
    assert not engine.tokens
    state = engine.apply(trade)
    for record in (completed, leg, payout):
        engine.apply(record)
    assert state.complete and len(state.trades) == 1
    assert state.reserve_blocker == "migration_route_unconfirmed"
    assert (
        state.last_reserve_event_id == trade.event_id and state.last_event_id == completed.event_id
    )


def test_same_slot_delayed_event_keeps_latest_reserves(provider):
    created, old, newer = logs(
        provider,
        w.SWAP,
        pool_creation(),
        swap_trade("BuyEvent"),
        swap_trade("SellEvent", free=True),
    )
    from datetime import timedelta

    old.received_at = newer.received_at - timedelta(seconds=1)
    state = TokenState(mint=created.mint)
    for record in (created, newer, old):
        state.apply(record)
    assert len(state.trades) == 1 and state.last_reserve_event_id == newer.event_id
    assert state.reserve_fee_components == (0, 0, 0)


def test_feature_fee_zero_keeps_its_observation_clock(provider):
    from signal_arcade.intelligence.features import FeatureEngine

    created, trade = logs(provider, w.SWAP, pool_creation(), swap_trade("SellEvent", free=True))
    engine = FeatureEngine()
    engine.apply(created)
    assert engine.snapshot(created.mint).values["observed_fee_bps"].value is None
    engine.apply(trade)
    snapshot = engine.snapshot(trade.mint)
    fee = snapshot.values["observed_fee_bps"]
    assert snapshot.number("observed_fee_bps", 125) == 0
    assert fee.as_of == trade.received_at and fee.missing_reason is None
    assert fee.sources == [trade.source]
