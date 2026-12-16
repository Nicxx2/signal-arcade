"""Public protocol vectors through the paper broker, immutable replay and learning."""

from dataclasses import replace
from datetime import datetime, timedelta
from struct import pack, pack_into

import pump_wire as w
import pytest
from signal_arcade.database import Database
from signal_arcade.intelligence.features import TokenState
from signal_arcade.intelligence.reserve_refresh import validated_learning_state
from signal_arcade.models import QuoteCurrency, RiskMode, Side
from signal_arcade.orchestrator import Orchestrator
from signal_arcade.paper.broker import PaperBroker
from signal_arcade.paper.economics import native_market, quote_state
from signal_arcade.paper.receipt_audit import fee_quote_replay_status
from signal_arcade.providers.anchor import AnchorEventDecoder
from signal_arcade.providers.solana import SolanaLogProvider
from solders.pubkey import Pubkey
from test_broker import make_decision, make_features
from test_learning import make_decision as learning_decision
from test_learning import policy_episode_for
from test_pump_accounts import NOW, original, refresh
from test_pump_economics import component_fees, exact_input
from test_pump_events import STAMP, TRADE, logs, pool_creation, swap_trade
from test_v1104_refresh import IDL_DIR, vault


@pytest.fixture
def decoder():
    return AnchorEventDecoder([IDL_DIR / "pump.json", IDL_DIR / "pump_amm.json"])


@pytest.mark.parametrize("program", [w.PUMP, w.SWAP])
def test_account_fill_prices_and_replays_both_sides(settings, decoder, program, monkeypatch):
    class FixedClock(datetime):
        @classmethod
        def now(cls, tz=None):
            return NOW

    monkeypatch.setattr("signal_arcade.paper.broker.datetime", FixedClock)
    state = refresh(decoder, program)
    database = Database(settings.database_path)
    try:
        broker = PaperBroker(database, settings)
        broker.initialize(QuoteCurrency.SOL, 10_000_000_000)
        order = broker.submit_decision(make_decision(NOW, state.mint))
        assert order
        features = make_features(NOW, state.mint)
        buy = broker._fill(order, state, features, "entry", NOW, None)
        assert buy
        assert buy.token_units == exact_input(
            order.requested_sol_lamports,
            state.reserve_fee_components,
            state.virtual_token_reserves,
            state.virtual_quote_reserves,
        )
        assert buy.execution_model_version == "pump-native-v2"
        assert fee_quote_replay_status(buy, order) == "matched"
        assert broker._fill(order, state, features, "again", NOW, None) is None
        for version in ("unknown", "constant-product-v1"):
            invalid = buy.model_copy(update={"execution_model_version": version})
            assert fee_quote_replay_status(invalid, order) == "unavailable"
        broken = buy.model_copy(deep=True)
        broken.execution_fee_provenance["legs"][0]["creator_fee"] += 1
        assert fee_quote_replay_status(broken, order) == "mismatch"
        broken = buy.model_copy(deep=True)
        broken.execution_fee_provenance["terms"]["protocol"] = True
        assert fee_quote_replay_status(broken, order) == "invalid_inputs"
        after = NOW + timedelta(seconds=1)
        assert broker.schedule_profile_transition_exits(after) == 1
        sell_order = next(o for o in broker.pending.values() if o.side == Side.SELL)
        sell = broker._fill(sell_order, state, features, "exit", after, None)
        assert sell and sell.execution_model_version == buy.execution_model_version
        assert fee_quote_replay_status(sell, sell_order) == "matched"
        assert broker.cash_lamports == database.ledger_balance("cash")
        assert broker.cash_lamports == 10_000_000_000 - buy.net_sol_lamports + sell.net_sol_lamports
        assert not broker.positions and not broker.chronology_issues()
    finally:
        database.close()


def test_reviewed_pre_tax_generation_and_unknown_inventory(decoder):
    view = refresh(decoder, w.PUMP, shared=w.global_data()[:1096], route=w.curve_data()[:166])
    market = native_market(view)
    assert market.terms.creation == "historical"
    assert market.terms.pending_creator == 11 and market.terms.pending_protocol == 17
    assert market.terms.creator_rate == "configured"
    with pytest.raises(ValueError, match="migration evidence"):
        market.buy(40_000_000_000, 0)
    for payload in [w.curve_data()[:165], w.curve_data()[:167]]:
        with pytest.raises(ValueError):
            refresh(decoder, w.PUMP, route=payload)


