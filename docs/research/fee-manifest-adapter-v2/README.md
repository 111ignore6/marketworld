# Additive strict versioned fee execution manifest / adapter (research foundation)

Parent carry source `0f42c754cb8a2c0744a93f699e246e615259a0ac`, exact tree `463f569c88d5c168d4db469bf2323c6619a52d3c`; actual parent bytes for fee_policy, v10_init, experiment, checkpoint and participants/service independently matched local verified candidate before this module. Product transport PR63 exact `0a5bc93045898eb2b7a54b14d4dcfaac6d046bd7` remains a separate base; this branch does not combine/merge PR63 or actor-refresh changes. See previous fee migration contract evidence `81dc7093a83dd06f3f13605d853b72db6cc08d56` for specific source gaps. No default, UI, ZIP or old manifest/parser change. No market/database opened. No formal rank.

## Why this source increment

Carry fee candidate currently `storage/v10_init.py:72–90` old InitManifest has only `fee_bps`; `initialize_v10(... research_fee_policy=...)` at 93–123 has an out-of-band kwarg. `scenarios/continuous_history.py:48–54` and `intraday_audit.py:39–45` directly reconstruct `ExperimentConfig` from old manifest and omit policy. Identical old manifest bytes can therefore initialize different economics, while independent tape/history replay silently selects floor policy. This foundational adapter gives the new execution edition one explicit immutable binding and one shared pure converter, but **does not yet wire any of those live paths**.

`src/marketworld/storage/fee_policy_manifest.py` has four responsibilities:

- `FeePolicyInitManifestV2` is a strict explicitly versioned *non-subclass* envelope, with `schema_version=2`, `fee_policy="account-carry-fee-v1"` and nested validated legacy `genesis: InitManifest`. Explicit fee rate in genesis and unit lots mandatory. The old model and parser remain exact; non-subclass envelope has no naked old `instruments/run_id` attributes, so old initializer cannot misread a v2 object as a legacy genesis. Unknown/missing version or policy, nested mixed policy, unsupported types, noncanonical v2 bytes, duplicate JSON fields, invalid fee and nonunit instruments fail closed. Valid old unversioned documents retain existing old class/parser semantics and canonical bytes.
- `parse_execution_manifest` dispatches explicit v2 vs old unversioned input. V2 canonical UTF-8 bytes use sorted keys, compressed separators, JSON finite numbers and default ASCII escapes, **no newline**. Legacy parser remains separately unchanged. `manifest_to_config` is a pure version-aware conversion, calls exact old constructor for legacy and explicit carry for new; direct unknown/subclasses rejected. It validates mutable nested genesis values again on new path. No I/O or run creation.
- `FeeExecutionEditionV2` is a new execution identity domain. It binds existing exogenous economic plan SHA (as a reference, not old carry identity), exact execution-manifest SHA including participants/events, configuration fingerprint, externally verified actual source SHA, explicit rate/denominator/policy/reserve rule/account-wide carry/durable trade ordering, V14 Lab engine and ranking false. Does not alter existing WorldConfig (which is used by the known Plan identities). Cross-product source identity must be externally attested independently; this module binds it, not attest files by itself.
- `verify_bound_config` accepts externally retained edition/actual source/exogenous-plan commitments and exact manifest+edition bytes, validates canonical data, independently reconstructs edition and checks all bindings. Returns a frozen config identical for both hypothetical genesis and independent replay invocations. Future callers should use the same verified immutable manifest bytes to parse initial participant/event declarations and never accept detached mutable object data after commitment verification. No hidden default carry mode.

## Pure checked evidence

`legacy_reference.py` was run against pre-carry exact guarded installed runtime to independently record canonical old manifest hash, exact old JSON schema hash, run-create payload hash, config fingerprint and both known engineering Plan identities. Then exact new module was tested in independent copy of carry parent package, not on old source or user environment. `check_fee_policy_manifest.py` showed these original legacy references byte/hash-equal, valid legacy pretty JSON still recognized as old; new config payload differs only by explicit `fee_policy`, config fingerprint and new edition/manifest digests differ, same expected config obtained twice via committed adapter (genesis/replay). Every recorded malformed/mixed/tamper negative rejected. Fixture source hash is synthetic, not actual attestation; this is pure data contract evidence only. No real run, market, storage, participant API or score gate tested.

Run tests under exact carry parent with this new module installed:

```shell
python -B tools/fee_manifest_adapter/check_fee_policy_manifest.py
```

Original reference may be regenerated under original pre-carry guarded package separately:

```shell
python -B tools/fee_manifest_adapter/legacy_reference.py
```

Safe exact output archived in `safe-result.json`; no protected private or user data.

## Next minimal integration (not yet done)

1. New explicit v2 initializer consuming `verify_bound_config` and exact immutable manifest bytes. For carry route drop out-of-band policy override; legacy initializer/parser remain v1 only, old research kwarg must not be usable by product path. Bind actual source/build/codec and immutable plan to exact genesis record. Reject unsupported V10/nonunit/control paths before any file/market side effect. Centralize independent history config and tape replay via same adapter, compare actual recovered `fee_policy` and genesis config identity; propagate through traded history and `economic_trial._init_manifest`/verified restore. No mixed/implicit fallback. Must have explicit new plan identity and provenance before actual execution.
2. Separate carry-only affordability cap and fresh actor snapshots; previous helper is not wired. Preserve legacy actor arithmetic and actor-refresh branch independence.
3. New independent reducer on actual durable ordered fees/remainders from genesis plus authenticated v2 participant fee observation/paid settlement feed/SDK. Legacy reducers must reject unsupported nonlegacy execution rather than report floor fee scores. Then controlled integrated native Windows partial actual proof of the new committed path if authorized; only after that consider full actual cohort. No hidden seed/market rerun requested or executed here.
