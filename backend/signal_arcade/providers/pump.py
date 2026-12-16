"""Versioned Pump account and event additions. See docs/PUMP_COMPATIBILITY.md."""

from __future__ import annotations

import hashlib
import struct
from typing import Any

from solders.pubkey import Pubkey

from .anchor import AnchorEventDecoder, DecodeError, _Cursor

PUMP_PROGRAM = "6EF8rrecthR5Dkzon8Nwu78hRvfCKubJ14M5uBEwF6P"
PUMP_AMM_PROGRAM = "pAMMBay6oceH9fJKBRHGP5D4bD4sWpmSwMn52FMfXEA"
CURRENT_RECIPE = "e244b35ba70864c029411e81ed1bbd4dee4d2926"
U64_MAX = (1 << 64) - 1

_CURRENT = {
    "Global": ("<BQQ", ("max_curve_depth", "min_configurable_creator_fee_bps", "block0_tax_bps")),
    "BondingCurve": (
        "<QQBQQQQ32s",
        (
            "creator_fee",
            "protocol_fees",
            "depth",
            "initial_virtual_quote_reserves",
            "post_complete_base_out",
            "post_complete_quote_in",
            "created_at_slot",
            "tax_exempt_creator",
        ),
    ),
    "Pool": ("<QQ", ("protocol_fees", "creator_fees")),
}

# Appended account fields from pump-rust-client 0.1.13 (published 2026-09-09).
# Its archive SHA-256 and independent account definitions are retained in
# tests/fixtures/pump_rust_account_contract_0_1_13.json. Keep the stream IDLs pinned:
# replacing them would also change historical CreateEvent/CreatePoolEvent decoding.
_ACCOUNT_EXTENSIONS = {
    "FeeConfig": "<QQQ",
    "Global": "<BQ",
    "GlobalConfig": "<BQ",
    "BondingCurve": "<QB",
    "Pool": "<QB",
}


class ReserveRefreshRejected(ValueError):
    def __init__(
        self,
        reason: str,
        *,
        account_type: str | None = None,
        layout: dict[str, int | str] | None = None,
    ) -> None:
        super().__init__(reason)
        # Diagnostic context only: keep the existing reason and acceptance rules intact.
        self.account_type = account_type
        self.layout = dict(layout) if layout is not None else None


def _layout_details(raw: bytes, reviewed_bytes: int | None = None) -> dict[str, int | str]:
    # Do not retain account bodies or hash arbitrarily large RPC data on the market boundary.
    # The explicit sample length distinguishes a full-account digest from a bounded prefix.
    sample = raw[:4096]
    details: dict[str, int | str] = {
        "account_bytes": len(raw),
        "sample_bytes": len(sample),
        "sample_sha256": hashlib.sha256(sample).hexdigest(),
    }
    if reviewed_bytes is not None:
        details["reviewed_bytes"] = reviewed_bytes
        details["unreviewed_bytes"] = max(0, len(raw) - reviewed_bytes)
    return details


