"""Reserve validation shared by learning collection and the position watchdog."""

from __future__ import annotations

import hashlib
import struct
from dataclasses import replace
from datetime import datetime
from typing import Any

from solders.pubkey import Pubkey

from ..providers.anchor import AnchorEventDecoder
from ..providers.http import SPL_TOKEN_PROGRAM, TOKEN_2022_PROGRAM, HttpProviders
from ..providers.pump import CURRENT_RECIPE, U64_MAX, creation_tax, pool_reserves
from ..providers.pump import ReserveRefreshRejected as ReserveRefreshRejected
from ..providers.pump import decode_account as _decoded
from ..providers.solana import PUMP_AMM_PROGRAM, PUMP_PROGRAM, SolanaLogProvider
from .features import NATIVE_SOL_MINT, WRAPPED_SOL_MINT, SwapPermissions, TokenState

FEE_PROGRAM = "pfeeUxB6jkeY1Hxd7CsFCAjcbHA9rWtchMGdZ6VojVZ"
RESERVE_PROOF_VERSION = "learning-account-snapshot-v2"
# Official holder-rewards contract; the fee amounts and trade interfaces are unchanged.
RESERVE_ACCOUNT_RECIPE = "f216b6724c6ede79d7cef9ce210b741f7e17e93b"


def pda(program: str, *seeds: bytes) -> str:
    return str(Pubkey.find_program_address(list(seeds), Pubkey.from_string(program))[0])


def route_identity(state: TokenState) -> tuple[str, ...]:
    return (
        state.mint,
        state.venue,
        state.curve_address,
        state.pool_address,
        state.pool_base_token_account,
        state.pool_quote_token_account,
        state.quote_mint,
    )


def curve_vault(state: TokenState, token_program: str) -> str:
    return pda(
        "ATokenGPvbdGVxr1b2hvZbsiqW5xWH25efTNsLJA8knL",
        bytes(Pubkey.from_string(state.curve_address)),
        bytes(Pubkey.from_string(token_program)),
        bytes(Pubkey.from_string(state.mint)),
    )


def reserve_addresses(state: TokenState) -> list[str]:
    program = PUMP_PROGRAM if state.venue == "pump_curve" else PUMP_AMM_PROGRAM
    if state.venue not in {"pump_curve", "pump_swap"}:
        raise ReserveRefreshRejected("unsupported_venue")
    addresses = [
        state.mint,
        pda(FEE_PROGRAM, b"fee_config", bytes(Pubkey.from_string(program))),
        pda(program, b"global" if state.venue == "pump_curve" else b"global_config"),
    ]
    if state.venue == "pump_curve":
        curve = pda(PUMP_PROGRAM, b"bonding-curve", bytes(Pubkey.from_string(state.mint)))
        if curve != state.curve_address:
            raise ReserveRefreshRejected("curve_pda_mismatch")
        addresses.append(curve)
    else:
        addresses.extend(
            [
                state.pool_address,
                state.pool_base_token_account,
                state.pool_quote_token_account,
            ]
        )
    for address in addresses:
        Pubkey.from_string(address)
    return addresses


def _account(accounts: dict[str, Any], address: str, owner: str) -> dict[str, Any]:
    account = accounts.get(address)
    if not isinstance(account, dict) or account.get("owner") != owner:
        raise ReserveRefreshRejected("missing_account_or_wrong_owner")
    if not isinstance(account.get("raw"), bytes) or account.get("executable", False):
        raise ReserveRefreshRejected("invalid_account_data")
    return account


def _vault(account: dict[str, Any], mint: str, authority: str) -> int:
    raw = account["raw"]
    if account["owner"] == SPL_TOKEN_PROGRAM:
        if len(raw) != 165:
            raise ReserveRefreshRejected("unsupported_vault_layout")
    elif account["owner"] == TOKEN_2022_PROGRAM:
        # The only supported account extension is ImmutableOwner (type 7, length 0).
        if len(raw) > 165:
            if raw[165] != 2:
                raise ReserveRefreshRejected("unsupported_vault_layout")
            offset = 166
            seen: set[int] = set()
            while offset < len(raw) and any(raw[offset:]):
                if offset + 4 > len(raw):
                    raise ReserveRefreshRejected("malformed_vault_extension")
                kind, length = struct.unpack_from("<HH", raw, offset)
                if kind != 7 or length != 0 or kind in seen:
                    raise ReserveRefreshRejected("unreviewed_vault_extension")
                seen.add(kind)
                offset += 4
    else:
        raise ReserveRefreshRejected("unsupported_token_program")
    values = SolanaLogProvider.decode_token_account(raw)
    if (
        values is None
        or values["state"] != 1
        or values["mint"] != mint
        or values["authority"] != authority
    ):
        raise ReserveRefreshRejected("vault_mapping_or_state_invalid")
    return int(values["amount"])


