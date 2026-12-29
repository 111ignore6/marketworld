"""Pure contract counterexamples only; no real seed derivation, nominal or market run."""
from __future__ import annotations

import json
import unittest
from dataclasses import replace
from hashlib import sha256
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from marketworld.scenarios import public_study_cohort_v2 as c
from marketworld.scenarios.economic_world import PublicNews, PublicWindow
from marketworld.scenarios.runtime_source_lock_v1 import (
    ExpectedRuntimeArtifactsV1,
    RuntimeArtifactsV1,
)

TEMPLATE = (Path(__file__).resolve().parents[1] /
            "tools/exam_stimulus_known_demo.json").read_bytes()
# Deliberately fake exact source/runtime identities and slot materials. They
# must not become public study roster inputs. No real design/market entropy.
ARTIFACTS = ExpectedRuntimeArtifactsV1("1"*40, "2"*40, "3"*64, "4"*64, "5"*64)
LOCK = "6"*64
MATERIAL = tuple(c.SeedSlotV2(i, 100*i, "%064x" % i, 0) for i in range(1, 5))


def h(raw: bytes) -> str:
    return sha256(raw).hexdigest()


def payload(slot: int, field: str) -> bytes:
    return f"synthetic-only:{slot}:{field}".encode()


def fixture() -> tuple[c.PublicStudyDesignV2, tuple[c.FrozenSlotV2, ...]]:
    raw = c.build_design_bytes(source_commit=ARTIFACTS.source_commit,
        source_tree=ARTIFACTS.source_tree,
        profile_policy_sha256="7"*64, independent_verifier_sha256="8"*64,
        metric_sha256="9"*64, driver_sha256="a"*64, workflow_sha256="b"*64)
    design = c.PublicStudyDesignV2(raw, h(raw))
    slots = []
    for material in MATERIAL:
        plan = c.exact_stimulus(TEMPLATE, material)
        n = material.slot
        nominal = c.NominalSlotV2(material, plan.commitment,
            h(payload(n, "baseline")), h(payload(n, "shocked")),
            c.NominalContrastV2(-10, 1, 0, 0, True, True, h(payload(n, "seller-rows"))))
        slots.append(c.FrozenSlotV2(nominal, h(payload(n, "manifest")),
                                    h(payload(n, "H0")), h(payload(n, "H"))))
    return design, tuple(slots)


def fake_cohort() -> c.PublicStudyCohortV2:
    design, slots = fixture()
    raw = c.build_cohort_bytes(design=design, template=TEMPLATE, source_lock_sha256=LOCK,
                               artifacts=ARTIFACTS, slots=slots)
    return c.PublicStudyCohortV2.from_bytes(raw, h(raw), design=design, template=TEMPLATE)


