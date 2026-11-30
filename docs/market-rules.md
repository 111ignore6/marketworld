# Initial market and accounting rules

This document records the first executable market rules. It is intentionally narrow; scenario mechanics and market microstructure extensions are specified separately.

## Price and quantity representation

- Prices are positive integer ticks.
- Cash is represented as integer minor currency units.
- Quantities are positive integer units.
- Binary floating-point is prohibited in order, cash, fee, and settlement calculations.

## Matching

- Continuous limit order book.
- Price priority first; FIFO insertion sequence within a price.
- Incoming buy orders execute against the lowest ask at or below their limit.
- Incoming sell orders execute against the highest bid at or above their limit.
- Execution price is the resting order's limit price.
- Unfilled quantity rests on the book.
- An order ID is unique for the lifetime of one order book, including after cancellation.
- Self-crossing orders are rejected; the book does not silently create wash trades.
- Cancellation removes only the unfilled remainder.

## Reservations

- Buy orders reserve limit-price notional plus the applicable maximum fee on that notional.
- Sell orders reserve inventory quantity.
- Reservations reduce available resources but do not change settled balances.
- Partial fills consume the corresponding reservation; cancellation releases the remainder.
- A participant cannot spend reserved cash or sell reserved inventory through another order.

## Fees and settlement

- Fee rate is expressed in basis points (1 bp = 0.01%).
- Fee rounding is integer floor per fill: fee = notional_minor * fee_bps // 10000.
- The fee rate is fixed for an exchange instance.
- Buyer pays execution notional plus buyer fee.
- Seller receives execution notional less seller fee.
- Fees are credited to a system fee account.
- Cash and inventory postings balance independently for every journal entry.

## Atomicity boundary

The in-memory exchange stages order-book and ledger changes on candidate copies and publishes them only after every fill settles. This protects against partial in-process mutations. It is not a substitute for a durable database transaction; persistent atomicity is a later milestone.
