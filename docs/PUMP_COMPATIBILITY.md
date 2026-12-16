# Pump compatibility reference

These are offline wire, validation and arithmetic contracts. They describe the public wire formats and a subset of
economic rules for SOL and wrapped SOL. A passing fixture does not establish support for
a venue, prove what a particular account contains or authorise a paper fill.

## Sources and reproduction

- The [historical IDLs](../THIRD_PARTY_NOTICES.md) remain the runtime source. The
  [holder generation](https://github.com/pump-fun/pump-public-docs/tree/f216b6724c6ede79d7cef9ce210b741f7e17e93b/idl)
  supplies a second boundary. Its field lists are prefixes of the current definitions below.
  The [protocol adapter](../backend/signal_arcade/providers/pump.py) decodes reviewed additions
  without changing the historical prefix definitions.
- Pinned [Pump](https://raw.githubusercontent.com/pump-fun/pump-public-docs/e244b35ba70864c029411e81ed1bbd4dee4d2926/idl/pump.json)
  and [PumpSwap](https://raw.githubusercontent.com/pump-fun/pump-public-docs/e244b35ba70864c029411e81ed1bbd4dee4d2926/idl/pump_amm.json)
  IDLs give field order, types and discriminators. The SHA-256 digests are
  `a6c28543705f154d55215f6b12ecebdd1208bde6b68ea3b0dd30021b522a09c7` and
  `b7d8c57a4d9c4dd0109a9ab893052352333252d4eedced10ac091d4d66cab89b`, respectively.
- Economic references include [Pump SDK 4.3.1](https://www.npmjs.com/package/@pump-fun/pump-sdk/v/4.3.1)
  (`bondingCurve.ts`) and [PumpSwap SDK 2.2.0](https://www.npmjs.com/package/@pump-fun/pump-swap-sdk/v/2.2.0)
  (`sdk/buy.ts`, `sdk/sell.ts`, `sdk/fees.ts`). Neither is a project dependency.

[Account builders](../tests/pump_wire.py) and [event bodies](../tests/test_pump_events.py)
use synthetic identities, deterministic PDAs, Anchor tags and explicit little-endian fields.
They never read the application's IDLs to manufacture inputs. Some fields contain deliberately
distinct sentinels for wire tests. Use the [arithmetic vectors](../tests/test_pump_economics.py)
for internally consistent quotes. These use exact fractions and literal expected amounts.

```sh
python -m pytest tests/test_pump_accounts.py tests/test_pump_events.py tests/test_pump_economics.py
python -m pytest tests/test_reserve_contract_integration.py tests/test_reserve_validation_health.py
python -m pytest tests/test_native_quotes.py tests/test_execution_economics.py
```

All 33 originally expected failures are now ordinary assertions. Fourteen cover accounts
and 19 cover event handling. The [quote tests](../tests/test_native_quotes.py) compare
the implementation to the independent vectors. [Integration tests](../tests/test_execution_economics.py)
cover execution, evidence, replay, stale data and restart.

### Reproducing the independent SDK comparison

Run `python -m pytest tests/test_sdk_reference.py`. The test streams the same input grid
through the application and checks a frozen SHA-256 reference derived independently from
the public SDKs. To regenerate that reference, use the npm source archives above and
bn.js 5.2.3 in an isolated directory. The archive SHA-256 values in that order are

- Pump `c8ff4e850651c81e9f488bfc6dffb4513a041bb4bca0819879dc19d9a72a4641`
- PumpSwap `b3afc4bcb1cca18c4460c3f41c08be8022bf44b4d6f7de22fac28b7c3edf2a57`
- bn.js `5f2a124bdfb5aa2dcfd4afef299ce6422a85637f6b1aa522d715856ab202c84a`

Walk the exact venue, fee and amount order in the test. Use BN integers, native quote,
identity transfer-fee conversions, a non-default creator, no slippage or network fees,
and return the supplied LP, protocol and creator rates from fee selection. Set buyback to
2,500 bps. Use the test reserves, curve balance and migration fee, incomplete regular curve,
or trade V2 pool with base supply 1,000,000, raw quote 10,028, adjustment −28 and pending
fees 28. For each value v use quote budget v, exact base output v and sell input 85 × v.

| Output | Pump | PumpSwap |
| --- | --- | --- |
| Base received | `getBuyV3TokenAmountFromQuoteAmount` | `buyQuoteInput.base` |
| Quote debit | `getBuyV3QuoteAmountFromTokenAmount` | `buyBaseInput.uiQuote` |
| Quote received | `getSellSolAmountFromTokenAmount` | `sellBaseInput.uiQuote` |
| Split | null | `Object.values(exactQuoteInFees(amount, rates))` |

Serialize the rows `[isSwap, rates, v, base, debit, received, split]` as one compact JSON
array of booleans, integers, arrays and nulls with a final LF. Its 23,590 rows include
4,980 completion crossings. The digest is
`a997fd513971cd453b49bdbf3f1a2a5099b3bc731e5469ad086aab8b72a01f00`.
Twelve price-only sells exceed available cover. Require rejection in the application and
check the nominal arithmetic separately. This isolates pricing. Account authentication,
fee selection, transfer restrictions and launch tax need their own evidence.

## Account boundaries

Offsets include the eight-byte discriminator. Integers are unsigned unless noted.

| Account | Supported history under test | Current wire requirement |
| --- | --- | --- |
| Global | 1,045, 1,054, 1,087, 1,096 bytes | 1,104 bytes. Depth limit u8 at 1,087, configurable creator minimum u64 at 1,088, creation tax u64 at 1,096 |
| BondingCurve | 115, 124, 125, 166 bytes | 206 bytes. Creator and protocol buckets at 125 and 133, depth at 141, initial virtual quote at 142, post-completion base out and quote in at 150 and 158, creation slot at 166, immutable exempt key at 174 |
| Pool | 245, 261, 270, 271 bytes | 287 bytes. Signed i128 at 245, creator rate at 261, edit and holder flags at 269 and 270, protocol and creator buckets at 271 and 279 |
| GlobalConfig | 940, 949 bytes | Creator gate and maximum at 940 and 941. No Pump Global tax suffix |
| FeeConfig | Variable length | Bump, admin, flat fees, two length-prefixed tier vectors and three exotic flat rates. Each tier has a u128 threshold and three u64 rates |

Authenticate each complete set together. Require the program, owner, discriminator, mint,
PDA, vault identities and authority, fee account, quote type, fresh slot and request window.
A length alone proves none of these. Preserve known historical zero padding. Reject invalid
booleans, truncated structures and unreviewed nonzero tails. A full zero suffix and padding
can be byte-identical. Treat zero-valued defaults separately from proof of the generation.
Require independent evidence before widening the list of accepted intermediate lengths.
For the documented pre-adjustment Pool shape, 245 bytes through the cashback flag, a
missing signed adjustment defaults to zero. A partial i128 cannot supply that default.

Route discovery and same-slot reserve validation share the reviewed account decoder.
The signed adjustment alone cannot establish sell cover. A negative adjustment with
insufficient recorded pending balances fails economic validation after successful decoding.
Pool identity verification cannot certify price, pending fees or sell cover.
Shared verification only tracks Global, GlobalConfig and FeeConfig failures by consumer
and venue. A green shared check cannot certify individual curve, Pool or vault validity.

## Pricing, fees and evidence

[Signed reserves](https://raw.githubusercontent.com/pump-fun/pump-public-docs/e244b35ba70864c029411e81ed1bbd4dee4d2926/docs/NEGATIVE_VIRTUAL_QUOTE_RESERVES.md),
[fee adjustments](https://raw.githubusercontent.com/pump-fun/pump-public-docs/e244b35ba70864c029411e81ed1bbd4dee4d2926/docs/VIRTUAL_QUOTE_RESERVES_FEE_ADJUSTMENT.md)
and [sweeps](https://raw.githubusercontent.com/pump-fun/pump-public-docs/e244b35ba70864c029411e81ed1bbd4dee4d2926/docs/instructions/SWEEP_FEES.md)
define three distinct quantities for a Pool.

- **Price** uses raw quote vault plus signed adjustment, in u64 range.
- **Sell cover** uses the raw vault less accrued protocol and creator amounts. Gross
  sell output less the retained LP fee must fit. A zero or invalid balance cannot become
  executable through clamping or by refreshing an older price.
- **Boost** equals signed adjustment plus the two pending buckets. A sweep reduces the
  vault and the matching bucket and increases the adjustment by the same amount.
  Effective and spendable liquidity stay unchanged. Do not subtract pending fees again
  from the price or reuse the pool formula for a curve's separate real quote field.

Use effective quote for canonical pool market cap and the highest applicable tier, including
an exact threshold. Ordinary curve supply is fixed and Mayhem curve supply is current.
The AMM reverses that supply choice. Noncanonical pools use flat fees. The creator gate and
a nonzero stored rate replace the scheduled creator rate. A missing creator pays zero.
Edit permissions and configuration bounds do not clamp an existing fee. Keep LP, protocol
and creator ceilings separate. Buyback, cashback and holder distributions require attribution
without a second charge. Preserve the difference between observed zero and unavailable rates.

For native exact-input buys, divide the budget by one plus the combined rate, round down,
compute each fee ceiling and reduce the net input by any overspend. Price using net minus
one. The AMM keeps the pre-reduction fee split. Pump recomputes the actual charge
on the reduced net. For a budget of 1,431 and rates of 5 and 7 bps, the preliminary
net is 1,429 and fees are 1 and 2. Reducing the net by one gives the same pricing
input on both venues. Pump charges 1 and 1, leaving one lamport unspent. PumpSwap
charges 1 and 2. See [receipt and order versions](PAPER_EXECUTION.md#price-and-rounding).

[Creation tax](https://raw.githubusercontent.com/pump-fun/pump-public-docs/e244b35ba70864c029411e81ed1bbd4dee4d2926/docs/BLOCK0_TAX.md)
applies on both curve sides when the slot is at or before creation and the trader differs
from the immutable exempt creator. Add it to the protocol rate before rounding.
`block0_fee` is part of the total fee. A changed creator or holder PDA cannot identify the
exempt party. Historical curves are exempt. A configured zero needs no assumed identity.
The public document describes a zero launch rate. A nonzero test rate is hypothetical.
An unknown rate, slot or identity that affects the result must remain unresolved.
The arithmetic predicate does not override chronological validity checks.

## Event and migration boundaries

- Preserve historical event prefixes and validate variable-length fields, nested invocations
  and the emitting program. Create events add creator and holder data, plus depth on Pump.
  Pool creation includes the edit flag. Buy and Sell add holder amounts and unclaimed
  creator fees. Trade adds these plus quote transfer fee and creation tax.
- A signed event can establish a price without establishing spendable reserves. Per-trade
  fees cannot reconstruct accumulated buckets after missed events. Deposit and Withdraw
  omit the adjustment. Do not substitute zero or let ignored curve events erase verified
  pool provenance. Unboosted trades with a consistent signed adjustment establish cover
  equal to effective quote. Boosted trades require independent balance evidence. A valid
  activity observation can remain visible while execution and checkpoint pricing are blocked.
- Fee sweeps, creator changes and configuration events are maintenance. They cannot
  trigger trades. Creator changes invalidate prior rates until new evidence arrives.
  Sweeps and post-completion legs remain transaction evidence. Failed inner calls, malformed
  stacks and unreviewed tails cannot establish mappings or executable ticks.
- A [synthetic migration](https://raw.githubusercontent.com/pump-fun/pump-public-docs/e244b35ba70864c029411e81ed1bbd4dee4d2926/docs/SYNTHETIC_MIGRATION.md)
  can emit Trade, Complete and PostCompleteBuy in one transaction. Account for both
  legs once. The second leg is retained as a separate non-trade event. Use the curve token
  balance less remaining inventory and the real quote raised less the native migration
  fee. Both legs pay curve rates. Exact-output curve cost uses floor plus one, while
  the pool leg uses a ceiling. Preserve dust when the leftover budget buys nothing.
  Later migration uses the remaining reserves. Await a verified Pool before routing.
  A field named `sol_amount` alone does not establish native units.

The current account adapter blocks unresolved creation-slot taxation and inconsistent
completion metadata. It records the actual creator separately from the immutable exempt key.
The paper engine has no signer. A first current trade with zero tax may be an exempt
trade. It cannot prove another trader's rate. A later slot or verified zero rate resolves
that uncertainty. A zero effective reserve, a nonzero
boost with no spendable quote and missing cover are distinct conditions. Only a complete
validated watchdog observation can establish a verified empty route.

## Execution limits

- [Pump v3](https://raw.githubusercontent.com/pump-fun/pump-public-docs/e244b35ba70864c029411e81ed1bbd4dee4d2926/docs/instructions/TRADE_V3.md)
  uses the same ordinary quote amounts as v2. Cashback curves require v2. Neither
  cashback nor Mayhem supports the synthetic crossing used here. The calculator
  accepts an explicit partial-fill option for these capped purchases. Ordinary
  broker orders grant no partial-fill consent.
- A crossing requires the associated base account in the **same response** as the
  curve, mint, fee schedule and Global. The adapter verifies its derivation, program,
  mint, authority, state and balance. Routine feeds do not request extra accounts
  or infer the balance. Crossings without this evidence remain unavailable. A
  completing simulated buy does not create a real pool or change shared market
  reserves. Its position and counterfactuals require an independently verified pool
  before exit valuation.
- A direct trade observation supplies its reported rates. A validated account set
  permits independent fee selection. Neither predicts future fee changes, account
  creation costs, rent, transaction ordering or network congestion. Unsupported
  mints, transfer fees, multi-hop pricing and unreviewed extensions cannot authorise
  execution. The only settlement is in the paper ledger.

## PumpSwap trading permissions

The program's GlobalConfig applies across pools. Buy and sell restrictions
(bits 3 and 4) and decoded DisableEvent updates are independent of trade prices,
liquidity changes, fee sweeps and the direction of later trades. The latest known
restriction survives restart in application settings. A newer configuration can
release a side. A same-slot conflict keeps it blocked. A newly released side
also needs reserves from at least the release slot. A curve buy that needs a
synthetic pool leg must respect the pool buy side.

This protection uses existing observations. It cannot discover a configuration
change during a provider gap until authoritative evidence arrives. An older
installation can lack a stored configuration. A permission alone never establishes
route identity, spendable reserves or fee validity.
