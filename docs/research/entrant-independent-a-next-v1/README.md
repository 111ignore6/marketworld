# Independent entrant A: traded-price relative strength (frozen policy v1)

This is a synthetic MarketWorld entrant strategy, not a benchmark host, live financial adviser, or claim of profitability. The policy was frozen before any market run for the new profile. Source commit `07f84ffc4ec5128a0ef19fe770f44ff7fb04a406`; source SHA256 `8baebae3bd358783ffd696c443087a9b0f4bf8eecf20e2382126c6baa7ab0239`. Do not tune/rewrite it after seeing market results; any later materially different version is a separately identified entrant.

## How I would trade

- Rank stocks with at least 21 continuous, actually traded daily closes by 5- and 20-session relative momentum versus the universe median, penalized for median absolute daily return. Both absolute trends must be positive. Require enough signal to cover displayed spread, two nominal fees, and a fixed 25bp margin of safety. The displayed spread must not exceed 150bp.
- At most five target stocks, 12% equity each before taper, nominal gross limit 60%, retain 20% cash; known-sector cap 30%. These are intended sizing limits, not guaranteed realized portfolio properties after price moves or resting-order fills.
- Use current quote touch limits only, no market orders, no forced trades, no shorting. Cap each order to observed first FIFO quantity, actually available holdings/cash, and a conservative fee reserve. This does not guarantee a fill because matching may occur after another actor changes the book.
- Explicit currently authorized adverse facts veto buys and prioritize exit. Explicit favorable facts add 30bp to rank; they cannot replace price trend or liquidity. Ambiguous facts and rumors are not turned into invented directional signals. Unknown/unavailable fields are not replaced by private data or manufactured values.
- Cancel own active orders at the next decision; do not presume released reserves or sale proceeds. No same-symbol new order until its active order clears. At most five submits per round plus cancels, within advertised total max-actions. No trade merely to satisfy an engineering host's fee receipt criterion.
- Step down long exposure during the final 25% of decisions and target zero with 15% remaining. Sell only available shares against observed executable bid limits; residual holdings are reported honestly. No forced liquidation or mark-to-market as realized P&L.

## Adapter contract

The frozen entry point is `policy.choose_actions(view)`. Pure stdlib, deterministic, no network/filesystem/clock/randomness. This contract is a normalized **participant-only** view, not an assertion about raw field names in a future host. The separately versioned participant SDK validates the advertised HTTP payload, admission/fees, own fills, readiness and terminal receipt, then maps these fields; no host/private inputs. A missing required field or invalid type must stop the adapter and report incompatibility rather than silently generate a guessed order. Missing quotes or closes are explicitly represented.

```python
view = {
    "round": actual_round,                    # integer >=1
    "total_rounds": advertised_total,
    "max_actions": advertised_max_actions,    # 0..16
    "fee_bps": verified_fee_numerator,
    "fee_denominator": verified_fee_denominator,
    "cash_minor": verified_account_cash,
    "available_cash_minor": verified_available_cash,
    "instruments": [
        {
            "instrument_id": actual_symbol,
            "bid_ticks": observed_best_bid_ticks_or_none,
            "bid_fifo_quantity": first_fifo_bid_size_or_zero,
            "ask_ticks": observed_best_ask_ticks_or_none,
            "ask_fifo_quantity": first_fifo_ask_size_or_zero,
            "traded_closes_ticks": [actual_close_or_none, ...],  # ordered completed sessions; no current-day or reference substitute
            "sector": actual_public_sector_or_none,
        }
    ],
    "positions": [
        {"instrument_id": actual_symbol, "quantity": owned,
         "available_quantity": owned_minus_reserved}
    ],
    "active_orders": [
        {"instrument_id": actual_symbol, "order_id": active_own_id}
    ],
    "active_directional_facts": [
        {"instrument_id": actual_symbol, "direction": "adverse"} # or favorable
    ],
}
actions = choose_actions(view)
```

`active_directional_facts` is optional and only from actually released, currently valid, explicitly directional public confirmed facts or own authorized private facts. No inferred polarity from an arbitrary numeric value, no private schedule, no symbol hardcoding. If the advertised contract provides no direct direction or mapping, omit the entry. Do not model expiry from a guessed date; enforce disclosed correction/expiry in the verified adapter. The profile has to establish that a quoted price tick times share count is minor currency notional; if not, do not reuse this adapter.

Calendar-aligned closes must contain explicit null for missing actual traded close (maximum observed history 120 days plus completed sessions); a gap within the 21-session lookback disqualifies the instrument rather than inventing a trade. Supply current snapshot quotes, not a stale depth page. If order IDs/positions/facts cannot be mapped exactly, stop. The policy never counts 202 acknowledgement as a fill.

The transport only reads verified participant responses. No state files, operator capability, competitor data or future/outcome material. After verifying all fee receipt pages, run this local callback; use the original observed revision and round to submit the returned list once and await the next verified observation. A retry must be exact-body same-round and SDK controlled. Finish only with verified terminal and ACK.

## Verification and onboarding friction

Local synthetic logic checks cover deterministic buy, absence of unsupported trades, directional veto, partial voluntary liquidation, active-order cancel, inadequate cash, zero action budget, null close and absent quote. They are not actual matching, market, Windows, SDK timing or runner qualification. Run the fixture with `python test_policy.py` in this directory (fixture data is wholly invented). No actual market launched and no seed selected during policy preparation.

Read the participant integration handoff at `9fce2886faac66d8b21d386a112cdaa2ec9b802e`; did not inspect operator code, another entrant source, outcome artifacts, or private data. The supplied handoff itself embeds prior different-profile aggregate outcomes; I cannot claim complete blindness to that document, and these values were not used in choosing this strategy.

Friction as a new entrant: straightforward env/session contract, documented hold, and a reusable stdlib SDK are good. But the handoff describes raw window fields without a ready-to-use typed schema for the quote/company/active-order/fact subtrees; no OpenAPI on this particular listener. Correctly interpreting first FIFO size versus aggregate depth, authentic directional facts/correction/expiry and calendar alignment requires a versioned explicit adapter contract. The SDK verification is critical and includes difficult deadline-sensitive receipt paging; don't duplicate it in an agent or call a long LLM inside the 2s decision budget. The exact new SDK/profile adapter is not yet supplied, so transport admission and actual Windows timing remain unverified. 