class PublicStudyContract(unittest.TestCase):
    def setUp(self) -> None:
        # This is the only source of a slot value in the tests below.
        self.mock_material = patch.object(c, "derive_seed_slots", return_value=MATERIAL)
        self.mock_material.start()
        self.addCleanup(self.mock_material.stop)

    def test_same_typed_script_but_distinct_arm_commitment_and_true_null(self) -> None:
        cohort = fake_cohort()
        h0, shocked = cohort.arm(1, "H0"), cohort.arm(1, "H")
        assert h0.config == shocked.config and h0.config.seed == 100
        assert h0.commitment != shocked.commitment
        assert h0.record()["physical_command"] is None and h0.record()["fact_grant"] is None
        assert h0.record()["physical_public_announcement"] is False
        assert shocked.record()["physical_command"]["capacity_bps"] == 6000
        assert shocked.record()["fact_grant"]["release_day"] == 6
        assert shocked.record()["physical_public_announcement"] is True
        assert h0.record()["common_authored_events"] == shocked.record()["common_authored_events"]
        assert h0.stimulus_plan().script_sha256 == c.SCRIPT_SHA256

    def test_modified_design_cannot_be_rehashed_into_valid_new_rules(self) -> None:
        design, _ = fixture()
        value = json.loads(design.raw)
        value["rules"]["primary"]["minimum_successes"] = 1
        poisoned = c.canonical(value)
        with self.assertRaises(ValueError):
            c.PublicStudyDesignV2(poisoned, h(poisoned))
        # Distinguish false from integer 0; exact canonical JSON is mandatory.
        value = json.loads(design.raw)
        value["rules"]["H0"]["physical_announcement"] = 0
        poisoned = c.canonical(value)
        with self.assertRaises(ValueError):
            c.PublicStudyDesignV2(poisoned, h(poisoned))

    def test_cannot_swap_slot_or_forge_stimulus_even_with_new_cohort_hash(self) -> None:
        cohort = fake_cohort()
        value = json.loads(cohort.raw)
        value["slots"][0], value["slots"][1] = value["slots"][1], value["slots"][0]
        raw = c.canonical(value)
        with self.assertRaises(ValueError):
            c.PublicStudyCohortV2.from_bytes(raw, h(raw), design=cohort.design, template=TEMPLATE)
        value = json.loads(cohort.raw)
        value["slots"][0]["nominal"]["stimulus_sha256"] = "c"*64
        raw = c.canonical(value)
        with self.assertRaises(ValueError):
            c.PublicStudyCohortV2.from_bytes(raw, h(raw), design=cohort.design, template=TEMPLATE)
        value = json.loads(cohort.raw)
        value["slots"][0]["nominal"]["material"]["nonce"] = "d"*64
        raw = c.canonical(value)
        with self.assertRaises(ValueError):
            c.PublicStudyCohortV2.from_bytes(raw, h(raw), design=cohort.design, template=TEMPLATE)

    def test_external_digest_and_nested_source_lineage_unknown_fields_are_rejected(self) -> None:
        cohort = fake_cohort()
        with self.assertRaises(ValueError):
            c.PublicStudyCohortV2.from_bytes(cohort.raw, "e"*64,
                                            design=cohort.design, template=TEMPLATE)
        for mutation in ("tree", "extra", "duplicate"):
            value = json.loads(cohort.raw)
            if mutation == "tree":
                value["source_artifacts"]["source_tree"] = "f"*40
            elif mutation == "extra":
                value["slots"][0]["nominal"]["possible_private_leak"] = True
            else:
                value["slots"][1]["h0_edition_sha256"] = value["slots"][0]["h0_edition_sha256"]
            raw = c.canonical(value)
            with self.assertRaises(ValueError):
                c.PublicStudyCohortV2.from_bytes(raw, h(raw),
                                                design=cohort.design, template=TEMPLATE)
        with self.assertRaises(ValueError):
            c.PublicStudyCohortV2.from_bytes(cohort.raw, h(cohort.raw), design=cohort.design,
                                            template=TEMPLATE + b" ")

    def test_arm_mismatch_rejected_before_source_or_nominal_generation(self) -> None:
        cohort = fake_cohort()
        irrelevant_paths = RuntimeArtifactsV1(*(Path("must-not-be-opened") for _ in range(4)))
        with patch.object(c, "verify_runtime_source_lock_v1") as verifier, \
             patch.object(c, "generate_nominal_physical_world") as generator:
            for slot, kind, manifest, edition in (
                (1, "H", payload(1, "manifest"), payload(1, "H0")),
                (1, "H0", payload(2, "manifest"), payload(1, "H0")),
                (1, "H0", payload(1, "manifest"), payload(2, "H0")),
                (True, "H0", payload(1, "manifest"), payload(1, "H0")),
            ):
                with self.assertRaises(ValueError):
                    c.prepare_study_genesis(cohort, slot, kind, source_lock_bytes=b"not-used",
                        source_artifacts=irrelevant_paths, manifest_bytes=manifest,
                        edition_bytes=edition)
            verifier.assert_not_called()
            generator.assert_not_called()

    def test_h0_public_news_timing_and_nonempty_physical_poison_rejected(self) -> None:
        arm = fake_cohort().arm(1, "H0")
        rows = tuple(PublicWindow((i-1)//24, (i-1)%24, 10000, (), (), (), ()) for i in range(1,721))
        with patch.object(c.PublicStudyNullEconomy, "baseline",
                          return_value=SimpleNamespace(trading=rows)):
            control = c.PublicStudyNullStimulus(c.PublicStudyNullEconomy(arm), "fake-run")
            observed = [control.next_public(i, i+120) for i in range(1, 721)]
            assert [(i, x.news[0].event_id) for i, x in enumerate(observed, 1) if x.news] == [
                (9, "director-rumor"), (17, "director-correction")]
        poisoned = (PublicWindow(0, 0, 10000, (), (
            PublicNews("physical-director-poison", "not acceptable", False, "materials", 0),
            ), (), ()), *rows[1:])
        with patch.object(c.PublicStudyNullEconomy, "baseline",
                          return_value=SimpleNamespace(trading=poisoned)):
            control = c.PublicStudyNullStimulus(c.PublicStudyNullEconomy(arm), "fake-run")
            with self.assertRaises(ValueError):
                control.next_public(1, 121)


class SyntheticNominalContrast(unittest.TestCase):
    @staticmethod
    def world(*, shock: bool) -> c.NetworkWorld:
        # Pure synthetic DTOs, no world/seed generator. Full-grid references
        # and seller-side rows expose cancellation, time-grid and rounding defects.
        names = tuple("F%02d" % i for i in range(1,21))
        firms = tuple(SimpleNamespace(symbol=s) for s in names)
        windows = []
        for i in range(720):
            d,w = divmod(i,24)
            base = 100 + 10*d
            prices = dict.fromkeys(names, base)
            if shock and d in (10, 11, 12):
                prices["F01"], prices["F06"] = base-14, base+14
                prices["F11"] = base-7 if w < 12 else base
            elif shock and d in (9,13):
                # Neighbor days are deliberate decoys, outside D10–D12.
                prices["F01"] = base + 40
            windows.append(PublicWindow(d,w,10000,(),(),tuple(prices.items()),()))
        truth = []
        for day in range(150):
            flows = []
            for symbol in names:
                units = 10 + day
                if shock and day == 128:  # actual D8
                    units += 1 if symbol == "F01" else -1 if symbol == "F06" else 0
                elif shock and day == 137:  # actual D17, inclusive
                    units += 2 if symbol == "F11" else -2 if symbol == "F16" else 0
                flows.append(SimpleNamespace(symbol=symbol,output_produced_units=20,
                    final_sold_units=units,internal_sold_units=0,final_receipts_minor=units*10,
                    internal_receipts_minor=0))
            truth.append(SimpleNamespace(day=day,flows=tuple(flows)))
        return c.NetworkWorld(c.fixed_world_config(100), firms, (), (), (), 0,
                              tuple(truth), (), tuple(windows), {})

    def test_full_window_equal_weight_and_seller_cancellation_not_nonbinding(self) -> None:
        baseline, shocked = self.world(shock=False), self.world(shock=True)
        got = c.compute_nominal_contrast(baseline, shocked)
        # Explicit absolute coordinate landmarks, independently of reducer slices.
        assert (baseline.trading[192].day, baseline.trading[192].window) == (8,0)
        assert (baseline.trading[240].day, baseline.trading[240].window) == (10,0)
        assert (baseline.trading[311].day, baseline.trading[311].window) == (12,23)
        assert baseline.truth[128].day == 128 and baseline.truth[137].day == 137
        # D3,4,5 pre mean=(130+140+150)/3=140. F01/F06 cancel.
        # F11: half of each D10,11,12 at -7 ticks, other half unchanged.
        # -3.5/140*10000/4 = -62.5 bp exactly; D9/D13 excluded.
        assert (got.reference_numerator, got.reference_denominator) == (-125, 2)
        # Explicit ten D8–D17 expected quantities, not derived by a shared
        # day-index expression. Endpoint D17 is changed, D7/D18 excluded.
        expected_rows = []
        days = ((8,138),(9,139),(10,140),(11,141),(12,142),
                (13,143),(14,144),(15,145),(16,146),(17,147))
        changes = {("F01",8):1, ("F06",8):-1, ("F11",17):2, ("F16",17):-2}
        for role in ("H0","H"):
            for sym in ("F01","F06","F11","F16"):
                for day,base_qty in days:
                    qty = base_qty + (changes.get((sym,day),0) if role == "H" else 0)
                    expected_rows.append({"role":role,"symbol":sym,"day":day,
                        "produced_units":20,"paid_final_units":qty,"paid_intercompany_units":0,
                        "paid_final_minor":qty*10,"paid_intercompany_minor":0})
        raw = json.dumps(expected_rows,sort_keys=True,separators=(",",":")).encode()
        assert got.seller_rows_sha256 == h(raw)
        assert got.paid_quantity_delta == got.paid_payment_minor_delta == 0
        assert got.quantity_diverged and got.payment_diverged and got.binding
        assert got.direction == -1
        assert c.compute_nominal_contrast(baseline, baseline).binding is False
        with self.assertRaises(ValueError):
            c.NominalContrastV2(20,2,0,0,True,True,"1"*64)

    def test_missing_nominal_window_and_wrong_seller_day_rejected(self) -> None:
        baseline, shocked = self.world(shock=False), self.world(shock=True)
        bad_window = replace(shocked.trading[240], reference_ticks=())
        malformed = replace(shocked,
                            trading=(*shocked.trading[:240], bad_window, *shocked.trading[241:]))
        with self.assertRaises(ValueError):
            c.compute_nominal_contrast(baseline, malformed)
        malformed_day = SimpleNamespace(day=127, flows=shocked.truth[128].flows)
        malformed = replace(shocked,truth=(*shocked.truth[:128],malformed_day,*shocked.truth[129:]))
        with self.assertRaises(ValueError):
            c.compute_nominal_contrast(baseline, malformed)


class FakeSeedAlgorithm(unittest.TestCase):
    def test_rejects_zero_old_b0_duplicate_with_fixed_counter_and_separate_domain(self) -> None:
        # Run the algorithm against deterministic fake digest output, never
        # SHA-derived market materials. Assert exact inputs independently.
        design, _ = fixture()
        full_input = bytes.fromhex(design.expected_sha256)
        table = {(1,0):0, (1,1):c.B0_SEED, (1,2):100,
                 (2,0):100, (2,1):200, (3,0):300, (4,0):400}
        calls: list[tuple[str, int, int]] = []
        def fake_digest(raw: bytes) -> SimpleNamespace:
            prefix, tail = raw[:-40], raw[-40:]
            assert tail[:32] == full_input
            slot = int.from_bytes(tail[32:36], "big")
            counter = int.from_bytes(tail[36:40], "big")
            if prefix == b"marketworld-public-hold-causal-v2\0seed\0":
                calls.append(("seed", slot, counter))
                # High bit deliberately set to verify the explicit 31-bit mask.
                return SimpleNamespace(digest=lambda: (table[(slot,counter)] | 0x80000000)
                                       .to_bytes(4, "big") + b"\0"*28)
            assert prefix == b"marketworld-public-hold-causal-v2\0nonce\0"
            calls.append(("nonce", slot, counter))
            return SimpleNamespace(hexdigest=lambda: "%064x" % (slot + counter*100))
        with patch.object(c, "sha256", side_effect=fake_digest):
            result = c.derive_seed_slots(design=design)
        assert [(v.slot,v.seed,v.counter,v.nonce) for v in result] == [
            (1,100,2,"%064x" % 201), (2,200,1,"%064x" % 102),
            (3,300,0,"%064x" % 3), (4,400,0,"%064x" % 4)]
        assert calls == [("seed",1,0), ("seed",1,1), ("seed",1,2), ("nonce",1,2),
                         ("seed",2,0), ("seed",2,1), ("nonce",2,1),
                         ("seed",3,0), ("nonce",3,0), ("seed",4,0), ("nonce",4,0)]


if __name__ == "__main__":
    unittest.main()