def decode_account(
    decoder: AnchorEventDecoder,
    account: dict[str, Any],
    program: str,
    name: str,
) -> dict[str, Any]:
    raw = account["raw"]
    # Only the exact pre-adjustment Pool ends immediately before the signed i128.
    # Authenticate its discriminator and decode every other field through the same IDL.
    legacy = name == "Pool" and program == PUMP_AMM_PROGRAM and len(raw) == 245
    result = decoder.decode_account(
        raw + bytes(16) if legacy else raw, expected_program=program, expected_name=name
    )
    if result is None:
        raise ReserveRefreshRejected(
            "unsupported_account_layout", account_type=name, layout=_layout_details(account["raw"])
        )
    values = result[2]
    remaining = int(values.get("_remaining_bytes", 0))
    tail = account["raw"][-remaining:] if remaining else b""
    layout = _ACCOUNT_EXTENSIONS.get(name)
    reviewed_bytes = len(account["raw"]) - remaining
    if layout is not None:
        size = struct.calcsize(layout)
        if tail:
            reviewed_bytes += size
        # Exact legacy prefixes have no appended fields. Do not zero-pad a partially
        # received extension, even when its bytes happen to be zero.
        if tail and len(tail) < size:
            raise ReserveRefreshRejected(
                "unsupported_account_layout",
                account_type=name,
                layout=_layout_details(account["raw"], reviewed_bytes),
            )
        extension = struct.unpack(layout, tail[:size] if tail else bytes(size))
        if name == "FeeConfig":
            values["exotic_flat_fees"] = dict(
                zip(("lp_fee_bps", "protocol_fee_bps", "creator_fee_bps"), extension, strict=True)
            )
        elif name in {"Global", "GlobalConfig"}:
            if extension[0] not in (0, 1):
                raise ReserveRefreshRejected(
                    "unsupported_account_layout",
                    account_type=name,
                    layout=_layout_details(account["raw"], reviewed_bytes),
                )
            values["creator_fee_configurable"] = bool(extension[0])
            values["max_configurable_creator_fee_bps"] = extension[1]
        else:
            if extension[1] not in (0, 1):
                raise ReserveRefreshRejected(
                    "unsupported_account_layout",
                    account_type=name,
                    layout=_layout_details(account["raw"], reviewed_bytes),
                )
            values["creator_fee_bps"] = extension[0]
            values["can_edit_creator_fee"] = bool(extension[1])
        tail = tail[size:]
    if name == "Global":
        values["holder_reward_claim_authority"] = str(Pubkey.default())
        values["is_holder_reward_enabled"] = False
        if len(tail) >= 33:
            reviewed_bytes += 33
            if tail[32] not in (0, 1):
                raise ReserveRefreshRejected(
                    "unsupported_account_layout",
                    account_type=name,
                    layout=_layout_details(account["raw"], reviewed_bytes),
                )
            values["holder_reward_claim_authority"] = str(Pubkey.from_bytes(tail[:32]))
            values["is_holder_reward_enabled"] = bool(tail[32])
            tail = tail[33:]
        elif any(tail):
            # Preserve legacy zero allocation padding, but never complete a partially
            # received authority with invented bytes or a default enabled flag.
            raise ReserveRefreshRejected(
                "unsupported_account_layout",
                account_type=name,
                layout=_layout_details(account["raw"], reviewed_bytes + 33),
            )
    elif name in {"BondingCurve", "Pool"}:
        values["is_holder_reward"] = False
        if tail:
            reviewed_bytes += 1
            if tail[0] not in (0, 1):
                raise ReserveRefreshRejected(
                    "unsupported_account_layout",
                    account_type=name,
                    layout=_layout_details(account["raw"], reviewed_bytes),
                )
            values["is_holder_reward"] = bool(tail[0])
            tail = tail[1:]
    if name in _CURRENT:
        fmt, names = _CURRENT[name]
        # BLOCK0_TAX documents both immediately preceding account boundaries.
        if name == "Global" and len(raw) == 1096:
            fmt, names = "<BQ", names[:-1]
        elif name == "BondingCurve" and len(raw) == 166:
            fmt, names = "<QQBQQQ", names[:-2]
        size = struct.calcsize(fmt)
        # Exact zero suffixes expose explicit zeros. Longer all-zero allocations
        # are ambiguous historical padding and cannot establish a generation.
        if len(tail) == size or (len(tail) > size and any(tail[:size])):
            values.update(zip(names, struct.unpack_from(fmt, tail), strict=True))
            if "tax_exempt_creator" in names:
                values["tax_exempt_creator"] = str(Pubkey.from_bytes(values["tax_exempt_creator"]))
            reviewed_bytes += size
            tail = tail[size:]
    if any(tail):
        raise ReserveRefreshRejected(
            "unreviewed_account_extension",
            account_type=name,
            layout=_layout_details(account["raw"], reviewed_bytes),
        )
    values["_remaining_bytes"] = len(tail)
    return values


def pool_reserves(raw: int, adjustment: int, protocol: int, creator: int) -> tuple[int, int]:
    """Return price and spendable quote from one atomic account observation."""
    if any(type(n) is not int or not 0 <= n <= U64_MAX for n in (raw, protocol, creator)):
        raise ReserveRefreshRejected("invalid_real_reserves")
    pending = protocol + creator
    if pending > raw:
        raise ReserveRefreshRejected("fees_exceed_quote_vault")
    if type(adjustment) is not int or adjustment + pending < 0:
        raise ReserveRefreshRejected("unsupported_negative_virtual_reserves")
    if raw + adjustment > U64_MAX:
        raise ReserveRefreshRejected("invalid_effective_quote")
    return raw + adjustment, raw - pending