def completion_view(decoder, balance):
    raw = bytearray(w.curve_data(rate=0))
    pack_into("<4Q", raw, 8, 1000, 9000, 100, 2000)
    response = w.snapshot(w.PUMP, shared=w.global_data(), route=bytes(raw))
    source = original(w.PUMP)
    ata, _ = w.derive(
        "ATokenGPvbdGVxr1b2hvZbsiqW5xWH25efTNsLJA8knL",
        w.CURVE,
        bytes(Pubkey.from_string(w.SPL)),
        w.MINT,
    )
    response["accounts"][w.key(ata)] = vault(source.mint, source.curve_address, balance)
    return validated_learning_state(source, response, decoder, requested_at=NOW, observed_at=NOW)


def test_completed_buy_and_restart_require_a_new_pool(settings, decoder):
    with pytest.raises(ValueError, match="invalid_curve_balance"):
        completion_view(decoder, 99)
    state = completion_view(decoder, 500)
    db = Database(settings.database_path)
    try:
        broker = PaperBroker(db, settings)
        broker.initialize(QuoteCurrency.SOL, 10_000_000_000)
        decision = make_decision(NOW, state.mint)
        decision.planned_order_size_sol = 0.000002006
        order = broker.submit_decision(decision)
        assert order and order.requested_sol_lamports == 2006
        features = make_features(NOW, state.mint)
        receipt = broker._fill(order, state, features, "crossing", NOW, None)
        assert receipt and len(receipt.execution_fee_provenance["legs"]) == 2
        assert receipt.token_units == 199
        # Two venue legs share one paper transaction.
        assert receipt.network_fee_lamports == 5_000 + 10_000
        assert (
            receipt.net_sol_lamports
            == 2006 + settings.network_fee_lamports + settings.priority_fee_lamports
        )
        assert fee_quote_replay_status(receipt, order) == "matched"
        restored = PaperBroker(db, settings)
        position = restored.positions[state.mint]
        assert position.requires_pool and not position.mark_is_executable
        assert "migration_route_unconfirmed" in position.mark_blockers
        assert not restored._fill(order, state, features, "again", NOW, None)
        assert len(db.list_fills()) == 1 and restored.cash_lamports == db.ledger_balance("cash")

        # A confirmed pool alone still cannot finance the sell. Only an observed
        # balance sufficient for the actual units and costs restores a mark.
        for slot, raw_quote, executable in [(102, 4001, False), (103, 50_000, True)]:
            response = w.snapshot(w.SWAP, slot=slot, quote=raw_quote)
            response["accounts"][w.key(w.BASE_VAULT)]["raw"] = w.vault(w.MINT, 301)
            at = NOW + timedelta(seconds=slot - 101)
            pool = validated_learning_state(
                original(w.SWAP), response, decoder, requested_at=at, observed_at=at
            )
            restored._mark_position(pool, features, None, at)
            assert position.mark_is_executable is executable
            assert len(db.list_fills()) == 1
        gross = 50_000 * 199 // (301 + 199)
        fees = sum(component_fees(gross, pool.reserve_fee_components))
        assert position.last_mark_lamports == (
            gross - fees - settings.network_fee_lamports - settings.priority_fee_lamports
        )
    finally:
        db.close()


def test_quote_proof_and_recovery(decoder):
    view = refresh(decoder, w.SWAP, route=w.pool_data(protocol=17, creator=11, adjustment=-28))

    def price(state, at=NOW):
        return quote_state(state, Side.BUY, 1_000_000, 125, 5, now=at, stale_after=10)

    expected = price(view)
    assert expected.terms.creator_rate == "configured"
    assert expected.terms.raw_quote == w.QUOTE
    assert price(view, NOW + timedelta(seconds=10)) == expected
    for at in (NOW - timedelta(microseconds=1), NOW + timedelta(seconds=10, microseconds=1)):
        with pytest.raises(ValueError):
            price(view, at)
    for changes in [
        dict(reserve_audit=None),
        dict(reserve_fee_components=None),
        dict(real_quote_reserves=None),
        dict(real_quote_reserves=0),
        dict(virtual_quote_reserves=view.virtual_quote_reserves + 1),
        dict(last_slot=102),
        dict(last_reserve_at=NOW - timedelta(seconds=1)),
        dict(route_verified=False),
        dict(creator=w.key(w.USER)),
        dict(reserve_lp_fee_bps=0),
        dict(reserve_blocker="missing_signed_adjustment"),
        dict(quote_mint=w.key(w.MINT)),
        dict(last_reserve_slot=0),
    ]:
        with pytest.raises(ValueError):
            price(replace(view, **changes))
    assert price(view) == expected
    disabled = bytearray(w.swap_config())
    disabled[56] = 8
    blocked = refresh(decoder, w.SWAP, shared=bytes(disabled))
    with pytest.raises(ValueError, match="buy unavailable"):
        price(blocked)
    assert native_market(blocked).sell(10**12, 5).wallet_sol_lamports > 0


