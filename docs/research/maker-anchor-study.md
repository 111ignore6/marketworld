# Maker quote-anchor research-only study

This preregistered engineering experiment isolates a suspected deterministic
quote discontinuity when the first execution moves a symbol from its initial
mark to a traded mark. It does not evaluate general investment skill. The
one-share public-only policy is fixed in `tools/maker_anchor_research_manifest.json`;
read this manifest before beginning or extending the matrix. Seed 42 is a
known engineering seed, seed 43 was fixed before seeing this study's results.

## Reproduce

Use a fresh exact source checkout (the baseline source commit is pinned in
the manifest), Python environment with the project installed, and a new
empty output directory per arm. Candidate mode requires the separate,
opt-in research implementation with `maker_quote_anchor_policy` keyword;
no default is changed. The harness uses the full actual 20-company,
100-background, 120 continuous matched prehistory sessions and 180 formal
decision rounds. It does not mock the exchange, checkpoint, recovery, or
fills. Use at most two independent processes at once to limit resource
contention. The built-in 300s, 1GiB RSS/workspace guards fail closed; no
score is invented for a failed or interrupted run.

PowerShell (native Windows acceptance):
```powershell
$env:PYTHONPATH = "src"
python tools/maker_anchor_research.py --scenario normal --seed 42 --arm legacy --policy untraded-gap-probe --output research-results/normal-42-legacy-probe --source BASE-COMMIT
python tools/maker_anchor_research.py --scenario normal --seed 42 --arm reference-on-untraded-v1 --policy untraded-gap-probe --output research-results/normal-42-candidate-probe --source CANDIDATE-COMMIT
python tools/maker_anchor_research_compare.py research-results --output research-summary.json
python tests/test_maker_anchor_research_probe.py
```

On the candidate checkout the legacy arm still uses the default legacy
behavior; for independent before/after source validation run the first
command in the original baseline checkout. Use the same frozen harness,
manifest, options and environment for both. Record exact source identities
and machine/platform. Do not change thresholds or drop failed runs after
examining results. Run all scene and seed combinations named in the
manifest; the comparator arms are cash and the existing momentum policy
with a fixed independent policy seed.

## Evidence

Each arm stores the immutable inputs and source identity, complete
participant-visible observation/action tape, original operator-owned
world with the actual committed database and report (or failure), separate
read-only durable trade/action audit, and compact result. The audit checks
committed hash chain, counts and unmodified database SHA-256. Compare
results with the aggregation tool, which reports missing, failed and
complete arms, checks both public-projection digests, and aligns the
legacy cash control's no-probe quote context when available. Do not publish
raw private initialization credentials; the aggregate and result fields
exclude them.

The primary quantity is net realized minor-unit P&L on actual matched
one-share buys and sells, including the floor-rounded fee **per fill**.
When no eligible opportunity or no matched buy occurs, return on invested
notional is undefined (not equivalent to zero-percent investing).
One-share fills cannot establish scalable profit. An initial untraded
reference/ask gap disappearing after a trade is not alone causal evidence
of market impact; it can reflect the quote anchor switching from initial
to last print plus subsequent background/exogenous actions. The cash
control supplies a no-probe reference trajectory, not an identical
endogenous counterfactual. Inspect next-window fills and gaps, background
trade counts, historical gaps in coverage, two-sided availability, resource
usage, and ordinary policy scores together. A candidate that removes the
target symptom at the cost of broad market liquidity must not be promoted
without further qualification. Native Windows evidence remains required.

### Frozen evidence and formatted runnable equivalent

The preregistered script bytes used by the reported trials are retained as
`docs/research/maker_anchor_research_preregistered.py.txt`. To reproduce the
exact registered harness digest, copy that file byte-for-byte next to the
manifest in `tools` (e.g. name it `maker_anchor_research_frozen.py`) and run
that path. The repository's formatted runnable clone has a different SHA-256
but an identical normalized non-import AST; the only import differences are
sorting two imports and removing unused `statistics`. See
`maker-anchor-ast-verification.json`. This avoids broad lint exemptions while
retaining the preregistered bytes. The original script's trial digest must
not be replaced by the new formatted script's digest in historical evidence.
