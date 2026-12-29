"""Real first-window old-RED/new-GREEN local formal group regression.

Known frozen material, one actual history and disposable DB copies. Old exact
production engine instance must fail group128; fixed actual production group16
and group128 must each complete the first window with identical actual frames,
paid receipts, durable records and recovered state. No global/actor monkeypatch,
HTTP, terminal ACK, ranking, independent new seed or full market.
"""
from __future__ import annotations

import argparse
import copy
import hashlib
import json
import os
import shutil
import sys
import tempfile
import types
import zipfile
from contextlib import closing
from dataclasses import asdict
from pathlib import Path
from time import perf_counter

from marketworld.evaluation.endogenous_local_fee_pages import iter_local_final_fee_pages
from marketworld.evaluation.fee_settlement_trace_v2 import FeeSettlementTraceV2
from marketworld.participants.service import RunManager
from marketworld.runs.state_stream import stream_state_fingerprint
from marketworld.scenarios import background_market_carry_actor_research as actor
from marketworld.scenarios import bound_formal_engine as formal
from marketworld.scenarios.bound_fee_history_writer import execute_fee_bound_continuous_history
from marketworld.scenarios.bound_operator_runtime import _actual_own_orders
from marketworld.scenarios.bound_policy_core import (
    ExpectedRuntimeArtifactsV1, PolicyPlanCore, _regenerate, canonical, digest,
)
from marketworld.scenarios.economic_trial import EconomicDecision
from marketworld.scenarios.economic_world import PublicSentiment
from marketworld.scenarios.endogenous_policy import EndogenousPolicy
from marketworld.scenarios.stimulus_projection import StimulusProjectionV1
from marketworld.storage.fee_execution_init import PreparedFeeExecution, initialize_fee_execution_v2
from marketworld.storage.fee_policy_manifest import canonical_manifest
from marketworld.storage.hybrid_recovery import _HybridReadStore
from marketworld.storage.hybrid_writer import open_hybrid_manager


def check(ok: object, detail: str) -> None:
    if not ok:
        raise RuntimeError(detail)


def module(name: str, source: bytes) -> types.ModuleType:
    obj = types.ModuleType(name)
    sys.modules[name] = obj
    exec(compile(source, name, "exec"), vars(obj))
    return obj


def active_probe_actions(normalized: dict) -> list[dict]:
    """Fixed short engineering participant; not a replacement for the frozen A policy."""
    held = {p['instrument_id']: p['available_quantity'] for p in normalized['positions']}
    out = []
    for q in normalized['instruments']:
        if len(out) >= 4:
            break
        sym = q['instrument_id']
        if held.get(sym, 0) and q['bid_ticks'] is not None:
            price, qty = q['bid_ticks'], min(held[sym], q['bid_fifo_quantity'])
            side = 'sell'
        elif q['ask_ticks'] is not None:
            price, qty = q['ask_ticks'], min(100, q['ask_fifo_quantity'])
            side = 'buy'
        else:
            continue
        if qty > 0:
            out.append({'kind': 'submit', 'order_id': f"profile-{normalized['round']}-{sym}",
                        'instrument_id': sym, 'side': side, 'price_ticks': price, 'quantity': qty})
    return out


