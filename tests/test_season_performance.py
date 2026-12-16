"""Receipt, ledger and mark reconciliation on disposable paper seasons."""

import asyncio
from datetime import datetime, timedelta

import pump_wire as w
import pytest
from signal_arcade.models import Side
from signal_arcade.paper.economics import MODEL
from signal_arcade.paper.performance import ReceiptTotals
from signal_arcade.paper.receipt_audit import fee_quote_replay_status
from test_broker import make_decision, make_features
from test_execution_economics import decoder  # noqa: F401
from test_investigation import observer  # noqa: F401
from test_pump_accounts import NOW, refresh
from test_results_boundaries import engine, open_trade  # noqa: F401


def test_reader_performance_is_opt_in_and_cannot_mutate_snapshot(observer):  # noqa: F811
    client, _, _ = observer
    path = "/api/v1/snapshot"
    view = client.get(path + "?performance=true").json()
    assert "provider_settings" not in view
    assert "performance" in view and view["performance"]["current"] is None
    assert "performance" not in client.get(path).json()


def test_unmatched_ledger_and_excluded_inventory_do_not_look_like_a_realized_loss(engine):  # noqa: F811
    open_trade(engine)
    p = engine.broker.positions["one"]
    p.last_marked_at -= timedelta(days=1)
    view = asyncio.run(engine.seasons_view())["performance"]
    assert view["state"] == "unreconciled"
    assert view["cash_difference_minor"] == 100
    assert view["excluded_cost_minor"] == 100
    assert view["realized_minor"] == 0
    assert view["unavailable_marks"] == 1
    assert view["executable_inventory_minor"] == 0


@pytest.fixture
def market_clock(monkeypatch):
    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return NOW

    monkeypatch.setattr("signal_arcade.paper.broker.datetime", Clock)


@pytest.mark.parametrize("priority", [0, 10_000, 25_000])
@pytest.mark.parametrize("program", [w.PUMP, w.SWAP])
def test_native_receipts_reconcile_costs_once_and_survive_cached_history(
    engine,  # noqa: F811
    decoder,  # noqa: F811
    monkeypatch,
    program,
    priority,
    market_clock,
):
    broker = engine.broker
    monkeypatch.setattr(broker.settings, "priority_fee_lamports", priority)
    state = refresh(decoder, program)
    order = broker.submit_decision(make_decision(NOW, state.mint))
    features = make_features(NOW, state.mint)
    buy = broker._fill(order, state, features, "entry", NOW, None)
    later = NOW + timedelta(seconds=1)
    assert broker.schedule_profile_transition_exits(later) == 1
    exit_order = next(o for o in broker.pending.values() if o.side == Side.SELL)
    sell = broker._fill(exit_order, state, features, "exit", later, None)
    assert buy and sell
    pnl = sell.account_net_minor - buy.account_net_minor
    assert pnl < 0
    report = asyncio.run(engine.seasons_view())["performance"]
    assert report["state"] == "reconciled"
    assert report["realized_minor"] == pnl == report["net_minor"]
    assert report["closed_gross_minor"] - report["closed_fees_minor"] == pnl
    assert report["drawdown_minor"] == report["peak_minor"] - report["starting_minor"] - pnl
    assert report["longest_losing_streak"] == report["current_losing_streak"] == 1
    assert report["by_model"][MODEL]["fills"] == 2
    assert report["cash_minor"] == engine.database.ledger_balance("cash")
    totals = report["by_model"][MODEL]
    for key in ("creator_fee", "protocol_fee", "lp_fee"):
        assert totals[key + "_lamports"] == sum(
            leg[key] for f in (buy, sell) for leg in f.execution_fee_provenance["legs"]
        )
    assert (
        totals["network_including_priority_lamports"]
        == buy.network_fee_lamports + sell.network_fee_lamports
    )
    counters = engine.monitor.snapshot()["counts"]
    for fill in (buy, sell):
        prefix = f"fill.{fill.side.value}."
        assert counters[prefix + "network"] == 5_000
        assert counters[prefix + "priority"] == priority
        assert fill.network_fee_lamports == 5_000 + priority
    if program == w.SWAP:
        # A wrong split can leave cash unchanged. Only replay detects the altered components.
        changed = buy.model_copy(deep=True)
        leg = changed.execution_fee_provenance["legs"][0]
        leg["creator_fee"] += 1
        leg["protocol_fee"] -= 1
        aggregate = ReceiptTotals()
        for item in (changed, sell):
            aggregate.observe(item, item.account_currency.value, item.account_decimals)
        aggregate.close(changed, sell, True)
        assert aggregate.report(broker.snapshot(engine.risk_mode))["state"] == "reconciled"
        assert fee_quote_replay_status(changed, order) == "mismatch"
        assert fee_quote_replay_status(buy, order) == "matched"
        assert report["closed_gross_minor"] == -40_901
        assert buy.protocol_fee_lamports + sell.protocol_fee_lamports == 421_073
        assert pnl == -40_901 - 421_073 - 2 * (5_000 + priority)
    engine._ui_seasons_cache = None
    engine._ui_leaderboard_cache["profit"] = (0, engine._ui_leaderboard_cache["profit"][1])
    assert asyncio.run(engine.seasons_view())["performance"] == report


def test_partial_exit_request_cannot_charge_for_an_unfilled_sale(engine, decoder, market_clock):  # noqa: F811
    broker = engine.broker
    state = refresh(decoder, w.SWAP)
    order = broker.submit_decision(make_decision(NOW, state.mint))
    features = make_features(NOW, state.mint)
    buy = broker._fill(order, state, features, "entry", NOW, None)
    assert buy and buy.token_units > 1
    later = NOW + timedelta(seconds=1)
    assert broker.schedule_profile_transition_exits(later) == 1
    sale = next(o for o in broker.pending.values() if o.side == Side.SELL)
    sale.requested_token_units = buy.token_units // 2
    cash = broker.cash_lamports
    assert broker._fill(sale, state, features, "partial", later, None) is None
    assert sale.order_id not in broker.pending
    assert broker.cash_lamports == engine.database.ledger_balance("cash") == cash
    assert broker.positions[state.mint].token_units == buy.token_units
    assert engine.database.list_fills() == [buy]
    assert "fill.sell.count" not in engine.monitor.snapshot()["counts"]
