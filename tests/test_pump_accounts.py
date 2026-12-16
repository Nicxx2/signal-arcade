"""Protocol contracts exercised through the real validation and monitoring paths."""

import asyncio
import copy
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pump_wire as wire
import pytest
from signal_arcade.intelligence import reserve_health
from signal_arcade.intelligence.features import TokenState
from signal_arcade.intelligence.reserve_refresh import (
    ReserveRefreshRejected,
    _decoded,
    validated_learning_state,
)
from signal_arcade.models import Position
from signal_arcade.orchestrator import Orchestrator
from signal_arcade.providers.anchor import AnchorEventDecoder
from test_v1104_refresh import IDL_DIR

NOW = datetime(2026, 1, 1, tzinfo=UTC)


@pytest.fixture
def decoder():
    return AnchorEventDecoder([IDL_DIR / "pump.json", IDL_DIR / "pump_amm.json"])


def original(program):
    state = TokenState(
        mint=wire.key(wire.MINT),
        venue="pump_curve" if program == wire.PUMP else "pump_swap",
        curve_address=wire.key(wire.CURVE),
        last_slot=100,
        last_event_at=NOW - timedelta(seconds=1),
    )
    if program == wire.SWAP:
        state.pool_address = wire.key(wire.POOL)
        state.pool_base_token_account = wire.key(wire.BASE_VAULT)
        state.pool_quote_token_account = wire.key(wire.QUOTE_VAULT)
    return state


def refresh(decoder, program, **kwargs):
    state = original(program)
    before = copy.deepcopy(state)
    try:
        return validated_learning_state(
            state, wire.snapshot(program, **kwargs), decoder, requested_at=NOW, observed_at=NOW
        )
    finally:
        assert state == before


@pytest.mark.parametrize(
    "program,shared,route,fees",
    [
        (wire.PUMP, 1045, 115, (0, 6, 8)),
        (wire.PUMP, 1054, 124, (0, 6, 75)),
        (wire.PUMP, 1087, 125, (0, 6, 75)),
        (wire.SWAP, 940, 261, (4, 6, 8)),
        (wire.SWAP, 949, 270, (4, 6, 75)),
        (wire.SWAP, 949, 271, (4, 6, 75)),
    ],
)
def test_reviewed_generations(decoder, program, shared, route, fees):
    global_bytes, route_bytes = (
        (wire.global_data(), wire.curve_data())
        if program == wire.PUMP
        else (wire.swap_config(), wire.pool_data())
    )
    result = refresh(decoder, program, shared=global_bytes[:shared], route=route_bytes[:route])
    assert result.reserve_fee_components == fees
    assert result.virtual_quote_reserves == wire.QUOTE
    assert result.real_quote_reserves == (20_000_000_000 if program == wire.PUMP else wire.QUOTE)


def test_fee_config_vectors_and_padding(decoder):
    raw = wire.fee_data(wire.SWAP)

    def parse(data):
        return _decoded(decoder, {"raw": data}, wire.SWAP, "FeeConfig")

    assert len(raw) == 177
    assert parse(raw[:-24])["exotic_flat_fees"]["protocol_fee_bps"] == 0
    assert parse(raw)["exotic_flat_fees"] == dict(
        lp_fee_bps=31, protocol_fee_bps=13, creator_fee_bps=19
    )
    assert parse(raw + bytes(16))["_remaining_bytes"] == 16
    for partial in range(1, 24):
        with pytest.raises(ReserveRefreshRejected, match="^unsupported_account_layout$"):
            parse(raw[: 153 + partial])
    with pytest.raises(ReserveRefreshRejected, match="^unreviewed_account_extension$"):
        parse(raw + b"\x01")


@pytest.mark.parametrize("delta,expected", [(-1, (3, 5, 7)), (0, (4, 6, 8)), (1, (4, 6, 8))])
def test_canonical_tier_boundary_uses_effective_quote(decoder, delta, expected):
    result = refresh(
        decoder,
        wire.SWAP,
        quote=wire.QUOTE - 100,
        route=wire.pool_data(adjustment=100 + delta, rate=0)[:271],
    )
    assert result.reserve_fee_components == expected
    assert (result.real_quote_reserves, result.virtual_quote_reserves) == (
        wire.QUOTE - 100,
        wire.QUOTE + delta,
    )