def test_sizing_learning_and_ai_use_the_same_decimal_budget(settings, decoder):
    state = refresh(decoder, w.SWAP)
    engine = Orchestrator(settings)
    try:
        engine.broker.initialize(QuoteCurrency.SOL, 10_000_000_000)
        decision = learning_decision(NOW, state.mint)
        decision.planned_order_size_sol = 0.015625002
        # The old binary float conversion dropped one lamport.
        assert int(decision.planned_order_size_sol * 10**9) == 15_625_001
        assert engine.learning.register(decision, state, live=True, evaluation_actionable=True)
        seed = engine.ai_lab._prepare_outcome(decision, state)
        observation = engine.learning.observations[state.mint]
        policy = policy_episode_for(engine.learning, state.mint)
        broker_decision = make_decision(NOW, state.mint)
        broker_decision.planned_order_size_sol = decision.planned_order_size_sol
        order = engine.broker.submit_decision(broker_decision)
        assert order and order.requested_sol_lamports == 15_625_002
        fill = engine.broker._fill(order, state, make_features(NOW, state.mint), "entry", NOW, None)
        assert fill and seed
        assert (
            observation.token_units == policy.token_units == seed["token_units"] == fill.token_units
        )
        assert (
            observation.entry_cost_lamports
            == policy.entry_cost_lamports
            == seed["entry_cost_lamports"]
            == fill.net_sol_lamports
        )
        for trial in observation.size_trials.values():
            assert trial.budget_lamports == int(15_625_002 * trial.multiplier)
            assert trial.token_units == exact_input(
                trial.budget_lamports, state.reserve_fee_components, w.SUPPLY, w.QUOTE
            )
        at = NOW + timedelta(seconds=300)
        # Only the expired 60-second windows close. Both primaries can still recover.
        assert engine.learning.observe_market(state, at, live=True, cached=True) == 2
        for row in (observation, policy):
            assert row.checkpoints["60"].missing_reason == "stale_cached_route"
            assert "300" not in row.checkpoints
        assert engine.learning.observe_market(state, at, live=True, cached=True) == 0
        newer = validated_learning_state(
            state, w.snapshot(w.SWAP, slot=102), decoder, requested_at=at, observed_at=at
        )
        assert engine.learning.observe_market(newer, at, live=True, cached=True) == 2
        for row in (observation, policy):
            assert (
                row.checkpoints["300"].exit_value_lamports
                == engine.broker.positions[state.mint].last_mark_lamports
            )
    finally:
        engine.database.close()


def test_event_zero_fees_and_creation_slot_uncertainty():
    provider = SolanaLogProvider("wss://example.invalid", IDL_DIR)
    created, paid = logs(provider, w.SWAP, pool_creation(), swap_trade("BuyEvent", free=True))
    state = TokenState(mint=created.mint)
    state.apply(created)
    state.apply(paid)
    state.route_verified = True
    v = quote_state(state, Side.BUY, 1_000_000, 125, 0, now=paid.received_at, stale_after=10)
    assert v.protocol_fee_lamports == 0 and v.terms.source == "observed_event"
    assert v.token_units == exact_input(1_000_000, (0, 0, 0), w.SUPPLY, w.QUOTE - 28)
    (first,) = logs(provider, w.PUMP, TRADE, slot=101)
    curve = TokenState(mint=first.mint)
    curve.apply(first)
    assert curve.reserve_blocker == "creation_tax_unresolved"
    (second,) = logs(provider, w.PUMP, TRADE, slot=102)
    second.payload["real_token_reserves"] = 100
    curve.apply(second)
    assert native_market(curve).terms.creation == "later_slot"
    (third,) = logs(provider, w.PUMP, TRADE, slot=103)
    third.payload["ix_name"] = "multi_hop_swap"
    curve.apply(third)
    assert curve.reserve_blocker == "unsupported_multi_hop_fees"


