# Public sector sentiment v1

```python
from marketworld.scenarios.economic_world import PublicSentiment

sentiment = PublicSentiment(windows_per_day=6)
# Operator processes ONLY the current public window at its release.
for window in released_windows:
    sector_signal = dict(sentiment.update(window))
    # Apply sector_signal[firm.industry] to a background trader's decision
    # policy; the market engine still owns orders, fills and trading prices.
```

PublicNews now has six fields: event ID, headline, unverified flag, industry,
signed signal_bps (−10,000 to +10,000), and optional corrects_event_id. The
signal values are an authored *public interpretation* of the headline
direction/strength. They are not calibrated returns, price forecasts, exact
private demand/capacity effects, proof of truth, or a trade command. Negative
values imply pessimistic belief pressure, positive values optimistic; zero
means no incremental directional belief signal. Public state is derived only
from events already released in the windows it has consumed. There is no
function argument referring to private events, accounting truth or future
windows, and the state ignores reference_ticks and disclosures.

Each nonzero headline contributes separately to its named industry. At each
new window the signed contribution decays in magnitude by integer
`floor(abs(value)*31/32)` per elapsed decision window, with symmetric sign
handling. For a 6-window day the nominal large-signal half-life is about
3.6 trading days; smaller integer signals eventually round to zero. Sector
totals sum active contributions and saturate to ±10,000. There is no
override of valuation marks, economic state, market price or order execution.
The consumer may combine this signal with inventory/risk tolerance, private
random streams, and visible quotes; an information-driven market response
exists only once the decision policy actually submits orders.

A correction identifies one previously published nonzero signal in the same
industry. It carries zero new directional signal and removes the remaining
contribution of only that prior headline (even an already-decayed signal can
be corrected). It does not supply hidden true effects or invert the price.
The correction means a prior public claim was withdrawn/not substantiated,
not an oracle assessment of private truth. Duplicate events, unknown or
cross-sector correction IDs, nonzero corrections, repeated corrections,
replayed/backward windows and malformed signal ranges fail before mutating
the sentiment state. Time starts at the first consumed window; reconstruct
state by replaying the same public windows in order.

Scenario fixtures (strengths are illustrative, not statistically estimated):
normal has no signals; speculation issues a positive tech rumor (+2,200),
information_noise issues a negative energy rumor (−1,600) then retracts it;
supply_crisis publishes negative materials sentiment (−1,800) only at the
scheduled outage disclosure, after the physical disruption and lagged real
supply transmission; transition publishes consumer (−1,200) and tech
(+1,500) directional headlines. Rumor/noise world truth and reference mark
sequences remain exactly equal to normal at the same seed.

The module does not instantiate background traders or determine returns.
It is a causal information input for downstream market behavior and should
be bound to the versioned run configuration before release. Cost is linear
in active signals and new headlines per window (with bounded decay loops);
memory holds active contributions and published/corrected event IDs for
duplicate prevention over the run.
