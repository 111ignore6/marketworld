"""Operator-private cross-domain raw-material burn store.

Separate immutable lease before the existing lane-specific cohort reservation.
No seed generation, no process start, no raw seed persistence, no public data.
The operator must use one externally anchored, ACL-protected global store;
there is no way to infer historical raw material from old lane-specific hashes.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any, Final, Sequence

from marketworld.scenarios.blind_client_binding import policy_rng_commitment
from marketworld.scenarios.blind_control_plan import BlindPairedPlanV1, SEED_BLOCKS
from marketworld.scenarios.blind_cohort_census import (
    BlindCohortRosterV1, ZERO_HEAD, _census_path_commitment, _exclusive, _hash, _read, _require,
)
from marketworld.scenarios.bound_policy_core import canonical, digest

REGISTRY_VERSION: Final = "bound-blind-private-common-raw-material-registry-v1"
RESERVATION_VERSION: Final = "bound-blind-private-common-raw-material-reservation-v2-metric-plan"


def material_fingerprint(material: bytes) -> str:
    """One PRIVATE domain for every seed and nonce, regardless of its role."""
    _require(type(material) is bytes and len(material) == 32,
             "exact 256-bit owner-custodied material required")
    return digest(b"marketworld-bound-private-raw-material-reuse-v1\x00" + material)


def material_registry_bytes(fingerprints: Sequence[str]) -> bytes:
    _require(all(_hash(v) for v in fingerprints) and len(set(fingerprints)) == len(fingerprints),
             "invalid or duplicate raw-material fingerprints")
    return canonical({"version": REGISTRY_VERSION, "burned_material_fingerprints": sorted(fingerprints)})


def _registry(raw: bytes, expected_sha256: str) -> tuple[str, ...]:
    value = _read(raw, expected_sha256)
    values = value.get("burned_material_fingerprints")
    _require(type(values) is list and raw == material_registry_bytes(values),
             "external exact private raw-material registry differs")
    return tuple(values)


def merge_raw_material_fingerprints(prior: Sequence[str], fresh: Sequence[str]) -> tuple[str, ...]:
    """Exact shared-domain union; reused cross-role/slot/history denied."""
    _require(len(fresh) == 3 * SEED_BLOCKS and all(_hash(v) for v in (*prior, *fresh))
             and len(set(prior)) == len(prior) and len(set(fresh)) == len(fresh)
             and not set(fresh).intersection(prior),
             "raw material reused across market, nonce or R role/slot/history")
    return tuple(sorted(set(prior) | set(fresh)))


def collect_raw_material_fingerprints(
    roster: BlindCohortRosterV1, paired_private_records: Sequence[bytes],
    private_R_seeds: Sequence[bytes],
) -> tuple[str, ...]:
    """Authenticate actual owner inputs, reject cross-role/cross-slot reuse."""
    _require(type(roster) is BlindCohortRosterV1
             and len(paired_private_records) == len(private_R_seeds) == SEED_BLOCKS,
             "exact all-eight owner-custodied paired and R materials required")
    result = []
    for slot, (raw, random_seed) in enumerate(zip(paired_private_records, private_R_seeds, strict=True)):
        row = roster.row(f"seed-{slot+1:02d}:H")
        pair = BlindPairedPlanV1.from_bytes(raw, row["pair_commitment"], roster.common)
        _require(pair.seed_slot == slot and policy_rng_commitment(random_seed)
                 == roster.row(f"seed-{slot+1:02d}:R")["private_policy_rng_commitment"],
                 "actual paired/R material does not open the frozen slot")
        result.extend(material_fingerprint(v) for v in (
            pair.seed.to_bytes(32, "big"), bytes.fromhex(pair.nonce_hex), random_seed,
        ))
    return merge_raw_material_fingerprints((), result)


class BlindRawMaterialBurnStoreV1:
    """One protected global path + separately retained monotonic latest head."""
    def __init__(self, root: Path, initial_bytes: bytes, initial_sha256: str) -> None:
        _registry(initial_bytes, initial_sha256)
        _require(not root.is_symlink() and not root.is_junction()
                 and (root / "initial-registry.json").read_bytes() == initial_bytes,
                 "actual initial raw-material registry differs")
        self.root, self.initial_bytes, self.initial_sha256 = (
            root, initial_bytes, initial_sha256,
        )

    @classmethod
    def create(cls, root: Path, initial_bytes: bytes, initial_sha256: str) -> BlindRawMaterialBurnStoreV1:
        _registry(initial_bytes, initial_sha256)
        root.mkdir(mode=0o700)
        (root / "reservations").mkdir(mode=0o700)
        _exclusive(root / "initial-registry.json", initial_bytes)
        return cls(root, initial_bytes, initial_sha256)

    def _replay(self) -> tuple[tuple[str, ...], str, tuple[bytes, ...]]:
        current = _registry(self.initial_bytes, self.initial_sha256)
        head = ZERO_HEAD
        records = []
        roster_ids: set[str] = set()
        directory = self.root / "reservations"
        _require(not directory.is_symlink() and not directory.is_junction(),
                 "raw-material reservation directory link")
        for n, path in enumerate(sorted(directory.iterdir()), 1):
            _require(path.name == f"{n:06d}.json" and path.is_file()
                     and not path.is_symlink() and not path.is_junction(),
                     "unexpected immutable raw-material reservation")
            raw = path.read_bytes()
            record = _read(raw, digest(raw))
            fresh = record.get("private_reserved_material_fingerprints")
            plans = record.get("metric_plan_sha256_by_seed")
            _require(type(fresh) is list and len(fresh) == 3 * SEED_BLOCKS
                     and type(plans) is list and len(plans) == SEED_BLOCKS
                     and all(_hash(v) for v in plans) and len(set(plans)) == SEED_BLOCKS
                     and fresh == sorted(set(fresh)) and all(_hash(v) for v in fresh)
                     and not set(fresh).intersection(current)
                     and _hash(record.get("roster_sha256"))
                     and record["roster_sha256"] not in roster_ids
                     and _hash(record.get("private_census_path_sha256")),
                     "invalid/reused global market, nonce or R material")
            merged = merge_raw_material_fingerprints(current, fresh)
            expected: dict[str, Any] = {
                "version": RESERVATION_VERSION, "sequence": n, "previous_reservation_sha256": head,
                "prior_registry_sha256": digest(material_registry_bytes(current)),
                "reserved_registry_sha256": digest(material_registry_bytes(merged)),
                "roster_sha256": record["roster_sha256"],
                "private_census_path_sha256": record["private_census_path_sha256"],
                "private_reserved_material_fingerprints": fresh,
                "metric_plan_sha256_by_seed": plans,
            }
            _require(canonical(expected) == raw, "actual raw-material burn hash chain differs")
            current, head = merged, digest(raw)
            records.append(raw)
            roster_ids.add(record["roster_sha256"])
        return current, head, tuple(records)

    def reserve_for_cohort(
        self, roster: BlindCohortRosterV1, census_root: Path, *,
        paired_private_records: Sequence[bytes], private_R_seeds: Sequence[bytes],
        metric_plan_bytes_by_seed: Sequence[bytes], externally_anchored_head: str,
    ) -> tuple[bytes, str]:
        current, head, records = self._replay()
        _require(_hash(externally_anchored_head) and externally_anchored_head == head,
                 "stale external raw-material burn head")
        fresh = collect_raw_material_fingerprints(roster, paired_private_records, private_R_seeds)
        merged = merge_raw_material_fingerprints(current, fresh)
        from marketworld.scenarios.blind_metric_prelaunch import validate_private_blind_metric_plan
        plans = roster.record()["metric_plan_sha256_by_seed"]
        _require(len(metric_plan_bytes_by_seed) == SEED_BLOCKS, "all eight frozen metric plan bytes required")
        for slot, plan_raw in enumerate(metric_plan_bytes_by_seed):
            pair = BlindPairedPlanV1.from_bytes(paired_private_records[slot],
                roster.row(f"seed-{slot+1:02d}:H")["pair_commitment"], roster.common)
            validate_private_blind_metric_plan(pair, plan_raw, plans[slot], independently_regenerate=True)
        raw = canonical({
            "version": RESERVATION_VERSION, "sequence": len(records) + 1,
            "previous_reservation_sha256": head,
            "prior_registry_sha256": digest(material_registry_bytes(current)),
            "reserved_registry_sha256": digest(material_registry_bytes(merged)),
            "roster_sha256": roster.expected_sha256,
            "private_census_path_sha256": _census_path_commitment(census_root),
            "private_reserved_material_fingerprints": list(fresh),
            "metric_plan_sha256_by_seed": plans,
        })
        # Exclusive durable append BEFORE any cohort/attempt/host side effect.
        # A crash after this reservation burns all 24; never reroll.
        _exclusive(self.root / "reservations" / f"{len(records)+1:06d}.json", raw)
        return raw, digest(raw)

    def require_reservation(self, roster: BlindCohortRosterV1, census_root: Path,
                            external_reservation_sha256: str) -> bytes:
        _, _, records = self._replay()
        matches = [raw for raw in records if digest(raw) == external_reservation_sha256]
        _require(len(matches) == 1, "actual global raw-material reservation absent")
        raw = matches[0]
        row = _read(raw, external_reservation_sha256)
        _require(row["roster_sha256"] == roster.expected_sha256
                 and row["private_census_path_sha256"] == _census_path_commitment(census_root)
                 and row["metric_plan_sha256_by_seed"] == roster.record()["metric_plan_sha256_by_seed"],
                 "raw-material reservation bound to different private roster/root")
        return raw
