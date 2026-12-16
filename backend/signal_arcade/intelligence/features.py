from __future__ import annotations

import math
from collections import Counter, defaultdict, deque
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from itertools import pairwise
from threading import RLock
from typing import Any

from ..models import DataValue, EventKind, FeatureSnapshot, MarketEvent, Side
from ..providers.pump import PUMP_AMM_PROGRAM, U64_MAX, pool_reserves
from .activity import ACTIVITY_UNITS, ActivityMetric, activity_metrics

LAMPORTS_PER_SOL = 1_000_000_000
PUMP_TOKEN_DECIMALS = 1_000_000
WRAPPED_SOL_MINT = "So11111111111111111111111111111111111111112"
NATIVE_SOL_MINT = "11111111111111111111111111111111"
SPL_TOKEN_PROGRAM = "TokenkegQfeZyiNwAJbNbGKPFXCWuBvf9Ss623VQ5DA"  # noqa: S105
TOKEN_2022_PROGRAM = "TokenzQdBNbLqP5VEhdkAS6EPFLC1PHnBqCXEpPxuEb"  # noqa: S105


def _value(payload: dict[str, Any], *keys: str, default: Any = None) -> Any:
    for key in keys:
        if key in payload and payload[key] is not None:
            return payload[key]
    return default


def _number(payload: dict[str, Any], *keys: str, default: int = 0) -> int:
    value = _value(payload, *keys, default=default)
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


@dataclass(slots=True)
class TradeObservation:
    received_at: datetime
    slot: int
    side: Side
    user: str
    token_units: int
    quote_lamports: int
    price_sol: float
    signature: str = ""
    venue: str = "pump_curve"


IntegrityMetric = tuple[float | None, float, str | None]


@dataclass(slots=True)
class RollingTradeMetrics:
    """At-most-one-second structural view of the bounded five-minute trade window."""

    computed_at: datetime
    venue: str
    trades_1m: tuple[TradeObservation, ...]
    trades_5m: tuple[TradeObservation, ...]
    buys_1m: int
    buys_5m: int
    buy_ratio: float
    users: frozenset[str]
    wallet_volume_hhi: float
    repeated_amount_ratio: float
    same_slot_ratio: float
    integrity: dict[str, IntegrityMetric]
    activity: dict[str, ActivityMetric] | None
    window_span_seconds: float
    buffer_saturated: bool
    momentum_1m: float
    momentum_5m: float
    drawdown_5m: float
    volume_5m_sol: float


class SwapPermissions:
    """One GlobalConfig per PumpSwap program, independent of pool reserve updates."""

    def __init__(self, restored: Any = None, save: Callable[[dict[str, Any]], None] | None = None):
        self._save = save
        self.slot = self.flags = self.buy_from = self.sell_from = 0
        self.sell_resumed: datetime | None = None
        if restored is not None:
            try:
                keys = ("slot", "flags", "buy_from", "sell_from")
                if not all(type(restored[k]) is int and 0 <= restored[k] <= U64_MAX for k in keys):
                    raise ValueError
                slot, flags, buy, sell = (restored[k] for k in keys)
                when = datetime.fromisoformat(restored["resumed"]) if sell else None
                if flags & ~24 or max(buy, sell) > slot or (when and not when.tzinfo):
                    raise ValueError
                self.slot, self.flags, self.buy_from, self.sell_from, self.sell_resumed = (
                    slot,
                    flags,
                    buy,
                    sell,
                    when,
                )
            except (ValueError, KeyError, TypeError):
                self.flags = 24

    def observe(self, slot: int, mask: int, at: datetime) -> None:
        if not 0 < slot <= U64_MAX or slot < self.slot:
            return
        # A slot alone gives no ordering inside the block. Resolve conflicts conservatively.
        mask = (mask & 24) | (self.flags if slot == self.slot else 0)
        if self.flags == mask and (not mask or slot == self.slot):
            self.slot = slot
            return
        released = self.flags & ~mask
        if released & 8:
            self.buy_from = slot
        if released & 16:
            self.sell_from = slot
            self.sell_resumed = at
        self.slot, self.flags = slot, mask
        if self._save:
            self._save(
                dict(
                    slot=slot,
                    flags=mask,
                    buy_from=self.buy_from,
                    sell_from=self.sell_from,
                    resumed=self.sell_resumed.isoformat() if self.sell_resumed else None,
                )
            )

    def blocked(self, side: Side, reserve_slot: int) -> bool:
        if side == Side.BUY:
            return bool(self.flags & 8) or reserve_slot < self.buy_from
        return bool(self.flags & 16) or reserve_slot < self.sell_from

    def mark_blocked(self, marked_at: datetime | None) -> bool:
        return bool(self.flags & 16) or bool(
            self.sell_resumed and (not marked_at or marked_at <= self.sell_resumed)
        )


def swap_configuration(event: MarketEvent) -> bool:
    return bool(
        event.kind == EventKind.MARKET
        and event.source == f"solana:{PUMP_AMM_PROGRAM}"
        and event.payload.get("event_name") == "DisableEvent"
        and event.signature
        and event.slot
        and type(event.payload.get("disable_buy")) is bool
        and type(event.payload.get("disable_sell")) is bool
    )