@pytest.mark.parametrize(
    "program,name,raw,reviewed,expected",
    [
        (
            wire.PUMP,
            "Global",
            wire.global_data(tax=37),
            1087,
            {"max_curve_depth": 2, "min_configurable_creator_fee_bps": 10, "block0_tax_bps": 37},
        ),
        (
            wire.PUMP,
            "BondingCurve",
            wire.curve_data(complete=True),
            125,
            {
                "creator_fee": 11,
                "protocol_fees": 17,
                "depth": 0,
                "initial_virtual_quote_reserves": 10_000_000_000,
                "post_complete_base_out": 41,
                "post_complete_quote_in": 43,
                "created_at_slot": 101,
                "tax_exempt_creator": wire.key(wire.USER),
            },
        ),
        (
            wire.SWAP,
            "Pool",
            wire.pool_data(adjustment=-28, protocol=17, creator=11),
            271,
            {"virtual_quote_reserves": -28, "protocol_fees": 17, "creator_fees": 11},
        ),
    ],
    ids=["global-17", "curve-81", "pool-16"],
)
def test_current_layout(decoder, program, name, raw, reviewed, expected):
    values = _decoded(decoder, {"raw": raw}, program, name)
    assert len(raw) > reviewed
    assert values["_remaining_bytes"] == 0
    assert {field: values[field] for field in expected} == expected


def test_pre_adjustment_pool_defaults_to_zero(decoder):
    state = refresh(decoder, wire.SWAP, route=wire.pool_data()[:245])
    assert state.virtual_quote_reserves == state.real_quote_reserves == wire.QUOTE


@pytest.mark.parametrize(
    "program,name,raw,length,flag",
    [
        (wire.PUMP, "Global", wire.global_data(), 1104, 1086),
        (wire.PUMP, "BondingCurve", wire.curve_data(), 206, 124),
        (wire.SWAP, "Pool", wire.pool_data(), 287, 270),
        (wire.SWAP, "GlobalConfig", wire.swap_config(), 949, 940),
    ],
)
def test_layout_integrity(decoder, program, name, raw, length, flag):
    assert len(raw) == length
    for malformed in (bytes(8) + raw[8:], raw[:flag] + b"\x02" + raw[flag + 1 :], raw + b"\x01"):
        with pytest.raises(ReserveRefreshRejected) as caught:
            _decoded(decoder, {"raw": malformed}, program, name)
        assert caught.value.account_type == name
    # A short prefix of a required scalar cannot be an older complete field.
    for size in range(1, 9):
        start = {"Global": 1045, "BondingCurve": 115, "Pool": 261, "GlobalConfig": 940}[name]
        with pytest.raises(ReserveRefreshRejected, match="^unsupported_account_layout$"):
            _decoded(decoder, {"raw": raw[: start + size]}, program, name)


@pytest.mark.parametrize(
    "offset,reason",
    [
        (43, "pool_mint_mismatch"),
        (75, "pool_mint_mismatch"),
        (11, "pool_pda_mismatch"),
        (139, "pool_vault_mapping_changed"),
        (171, "pool_vault_mapping_changed"),
    ],
)
def test_wrong_pool_binding(decoder, offset, reason):
    route = bytearray(wire.pool_data()[:271])
    route[offset] ^= 1
    with pytest.raises(ReserveRefreshRejected, match=f"^{reason}$"):
        refresh(decoder, wire.SWAP, route=bytes(route))


def test_owner_time_and_route_boundaries(decoder):
    state = original(wire.SWAP)

    def check(result, age=8):
        return validated_learning_state(
            state, result, decoder, requested_at=NOW, observed_at=NOW + timedelta(seconds=age)
        )

    good = wire.snapshot(wire.SWAP)
    assert check(good).last_reserve_slot == 101
    for account in good["accounts"]:
        bad = copy.deepcopy(good)
        bad["accounts"][account]["owner"] = wire.key(wire.USER)
        with pytest.raises(ReserveRefreshRejected):
            check(bad)
    for result, age in [
        (good, 8.000001),
        (good, -0.000001),
        (wire.snapshot(wire.SWAP, slot=99), 0),
    ]:
        with pytest.raises(ReserveRefreshRejected, match="^stale_slot_or_timestamp$"):
            check(result, age)
    with pytest.raises(ReserveRefreshRejected, match="^curve_migrated$"):
        refresh(decoder, wire.PUMP, route=wire.curve_data(complete=True)[:125])
    assert check(good).last_reserve_slot == 101


def test_reject_signed_addition_overflow(decoder):
    maximum = 2**64 - 1
    assert refresh(decoder, wire.SWAP, quote=maximum).virtual_quote_reserves == maximum
    with pytest.raises(ReserveRefreshRejected, match="^invalid_effective_quote$"):
        refresh(decoder, wire.SWAP, quote=maximum, route=wire.pool_data(adjustment=1)[:271])