def test_upgrade_keeps_historical_champion_without_authority(settings, monkeypatch):
    from signal_arcade.models import ChallengerSkill, LearningMode
    from signal_arcade.risk_profiles import build_season_profile
    from test_participation_progression import activate_first

    with monkeypatch.context() as previous:
        previous.setattr("signal_arcade.orchestrator.ECONOMIC_MODEL", "constant-product-v1")
        engine = Orchestrator(settings)
        try:
            engine.database.set_setting("demo_mode", False)
            engine.demo_mode = False
            profile = build_season_profile(engine.risk_mode, locked_at=NOW)
            engine.broker.initialize(
                QuoteCurrency.SOL, 10_000_000_000, profile.model_dump(mode="json")
            )
            champion = activate_first(engine.learning, ChallengerSkill.SIZING)
            locked = engine.broker.season_profile
            old = engine._configuration_fingerprint()
            assert champion.configuration_fingerprint == old
            original = {
                row.episode_id: row.model_dump_json()
                for row in engine.database.list_learning_evidence_episodes()
            }
        finally:
            engine.database.close()
    current = Orchestrator(settings)
    try:
        learner = current.learning
        assert current._configuration_fingerprint() != old
        assert learner.auto_participation and learner.mode == LearningMode.SHADOW
        assert learner.active_skill_versions == {} and learner.active_model is None
        assert current.broker.season_profile == locked
        assert learner.skill_artifacts[champion.version] == champion
        assert any(
            row.champion_version == champion.version and row.active_version is None
            for row in learner.skill_states.values()
        )
        assert {k: v.model_dump_json() for k, v in learner.evidence_episodes.items()} == original
        assert learner._current_skill_state(ChallengerSkill.SIZING) is None
    finally:
        current.database.close()


def test_pending_orders_keep_their_terms_across_a_quote_upgrade(settings):
    from signal_arcade.models import RiskMode
    from test_learning import make_state
    from test_v1104_refresh import route_fixture

    db = Database(settings.database_path)
    try:
        # Seed v1 book cost and an exit, plus a second pending entry. No pending
        # order contains a promise to execute against a specific pricing snapshot.
        old = PaperBroker(db, settings)
        old.initialize(QuoteCurrency.SOL, 10_000_000_000)
        sell_route, buy_route = [route_fixture(seed=seed) for seed in (42, 43)]
        held, pending = sell_route[0].mint, buy_route[0].mint
        at = buy_route[-1]
        entry = old.submit_decision(make_decision(at, held))
        state = make_state(held)
        state.last_reserve_at = state.last_event_at = at
        historical = old._fill(entry, state, make_features(at, held), "historical", at, None)
        assert historical and historical.execution_model_version == "constant-product-v1"
        saved = historical.model_dump_json()
        assert old.schedule_profile_transition_exits(at) == 1
        buy = old.submit_decision(make_decision(at, pending))
        assert buy
        cash = old.cash_lamports
        restored = PaperBroker(db, settings)
        assert restored.positions[held].entry_cost_lamports == historical.net_sol_lamports
        assert restored.pending == old.pending
        for route, side in [(sell_route, Side.SELL), (buy_route, Side.BUY)]:
            source, response, decoder, _ = route
            now = at + timedelta(seconds=1)
            view = validated_learning_state(
                source, response, decoder, requested_at=now, observed_at=now
            )
            order = next(o for o in restored.pending.values() if o.side == side)
            args = dict(
                features=make_features(now, source.mint),
                source_event_id="after",
                now=now,
                mode=RiskMode.BALANCED,
            )
            # Changing just a component while retaining the same proof is invalid.
            missing = replace(view, reserve_fee_components=None)
            assert not restored.process_due_orders(state=missing, **args)
            assert order.order_id in restored.pending and restored.cash_lamports == cash
            (fill,) = restored.process_due_orders(state=view, **args)
            assert fill.side == side and fill.execution_model_version == "pump-native-v2"
            assert fee_quote_replay_status(fill, order) == "matched"
            if side == Side.BUY:
                assert (
                    fill.gross_sol_lamports + fill.protocol_fee_lamports
                    <= buy.requested_sol_lamports
                )
            cash += fill.account_net_minor * (1 if side == Side.SELL else -1)
            assert not restored.process_due_orders(state=view, **args)
            assert restored.cash_lamports == db.ledger_balance("cash") == cash
        again = PaperBroker(db, settings)
        assert set(again.positions) == {pending} and not again.pending
        assert len(db.list_fills()) == 3 and not again.chronology_issues()
        assert any(row.model_dump_json() == saved for row in db.list_fills())
        assert fee_quote_replay_status(historical, entry) == "matched"
    finally:
        db.close()


