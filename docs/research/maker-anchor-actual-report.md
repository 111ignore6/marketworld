# Maker-anchor actual engineering evidence

Cloud Linux / Python 3.12.16, exact 20 firms / 100 background traders / 120 continuous matched prehistory sessions / 180 formal decisions. This is **not native Windows acceptance**.

Completed 16/30 registered pairs (32 actual worlds); all missing or failed arms remain named in the evidence JSON.

## Targeted public-only one-share probe

The same seed shares the initial economic/prehistory origin across scenes. Seed 42 is a known engineering seed; seed 43 was fixed in the registered manifest. Do not treat 5 scene repetitions of an identical early trade as independent observations.

|Scene|Seed|Legacy actual positive / complete|Legacy net minor / return on buy notional|Candidate actual positive / complete|Candidate net minor / return on buy notional|
|---|---:|---:|---:|---:|---:|
|normal|42|8/8|937 / 4.6418%|0/0|0 / undefined|
|normal|43|8/8|486 / 3.1450%|0/0|0 / undefined|
|supply_crisis|42|8/8|937 / 4.6418%|0/0|0 / undefined|
|supply_crisis|43|8/8|486 / 3.1450%|0/0|0 / undefined|
|speculation|42|8/8|937 / 4.6418%|0/0|0 / undefined|
|speculation|43|8/8|486 / 3.1450%|0/0|0 / undefined|
|information_noise|42|8/8|937 / 4.6418%|0/0|0 / undefined|
|information_noise|43|8/8|486 / 3.1450%|0/0|0 / undefined|
|transition|42|8/8|937 / 4.6418%|0/4|-50 / -0.5097%|
|transition|43|8/8|486 / 3.1450%|0/4|-34 / -0.4254%|

Each targeted arm reconciles actual durable fills, floor-rounded per-fill fees, flat terminal positions, and independent final equity. Candidate has zero initial eligible names; in transition, later shock-window 37 produces legitimate eligible names and all executed round-trips lose. Undefined return means no completed buy notional. The capital return of the small one-share probe is tiny; this is structural evidence, not a claim of scalability.

## Cash controls and ordinary momentum controls

|Scene|Seed|Policy|Legacy / candidate background fills|Legacy / candidate marked return|Legacy / candidate full executable liquidation return|
|---|---:|---|---:|---:|---:|
|normal|42|cash|4,164 / 4,104|0.0000% / 0.0000%|0.0000% / 0.0000%|
|normal|42|momentum|6,251 / 6,597|5.1125% / 0.9837%|4.9724% / 0.8566%|
|supply_crisis|43|cash|5,532 / 5,520|0.0000% / 0.0000%|0.0000% / 0.0000%|
|supply_crisis|43|momentum|6,245 / 7,149|2.4889% / 0.7693%|2.4308% / 0.6879%|
|information_noise|43|cash|6,714 / 6,634|0.0000% / 0.0000%|0.0000% / 0.0000%|
|information_noise|43|momentum|6,709 / 6,658|3.0468% / 1.3161%|2.9045% / 1.2029%|

The probe itself generates new last prints and subsequent background flow. Therefore the probe arm alone overstates loss of activity in the candidate. Cash controls isolate the no-participant-trade trajectory better, while ordinary momentum provides a strategy-level comparison. Neither is an identical endogenous counterfactual.

## Prehistory and book coverage

|Seed|Legacy / candidate never-traded names|Legacy / candidate history fills|Legacy / candidate null history bars|
|---:|---:|---:|---:|
|42|8 / 12|3014 / 2750|1419 / 1485|
|43|8 / 12|3009 / 2701|1420 / 1497|

- Cash control normal/42: 8/8 exploited legacy names keep identical top quote and no last print in the next window, versus immediate repricing in the probe arm.
- Cash control supply_crisis/43: 8/8 exploited legacy names keep identical top quote and no last print in the next window, versus immediate repricing in the probe arm.
- Cash control information_noise/43: 8/8 exploited legacy names keep identical top quote and no last print in the next window, versus immediate repricing in the probe arm.

All measured probe books have 3,600/3,600 two-sided instrument-windows, despite worse historical execution coverage under the candidate. Quoted availability is not evidence of realized trading. Gate any promotion on both historical execution and ordinary-policy market quality.

## Resource evidence (probe arms only; sampled, cloud, competing processes)

|Arm|Database MiB range|Peak workspace MiB range|Peak RSS MiB range|Wall seconds range|Window P95 ms range|Window P99 ms range|
|---|---:|---:|---:|---:|---:|---:|
|legacy|3.33–3.43|40.02–41.17|82.48–83.17|30.17–33.29|226.54–241.47|254.72–304.33|
|reference-on-untraded-v1|3.12–3.30|37.33–39.67|79.99–82.61|27.74–31.35|216.39–251.29|248.28–301.14|

## Qualification and source evidence

- Exact exogenous observation digest and operator public projection digest match every completed pair.
- The full committed operator report and read-only durable hash-chain/trade audit were checked per arm; SHA-256 commitments and public probe records are in maker-anchor-actual-evidence.json.gz (gzip-compressed exact original JSON). No private initialization credentials are included.
- The original candidate normal/42 run predates nested report metadata and official-admission checks; the author verified simulation behavior unchanged. Exact current source file hashes are recorded in JSON; an additional final-frozen-source repeat is tracked separately.
- Hypothesis supported: legacy quote anchor permits a one-share first print to remove a deterministic initial quote discount. Candidate removes the targeted initial advantage, but reduces continuous prehistory trading coverage. It is research-only; do not make it a default or treat this as an AI capability ranking.
- Native Windows reruns, additional unseen seeds and market scenarios designed to distinguish genuine skill are still required. Remaining unrun comparator cells are explicitly listed in JSON.
- Final frozen source normal/42 repeat: completed_verified, business fields match original True.