@pytest.mark.parametrize(
    "shared",
    [wire.global_data() + b"\x01", wire.global_data(tax=37)[:-1]],
    ids=["future", "partial"],
)
@pytest.mark.parametrize("extended", [False, True])
def test_shared_rejection_and_independent_recovery(settings, monkeypatch, shared, extended):
    # Unknown and partial suffixes stay invalid after support for the complete layout.
    engine = Orchestrator(settings)
    state = original(wire.PUMP)
    mint = state.mint
    now = datetime.now(UTC)
    state.last_event_at = now - timedelta(minutes=2)
    engine.features.tokens[mint] = state
    engine.broker.positions[mint] = Position(
        position_id="test",
        mint=mint,
        symbol="TEST",
        token_units=10**12,
        entry_cost_lamports=30_000_000,
        book_value_lamports=30_000_000,
        opened_at=now - timedelta(minutes=2),
        entry_fill_id="entry",
        last_marked_at=now - timedelta(minutes=1),
    )
    targets = engine._position_watchdog_targets()[0]
    tick = [0]
    monkeypatch.setattr(
        reserve_health,
        "time",
        SimpleNamespace(monotonic=lambda: tick[0], time=lambda: 1_800_000_000 + tick[0]),
    )

    def statuses():
        rows = engine._reserve_validation.status(learning=True, watchdog=True)["components"]
        return {r["source"]: r["state"] for r in rows if r["venue"] == "pump_curve"}

    def learn(result):
        engine._apply_learning_reserve_result(
            {mint: copy.copy(state)}, {mint: state}, result, datetime.now(UTC)
        )

    def watch(result):
        return engine._apply_position_watchdog_result(targets, result, datetime.now(UTC))[1]

    try:
        bad = wire.snapshot(wire.PUMP, shared=shared)
        for elapsed in (0, 15, 30):
            tick[0] = elapsed
            learn(bad)
            assert not watch(bad)
        assert statuses() == {"learning": "blocked", "watchdog": "blocked"}
        assert state.last_reserve_slot == 0
        assert not watch({})
        learn(wire.snapshot(wire.PUMP, slot=99))
        assert statuses() == {"learning": "blocked", "watchdog": "blocked"}
        good = wire.snapshot(wire.PUMP, slot=102, shared=wire.global_data() if extended else None)
        learn(good)
        assert statuses() == {"learning": "verified", "watchdog": "blocked"}
        assert state.last_reserve_slot == 0
        assert watch(good) == {mint}
        assert statuses() == {"learning": "verified", "watchdog": "verified"}
        assert not watch(good)
        assert state.last_reserve_slot == 102
        counts = engine.monitor.snapshot()["counts"]
        for source in ("watchdog", "learning"):
            assert counts.get(source + ".pump_curve.global_17", 0) == int(extended)
            assert counts[source + ".pump_curve.applied"] == 1
            assert counts[source + ".pump_curve.reason.layout"] == 3
    finally:
        asyncio.run(engine.http.close())
        engine.database.close()


@pytest.mark.parametrize("boost", [0, 10, 28, 100])
def test_current_and_swept_pool_have_identical_price_and_cover(decoder, boost):
    # The successor slot has paid both buckets. Its all-zero tail records both buckets.
    swept = refresh(
        decoder, wire.SWAP, quote=wire.QUOTE, slot=102, route=wire.pool_data(adjustment=boost)
    )
    assert swept.real_quote_reserves == wire.QUOTE
    assert swept.virtual_quote_reserves == wire.QUOTE + boost
    pending = refresh(
        decoder,
        wire.SWAP,
        quote=wire.QUOTE + 28,
        route=wire.pool_data(adjustment=boost - 28, protocol=17, creator=11),
    )
    assert pending.virtual_quote_reserves == swept.virtual_quote_reserves
    assert pending.real_quote_reserves == swept.real_quote_reserves
    assert pending.reserve_fee_components == swept.reserve_fee_components


def test_signed_guard_is_distinct_from_layout_validation(decoder):
    # This truncation is a diagnostic control, not a valid historical negative-fee pool.
    prefix = wire.pool_data(adjustment=-28, protocol=17, creator=11)[:271]
    parsed = _decoded(decoder, {"raw": prefix}, wire.SWAP, "Pool")
    assert parsed["virtual_quote_reserves"] == -28
    with pytest.raises(ReserveRefreshRejected, match="^unsupported_negative_virtual_reserves$"):
        refresh(decoder, wire.SWAP, route=prefix)


