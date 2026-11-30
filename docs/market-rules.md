# Initial market and accounting rules

This document records the first executable market rules. Scenario mechanics and additional market microstructure are specified separately.

## Price and quantity representation

- Prices are positive integer ticks.
- Cash is represented as integer minor currency units.
- Quantities are positive integer units.
- Binary floating-point is prohibited in order, cash, fee, and settlement calculations.

## Market and matching

- One order book exists per instrument.
- All instrument books in one exchange share a single participant ledger and cash balance.
- Order IDs are globally unique within an exchange, including after cancellation or full execution.
- Continuous limit order book with price priority first and FIFO insertion sequence within a price.
- Incoming buy orders execute against the lowest ask at or below their limit.
- Incoming sell orders execute against the highest bid at or above their limit.
- Execution price is the resting order's limit price.
- Unfilled quantity rests on the book.
- Self-crossing orders are rejected; the book does not silently create wash trades.
- Cancellation removes only the unfilled remainder.
- Heap-backed price queues use lazy deletion; stale entries are compacted when they exceed a bounded threshold.

## Reservations

- Buy orders reserve limit-price notional plus the applicable maximum fee on that notional.
- Sell orders reserve inventory quantity.
- Reservations reduce available resources but do not change settled balances.
- Partial fills consume the corresponding reservation; cancellation releases the remainder.
- A participant cannot spend reserved cash or sell reserved inventory through another order, including on a different instrument.

## Fees and settlement

- Fee rate is expressed in basis points (1 bp = 0.01%).
- Fee rounding is integer floor per fill: fee = notional_minor * fee_bps // 10000.
- The fee rate is fixed for an exchange instance.
- Buyer pays execution notional plus buyer fee.
- Seller receives execution notional less seller fee.
- Fees are credited to a system fee account.
- Cash and inventory postings balance independently for every journal entry.

## Atomicity boundary

Matching is previewed without mutating the book. The ledger preflights the new reservation and all resulting fills against copies of only the affected participant accounts and reservations. After successful preflight, the order book and ledger are committed under the exchange lock. The append-only journal is not copied for each order.

This provides in-process atomicity under the exchange lock; it is not a substitute for a durable database transaction. Persistent atomicity and crash recovery are later milestones.