@dataclass(slots=True)
class TokenState:
    mint: str
    name: str = "Unknown token"
    symbol: str = "?"
    identity_source: str = "unavailable"
    uri: str = ""
    creator: str = ""
    venue: str = "pump_curve"
    curve_address: str = ""
    pool_address: str = ""
    pool_base_token_account: str = ""
    pool_quote_token_account: str = ""
    quote_mint: str = WRAPPED_SOL_MINT
    route_verified: bool = False
    token_program: str = ""
    created_at: datetime | None = None
    last_event_at: datetime | None = None
    last_event_id: str | None = None
    last_slot: int = 0
    last_reserve_at: datetime | None = None
    last_reserve_slot: int = 0
    reserve_source: str = ""
    protocol_observation: bool = False
    event_raw_quote: int | None = None
    first_curve_slot: int | None = None
    reserve_blocker: str | None = None
    reserve_audit: dict[str, Any] | None = None
    reserve_fee_components: tuple[int, ...] | None = None
    reserve_lp_fee_bps: int = 0
    # Exact provenance for the reserve state used by paper execution. These fields are kept in
    # memory and copied into immutable fill receipts; raw trade rows may later be pruned.
    last_reserve_event_id: str | None = None
    last_reserve_signature: str | None = None
    virtual_token_reserves: int = 0
    virtual_quote_reserves: int = 0
    real_token_reserves: int = 0
    # Exact spendable quote liquidity when the source exposes it. None keeps legacy/replay
    # evidence usable without pretending that an unobserved vault balance is zero.
    real_quote_reserves: int | None = None
    initial_real_token_reserves: int = 0
    token_total_supply: int = 0
    complete: bool = False
    fee_bps: int = 0
    trades: deque[TradeObservation] = field(default_factory=lambda: deque(maxlen=5_000))
    last_evicted_trade: TradeObservation | None = None
    rolling_trade_metrics: RollingTradeMetrics | None = None
    sources: set[str] = field(default_factory=set)
    enrichment: dict[str, Any] = field(default_factory=dict)
    enrichment_times: dict[str, datetime] = field(default_factory=dict)

    swap_permissions: SwapPermissions | None = field(default=None, compare=False, repr=False)

    def swap_blocked(self, side: Side) -> bool:
        return (
            self.venue == "pump_swap"
            and self.swap_permissions is not None
            and self.swap_permissions.blocked(side, self.last_reserve_slot)
        )

    def apply(self, event: MarketEvent) -> None:
        payload = event.payload
        # The live orchestrator rejects queue-order and slot regressions before this method. A
        # monotonic effective timestamp is still required for direct integrations and for the
        # rare case where a host clock is corrected backwards while slots continue forwards.
        effective_at = max(
            observed_at
            for observed_at in (
                event.received_at,
                self.last_event_at,
                self.last_reserve_at,
            )
            if observed_at is not None
        )
        is_amm = "pAMMBay6" in event.source or str(payload.get("event_name", "")).lower() in {
            "buyevent",
            "sellevent",
            "createpoolevent",
        }
        if (
            (event.slot and event.slot < max(self.last_slot, self.last_reserve_slot))
            or (
                event.slot
                and event.slot == max(self.last_slot, self.last_reserve_slot)
                and event.received_at < effective_at
            )
            or event.event_id == self.last_event_id
            or (self.venue == "pump_swap" and self.route_verified and not is_amm)
            or (event.mint and event.mint != self.mint)
        ):
            return
        # Sweeps preserve price and cover. Post-completion legs remain transaction
        # evidence only. None of these can renew a route or change its identity.
        if event.kind == EventKind.MARKET and (
            payload.get("event_name")
            in {"PostCompleteBuyEvent", "SweepPoolFeeEvent", "SweepBondingCurveFeeEvent"}
            or (payload.get("pool") and payload["pool"] != self.pool_address)
        ):
            return
        if event.kind != EventKind.MARKET:
            self.last_event_at = effective_at
            self.last_event_id = event.event_id
        self.last_slot = max(self.last_slot, event.slot or 0)
        self.sources.add(event.source)
        curve = _value(payload, "bonding_curve", "bondingCurve")
        if isinstance(curve, str) and 30 <= len(curve) <= 50:
            self.curve_address = curve
        quote_mint = _value(payload, "quote_mint", "quoteMint")
        # Once an AMM route is confirmed from its exact program-owned Pool account, later log
        # payloads for that same pool cannot replace the pinned quote. A newly observed pool below
        # clears route verification and may carry an untrusted provisional quote until RPC checks
        # it.
        if isinstance(quote_mint, str) and not (self.venue == "pump_swap" and self.route_verified):
            self.quote_mint = quote_mint
        token_program = _value(payload, "token_program", "tokenProgram")
        if isinstance(token_program, str):
            self.token_program = token_program
        latest_creator = _value(
            payload,
            "new_coin_creator",
            "newCoinCreator",
            "new_creator",
            "newCreator",
            "coin_creator",
            "coinCreator",
            "creator",
        )
        if isinstance(latest_creator, str) and event.kind == EventKind.MARKET:
            self.creator = latest_creator
        if event.kind == EventKind.CREATE:
            name = _bounded_display_text(_value(payload, "name"), 100)
            symbol = _bounded_display_text(_value(payload, "symbol"), 30)
            if name:
                self.name = name
            if symbol:
                self.symbol = symbol
            if name or symbol:
                self.identity_source = "pump_create_event"
            self.uri = str(_value(payload, "uri", default=""))[:500]
            self.creator = str(
                _value(
                    payload,
                    "coin_creator",
                    "coinCreator",
                    "creator",
                    "user",
                    default="",
                )
            )
            timestamp = _number(payload, "timestamp")
            self.created_at = (
                datetime.fromtimestamp(timestamp, UTC)
                if 1_500_000_000 < timestamp < 253402300800
                else effective_at
            )
            self.token_total_supply = _number(
                payload, "token_total_supply", "tokenTotalSupply", default=self.token_total_supply
            )
        if event.kind in {EventKind.COMPLETE, EventKind.MIGRATE}:
            self.complete = True
        if is_amm:
            self.venue = "pump_swap"
            pool = _value(payload, "pool")
            if isinstance(pool, str) and pool != self.pool_address:
                self.pool_address = pool
                self.pool_base_token_account = self.pool_quote_token_account = ""
                self.route_verified = False
                self._clear_provenance()
                if isinstance(quote_mint, str):
                    self.quote_mint = quote_mint
        self._observe_reserves(event, effective_at, is_amm)
        # A reported trade can establish activity without establishing new depth.
        if event.kind == EventKind.TRADE:
            if isinstance(latest_creator, str) and self.last_reserve_event_id == event.event_id:
                self.creator = latest_creator
            self._apply_trade(event, effective_at=effective_at)

    def _clear_provenance(self) -> None:
        self.reserve_fee_components = None
        self.reserve_lp_fee_bps = self.fee_bps = 0
        self.reserve_audit = None
        self.event_raw_quote = None

    def _observe_reserves(self, event: MarketEvent, at: datetime, is_amm: bool) -> None:
        """Publish a complete pair or block use of the previous observation."""
        payload = event.payload
        name = payload.get("event_name")
        wire = "_remaining_bytes" in payload
        if event.kind == EventKind.MARKET and name not in {
            "DepositEvent",
            "WithdrawEvent",
            "BoostBuyAndBurnEvent",
        }:
            if isinstance(name, str) and ("Creator" in name or "Cto" in name):
                self._clear_provenance()
                self.reserve_blocker = "creator_terms_changed"
            return
        if event.kind in {EventKind.COMPLETE, EventKind.MIGRATE}:
            self.reserve_blocker = "migration_route_unconfirmed"
            return
        if is_amm:
            base = _value(
                payload,
                "pool_base_token_reserves",
                "poolBaseTokenReserves",
                "pool_base_amount",
                "poolBaseAmount",
                "base_reserves_after",
                "baseReservesAfter",
            )
            raw = _value(
                payload,
                "pool_quote_token_reserves",
                "poolQuoteTokenReserves",
                "pool_quote_amount",
                "poolQuoteAmount",
                "real_quote_reserves_after",
                "realQuoteReservesAfter",
            )
            adjustment = _value(payload, "virtual_quote_reserves", "virtualQuoteReserves")
            if adjustment is None and event.kind == EventKind.MARKET and (wire or event.slot):
                self.reserve_blocker = "missing_signed_adjustment"
                return
            # Legacy observations may describe raw amounts. They do not prove
            # executable depth in the absence of signed adjustment evidence.
            if adjustment is None:
                adjustment = 0
            if type(raw) is not int or not 0 <= raw <= U64_MAX or type(adjustment) is not int:
                self.reserve_blocker = "invalid_pool_reserves"
                return
            effective = raw + adjustment
            inventory = base
            cover = None
            if event.kind == EventKind.CREATE or (
                event.kind == EventKind.MARKET and not wire and event.slot is None
            ):
                cover = raw
            elif (
                payload.get("can_boost") is False
                and adjustment <= 0
                and "virtual_quote_reserves" in payload
            ):
                # With no boost the signed value equals minus all pending fees.
                cover = effective
        else:
            base = _value(payload, "virtual_token_reserves", "virtualTokenReserves")
            effective = _value(
                payload,
                "virtual_quote_reserves",
                "virtualQuoteReserves",
                "virtual_sol_reserves",
                "virtualSolReserves",
            )
            inventory = _value(payload, "real_token_reserves", "realTokenReserves")
            cover = _value(
                payload,
                "real_quote_reserves",
                "realQuoteReserves",
                "real_sol_reserves",
                "realSolReserves",
            )
            # Slotless non-chain integrations can supply activity separately
            # from an external reserve view. Leave that view and its clock alone.
            if (
                event.slot is None
                and not wire
                and not event.source.startswith("solana:")
                and base is effective is inventory is cover is None
            ):
                return
        if (
            type(base) is not int
            or not 0 < base <= U64_MAX
            or type(effective) is not int
            or not 0 < effective <= U64_MAX
            or (
                inventory is not None
                and (type(inventory) is not int or not 0 <= inventory <= U64_MAX)
            )
            or (cover is not None and (type(cover) is not int or not 0 <= cover <= U64_MAX))
        ):
            self.reserve_blocker = "incomplete_or_invalid_depth"
            return
        # Cashback, buyback, holder rewards and block0_fee are already included.
        keys = (
            (
                ("lp_fee_basis_points", "lpFeeBasisPoints"),
                ("protocol_fee_basis_points", "protocolFeeBasisPoints"),
                ("coin_creator_fee_basis_points", "coinCreatorFeeBasisPoints"),
            )
            if is_amm
            else (
                ("fee_basis_points", "feeBasisPoints"),
                ("creator_fee_basis_points", "creatorFeeBasisPoints"),
            )
        )
        rates = tuple(_value(payload, *pair) for pair in keys)
        blocker = None
        self._clear_provenance()
        if all(type(rate) is int and 0 <= rate <= 5000 for rate in rates) and sum(rates) <= 5000:
            components = rates if is_amm else (0, *rates)
            self.reserve_fee_components = components
            self.reserve_lp_fee_bps = components[0]
            self.fee_bps = sum(components)
        elif wire or any(rate is not None for rate in rates):
            blocker = "fee_evidence_unavailable"
        if is_amm and (cover is None or event.kind == EventKind.MARKET):
            blocker = "spendable_quote_unknown"
        elif payload.get("quote_transfer_fee") or payload.get("block0_fee"):
            blocker = "unsupported_trade_fee_context"
        elif wire and (inventory is None or cover is None):
            blocker = "incomplete_reserves"
        elif wire and not event.slot:
            blocker = "missing_reserve_slot"
        self.protocol_observation = wire or event.source.startswith("solana:")
        if self.protocol_observation:
            if is_amm:
                self.event_raw_quote = raw
            elif event.slot:
                # A first trade may be by the exempt signer. Its zero tax does
                # not establish the rate for a different trader in this slot.
                self.first_curve_slot = self.first_curve_slot or event.slot
                if event.slot <= self.first_curve_slot and "block0_fee" in payload:
                    blocker = blocker or "creation_tax_unresolved"
            if payload.get("ix_name") == "multi_hop_swap":
                blocker = "unsupported_multi_hop_fees"
        self.reserve_blocker = blocker
        self.virtual_token_reserves = base
        self.virtual_quote_reserves = effective
        self.real_quote_reserves = cover
        self.real_token_reserves = inventory if inventory is not None else 0
        if self.initial_real_token_reserves == 0:
            self.initial_real_token_reserves = self.real_token_reserves
        self.last_reserve_at = at
        self.last_reserve_slot = max(self.last_reserve_slot, event.slot or 0)
        self.reserve_source = event.source
        self.last_reserve_event_id = event.event_id
        self.last_reserve_signature = event.signature

    def _apply_trade(self, event: MarketEvent, *, effective_at: datetime) -> None:
        payload = event.payload
        event_name = str(payload.get("event_name") or "").lower()
        is_buy = _value(payload, "is_buy", "isBuy")
        if is_buy is None:
            is_buy = "buy" in event_name
        side = Side.BUY if bool(is_buy) else Side.SELL
        token_units = _number(
            payload,
            "token_amount",
            "tokenAmount",
            "base_amount_out" if side == Side.BUY else "base_amount_in",
            "baseAmountOut" if side == Side.BUY else "baseAmountIn",
        )
        quote_lamports = _number(
            payload,
            "sol_amount",
            "solAmount",
            "quote_amount_in" if side == Side.BUY else "quote_amount_out",
            "quoteAmountIn" if side == Side.BUY else "quoteAmountOut",
        )
        price = self.price_sol if self.reserve_blocker is None else 0.0
        if token_units > 0 and quote_lamports > 0:
            price = (quote_lamports / LAMPORTS_PER_SOL) / (token_units / PUMP_TOKEN_DECIMALS)
        # Every trade-derived feature uses at most five minutes. Keep the inclusive boundary
        # and the separate capacity-eviction marker: expired trades are not missing evidence.
        # effective_at is monotonic even when a source/host timestamp moves backwards.
        cutoff = effective_at - timedelta(seconds=300)
        while self.trades and self.trades[0].received_at < cutoff:
            self.trades.popleft()
        if self.trades.maxlen is not None and len(self.trades) >= self.trades.maxlen:
            self.last_evicted_trade = self.trades[0]
        self.trades.append(
            TradeObservation(
                received_at=effective_at,
                slot=event.slot or 0,
                side=side,
                user=str(_value(payload, "user", default="unknown")),
                token_units=max(0, token_units),
                quote_lamports=max(0, quote_lamports),
                price_sol=max(0.0, price),
                signature=event.signature or "",
                venue=self.venue,
            )
        )

    @property
    def price_sol(self) -> float:
        if self.virtual_token_reserves <= 0 or self.virtual_quote_reserves <= 0:
            return 0.0
        return (self.virtual_quote_reserves / LAMPORTS_PER_SOL) / (
            self.virtual_token_reserves / PUMP_TOKEN_DECIMALS
        )