@pytest.mark.parametrize("mode", list(RiskMode))
@pytest.mark.parametrize("extra", [-1, 0, 1])
def test_funding_estimate_uses_exact_trade_budget(settings, monkeypatch, mode, extra):
    from signal_arcade.paper.economics import trade_budget

    settings.priority_fee_lamports = 25_000
    db = Database(settings.database_path)
    try:
        broker = PaperBroker(db, settings)
        broker.initialize(QuoteCurrency.SOL, 939_000_210)
        size = broker.planned_order_size_sol(mode)
        if mode == RiskMode.AGGRESSIVE:
            assert size == 0.031300007
            assert broker.can_fund_permitted_entry(mode) == (True, 31_330_007)
        assert trade_budget(0.0313000079) == 31_300_007
        monkeypatch.setattr(broker, "planned_order_size_sol", lambda *a, **kw: 0.031300007)
        monkeypatch.setattr(db, "ledger_balance", lambda _: 31_330_007 + extra)
        assert broker.can_fund_permitted_entry(mode) == (extra >= 0, 31_330_007)
    finally:
        db.close()


def test_disabled_buy_survives_opposite_trade_and_broker_processing(decoder, settings):
    cfg = bytearray(w.swap_config())
    cfg[56] = 8
    state = refresh(decoder, w.SWAP, shared=bytes(cfg), route=w.pool_data(rate=0))

    def buy():
        return quote_state(
            state, Side.BUY, 1_000_000, 125, 5000, now=state.last_reserve_at, stale_after=20
        )

    with pytest.raises(ValueError):
        buy()
    provider = SolanaLogProvider("wss://example.invalid", IDL_DIR)
    _, sell = logs(
        provider,
        w.SWAP,
        pool_creation(),
        swap_trade("SellEvent", adjustment=0) + bytes(24),
        slot=102,
    )
    sell.received_at = NOW + timedelta(milliseconds=500)
    state.apply(sell)
    assert state.last_reserve_slot == 102
    assert native_market(state).sell(1_000_000_000, 0).wallet_sol_lamports > 0
    with pytest.raises(ValueError):
        buy()
    db = Database(settings.database_path)
    try:
        broker = PaperBroker(db, settings)
        broker.initialize(QuoteCurrency.SOL, 10_000_000_000)
        order = broker.submit_decision(make_decision(NOW, state.mint))
        assert order
        assert (
            broker._fill(
                order,
                state,
                make_features(sell.received_at, state.mint),
                "entry",
                sell.received_at,
                None,
            )
            is None
        )
        assert not db.list_fills() and broker.cash_lamports == 10_000_000_000
    finally:
        db.close()