# Primitive fields in declaration order, scoped to the emitting program. Two
# programs share the config discriminator but disagree on the body.
_EXTRA_EVENTS = {
    PUMP_PROGRAM: {
        "PostCompleteBuyEvent": (
            "user:pubkey mint:pubkey bonding_curve:pubkey quote_mint:pubkey timestamp:i64 "
            "base_out:u64 quote_in:u64 fee_basis_points:u64 fee:u64 creator_fee_basis_points:u64 "
            "creator_fee:u64 buyback_fee:u64 pool_base_reserves_before:u64 "
            "pool_quote_reserves_before:u64 pool_base_reserves_after:u64 "
            "pool_quote_reserves_after:u64 block0_fee:u64"
        ),
        "SweepBondingCurveFeeEvent": (
            "timestamp:i64 mint:pubkey bonding_curve:pubkey quote_mint:pubkey recipient:pubkey "
            "amount:u64 bucket:u8"
        ),
        "AdminCtoEvent": (
            "timestamp:i64 authority:pubkey mint:pubkey bonding_curve:pubkey old_creator:pubkey "
            "new_creator:pubkey is_holder_reward:bool is_cashback_coin:bool "
            "old_creator_fee_bps:u64 "
            "new_creator_fee_bps:u64 sharing_config_reset:bool swept_to_holder_vault:u64 "
            "pool_updated:bool"
        ),
        "UpdateCreatorFeeConfigEvent": (
            "timestamp:i64 authority:pubkey creator_fee_configurable:bool "
            "max_configurable_creator_fee_bps:u64 min_configurable_creator_fee_bps:u64"
        ),
    },
    PUMP_AMM_PROGRAM: {
        "SweepPoolFeeEvent": (
            "timestamp:i64 pool:pubkey base_mint:pubkey quote_mint:pubkey recipient:pubkey "
            "payer:pubkey amount:u64 bucket:u8"
        ),
        "AdminCtoPoolEvent": (
            "timestamp:i64 base_mint:pubkey pool:pubkey old_coin_creator:pubkey "
            "new_coin_creator:pubkey "
            "is_holder_reward:bool is_cashback_coin:bool "
            "old_creator_fee_bps:u64 "
            "new_creator_fee_bps:u64"
        ),
        "UpdateCreatorFeeConfigEvent": (
            "timestamp:i64 admin:pubkey creator_fee_configurable:bool "
            "max_configurable_creator_fee_bps:u64"
        ),
    },
}

_HOLDER = "holder_rewards_bps:u64 holder_rewards:u64"
_SWAP = {16: _HOLDER, 24: _HOLDER + " creator_fee_unclaimed:u64"}
_CREATE = "creator_fee_bps:u64 is_holder_reward:bool"
_SUFFIXES = {
    "CreateEvent": {9: _CREATE, 10: _CREATE + " depth:u8"},
    "CreatePoolEvent": {10: "creator_fee_bps:u64 can_edit_creator_fee:bool is_holder_reward:bool"},
    "TradeEvent": {
        16: _HOLDER,
        40: _HOLDER + " creator_fee_unclaimed:u64 quote_transfer_fee:u64 block0_fee:u64",
    },
    "BuyEvent": _SWAP,
    "SellEvent": _SWAP,
}


class PumpDecoder(AnchorEventDecoder):
    def register_events(self) -> None:
        for program, events in _EXTRA_EVENTS.items():
            for name, body in events.items():
                tag = hashlib.sha256(f"event:{name}".encode()).digest()[:8]
                fields = [
                    dict(zip(("name", "type"), field.split(":"), strict=True))
                    for field in body.split()
                ]
                self.events[program, tag] = (program, {"name": name, "fields": fields}, {})

    def _read_event_tail(self, name: str, cursor: _Cursor, values: dict[str, Any]) -> None:
        size = len(cursor.data) - cursor.offset
        if not size:
            return
        layout = _SUFFIXES.get(name, {}).get(size)
        if layout is None:
            raise DecodeError("unreviewed event extension")
        for spec in layout.split():
            field, primitive = spec.split(":")
            values[field] = self._read_primitive(cursor, primitive)


def creation_tax(
    *,
    slot: int | None,
    created: int | None,
    tax: int | None,
    user: str | None = None,
    exempt: str | None = None,
) -> int:
    """Extra protocol bps before rounding. Paper execution never supplies a signer."""
    if any(
        v is not None and (type(v) is not int or not 0 <= v <= U64_MAX)
        for v in (slot, created, tax)
    ):
        raise ReserveRefreshRejected("invalid_creation_terms")
    if created == 0 or tax == 0 or (slot is not None and created is not None and slot > created):
        return 0
    if not slot or not created or not user or not exempt or exempt == str(Pubkey.default()):
        raise ReserveRefreshRejected("creation_tax_unresolved")
    if user == exempt:
        return 0
    if tax is None or tax > 10_000:
        raise ReserveRefreshRejected("creation_tax_unresolved")
    return tax