class FeatureEngine:
    def __init__(self, *, stale_market_seconds: int = 20) -> None:
        self.tokens: dict[str, TokenState] = {}
        self.swap_permissions = SwapPermissions()
        self.stale_market_seconds = stale_market_seconds
        # UI snapshots are assembled in a worker thread so large database reads cannot
        # stall the market event loop. Protect the in-memory feature state while that
        # thread reads it; otherwise a live trade can mutate a deque mid-snapshot.
        self._lock = RLock()

    def apply(self, event: MarketEvent) -> TokenState | None:
        with self._lock:
            if swap_configuration(event):
                mask = 8 * event.payload["disable_buy"] + 16 * event.payload["disable_sell"]
                self.swap_permissions.observe(event.slot or 0, mask, event.received_at)
                return None
            mint = event.mint
            if not mint:
                return None
            state = self.tokens.get(mint)
            if state is None:
                # A maintenance log can have no associated market activity. Such
                # tokens have no last_event_at and could otherwise evade pruning.
                if event.kind == EventKind.MARKET:
                    return None
                state = TokenState(mint=mint, swap_permissions=self.swap_permissions)
                self.tokens[mint] = state
            event_is_amm = "pAMMBay6" in event.source or str(
                event.payload.get("event_name", "")
            ).lower() in {"buyevent", "sellevent", "createpoolevent"}
            if (
                event.kind == EventKind.TRADE
                and state.venue == "pump_swap"
                and state.route_verified
                and not event_is_amm
            ):
                return state
            state.apply(event)
            return state

    def add_enrichment(
        self,
        mint: str,
        data: dict[str, Any],
        at: datetime | None = None,
        *,
        source: str,
    ) -> None:
        with self._lock:
            state = self.tokens.get(mint)
            if state is None:
                return
            state.enrichment.update(data)
            state.enrichment_times[source] = at or datetime.now(UTC)
            if source == "dexscreener":
                fallback_name = _bounded_display_text(data.get("base_token_name"), 100)
                fallback_symbol = _bounded_display_text(data.get("base_token_symbol"), 30)
                identity_added = False
                if state.name == "Unknown token" and fallback_name:
                    state.name = fallback_name
                    identity_added = True
                if state.symbol == "?" and fallback_symbol:
                    state.symbol = fallback_symbol
                    identity_added = True
                if identity_added:
                    state.identity_source = (
                        "dexscreener"
                        if state.identity_source == "unavailable"
                        else "pump_create_event+dexscreener"
                    )

    def prune(self, inactive_before: datetime, keep_mints: set[str]) -> int:
        with self._lock:
            stale = [
                mint
                for mint, state in self.tokens.items()
                if mint not in keep_mints
                and state.last_event_at is not None
                and state.last_event_at < inactive_before
            ]
            for mint in stale:
                self.tokens.pop(mint, None)
            return len(stale)

    def snapshot(
        self, mint: str, now: datetime | None = None, *, include_activity: bool = True
    ) -> FeatureSnapshot | None:
        with self._lock:
            state = self.tokens.get(mint)
            if state is None:
                return None
            return self._snapshot_state(
                state, now or datetime.now(UTC), include_activity=include_activity
            )

    def position_snapshot(
        self,
        mint: str,
        now: datetime | None = None,
    ) -> FeatureSnapshot | None:
        """Build a held-position snapshot whose route freshness may come from exact RPC state."""

        with self._lock:
            state = self.tokens.get(mint)
            if state is None:
                return None
            return self._snapshot_state(state, now or datetime.now(UTC), position_mark=True)

    def confirm_pumpswap_route(
        self,
        mint: str,
        *,
        pool_address: str,
        quote_mint: str,
        pool_base_token_account: str = "",
        pool_quote_token_account: str = "",
    ) -> bool:
        """Apply a route only after its on-chain Pool account has been decoded and matched."""

        with self._lock:
            state = self.tokens.get(mint)
            if (
                state is None
                or state.venue != "pump_swap"
                or not pool_address
                or state.pool_address != pool_address
            ):
                return False
            state.quote_mint = quote_mint
            if pool_base_token_account:
                state.pool_base_token_account = pool_base_token_account
            if pool_quote_token_account:
                state.pool_quote_token_account = pool_quote_token_account
            state.route_verified = True
            return True

    def refresh_pump_curve(
        self,
        mint: str,
        *,
        curve_address: str,
        values: dict[str, Any],
        slot: int,
        at: datetime,
        observation_id: str,
    ) -> bool:
        with self._lock:
            state = self.tokens.get(mint)
            if (
                state is None
                or state.venue != "pump_curve"
                or not curve_address
                or state.curve_address != curve_address
                or not observation_id
                or slot < max(state.last_slot, state.last_reserve_slot)
                or (state.last_reserve_slot > 0 and slot <= state.last_reserve_slot)
            ):
                return False
            virtual_token = _number(values, "virtual_token_reserves")
            virtual_quote = _number(
                values,
                "virtual_quote_reserves",
                "virtual_sol_reserves",
            )
            real_token = _number(values, "real_token_reserves")
            real_quote = _number(
                values,
                "real_quote_reserves",
                "real_sol_reserves",
                default=-1,
            )
            quote_mint = values.get("quote_mint")
            if (
                not 0 < virtual_token <= U64_MAX
                or not 0 < virtual_quote <= U64_MAX
                or not 0 <= real_token <= U64_MAX
                or not 0 <= real_quote <= U64_MAX
                or "real_token_reserves" not in values
                or slot <= 0
            ):
                return False
            if isinstance(quote_mint, str) and quote_mint != state.quote_mint:
                return False
            state.virtual_token_reserves = virtual_token
            state.virtual_quote_reserves = virtual_quote
            state.real_token_reserves = real_token
            state.real_quote_reserves = real_quote
            state._clear_provenance()
            state.reserve_blocker = "fee_evidence_unavailable"
            state.token_total_supply = max(
                state.token_total_supply,
                _number(values, "token_total_supply"),
            )
            state.complete = bool(values.get("complete", state.complete))
            state.last_reserve_at = max(state.last_reserve_at, at) if state.last_reserve_at else at
            state.last_reserve_slot = slot
            state.reserve_source = "solana_rpc:position_watchdog"
            state.last_reserve_event_id = observation_id
            state.last_reserve_signature = None
            return True

    def apply_validated_watchdog_snapshot(self, snapshot: TokenState) -> bool:
        """Apply all validated reserve fields atomically, including verified empty routes."""
        with self._lock:
            state = self.tokens.get(snapshot.mint)
            if (
                state is None
                or state.venue != snapshot.venue
                or state.curve_address != snapshot.curve_address
                or state.pool_address != snapshot.pool_address
                or state.pool_base_token_account != snapshot.pool_base_token_account
                or state.pool_quote_token_account != snapshot.pool_quote_token_account
                or snapshot.last_reserve_slot < state.last_slot
                or snapshot.last_reserve_slot <= state.last_reserve_slot
                or snapshot.reserve_audit is None
            ):
                return False
            if snapshot.swap_permissions is not None and snapshot.last_reserve_at:
                proof = snapshot.swap_permissions
                self.swap_permissions.observe(proof.slot, proof.flags, snapshot.last_reserve_at)
                state.swap_permissions = self.swap_permissions
            for name in (
                "virtual_token_reserves",
                "virtual_quote_reserves",
                "real_token_reserves",
                "real_quote_reserves",
                # Commit the account-verified quote together with its reserves and proof.
                # This also repairs older snapshots that incorrectly verified a cached quote.
                "quote_mint",
                "route_verified",
                "creator",
                "reserve_blocker",
                "fee_bps",
                "reserve_fee_components",
                "reserve_lp_fee_bps",
                "protocol_observation",
                "event_raw_quote",
                "reserve_audit",
                "last_reserve_at",
                "last_reserve_slot",
            ):
                setattr(state, name, getattr(snapshot, name))
            state.reserve_source = "solana_rpc:position_watchdog"
            state.last_reserve_event_id = f"solana-rpc:{snapshot.last_reserve_slot}:{snapshot.mint}"
            state.last_reserve_signature = None
            return True

    def refresh_pumpswap_reserves(
        self,
        mint: str,
        *,
        pool_address: str,
        base_token_account: str,
        quote_token_account: str,
        base_amount: int,
        quote_amount: int,
        virtual_quote_reserves: int,
        protocol_fees: int = 0,
        creator_fees: int = 0,
        slot: int,
        at: datetime,
        observation_id: str,
    ) -> bool:
        with self._lock:
            state = self.tokens.get(mint)
            if (
                state is None
                or state.venue != "pump_swap"
                or not state.route_verified
                or state.pool_address != pool_address
                or state.pool_base_token_account != base_token_account
                or state.pool_quote_token_account != quote_token_account
                or not observation_id
                or slot < max(state.last_slot, state.last_reserve_slot)
                or (state.last_reserve_slot > 0 and slot <= state.last_reserve_slot)
                or type(base_amount) is not int
                or not 0 < base_amount <= U64_MAX
                or slot <= 0
            ):
                return False
            try:
                price, cover = pool_reserves(
                    quote_amount, virtual_quote_reserves, protocol_fees, creator_fees
                )
            except ValueError:
                return False
            if not price or not cover:
                return False
            state._clear_provenance()
            state.reserve_blocker = "fee_evidence_unavailable"
            state.virtual_token_reserves = base_amount
            state.real_token_reserves = base_amount
            state.virtual_quote_reserves = price
            state.real_quote_reserves = cover
            if state.initial_real_token_reserves == 0:
                state.initial_real_token_reserves = base_amount
            state.last_reserve_at = max(state.last_reserve_at, at) if state.last_reserve_at else at
            state.last_reserve_slot = slot
            state.reserve_source = "solana_rpc:position_watchdog"
            state.last_reserve_event_id = observation_id
            state.last_reserve_signature = None
            return True

    def _snapshot_state(
        self,
        state: TokenState,
        now: datetime,
        *,
        position_mark: bool = False,
        include_activity: bool = False,
        value_names: frozenset[str] | None = None,
    ) -> FeatureSnapshot:
        last_event = state.last_event_at or state.created_at or now
        freshness = max(0.0, (now - last_event).total_seconds())
        reserve_at = state.last_reserve_at or last_event
        reserve_freshness = max(0.0, (now - reserve_at).total_seconds())
        route_freshness = reserve_freshness if position_mark else freshness
        created = state.created_at or last_event
        age = max(0.0, (now - created).total_seconds())
        rolling = _rolling_trade_metrics(state, now)
        trades_1m = rolling.trades_1m
        trades_5m = rolling.trades_5m
        buys_1m = rolling.buys_1m
        buys_5m = rolling.buys_5m
        sells_5m = len(trades_5m) - buys_5m
        buy_ratio = rolling.buy_ratio
        users = rolling.users
        hhi = rolling.wallet_volume_hhi
        repeated_ratio = rolling.repeated_amount_ratio
        same_slot_ratio = rolling.same_slot_ratio
        integrity = rolling.integrity
        creator_sells = sum(
            trade.side == Side.SELL and trade.user == state.creator for trade in trades_5m
        )
        progress = 0.0
        if state.initial_real_token_reserves > 0 and state.real_token_reserves >= 0:
            progress = 1 - state.real_token_reserves / state.initial_real_token_reserves
        progress = min(1.0, max(0.0, progress))
        momentum_1m = rolling.momentum_1m
        momentum_5m = rolling.momentum_5m
        drawdown = rolling.drawdown_5m
        volume_5m_sol = rolling.volume_5m_sol
        reserve_sol = state.virtual_quote_reserves / LAMPORTS_PER_SOL
        dex_at = state.enrichment_times.get("dexscreener")
        dex_age = max(0.0, (now - dex_at).total_seconds()) if dex_at else math.inf
        mint_safety_at = state.enrichment_times.get("solana_rpc")
        mint_safety_age = (
            max(0.0, (now - mint_safety_at).total_seconds()) if mint_safety_at else freshness
        )

        hard_flags: list[str] = []
        if (
            state.reserve_blocker
            or state.virtual_token_reserves <= 0
            or state.virtual_quote_reserves <= 0
        ):
            hard_flags.append("missing_curve_reserves")
        if route_freshness > self.stale_market_seconds:
            hard_flags.append("stale_market_data")
        if state.complete and state.venue == "pump_curve":
            hard_flags.append("curve_complete_route_unconfirmed")
        if creator_sells:
            hard_flags.append("creator_sold_recently")
        if state.venue == "pump_swap":
            if not state.route_verified:
                hard_flags.append("pumpswap_route_unverified")
            elif state.quote_mint != WRAPPED_SOL_MINT:
                hard_flags.append("unsupported_quote_mint_v1")
        elif state.quote_mint not in {WRAPPED_SOL_MINT, NATIVE_SOL_MINT}:
            hard_flags.append("unsupported_quote_mint_v1")
        if state.token_program and state.token_program not in {
            SPL_TOKEN_PROGRAM,
            TOKEN_2022_PROGRAM,
        }:
            hard_flags.append("unsupported_token_program")
        live_source = any(source.startswith("solana:") for source in state.sources)
        mint_safety = state.enrichment.get("mint_safety")
        if live_source and mint_safety is None:
            hard_flags.append("mint_safety_unverified")
        elif isinstance(mint_safety, dict) and not mint_safety.get("safe", False):
            hard_flags.append("mint_account_failed_safety_checks")

        sources = sorted(state.sources) or ["unknown"]
        values: dict[str, DataValue] = {}
        rolling_freshness = max(0.0, (now - rolling.computed_at).total_seconds())
        rolling_keys = {
            "trade_count_1m",
            "trade_count_5m",
            "buys_1m",
            "buys_5m",
            "sells_5m",
            "buy_ratio_5m",
            "unique_wallets_5m",
            "wallet_volume_hhi",
            "repeated_amount_ratio",
            "same_slot_ratio",
            "known_wallet_trade_coverage",
            "signed_trade_coverage",
            "trade_window_span_seconds",
            "trade_buffer_saturated",
            "trade_density_5m",
            "median_trade_quote_sol",
            "creator_sells_5m",
            "momentum_1m",
            "momentum_5m",
            "drawdown_5m",
            "volume_5m_sol",
            *integrity,
            *ACTIVITY_UNITS,
        }

        def put(
            key: str,
            value: float | int | str | bool | None,
            unit: str,
            *,
            quality: float = 1.0,
            source_list: list[str] | None = None,
            item_freshness: float | None = None,
            item_as_of: datetime | None = None,
            missing_reason: str | None = None,
        ) -> None:
            if value_names is not None and key not in value_names:
                return
            values[key] = DataValue(
                value=value,
                unit=unit,
                as_of=item_as_of or (rolling.computed_at if key in rolling_keys else last_event),
                sources=source_list or sources,
                freshness_seconds=(
                    rolling_freshness
                    if item_freshness is None and key in rolling_keys
                    else freshness
                    if item_freshness is None
                    else item_freshness
                ),
                quality=max(0.0, min(1.0, quality)),
                missing_reason=missing_reason,
            )

        put("age_seconds", age, "seconds")
        put("market_freshness", freshness, "seconds")
        put(
            "reserve_freshness",
            reserve_freshness,
            "seconds",
            source_list=[state.reserve_source] if state.reserve_source else sources,
            item_freshness=reserve_freshness,
            item_as_of=reserve_at,
        )
        put("trade_count_1m", len(trades_1m), "count")
        put("trade_count_5m", len(trades_5m), "count")
        put("buys_1m", buys_1m, "count")
        put("buys_5m", buys_5m, "count")
        put("sells_5m", sells_5m, "count")
        put("buy_ratio_5m", buy_ratio, "fraction")
        if include_activity:
            # Full decision evidence only. Compact dashboard cards and held-position
            # marking never use these fields and must not pay for another window scan.
            if rolling.activity is None:
                rolling.activity = activity_metrics(rolling.trades_5m, rolling.computed_at)
            for name, unit in ACTIVITY_UNITS.items():
                value, quality, reason = rolling.activity[name]
                if state.quote_mint not in {NATIVE_SOL_MINT, WRAPPED_SOL_MINT}:
                    value, quality, reason = None, 0.0, "unsupported_quote_mint"
                put(name, value, unit, quality=quality, missing_reason=reason)
        put("unique_wallets_5m", len(users), "count")
        put("wallet_volume_hhi", hhi, "fraction")
        put("repeated_amount_ratio", repeated_ratio, "fraction")
        put("same_slot_ratio", same_slot_ratio, "fraction")
        for key in (
            "single_trade_wallet_ratio",
            "round_trip_wallet_ratio",
            "round_trip_volume_ratio",
            "net_quote_flow_ratio",
            "side_alternation_ratio",
            "quantized_amount_repeat_ratio",
            "slot_concentration_hhi",
            "price_direction_consistency",
            "multi_trade_signature_ratio",
            "microtrade_count_ratio",
            "meaningful_volume_ratio",
            "meaningful_wallet_ratio",
            "price_path_efficiency",
            "rapid_price_reversal_ratio",
        ):
            metric = integrity[key]
            put(
                key,
                metric[0],
                "fraction",
                quality=metric[1],
                missing_reason=metric[2],
            )
        put("known_wallet_trade_coverage", integrity["known_wallet_trade_coverage"][0], "fraction")
        put("signed_trade_coverage", integrity["signed_trade_coverage"][0], "fraction")
        put("trade_window_span_seconds", rolling.window_span_seconds, "seconds")
        current_evicted = state.last_evicted_trade
        trade_buffer_saturated = bool(
            rolling.buffer_saturated
            or (
                current_evicted is not None
                and current_evicted.venue == state.venue
                and 0 <= (now - current_evicted.received_at).total_seconds() <= 300
            )
        )
        put("trade_buffer_saturated", trade_buffer_saturated, "boolean")
        put("trade_density_5m", min(1.0, len(trades_5m) / 3_600), "fraction")
        median_trade = integrity["median_trade_quote_sol"]
        put(
            "median_trade_quote_sol",
            median_trade[0],
            "SOL",
            quality=median_trade[1],
            missing_reason=median_trade[2],
        )
        put("creator_sells_5m", creator_sells, "count")
        put("curve_progress", progress, "fraction")
        put("momentum_1m", momentum_1m, "fraction")
        put("momentum_5m", momentum_5m, "fraction")
        put("drawdown_5m", drawdown, "fraction")
        put("volume_5m_sol", volume_5m_sol, "SOL")
        reserve_sources = [state.reserve_source] if state.reserve_source else sources
        put(
            "virtual_quote_reserve_sol",
            reserve_sol,
            "SOL",
            source_list=reserve_sources,
            item_freshness=reserve_freshness,
            item_as_of=reserve_at,
        )
        put(
            "price_sol",
            state.price_sol,
            "SOL/token",
            source_list=reserve_sources,
            item_freshness=reserve_freshness,
            item_as_of=reserve_at,
        )
        identity_sources = (
            ["solana:pump_create_event"]
            if state.identity_source == "pump_create_event"
            else ["dexscreener"]
            if state.identity_source == "dexscreener"
            else ["solana:pump_create_event", "dexscreener"]
            if state.identity_source == "pump_create_event+dexscreener"
            else sources
        )
        put(
            "identity_source",
            state.identity_source,
            "label",
            quality=(
                1.0
                if state.identity_source == "pump_create_event"
                else 0.6
                if state.identity_source in {"dexscreener", "pump_create_event+dexscreener"}
                else 0.0
            ),
            source_list=identity_sources,
            missing_reason=(
                "name_and_symbol_not_observed" if state.identity_source == "unavailable" else None
            ),
        )
        fee_observed = state.reserve_fee_components is not None or state.fee_bps > 0
        put(
            "observed_fee_bps",
            state.fee_bps if fee_observed else None,
            "basis_points",
            source_list=reserve_sources,
            item_freshness=reserve_freshness,
            item_as_of=reserve_at,
            missing_reason=None if fee_observed else "not_observed_yet",
        )
        put("complete", state.complete, "boolean")
        put("quote_mint", state.quote_mint, "address")
        put(
            "mint_safety_verified",
            mint_safety.get("safe") if isinstance(mint_safety, dict) else None,
            "boolean",
            quality=1.0 if isinstance(mint_safety, dict) else 0.0,
            source_list=["solana_rpc"],
            item_freshness=mint_safety_age,
            item_as_of=mint_safety_at,
            missing_reason=None if isinstance(mint_safety, dict) else "not_checked_yet",
        )
        dex_values = {
            "liquidity_usd": "USD",
            "volume_5m_usd": "USD",
            "market_cap_usd": "USD",
            "price_usd": "USD/token",
            "price_native": "SOL/token",
            "sol_usd_price": "USD/SOL",
        }
        for key, unit in dex_values.items():
            value = state.enrichment.get(key)
            stale = value is not None and dex_age > 120
            put(
                key,
                value,
                unit,
                quality=0.8 if value is not None and not stale else 0.0,
                source_list=["dexscreener"],
                item_freshness=freshness if math.isinf(dex_age) else dex_age,
                item_as_of=dex_at,
                missing_reason=(
                    "stale_enrichment"
                    if stale
                    else None
                    if value is not None
                    else "not_enriched_or_unavailable"
                ),
            )

        event_score = min(1.0, len(trades_5m) / 30)
        wallet_score = min(1.0, len(users) / 15)
        freshness_score = max(0.0, 1 - freshness / self.stale_market_seconds)
        reserve_score = 1.0 if state.virtual_quote_reserves > 0 else 0.0
        confidence = (
            0.30 * event_score + 0.20 * wallet_score + 0.30 * freshness_score + 0.20 * reserve_score
        )
        return FeatureSnapshot(
            mint=state.mint,
            symbol=state.symbol,
            name=state.name,
            venue=state.venue,
            computed_at=now,
            values=values,
            data_confidence=max(0.0, min(1.0, confidence)),
            hard_flags=hard_flags,
        )

    def list_snapshots(
        self, limit: int = 50, *, value_names: frozenset[str] | None = None
    ) -> list[FeatureSnapshot]:
        with self._lock:
            oldest = datetime.min.replace(tzinfo=UTC)
            states = sorted(
                self.tokens.values(),
                key=lambda state: state.last_event_at or state.created_at or oldest,
                reverse=True,
            )[:limit]
            now = datetime.now(UTC)
            # Keep rolling calculations/cache warming identical to the full path. The
            # dashboard only avoids constructing values it would immediately discard.
            return [self._snapshot_state(state, now, value_names=value_names) for state in states]