def _fees(config: dict[str, Any], market_cap: int, canonical: bool) -> dict[str, int]:
    selected = config.get("flat_fees")
    if canonical:
        tiers = config.get("fee_tiers")
        if not isinstance(tiers, list) or not 1 <= len(tiers) <= 128:
            raise ReserveRefreshRejected("invalid_fee_tiers")
        thresholds = [int(tier["market_cap_lamports_threshold"]) for tier in tiers]
        if thresholds != sorted(set(thresholds)) or thresholds[0] < 0:
            raise ReserveRefreshRejected("unordered_fee_tiers")
        selected = tiers[0]["fees"]
        for tier, threshold in zip(tiers, thresholds, strict=True):
            if threshold <= market_cap:
                selected = tier["fees"]
    if not isinstance(selected, dict):
        raise ReserveRefreshRejected("missing_fees")
    result = {
        key: int(selected[key])
        for key in (
            "lp_fee_bps",
            "protocol_fee_bps",
            "creator_fee_bps",
        )
    }
    if any(value < 0 for value in result.values()) or sum(result.values()) >= 10_000:
        raise ReserveRefreshRejected("invalid_fee_rates")
    return result


def validated_learning_state(
    original: TokenState,
    result: dict[str, Any],
    decoder: AnchorEventDecoder,
    *,
    requested_at: datetime,
    observed_at: datetime,
    allow_empty: bool = False,
) -> TokenState:
    """Return a separate reserve view after validating the entire same-slot account set."""
    slot = result.get("slot")
    if (
        type(slot) is not int
        or not 0 < slot <= U64_MAX
        or slot <= original.last_reserve_slot
        or slot < original.last_slot
        or not 0 <= (observed_at - requested_at).total_seconds() <= 8
        or any(
            at is not None and at > observed_at
            for at in (
                original.last_event_at,
                original.last_reserve_at,
            )
        )
    ):
        raise ReserveRefreshRejected("stale_slot_or_timestamp")
    accounts = result.get("accounts")
    if not isinstance(accounts, dict):
        raise ReserveRefreshRejected("missing_accounts")
    addresses = reserve_addresses(original)
    mint_account = accounts.get(original.mint)
    safety = HttpProviders.mint_safety_from_account(mint_account)
    if not safety or not safety.get("safe") or not safety.get("verified"):
        raise ReserveRefreshRejected("mint_not_verified_safe")
    _account(accounts, original.mint, safety["owner"])
    mint_supply = int(safety["supply"])
    if not 0 < mint_supply <= 2**64 - 1:
        raise ReserveRefreshRejected("invalid_fee_supply")
    program = PUMP_PROGRAM if original.venue == "pump_curve" else PUMP_AMM_PROGRAM
    fee_account = _account(accounts, addresses[1], FEE_PROGRAM)
    fee_config = _decoded(decoder, fee_account, program, "FeeConfig")
    global_values = _decoded(
        decoder,
        _account(accounts, addresses[2], program),
        program,
        "Global" if original.venue == "pump_curve" else "GlobalConfig",
    )
    state = replace(original, reserve_blocker=None, last_reserve_signature=None)
    if program == PUMP_AMM_PROGRAM:
        # The canonical program account is independently authoritative even if this
        # particular pool later fails validation. No price update changes these bits.
        state.swap_permissions = original.swap_permissions or SwapPermissions()
        state.swap_permissions.observe(slot, global_values["disable_flags"], observed_at)
    evidence: dict[str, Any] = {}
    creator: str
    coin_creator_fee_bps: int
    canonical = True
    mayhem = False
    holder_reward = False
    if original.venue == "pump_curve":
        curve = _decoded(
            decoder,
            _account(accounts, original.curve_address, program),
            program,
            "BondingCurve",
        )
        if curve["complete"] or original.complete:
            raise ReserveRefreshRejected("curve_migrated")
        if curve.get("quote_mint") not in {NATIVE_SOL_MINT, WRAPPED_SOL_MINT}:
            raise ReserveRefreshRejected("unsupported_quote_mint")
        created = curve.get("created_at_slot", 0)
        if created > slot:
            raise ReserveRefreshRejected("future_creation_slot")
        creation_tax(slot=slot, created=created, tax=global_values.get("block0_tax_bps"))
        evidence["creation"] = (
            "historical" if not created else "later_slot" if created < slot else "zero_rate"
        )
        evidence["is_cashback_coin"] = curve["is_cashback_coin"]
        # Accept inventory only from the same atomic response. Never infer it
        # from supply or open another request for a hypothetical crossing.
        if (
            len(accounts) > len(addresses)
            and (vault := curve_vault(original, safety["owner"])) in accounts
        ):
            balance = _vault(
                _account(accounts, vault, safety["owner"]), original.mint, original.curve_address
            )
            if balance < curve["real_token_reserves"] or balance > mint_supply:
                raise ReserveRefreshRejected("invalid_curve_balance")
            addresses.append(vault)
            evidence["curve_balance"] = balance
            evidence["migration_fee"] = global_values["pool_migration_fee"]
        if curve.get("post_complete_base_out") or curve.get("post_complete_quote_in"):
            raise ReserveRefreshRejected("inconsistent_completion")
        if "block0_tax_bps" in global_values:
            evidence.update(
                {
                    k: global_values[k]
                    for k in (
                        "block0_tax_bps",
                        "max_curve_depth",
                        "min_configurable_creator_fee_bps",
                    )
                }
            )
        if "protocol_fees" in curve:
            evidence.update(protocol_fees=curve["protocol_fees"], creator_fee=curve["creator_fee"])
        if "created_at_slot" in curve:
            evidence.update(
                {
                    k: curve[k]
                    for k in (
                        "created_at_slot",
                        "tax_exempt_creator",
                        "depth",
                        "initial_virtual_quote_reserves",
                        "creator_fee",
                        "protocol_fees",
                    )
                }
            )
        state.quote_mint = curve["quote_mint"]
        mayhem = bool(curve.get("is_mayhem_mode"))
        holder_reward = bool(curve["is_holder_reward"])
        state.virtual_token_reserves = int(curve["virtual_token_reserves"])
        state.virtual_quote_reserves = int(curve["virtual_quote_reserves"])
        state.real_token_reserves = int(curve["real_token_reserves"])
        state.real_quote_reserves = int(curve["real_quote_reserves"])
        creator = str(curve["creator"])
        coin_creator_fee_bps = int(curve["creator_fee_bps"])
        # pump-rust-client 0.1.13 math/bonding_curve.rs fee_for_quote(): curve
        # Mayhem sells use current mint supply; ordinary curves use fixed supply.
        fixed_supply = not mayhem
        fee_supply = 1_000_000_000_000_000 if fixed_supply else mint_supply
        state.reserve_lp_fee_bps = 0
    else:
        pool = _decoded(
            decoder,
            _account(accounts, original.pool_address, program),
            program,
            "Pool",
        )
        mayhem = bool(pool.get("is_mayhem_mode"))
        holder_reward = bool(pool["is_holder_reward"])
        if pool["base_mint"] != original.mint or pool["quote_mint"] != WRAPPED_SOL_MINT:
            raise ReserveRefreshRejected("pool_mint_mismatch")
        expected_pool = pda(
            program,
            b"pool",
            int(pool["index"]).to_bytes(2, "little"),
            bytes(Pubkey.from_string(pool["creator"])),
            bytes(Pubkey.from_string(original.mint)),
            bytes(Pubkey.from_string(WRAPPED_SOL_MINT)),
        )
        if expected_pool != original.pool_address:
            raise ReserveRefreshRejected("pool_pda_mismatch")
        if (
            pool["pool_base_token_account"] != original.pool_base_token_account
            or pool["pool_quote_token_account"] != original.pool_quote_token_account
        ):
            raise ReserveRefreshRejected("pool_vault_mapping_changed")
        evidence["buys_disabled"] = bool(int(global_values["disable_flags"]) & 8)
        if int(global_values["disable_flags"]) & 16:
            raise ReserveRefreshRejected("pool_sells_disabled")
        base = _vault(
            _account(accounts, original.pool_base_token_account, safety["owner"]),
            original.mint,
            original.pool_address,
        )
        quote = _vault(
            _account(accounts, original.pool_quote_token_account, SPL_TOKEN_PROGRAM),
            WRAPPED_SOL_MINT,
            original.pool_address,
        )
        virtual_quote = int(pool.get("virtual_quote_reserves", 0))
        state.virtual_token_reserves = state.real_token_reserves = base
        state.virtual_quote_reserves, state.real_quote_reserves = pool_reserves(
            quote, virtual_quote, pool.get("protocol_fees", 0), pool.get("creator_fees", 0)
        )
        if "protocol_fees" in pool:
            evidence.update(protocol_fees=pool["protocol_fees"], creator_fees=pool["creator_fees"])
        evidence.update(raw_quote_vault=quote, signed_adjustment=virtual_quote)
        # Migration/restart logs may retain the curve's native-SOL marker. The exact
        # Pool and quote vault above prove this identity; never mark an old quote verified.
        state.quote_mint = str(pool["quote_mint"])
        state.route_verified = True
        creator = str(pool["coin_creator"])
        coin_creator_fee_bps = int(pool["creator_fee_bps"])
        canonical = pool["creator"] == pda(
            PUMP_PROGRAM,
            b"pool-authority",
            bytes(Pubkey.from_string(original.mint)),
        )
        # This differs from bonding curves. The current SDK's sdk/mod.rs
        # fee_tier_supply(), mirroring Pool::market_cap, fixes Mayhem AMM supply.
        fixed_supply = mayhem
        fee_supply = 1_000_000_000_000_000 if fixed_supply else mint_supply
    if not 0 < fee_supply <= 2**64 - 1:
        raise ReserveRefreshRejected("invalid_fee_supply")
    if state.real_quote_reserves < 0 or state.real_token_reserves < 0:
        raise ReserveRefreshRejected("invalid_real_reserves")
    state.creator = creator
    empty = state.virtual_token_reserves == 0 or state.virtual_quote_reserves == 0
    if not empty and state.real_quote_reserves == 0:
        # A nonzero boosted price (or curve virtual reserve) alone is not sell cover.
        if not allow_empty:
            raise ReserveRefreshRejected("no_spendable_quote")
        state.reserve_blocker = "no_spendable_quote"
    if empty and not allow_empty:
        raise ReserveRefreshRejected("no_executable_reserves")
    market_cap = (
        state.virtual_quote_reserves * fee_supply // state.virtual_token_reserves
        if not empty
        else None
    )
    fees = _fees(fee_config, market_cap or 0, canonical)
    creator_fee_gate = bool(global_values["creator_fee_configurable"])
    if creator_fee_gate and coin_creator_fee_bps != 0:
        # The global maximum and can_edit_creator_fee constrain configuration,
        # not a trade against an existing stored rate. Zero means use the schedule.
        fees["creator_fee_bps"] = coin_creator_fee_bps
    state.reserve_lp_fee_bps = fees["lp_fee_bps"] if original.venue == "pump_swap" else 0
    state.reserve_fee_components = (
        state.reserve_lp_fee_bps,
        fees["protocol_fee_bps"],
        fees["creator_fee_bps"] if creator != NATIVE_SOL_MINT else 0,
    )
    state.fee_bps = sum(state.reserve_fee_components)
    if any(value < 0 for value in state.reserve_fee_components) or state.fee_bps >= 10_000:
        raise ReserveRefreshRejected("invalid_fee_rates")
    if empty:
        # No pricing claim is made for an empty route. Only the watchdog may use this
        # fully validated state as evidence of current non-executability.
        state.reserve_fee_components = None
        state.reserve_lp_fee_bps = 0
        state.fee_bps = 0
    state.last_reserve_at = observed_at
    state.last_reserve_slot = slot
    state.reserve_source = "solana-rpc-learning"
    state.protocol_observation = True
    state.event_raw_quote = None
    state.last_reserve_event_id = f"learning-rpc:{slot}:{state.mint}"
    state.reserve_audit = {
        "proof_version": RESERVE_PROOF_VERSION,
        "requested_at": requested_at.isoformat(),
        "observed_at": observed_at.isoformat(),
        "slot": slot,
        "commitment": "confirmed",
        "route_identity": list(route_identity(state)),
        "virtual_token_reserves": state.virtual_token_reserves,
        "virtual_quote_reserves": state.virtual_quote_reserves,
        "real_quote_reserves": state.real_quote_reserves,
        "fee_components_bps": (
            list(state.reserve_fee_components) if state.reserve_fee_components is not None else None
        ),
        "economic_state": "empty_route" if empty else state.reserve_blocker or "reserves_present",
        "creator": creator,
        "real_token_reserves": state.real_token_reserves,
        "buyback_bps": 0 if mayhem else global_values.get("buyback_basis_points"),
        "creator_rate": (
            "absent"
            if creator == NATIVE_SOL_MINT
            else "configured"
            if creator_fee_gate and coin_creator_fee_bps
            else "schedule"
        ),
        **evidence,
        "fee_market_cap": market_cap,
        "fee_supply": fee_supply,
        "fee_supply_source": "fixed_billion" if fixed_supply else "verified_mint",
        "is_mayhem_mode": mayhem,
        "is_holder_reward": holder_reward,
        "account_recipe": CURRENT_RECIPE
        if "protocol_fees" in evidence or "block0_tax_bps" in evidence
        else RESERVE_ACCOUNT_RECIPE,
        "creator_fee_configurable": creator_fee_gate,
        "stored_creator_fee_bps": coin_creator_fee_bps,
        "fee_recipe": "pump-rust-client-0.1.13",
        "accounts": [
            {
                "address": address,
                "owner": accounts[address]["owner"],
                "sha256": hashlib.sha256(accounts[address]["raw"]).hexdigest(),
            }
            for address in addresses
        ],
    }
    return state
