"""Decision-window batching must preserve evidence and never hold an agent wait open."""
from __future__ import annotations

import json
from contextlib import closing, contextmanager, nullcontext
from pathlib import Path

import pytest
from test_decision_windows import _small
from test_information_windows import manifest, plan

from marketworld.scenarios.windows import ENTRANT, PROVIDER, run_windows
from marketworld.storage.hybrid_recovery import _HybridReadStore, recover_hybrid
from marketworld.storage.hybrid_writer import _HybridWriteStore
from marketworld.storage.sqlite import StorageError
from marketworld.storage.stage_profile import StageProfiler


def _decision(request):
    observation = request["observation"]
    actions = []
    if request["round"] == 1:
        actions = [
            {"kind": "submit", "order_id": "buy-one", "instrument_id": "ACME",
             "side": "buy", "price_ticks": observation["instruments"][0]["best_ask"][0],
             "quantity": 1},
            {"kind": "cancel", "order_id": "missing-order"},
        ]
    return json.dumps({
        "protocol": request["protocol"], "round": request["round"],
        "observed_revision": observation["market_revision"], "actions": actions,
    })


def _timeline(root: Path):
    with closing(_HybridReadStore(root / "market.sqlite3")) as store:
        assert store.verify_hash_chain("interactive")
        rows = []
        for event in store.iter_timeline("interactive", include_trades=True):
            if event["event_type"] == "participant_registered":
                continue
            payload, response = event["payload"], event["response"]
            if event["event_type"] == "checkpoint_created":
                # The independently generated participant credentials change
                # the chain anchor and checkpoint envelope bytes. Both
                # databases independently replayed; compare checkpoint
                # boundary/sequence/layout, not credential-dependent digests.
                payload = {
                    key: value for key, value in payload.items()
                    if key not in {"base_hash", "state_hash", "state_size_bytes"}
                }
                response = {key: value for key, value in response.items() if key != "state_hash"}
            rows.append((
                event["sequence"], event["tick"], event["event_type"],
                event["participant_id"], event["action_id"], event["accepted"],
                payload, response, event.get("trades"),
            ))
        return rows


@pytest.mark.parametrize("with_information", [False, True])
def test_grouped_windows_match_ungrouped_evidence_and_observations(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, with_information: bool,
) -> None:
    scenario = manifest() if with_information else _small()
    information = plan() if with_information else None
    requests = []
    def capture(request):
        requests.append(request)
        return _decision(request)

    # The previous V14 path committed each action independently.
    before_root = tmp_path / "before"
    baseline_profile = StageProfiler(tmp_path)
    with monkeypatch.context() as patch:
        patch.setattr(_HybridWriteStore, "action_group", lambda self: nullcontext())
        with baseline_profile:
            before = run_windows(
                scenario, before_root, capture, information=information, storage_engine="v14-lab",
            )
    baseline_requests = requests.copy()
    requests.clear()
    group_store = None
    original = _HybridWriteStore.action_group

    @contextmanager
    def tracked(store):
        nonlocal group_store
        group_store = store
        with original(store):
            yield

    with monkeypatch.context() as patch:
        patch.setattr(_HybridWriteStore, "action_group", tracked)
        def observe(request):
            assert group_store is not None
            assert not group_store._group_active and not group_store._connection.in_transaction
            return capture(request)

        after_root = tmp_path / "after"
        grouped_profile = StageProfiler(tmp_path)
        with grouped_profile:
            after = run_windows(
                scenario, after_root, observe, information=information, storage_engine="v14-lab",
            )
    assert requests == baseline_requests
    assert {
        key: value for key, value in before.items()
        if key not in {"database_bytes", "wall_seconds_including_decisions_and_recovery"}
    } == {
        key: value for key, value in after.items()
        if key not in {"database_bytes", "wall_seconds_including_decisions_and_recovery"}
    }
    assert _timeline(before_root) == _timeline(after_root)
    assert recover_hybrid(before_root / "market.sqlite3") == recover_hybrid(
        after_root / "market.sqlite3"
    )
    assert grouped_profile.report()["sqlite_commit_sync"]["calls"] < (
        baseline_profile.report()["sqlite_commit_sync"]["calls"]
    )


@pytest.mark.parametrize("phase", ["quotes", "decision"])
def test_failed_group_rolls_back_phase_and_never_scores(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, phase: str,
) -> None:
    path = tmp_path / "world"
    original = _HybridWriteStore._flush_group_actions
    attempted_groups = 0
    callback_count = 0

    def fail(store):
        nonlocal attempted_groups
        attempted_groups += 1
        # Fail after physically inserting staged rows, before transaction commit.
        original(store)
        if attempted_groups == (1 if phase == "quotes" else 2):
            raise StorageError("injected group flush failure")

    def decide(request):
        nonlocal callback_count
        callback_count += 1
        return _decision(request)

    monkeypatch.setattr(_HybridWriteStore, "_flush_group_actions", fail)
    with pytest.raises(StorageError, match="injected group flush failure"):
        run_windows(_small(), path, decide, storage_engine="v14-lab")
    assert callback_count == (0 if phase == "quotes" else 1)
    assert not (path / "report.json").exists()
    db = path / "market.sqlite3"
    recovered = recover_hybrid(db)
    assert recovered["verified"] and recovered["runs"]["interactive"]["status"] == "running"
    events = _timeline(path)
    entrant_events = [event for event in events if event[3] == ENTRANT]
    provider_events = [event for event in events if event[3] == PROVIDER]
    assert entrant_events == []
    assert len(provider_events) == (0 if phase == "quotes" else 4)
    assert all(event[2] == "submit_order" for event in provider_events)