def _rolling_trade_metrics(state: TokenState, now: datetime) -> RollingTradeMetrics:
    """Build one coherent venue-local window and reuse it briefly during dense bursts."""

    cached = state.rolling_trade_metrics
    if cached is not None and cached.venue == state.venue:
        cache_age = (now - cached.computed_at).total_seconds()
        if 0 <= cache_age < 1.0:
            return cached

    trades_5m = tuple(
        trade
        for trade in state.trades
        if trade.venue == state.venue and 0 <= (now - trade.received_at).total_seconds() <= 300
    )
    trades_1m = tuple(
        trade for trade in trades_5m if (now - trade.received_at).total_seconds() <= 60
    )
    buys_1m = sum(trade.side == Side.BUY for trade in trades_1m)
    buys_5m = sum(trade.side == Side.BUY for trade in trades_5m)
    users = frozenset(trade.user for trade in trades_5m if trade.user != "unknown")
    wallet_volume: dict[str, int] = defaultdict(int)
    for trade in trades_5m:
        wallet_volume[trade.user] += trade.quote_lamports
    total_volume = sum(wallet_volume.values())
    hhi = (
        sum((value / total_volume) ** 2 for value in wallet_volume.values())
        if total_volume > 0
        else 1.0
    )
    amounts = Counter(trade.quote_lamports for trade in trades_5m if trade.quote_lamports > 0)
    repeated_ratio = max(amounts.values(), default=0) / len(trades_5m) if trades_5m else 0.0
    slots = Counter(trade.slot for trade in trades_5m if trade.slot > 0)
    same_slot_ratio = max(slots.values(), default=0) / len(trades_5m) if trades_5m else 0.0
    span = (
        max(0.0, (trades_5m[-1].received_at - trades_5m[0].received_at).total_seconds())
        if len(trades_5m) > 1
        else 0.0
    )
    evicted = state.last_evicted_trade
    buffer_saturated = bool(
        evicted is not None
        and evicted.venue == state.venue
        and 0 <= (now - evicted.received_at).total_seconds() <= 300
    )
    result = RollingTradeMetrics(
        computed_at=now,
        venue=state.venue,
        trades_1m=trades_1m,
        trades_5m=trades_5m,
        buys_1m=buys_1m,
        buys_5m=buys_5m,
        buy_ratio=buys_5m / len(trades_5m) if trades_5m else 0.0,
        users=users,
        wallet_volume_hhi=hhi,
        repeated_amount_ratio=repeated_ratio,
        same_slot_ratio=same_slot_ratio,
        integrity=_stream_integrity_metrics(list(trades_5m)),
        activity=None,
        window_span_seconds=span,
        buffer_saturated=buffer_saturated,
        momentum_1m=_momentum(trades_1m),
        momentum_5m=_momentum(trades_5m),
        drawdown_5m=_drawdown(trades_5m),
        volume_5m_sol=total_volume / LAMPORTS_PER_SOL,
    )
    state.rolling_trade_metrics = result
    return result


