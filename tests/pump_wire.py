"""Synthetic Borsh vectors for the public contracts in docs/PUMP_COMPATIBILITY.md.

These bytes do not depend on Signal Arcade's IDLs, decoder, route builder or maths.
Lengths include the Anchor discriminator. Slice only at documented field boundaries
for historical inputs. Nonzero sentinels distinguish swapped or skipped fields.
"""

from hashlib import sha256
from struct import pack

from solders.pubkey import Pubkey

PUMP = "6EF8rrecthR5Dkzon8Nwu78hRvfCKubJ14M5uBEwF6P"
SWAP = "pAMMBay6oceH9fJKBRHGP5D4bD4sWpmSwMn52FMfXEA"
FEES = "pfeeUxB6jkeY1Hxd7CsFCAjcbHA9rWtchMGdZ6VojVZ"
SPL = "TokenkegQfeZyiNwAJbNbGKPFXCWuBvf9Ss623VQ5DA"  # noqa: S105
WSOL = bytes(Pubkey.from_string("So11111111111111111111111111111111111111112"))
ZERO = bytes(32)
MINT, CREATOR, USER, BASE_VAULT, QUOTE_VAULT, LP_MINT = (bytes([i]) * 32 for i in range(1, 7))
SUPPLY = 10**15
QUOTE = 30_000_000_000


def key(raw):
    return str(Pubkey.from_bytes(raw))


def derive(program, *seeds):
    address, bump = Pubkey.find_program_address(seeds, Pubkey.from_string(program))
    return bytes(address), bump


CURVE, _ = derive(PUMP, b"bonding-curve", MINT)
AUTHORITY, _ = derive(PUMP, b"pool-authority", MINT)
POOL, BUMP = derive(SWAP, b"pool", bytes(2), AUTHORITY, MINT, WSOL)


def tag(name, kind="account"):
    return sha256(f"{kind}:{name}".encode()).digest()[:8]


def global_data(*, gate=True, tax=0, minimum=10, depth=2):
    # Initialised flag followed by the rest of the 1,045-byte original layout.
    return (
        tag("Global")
        + b"\x01"
        + bytes(1036)
        + pack("<BQ", gate, 100)
        + CREATOR
        + b"\x01"
        + pack("<BQQ", depth, minimum, tax)
    )


def swap_config(*, gate=True):
    return tag("GlobalConfig") + bytes(932) + pack("<BQ", gate, 100)


def fee_data(program, threshold=QUOTE):
    _, bump = derive(FEES, b"fee_config", bytes(Pubkey.from_string(program)))
    flat = pack("<3Q", 21, 11, 9)
    tiers = (
        bytes(16) + pack("<3Q", 3, 5, 7) + threshold.to_bytes(16, "little") + pack("<3Q", 4, 6, 8)
    )
    return (
        tag("FeeConfig")
        + bytes([bump])
        + USER
        + flat
        + pack("<I", 2)
        + tiers
        + bytes(4)
        + pack("<3Q", 31, 13, 19)
    )


def curve_data(*, rate=75, creator=CREATOR, complete=False, created=101, tax_exempt=USER):
    remaining = 0 if complete else SUPPLY // 2
    return (
        tag("BondingCurve")
        + pack("<5QB", SUPPLY, QUOTE, remaining, 20_000_000_000, SUPPLY, complete)
        + creator
        + bytes(2)
        + ZERO
        + pack("<QBB", rate, 0, 0)
        + pack(
            "<QQB4Q",
            11,
            17,
            0,
            10_000_000_000,
            41 if complete else 0,
            43 if complete else 0,
            created,
        )
        + tax_exempt
    )


def pool_data(*, adjustment=0, protocol=0, creator=0, rate=75, coin_creator=CREATOR):
    return (
        tag("Pool")
        + pack("<BH", BUMP, 0)
        + AUTHORITY
        + MINT
        + WSOL
        + LP_MINT
        + BASE_VAULT
        + QUOTE_VAULT
        + pack("<Q", 1000)
        + coin_creator
        + bytes(2)
        + adjustment.to_bytes(16, "little", signed=True)
        + pack("<QBBQQ", rate, 0, 0, protocol, creator)
    )


def vault(mint, amount):
    return mint + POOL + pack("<Q", amount) + bytes(36) + b"\x01" + bytes(56)


def snapshot(program, *, shared=None, route=None, quote=QUOTE, slot=101):
    """Same-slot set. Defaults use the holder-generation account boundaries."""
    is_curve = program == PUMP
    shared_key, _ = derive(program, b"global" if is_curve else b"global_config")
    fee_key, _ = derive(FEES, b"fee_config", bytes(Pubkey.from_string(program)))
    if shared is None:
        shared = global_data()[:1087] if is_curve else swap_config()
    if route is None:
        route = curve_data()[:125] if is_curve else pool_data()[:271]
    mint = bytes(36) + pack("<QBB", SUPPLY, 6, 1) + bytes(36)
    accounts = {
        key(MINT): {"owner": SPL, "raw": mint},
        key(fee_key): {"owner": FEES, "raw": fee_data(program)},
        key(shared_key): {"owner": program, "raw": shared},
        key(CURVE if is_curve else POOL): {"owner": program, "raw": route},
    }
    if not is_curve:
        accounts[key(BASE_VAULT)] = {"owner": SPL, "raw": vault(MINT, SUPPLY)}
        accounts[key(QUOTE_VAULT)] = {"owner": SPL, "raw": vault(WSOL, quote)}
    return {"slot": slot, "accounts": accounts}