@pytest.mark.parametrize(
    "raw",
    [
        wire.global_data(depth=2, minimum=0, tax=0),
        wire.global_data(depth=0, minimum=10, tax=0),
        wire.global_data(depth=0, minimum=0, tax=37),
    ],
    ids=["depth", "minimum", "creation-tax"],
)
def test_global_extension_alone_does_not_change_later_slot_fees(decoder, raw):
    result = refresh(decoder, wire.PUMP, shared=raw, slot=102)
    assert result.reserve_fee_components == (0, 6, 75)


@pytest.mark.parametrize(
    "program,raw,field",
    [
        (wire.PUMP, wire.global_data(depth=0, minimum=0, tax=0), "block0_tax_bps"),
        (wire.SWAP, wire.pool_data(), "creator_fees"),
    ],
    ids=["global", "pool"],
)
def test_complete_zero_suffix_exposes_explicit_zero(decoder, program, raw, field):
    name = "Global" if program == wire.PUMP else "Pool"
    values = _decoded(decoder, {"raw": raw}, program, name)
    assert values[field] == 0 and values["_remaining_bytes"] == 0


@pytest.mark.parametrize("size", range(246, 261))
def test_no_partial_signed_default(decoder, size):
    with pytest.raises(ReserveRefreshRejected, match="unsupported_account_layout"):
        refresh(decoder, wire.SWAP, route=wire.pool_data()[:size])


@pytest.mark.parametrize(
    "amount,adjustment,protocol,creator,reason",
    [
        (27, -27, 17, 11, "fees_exceed_quote_vault"),
        (28, -29, 17, 11, "unsupported_negative_virtual_reserves"),
        (28, -28, 17, 11, "no_executable_reserves"),
        (28, -27, 17, 11, "no_spendable_quote"),
        (2**64 - 1, 0, 2**64 - 1, 1, "fees_exceed_quote_vault"),
        (0, 2**127 - 1, 0, 0, "invalid_effective_quote"),
    ],
)
def test_inconsistent_or_unspendable_pool(decoder, amount, adjustment, protocol, creator, reason):
    route = wire.pool_data(adjustment=adjustment, protocol=protocol, creator=creator)
    with pytest.raises(ReserveRefreshRejected, match=f"^{reason}$"):
        refresh(decoder, wire.SWAP, route=route, quote=amount)
    if reason.startswith("no_"):
        view = validated_learning_state(
            original(wire.SWAP),
            wire.snapshot(wire.SWAP, route=route, quote=amount),
            decoder,
            requested_at=NOW,
            observed_at=NOW,
            allow_empty=True,
        )
        assert view.real_quote_reserves == 0
        assert view.reserve_audit["raw_quote_vault"] == 28
        assert view.reserve_audit["signed_adjustment"] == adjustment
        assert view.reserve_audit["economic_state"] == (
            "empty_route" if adjustment == -28 else reason
        )


def test_current_curve_keeps_buckets_distinct_and_creation_context(decoder):
    route = wire.curve_data()
    for slot, reason in [(100, "future_creation_slot"), (101, "creation_tax_unresolved")]:
        with pytest.raises(ReserveRefreshRejected, match=reason):
            refresh(decoder, wire.PUMP, route=route, shared=wire.global_data(tax=37), slot=slot)
    for slot, tax in [(101, 0), (102, 37)]:
        view = refresh(decoder, wire.PUMP, route=route, shared=wire.global_data(tax=tax), slot=slot)
        assert view.real_quote_reserves == 20_000_000_000
        assert view.creator == wire.key(wire.CREATOR)
        assert view.reserve_audit["tax_exempt_creator"] == wire.key(wire.USER)
        assert view.reserve_audit["creator_fee"] == 11
        assert view.reserve_audit["protocol_fees"] == 17
        assert view.reserve_audit["block0_tax_bps"] == tax


def test_repeated_learning_rpc_does_not_renew_proof(settings, monkeypatch):
    engine = Orchestrator(settings)
    state = original(wire.SWAP)
    engine.features.tokens[state.mint] = state
    calls = []
    monkeypatch.setattr(
        engine.learning, "observe_market", lambda view, *a, **k: calls.append(view) or 0
    )
    try:
        for slot in (103, 103, 102, 104):
            engine._apply_learning_reserve_result(
                {state.mint: copy.copy(state)},
                {state.mint: state},
                wire.snapshot(wire.SWAP, slot=slot),
                datetime.now(UTC),
            )
        assert [x.last_reserve_slot for x in calls] == [103, 104]
        assert state.last_reserve_slot == 0
    finally:
        asyncio.run(engine.http.close())
        engine.database.close()