def _momentum(trades: Sequence[TradeObservation]) -> float:
    prices = [trade.price_sol for trade in trades if trade.price_sol > 0]
    if len(prices) < 2 or prices[0] <= 0:
        return 0.0
    return max(-1.0, min(10.0, prices[-1] / prices[0] - 1))


def _stream_integrity_metrics(trades: list[TradeObservation]) -> dict[str, IntegrityMetric]:
    """Describe stream structure without assigning a scam label or changing a decision.

    Every ratio is derived only from trades already present at the decision timestamp. Coverage
    is kept separate so a missing wallet, amount, slot, price, or signature cannot masquerade as
    reassuring zero evidence.
    """

    count = len(trades)
    missing: IntegrityMetric = (None, 0.0, "insufficient_trade_evidence")
    if count == 0:
        return {
            key: missing
            for key in (
                "single_trade_wallet_ratio",
                "round_trip_wallet_ratio",
                "round_trip_volume_ratio",
                "net_quote_flow_ratio",
                "side_alternation_ratio",
                "quantized_amount_repeat_ratio",
                "slot_concentration_hhi",
                "price_direction_consistency",
                "multi_trade_signature_ratio",
                "microtrade_count_ratio",
                "meaningful_volume_ratio",
                "meaningful_wallet_ratio",
                "median_trade_quote_sol",
                "price_path_efficiency",
                "rapid_price_reversal_ratio",
                "known_wallet_trade_coverage",
                "signed_trade_coverage",
            )
        }

    known = [trade for trade in trades if trade.user and trade.user != "unknown"]
    wallet_coverage = len(known) / count
    wallet_counts = Counter(trade.user for trade in known)
    wallet_sides: dict[str, set[Side]] = defaultdict(set)
    for trade in known:
        wallet_sides[trade.user].add(trade.side)
    round_trip_wallets = {
        wallet for wallet, sides in wallet_sides.items() if {Side.BUY, Side.SELL} <= sides
    }
    single_trade = (
        sum(value == 1 for value in wallet_counts.values()) / len(wallet_counts)
        if wallet_counts
        else None
    )
    round_trip = len(round_trip_wallets) / len(wallet_counts) if wallet_counts else None

    known_volume = sum(trade.quote_lamports for trade in known if trade.quote_lamports > 0)
    round_trip_volume = (
        sum(
            trade.quote_lamports
            for trade in known
            if trade.quote_lamports > 0 and trade.user in round_trip_wallets
        )
        / known_volume
        if known_volume > 0
        else None
    )
    valued = [trade for trade in trades if trade.quote_lamports > 0]
    amount_coverage = len(valued) / count
    gross_quote = sum(trade.quote_lamports for trade in valued)
    net_quote = sum(
        trade.quote_lamports if trade.side == Side.BUY else -trade.quote_lamports
        for trade in valued
    )
    net_flow = abs(net_quote) / gross_quote if gross_quote > 0 else None
    amount_buckets = Counter(_amount_bucket(trade.quote_lamports) for trade in valued)
    quantized_repetition = max(amount_buckets.values(), default=0) / len(valued) if valued else None
    microtrade_lamports = 3_000_000
    meaningful_lamports = 10_000_000
    valued_amounts = sorted(trade.quote_lamports for trade in valued)
    median_lamports = (
        (
            valued_amounts[len(valued_amounts) // 2]
            if len(valued_amounts) % 2
            else (
                valued_amounts[len(valued_amounts) // 2 - 1]
                + valued_amounts[len(valued_amounts) // 2]
            )
            / 2
        )
        if valued_amounts
        else None
    )
    microtrade_ratio = (
        sum(trade.quote_lamports <= microtrade_lamports for trade in valued) / len(valued)
        if valued
        else None
    )
    meaningful_volume_ratio = (
        sum(trade.quote_lamports for trade in valued if trade.quote_lamports >= meaningful_lamports)
        / gross_quote
        if gross_quote > 0
        else None
    )
    wallet_quote: dict[str, int] = defaultdict(int)
    for trade in known:
        if trade.quote_lamports > 0:
            wallet_quote[trade.user] += trade.quote_lamports
    meaningful_wallet_ratio = (
        sum(value >= meaningful_lamports for value in wallet_quote.values()) / len(wallet_quote)
        if wallet_quote
        else None
    )

    ordered = sorted(enumerate(trades), key=lambda row: (row[1].received_at, row[1].slot, row[0]))
    ordered_trades = [trade for _, trade in ordered]
    alternation = (
        sum(left.side != right.side for left, right in pairwise(ordered_trades)) / (count - 1)
        if count > 1
        else None
    )

    known_slots = [trade.slot for trade in trades if trade.slot > 0]
    slot_coverage = len(known_slots) / count
    slot_counts = Counter(known_slots)
    slot_hhi = (
        sum((slot_count / len(known_slots)) ** 2 for slot_count in slot_counts.values())
        if known_slots
        else None
    )

    prices = [trade.price_sol for trade in ordered_trades if trade.price_sol > 0]
    price_coverage = len(prices) / count
    price_moves = [right - left for left, right in pairwise(prices) if right != left]
    direction_consistency = (
        max(
            sum(move > 0 for move in price_moves),
            sum(move < 0 for move in price_moves),
        )
        / len(price_moves)
        if price_moves
        else 0.0
        if len(prices) >= 2
        else None
    )
    total_price_travel = sum(abs(move) for move in price_moves)
    path_efficiency = (
        abs(prices[-1] - prices[0]) / total_price_travel
        if len(prices) >= 2 and total_price_travel > 0
        else None
    )
    move_signs = [1 if move > 0 else -1 for move in price_moves]
    reversal_ratio = (
        sum(left != right for left, right in pairwise(move_signs)) / (len(move_signs) - 1)
        if len(move_signs) > 1
        else None
    )

    signed = [trade.signature for trade in trades if trade.signature]
    signature_coverage = len(signed) / count
    signature_counts = Counter(signed)
    bundled = (
        sum(value for value in signature_counts.values() if value > 1) / len(signed)
        if signed
        else None
    )

    def metric(
        value: float | None,
        quality: float,
        reason: str,
        *,
        minimum_quality: float = 0.0,
    ) -> IntegrityMetric:
        if value is None or quality < minimum_quality:
            return None, max(0.0, min(1.0, quality)), reason
        return max(0.0, min(1.0, value)), max(0.0, min(1.0, quality)), None

    return {
        "single_trade_wallet_ratio": metric(
            single_trade, wallet_coverage, "wallet_identity_unavailable", minimum_quality=0.8
        ),
        "round_trip_wallet_ratio": metric(
            round_trip, wallet_coverage, "wallet_identity_unavailable", minimum_quality=0.8
        ),
        "round_trip_volume_ratio": metric(
            round_trip_volume,
            min(wallet_coverage, amount_coverage),
            "wallet_or_trade_amount_unavailable",
            minimum_quality=0.8,
        ),
        "net_quote_flow_ratio": metric(
            net_flow, amount_coverage, "trade_amount_unavailable", minimum_quality=0.8
        ),
        "side_alternation_ratio": metric(alternation, 1.0, "insufficient_trade_sequence"),
        "quantized_amount_repeat_ratio": metric(
            quantized_repetition,
            amount_coverage,
            "trade_amount_unavailable",
            minimum_quality=0.8,
        ),
        "slot_concentration_hhi": metric(
            slot_hhi, slot_coverage, "slot_evidence_unavailable", minimum_quality=0.8
        ),
        "price_direction_consistency": metric(
            direction_consistency,
            price_coverage,
            "price_path_unavailable",
            minimum_quality=0.8,
        ),
        "multi_trade_signature_ratio": metric(
            bundled,
            signature_coverage,
            "signature_evidence_unavailable",
            minimum_quality=0.8,
        ),
        "microtrade_count_ratio": metric(
            microtrade_ratio,
            amount_coverage,
            "trade_amount_unavailable",
            minimum_quality=0.8,
        ),
        "meaningful_volume_ratio": metric(
            meaningful_volume_ratio,
            amount_coverage,
            "trade_amount_unavailable",
            minimum_quality=0.8,
        ),
        "meaningful_wallet_ratio": metric(
            meaningful_wallet_ratio,
            min(wallet_coverage, amount_coverage),
            "wallet_or_trade_amount_unavailable",
            minimum_quality=0.8,
        ),
        "median_trade_quote_sol": (
            None if median_lamports is None else median_lamports / LAMPORTS_PER_SOL,
            amount_coverage,
            (
                None
                if median_lamports is not None and amount_coverage >= 0.8
                else "trade_amount_unavailable"
            ),
        ),
        "price_path_efficiency": metric(
            path_efficiency,
            price_coverage,
            "price_path_unavailable",
            minimum_quality=0.8,
        ),
        "rapid_price_reversal_ratio": metric(
            reversal_ratio,
            price_coverage,
            "price_path_unavailable",
            minimum_quality=0.8,
        ),
        "known_wallet_trade_coverage": (wallet_coverage, 1.0, None),
        "signed_trade_coverage": (signature_coverage, 1.0, None),
    }


def _amount_bucket(value: int) -> int:
    """Round a positive raw amount to two significant digits for sizing-pattern evidence."""

    if value <= 0:
        return 0
    width = 10 ** max(0, int(math.floor(math.log10(value))) - 1)
    return int(round(value / width) * width)


def _drawdown(trades: Sequence[TradeObservation]) -> float:
    prices = [trade.price_sol for trade in trades if trade.price_sol > 0]
    if not prices:
        return 0.0
    peak = max(prices)
    return 0.0 if peak <= 0 else min(1.0, max(0.0, 1 - prices[-1] / peak))


def _bounded_display_text(value: Any, limit: int) -> str | None:
    if not isinstance(value, str):
        return None
    printable = "".join(character for character in value if character.isprintable())
    normalized = " ".join(printable.split())
    return normalized[:limit] or None