def test_configuration_is_shared_ordered_and_durable(settings, decoder):
    provider = SolanaLogProvider("wss://example.invalid", IDL_DIR)
    engine = Orchestrator(settings)

    def config(slot, buy, sell):
        body = (
            w.tag("DisableEvent", "event")
            + pack("<q", STAMP)
            + w.USER
            + bytes([0, 0, 0, buy, sell])
        )
        (event,) = logs(provider, w.SWAP, body, slot=slot)
        assert not event.mint and engine._critical_event(event)
        engine.features.apply(event)
        return event

    try:
        create, trade = logs(
            provider,
            w.SWAP,
            pool_creation(),
            swap_trade("BuyEvent", adjustment=0) + bytes(24),
            slot=102,
        )
        a = engine.features.apply(create)
        b = engine.features.apply(create.model_copy(update={"mint": "second"}))
        assert a and b
        a = validated_learning_state(
            replace(original(w.SWAP), swap_permissions=a.swap_permissions),
            w.snapshot(w.SWAP),
            decoder,
            requested_at=create.received_at,
            observed_at=create.received_at,
        )
        engine.features.tokens[a.mint] = a
        config(101, 0, 1)
        engine.features.apply(trade)
        assert a.last_reserve_slot == 102
        for pool in (a, b):
            assert pool.swap_blocked(Side.SELL)
        assert not a.swap_blocked(Side.BUY)
        with pytest.raises(ValueError, match="pool_sells_disabled"):
            native_market(a).sell(1_000_000_000, 0)
        config(101, 1, 0)
        config(100, 0, 0)
        malformed = config(101, 0, 0)
        malformed.slot = 103
        del malformed.payload["disable_buy"]
        engine.features.apply(malformed)
        engine.features.apply(trade)
        assert a.swap_blocked(Side.BUY) and a.swap_blocked(Side.SELL)
        assert engine.broker.swap_permissions.mark_blocked(trade.received_at)
        permissions = PaperBroker(engine.database, settings).swap_permissions
        assert permissions.flags == 24 and permissions.slot == 101
        config(103, 0, 0)
        assert a.swap_blocked(Side.SELL) and b.swap_blocked(Side.BUY)
        engine.features.apply(trade.model_copy(update={"slot": 104, "event_id": "newer"}))
        assert not a.swap_blocked(Side.SELL) and not a.swap_blocked(Side.BUY)
        assert native_market(a).sell(1_000_000_000, 0).wallet_sol_lamports > 0
        assert b.swap_blocked(Side.SELL)
        assert PaperBroker(engine.database, settings).swap_permissions.sell_from == 103
    finally:
        engine.database.close()


def test_rpc_restriction_reaches_all_pools_even_when_sell_snapshot_rejected(decoder):
    from signal_arcade.intelligence.features import SwapPermissions
    from signal_arcade.intelligence.reserve_refresh import ReserveRefreshRejected

    permissions = SwapPermissions()
    first = replace(original(w.SWAP), swap_permissions=permissions)
    other = replace(first, mint="other")
    cfg = bytearray(w.swap_config())
    cfg[56] = 24
    snapshot = w.snapshot(w.SWAP, shared=bytes(cfg))

    def refresh_at(slot):
        return validated_learning_state(
            first, {**snapshot, "slot": slot}, decoder, requested_at=NOW, observed_at=NOW
        )

    with pytest.raises(ReserveRefreshRejected, match="pool_sells_disabled"):
        refresh_at(103)
    assert first.last_reserve_slot == 0 and other.swap_blocked(Side.SELL)
    snapshot = w.snapshot(w.SWAP)
    delayed = refresh_at(102)
    assert delayed.swap_blocked(Side.BUY)
    current = refresh_at(104)
    assert not current.swap_blocked(Side.BUY) and not current.swap_blocked(Side.SELL)
    assert other.swap_blocked(Side.SELL)


def test_global_sides_gate_ai_sizing_checkpoints_and_migration(settings, decoder):
    engine = Orchestrator(settings)
    try:
        gate = engine.features.swap_permissions
        state = replace(refresh(decoder, w.SWAP), swap_permissions=gate)
        decision = learning_decision(NOW, state.mint)
        assert engine.ai_lab._prepare_outcome(decision, state)
        gate.observe(101, 8, NOW)
        assert not engine.ai_lab._prepare_outcome(decision, state)
        assert not engine.learning.register(decision, state, live=True, evaluation_actionable=True)
        curve = replace(completion_view(decoder, 500), swap_permissions=gate)
        with pytest.raises(ValueError, match="pool_buys_disabled"):
            native_market(curve).buy(2006, 0)
        state = validated_learning_state(
            state, w.snapshot(w.SWAP, slot=102), decoder, requested_at=NOW, observed_at=NOW
        )
        assert engine.learning.register(decision, state, live=True, evaluation_actionable=True)
        due = NOW + timedelta(seconds=60)
        gate.observe(103, 16, due)
        state = replace(state, last_reserve_at=due, last_reserve_slot=103)
        assert not engine.learning.observe_market(state, due, live=True)
        episode = policy_episode_for(engine.learning, state.mint)
        assert all(not trial.checkpoints for trial in episode.size_trials.values())
        later = due + timedelta(seconds=1)
        fresh = validated_learning_state(
            state, w.snapshot(w.SWAP, slot=104), decoder, requested_at=later, observed_at=later
        )
        assert engine.learning.observe_market(fresh, later, live=True) == 2
        assert episode.checkpoints["60"].reserve_observed_at == later
        assert episode.size_trials["1"].checkpoints["60"].exit_value_lamports > 0
    finally:
        engine.database.close()