def profile(bundle: Path, old_engine_source: Path, old_engine_sha256: str) -> dict:
    group_order, windows, policy_mode = [16, 128], 1, "active-probe-v1"
    old_raw = old_engine_source.read_bytes()
    check(hashlib.sha256(old_raw).hexdigest() == old_engine_sha256, "exact old engine source bytes required")
    fixed_raw = Path(formal.__file__).read_bytes()
    anchor = b"            group_traders=self._formal_group_traders,\n"
    check(old_raw.count(anchor) == 1 and fixed_raw == old_raw.replace(
        anchor, anchor + b"            experimental_large_groups=self._formal_group_traders == 128,\n"),
        "fixed actual installed engine must differ only by explicit opt-in keyword")
    old = module("exact_old_bound_formal_engine_red", old_raw)
    with zipfile.ZipFile(bundle) as z:
        check(z.testzip() is None, "bundle CRC failed")
        raw = {n: z.read("frozen-local/" + n) for n in (
            "private-core.json", "source-lock.json", "stimulus.json",
            "fee-manifest.json", "fee-edition.json", "precommit-A.json",
        )}
        artifacts = ExpectedRuntimeArtifactsV1(**json.loads(z.read("expected-artifacts.json")))
        policy_raw = z.read("external-runner/policy-A.py")
        client_raw = z.read("external-runner/participant_client.py")
    pre = json.loads(raw["precommit-A.json"])
    check(digest(policy_raw) == pre["policy_sha256"], "exact frozen A policy differs")
    core = PolicyPlanCore(raw["private-core.json"], pre["core_sha256"],
                          pre["source_lock_sha256"], artifacts)
    check(core.record()["policies"]["actors"]["group_traders"] == 16,
          "diagnostic must retain original unaltered group16 policy identity")
    adapter, roster, manifest = _regenerate(core, raw["stimulus.json"])
    check(canonical_manifest(manifest) == raw["fee-manifest.json"], "actual genesis differs")
    prepared = PreparedFeeExecution(
        raw["fee-manifest.json"], raw["fee-edition.json"], pre["edition_sha256"],
        pre["core_sha256"], pre["source_lock_sha256"],
    )
    world = adapter.baseline()
    check(len(world.firms) == 20 and len(roster) == 100, "exact standard scale required")
    industry = {f.symbol: f.industry for f in world.firms}
    shares = {f.symbol: f.shares for f in world.firms}
    company_profiles = [{"symbol": f.symbol, "industry": f.industry, "shares": f.shares}
                        for f in world.firms]
    run_id = prepared.config.run_id
    policy = module("diagnostic_exact_policy_A", policy_raw)
    client = module("diagnostic_exact_normalizer", client_raw)
    existing_proof = None
    outcomes = []
    with tempfile.TemporaryDirectory(prefix="marketworld-group-profile-") as tmp:
        root = Path(tmp)
        baseline = root / "history.db"
        initialized = initialize_fee_execution_v2(
            baseline, manifest_bytes=prepared.manifest_bytes, edition_bytes=prepared.edition_bytes,
            expected_edition_sha256=prepared.expected_edition_sha256,
            expected_economic_plan_sha256=prepared.expected_economic_plan_sha256,
            expected_actual_source_sha256=prepared.expected_actual_source_sha256, codec="zstd-9",
        )
        tokens = initialized["participant_tokens"]
        sentiment = PublicSentiment(24)
        endogenous = EndogenousPolicy(shares)
        with open_hybrid_manager(baseline, checkpoint_zstd_buffered=True) as manager:
            actors = {r.participant_id: manager.authenticate(run_id, tokens[r.participant_id])
                      for r in roster}
            started = perf_counter()
            bars, history_report = execute_fee_bound_continuous_history(
                manager, prepared, "entrant", world.history, roster, actors,
                sentiment=sentiment, industries=industry, listed_shares=shares,
                check_budget=lambda: None, endogenous=endogenous,
            )
            history_wall = perf_counter() - started
            history_head = manager._store.timeline_head_sequence(run_id)
        history = {
            "reference_history": [
                {"day": p.day, "reference_ticks": p.reference_ticks, "index_levels": p.index_levels}
                for p in world.history
            ],
            "traded_history": bars,
            "history_sessions": 120,
            "basis": {
                "continuous_with_formal_exchange": True, "missing_trades_are_null": True,
                "reference_is_not_traded_price": True, "volume_unit": "shares",
            },
        }
        history = json.loads(canonical({**history, "history_sha256": digest(canonical(history))}))
        contract = {
            "decisions": 180, "market_windows": 720,
            "fee_execution": {"fee_bps": 5, "fee_denominator": 10000,
                              "reserve_rule": "unit-share-ceil-v1"},
        }
        old_db = root / "old-group128.db"
        shutil.copyfile(baseline, old_db)
        old_sent = copy.deepcopy(sentiment)
        old_endogenous = copy.deepcopy(endogenous)
        with open_hybrid_manager(old_db, checkpoint_zstd_buffered=True) as manager:
            actors = {r.participant_id: manager.authenticate(run_id, tokens[r.participant_id]) for r in roster}
            entrant = manager.authenticate(run_id, tokens["entrant"])
            stimulus = StimulusProjectionV1(
                adapter, private_stimulus_bytes=raw["stimulus.json"],
                expected_stimulus_sha256=pre["stimulus_sha256"],
                expected_core_sha256=pre["core_sha256"], run_id=run_id,
            )
            old_engine = old.BoundFormalEngine(
                manager, prepared, adapter, roster, actors, entrant, old_sent,
                history_report, root / "physical-old.jsonl", stimulus=stimulus,
                expected_stimulus_sha256=pre["stimulus_sha256"], check_budget=lambda: None,
                endogenous=old_endogenous, group_entrant_actions=True, formal_group_traders=128,
            )
            check(old_engine.formal_group_traders == 128, "old production instance group differs")
            try:
                old_engine.advance_background()
            except ValueError as exc:
                check(str(exc) == "invalid world window or background batch size",
                      "old production failed at a different boundary")
            else:
                raise RuntimeError("exact old production first window unexpectedly succeeded")
        old_db.unlink()
        for arm, group in enumerate(group_order):
            db = root / f"arm-{arm}.db"
            shutil.copyfile(baseline, db)
            local_sent = copy.deepcopy(sentiment)
            local_endogenous = copy.deepcopy(endogenous)
            normalizer = client.Normalizer({"contract": contract, "history": history})
            commits = 0
            def trace(sql: str) -> None:
                nonlocal commits
                if sql.strip().upper() == "COMMIT":
                    commits += 1
            frames = []
            decisions = []
            used_orders: set[str] = set()
            entrant_receipts = []
            with open_hybrid_manager(db, checkpoint_zstd_buffered=True) as manager:
                store = manager._store
                check(store._connection.execute("PRAGMA synchronous").fetchone()[0] == 2
                      and store._connection.execute("PRAGMA journal_mode").fetchone()[0] == "delete",
                      "actual FULL/DELETE required")
                actors = {r.participant_id: manager.authenticate(run_id, tokens[r.participant_id])
                          for r in roster}
                entrant = manager.authenticate(run_id, tokens["entrant"])
                stimulus = StimulusProjectionV1(
                    adapter, private_stimulus_bytes=raw["stimulus.json"],
                    expected_stimulus_sha256=pre["stimulus_sha256"],
                    expected_core_sha256=pre["core_sha256"], run_id=run_id,
                )
                engine = formal.BoundFormalEngine(
                    manager, prepared, adapter, roster, actors, entrant, local_sent,
                    history_report, root / f"physical-{arm}.jsonl", stimulus=stimulus,
                    expected_stimulus_sha256=pre["stimulus_sha256"], check_budget=lambda: None,
                    endogenous=local_endogenous, group_entrant_actions=True,
                    formal_group_traders=group,
                )
                check(engine.formal_group_traders == group, "fixed production instance group differs")
                store._connection.set_trace_callback(trace)
                start = perf_counter()
                for w in range(1, windows + 1):
                    frame = engine.advance_background()
                    frames.append((frame.cut, frame.public_bytes, frame.background_bytes, frame.tape_bytes))
                    engine.acknowledge_publication(frame.public_sha256)
                    if frame.decision_round is None:
                        engine.close_nondecision()
                        continue
                    public = json.loads(frame.public_bytes)
                    observation = asdict(manager.observation(entrant))
                    # All normalized policy fields come from the actual same cut;
                    # this calls only the frozen normalizer, NOT the HTTP SDK.
                    # Default active probe is distinct from frozen A.
                    req = {
                        "round": frame.decision_round, "tick": frame.cut.logical_tick,
                        "market_window": w, "observation": observation,
                        "max_actions": 16, "trading_rules": {
                            "fee_bps": 5, "fee_policy": "account-carry-fee-v1",
                            "lot_sizes": {s.instrument_id: s.lot_size for s in prepared.config.instruments},
                        },
                        "own_orders": _actual_own_orders(manager, entrant, used_orders, prune_inactive=True),
                        "public_company_profiles": company_profiles,
                        "prior_traded_closes": public["prior_traded_close"],
                    }
                    if frame.decision_round == 1:
                        req["public_history"] = {"route": "/history", "history_sha256": history["history_sha256"],
                                                 "sessions": 120}
                    normalized, _ = normalizer.view({
                        "window": req, "execution_fee_state": {"market_revision": frame.cut.revision},
                    })
                    selected = active_probe_actions(normalized) if policy_mode == 'active-probe-v1' else policy.choose_actions(normalized)
                    actions = client.check_actions(selected, 16)
                    decision = EconomicDecision.model_validate({
                        "protocol": "marketworld-economic-window-v1", "round": frame.decision_round,
                        "observed_revision": frame.cut.revision, "actions": tuple(actions),
                    })
                    actual = engine.apply_decision(canonical(decision.model_dump(mode="json")))
                    decisions.append((normalized, actual.decision_bytes, actual.origin_cut,
                                      actual.apply_cut, actual.receipts))
                    entrant_receipts.extend(actual.receipts)
                    used_orders.update(action["order_id"] for action in actions if action["kind"] == "submit")
                wall = perf_counter() - start
                store._connection.set_trace_callback(None)
                fp = stream_state_fingerprint(manager.get_run(run_id))
                head = store.timeline_head_sequence(run_id)
                audit = local_endogenous.audit_record()
            with closing(_HybridReadStore(db)) as store:
                check(store.verify_hash_chain(run_id), "short actual chain invalid")
                check(stream_state_fingerprint(RunManager(store).get_run(run_id)) == fp,
                      "short actual recovered state differs")
                rows = tuple(store.iter_timeline(run_id, include_trades=True))
            with FeeSettlementTraceV2(db, prepared) as fee_trace:
                cut = fee_trace.cut_at(head)
                own_receipts = tuple(r for page in iter_local_final_fee_pages(
                    fee_trace, tokens["entrant"], expected_snapshot_head_sha256=fee_trace.head_sha256,
                ) for r in page.receipts)
            proof = (fp, head, audit, rows, tuple(frames), tuple(decisions), cut, own_receipts)
            if existing_proof is None:
                existing_proof = proof
            else:
                check(proof == existing_proof, "group-size short actual semantic divergence")
            if policy_mode == 'active-probe-v1':
                check(bool(own_receipts) and sum(r.paid_fee_minor for r in own_receipts) > 0,
                      'active engineering probe produced no genuine paid fills')
            outcome = {
                "arm": arm, "group_traders": group, "wall_seconds": wall,
                "full_commits": commits,
                "formal_windows": windows, "actual_decisions": len(decisions),
                "entrant_actions": len(entrant_receipts), "entrant_accepted": sum(r.accepted for r in entrant_receipts),
                "actual_entrant_action_fills": sum(len(r.trades) for r in entrant_receipts),
                "independent_own_receipts": len(own_receipts),
                "independent_own_paid_fee_minor": sum(r.paid_fee_minor for r in own_receipts),
                "actual_durable_head": head, "formal_events": head - history_head,
                "actual_durable_head_sha256": rows[-1]["event_hash"].hex(),
                "recovered_state_sha256": fp,
                "actor_audit_sha256": digest(canonical(audit)),
                "public_frame_sequence_sha256": digest(canonical([digest(r[1]) for r in frames])),
                "decision_sequence_sha256": digest(canonical([digest(r[1]) for r in decisions])),
                "independent_fee_cut_sha256": cut.state_sha256,
                "independent_own_receipts_sha256": digest(canonical([asdict(r) for r in own_receipts])),
                "actual_db_bytes": db.stat().st_size,
                "chain_recovery_and_fee_parity": True,
                "same_selected_diagnostic_policy_actions": True,
                "same_exact_frozen_policy_regenerated_actions": policy_mode == "frozen-a",
            }
            outcomes.append(outcome)
            print(json.dumps(outcome, sort_keys=True), flush=True)
            # Keep only the immutable baseline, not later arm DBs, as input.
            db.unlink()
    return {
        "version": "marketworld-production-first-formal-group128-regression-v1",
        "old_exact_engine_sha256": hashlib.sha256(old_raw).hexdigest(),
        "fixed_exact_engine_sha256": hashlib.sha256(fixed_raw).hexdigest(),
        "old_group128_exact_first_window_valueerror": True,
        "no_global_or_actor_monkeypatch": True,
        "scope": "disposable engineering timing; same observed inputs and explicit diagnostic participant policy; no HTTP, no terminal ACK, no ranking, no independent sample",
        "policy_mode": policy_mode,
        "frozen_a_policy_used": policy_mode == "frozen-a",
        "diagnostic_active_probe_definition": "four-symbol FIFO; sell available holdings at observed bid else buy up to 100 at observed ask; not A" if policy_mode == "active-probe-v1" else None,
        "frozen_material_source_commit": artifacts.source_commit,
        "frozen_policy_sha256": pre["policy_sha256"],
        "history_days_once": 120, "history_wall_seconds": history_wall,
        "history_head": history_head, "formal_windows_per_arm": windows,
        "codec": "zstd-9", "sqlite_synchronous": "FULL", "sqlite_journal_mode": "DELETE",
        "budget_scope": "bounded-short-window-diagnostic-external-runner-limit-not-full-trial-budget",
        "same_actual_rows_event_hashes_actor_audit_public_bytes_actions_fills_fees_recovered_state": True,
        "results": outcomes,
        "ranking_eligible": False,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--freeze-zip", type=Path, required=True)
    parser.add_argument("--old-engine-source", type=Path, required=True)
    parser.add_argument("--old-engine-sha256", required=True)
    parser.add_argument("--safe-output", type=Path, required=True)
    args = parser.parse_args()
    check(not args.safe_output.exists(), "fresh safe output required")
    result = profile(args.freeze_zip, args.old_engine_source, args.old_engine_sha256)
    with args.safe_output.open("xb") as out:
        out.write(canonical(result) + b"\n")
        out.flush()
        os.fsync(out.fileno())
