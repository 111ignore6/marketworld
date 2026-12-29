"""Small comparison contracts. Pure tests only, no market/Windows acceptance."""
from __future__ import annotations
import importlib.util
from pathlib import Path
import unittest

spec=importlib.util.spec_from_file_location("owner_local_comparison",Path(__file__).with_name("owner_local_comparison.py"))
m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)

def frozen_fixture(seed=7,nonce="a"*64,headline="public rumor",fee=5,budget=2):
    # Synthetic compact records exercise exact crosslink logic. Actual source
    # StageA + native primary archived fixture checks are separate.
    script={"events":[{"headline":headline}],"physical_command":{"target":"F01"},"fact_grant":None}
    stim={"edition_sha256":m.sha({"seed":seed}),"engine_base_commit":"a"*40,
          **script,"mode":"engineering","profile":"canonical-normal-v2","ranking_eligible":False,
          "scenario":"normal","script_sha256":m.sha(script),"seed":seed,
          "seed_nonce":nonce,"seed_visibility":"public-known-engineering","version":"fixture-stimulus-v1"}
    stim["seed_commitment"]=m.sha({"domain":stim["version"],"seed":seed,"nonce":nonce})
    src={"source_commit":"b"*40,"source_tree":"c"*40,"source_zip_sha256":"1"*64,
         "host_wheel_sha256":"2"*64,"runtime_hash_lock_sha256":"3"*64}
    core={"actual_source_lock_sha256":"4"*64,"nominal_baseline_ledger_sha256":m.sha({"baseline":seed}),
          "physical_shock_sha256":m.sha(script["physical_command"]),"policies":{"background":"fixture"},
          "profile":"endogenous-public-value-v1","seed_commitment":stim["seed_commitment"],
          "source_artifacts":src,"stimulus_manifest_sha256":m.digest(m.canonical(stim)+b"\n"),
          "version":"marketworld-integrated-admission-v1",
          "world_config":{"seed":seed,"initial_participant_cash_minor":100000000,"fee_bps":fee}}
    plan=m.sha(core);manifest=m.sha({"seed":seed,"fee":fee})
    edition={"economic_plan_sha256":plan,"execution_manifest_sha256":manifest,
        "actual_source_sha256":"4"*64,"fee_bps":fee,"fee_denominator":10000,"fee_policy":"account-carry-fee-v1",
        "reserve_rule":"unit-share-ceil-v1","configuration_fingerprint":m.sha({"fee-manifest":manifest}),"ranking_eligible":False}
    ed=m.sha(edition);binding={"schema_version":2,"manifest_sha256":manifest,"edition_sha256":ed}
    t={"plan_commitment":plan,"fee_execution_binding":binding,"fee_bps":fee,"fee_denominator":10000,
       "fee_policy":"account-carry-fee-v1","reserve_rule":"unit-share-ceil-v1","actual_decision_budget_seconds":budget,
       "version":"fixture-transport"}
    tr=m.sha(t);risk=m.sha({"risk-policy":"fixture"});config=m.sha({"config-wire":ed});exec_risk=m.sha({"risk-wire":plan})
    common={"private_core_commitment":{"version":"marketworld-integrated-admission-v1","profile":core["profile"],
        "core_sha256":plan,"seed_commitment":stim["seed_commitment"],"ranking_eligible":False,"score_eligible":False},
        "plan_commitment":plan,"transport_commitment":tr,"fee_execution_binding":binding,"ranking_eligible":False,
        "score_eligible":False,"actual_decision_budget_seconds":budget,"market_windows":720,"decisions":180,
        "risk_policy_sha256":risk}
    bc={**common,"version":"base-contract"}
    base={"core_sha256":plan,"source_lock_sha256":"4"*64,"manifest_sha256":manifest,"fee_edition_sha256":ed,
        "transport_commitment":tr,"risk_execution_sha256":exec_risk,"risk_policy_sha256":risk,
        "ranking_eligible":False,"score_eligible":False,"bound_config_fingerprint":config}
    ba={**base,"version":"base-admission","qualification_only":True,"public_contract_core_sha256":m.sha(bc)}
    op={"group":128};terminal={"completion":"fixture"};actor=m.sha({"actor":"fixture"})
    lc={**common,"version":"local-contract","participant_profile":"endogenous-local-participant-v1",
        "trusted_owner_local":True,"qualification_only":False,"internal_base_contract_core_sha256":m.sha(bc),
        "internal_base_admission_commitment":m.sha(ba),"local_operational_policy":op,
        "terminal_completion_profile":terminal,"endogenous_actor_policy_sha256":actor}
    la={**base,"version":"local-admission","qualification_only":False,"public_contract_core_sha256":m.sha(lc),
        "internal_base_admission_commitment":m.sha(ba),"trusted_owner_local":True,
        "participant_profile":lc["participant_profile"],"local_operational_policy_sha256":m.sha(op),
        "terminal_completion_profile_sha256":m.sha(terminal),"endogenous_actor_policy_sha256":actor}
    pre={"core_sha256":plan,"stimulus_sha256":core["stimulus_manifest_sha256"],"edition_sha256":ed,
        "transport_commitment":tr,"source_artifacts":src,"source_lock_sha256":"4"*64,
        "manifest_sha256":manifest,"base_public_contract_core_sha256":m.sha(bc),"base_admission_commitment":m.sha(ba),
        "public_contract_core_sha256":m.sha(lc),"admission_commitment":m.sha(la),"risk_execution_sha256":exec_risk,
        "sdk_sha256":"5"*64,"base_sdk_sha256":"6"*64,"verifier_sha256":"7"*64,"local_operational_policy_sha256":m.sha(op),
        "policy_sha256":"8"*64,"version":"fixture-pre"}
    files=dict(zip(("private-core.json","stimulus.json","fee-edition.json","transport-identity.json",
        "public-contract-core.json","admission-envelope.json","local-public-contract-core.json","local-admission-envelope.json"),
        (core,stim,edition,t,bc,ba,lc,la)))
    seal={"nominal_baseline_sha256":core["nominal_baseline_ledger_sha256"],"nominal_shocked_sha256":m.sha({"shocked":seed}),
          "code_sha256":{"fixture":"9"*64}}
    return pre,seal,files

def result_fixture(pnl=0,flat=True,held=0,fills=0):
    cash=100000000+pnl
    grid=lambda points:{"grid_points":points,"held_points":held,"cash_only_points":points-held,
                         "held_quote_supported_points":0,"held_fully_immediately_executable_points":0}
    return {"actual_market_windows":720,"actual_decisions":180,"independently_verified_own_cuts":181,
        "verified_risk_paid_cuts":721,"actual_terminal_ack":True,"independent_actual_projection_verified":True,
        "external_endogenous_actor_intent_replay_verified":True,"ranking_eligible":False,"score_eligible":False,
        "full_hour_completed":False,"actual_financial_outcomes":{"actual_settled_cash_minor":cash,
            "fully_flat":flat,"holdings_flat":flat,"orders_flat":True,"actual_cash_only_pnl_minor":pnl if flat else None,
            "actual_last_trade_mark_equity_minor":cash+10 if not flat else cash,
            "hypothetical_exit_equity_minor":None if not flat else cash,"terminal_quote_supported":flat,
            "terminal_fully_immediately_executable":flat,"actual_paid_fee_minor":fills,"actual_paid_turnover_minor":fills*1000},
        "actual_execution_summary":{"actual_cash_minor":cash,"actual_own_paid_fee_minor":fills},
        "actual_action_counts":{"entrant_actions":fills,"entrant_accepted":fills,"entrant_rejected":0,"entrant_party_fills":fills},
        "verified_own_receipts":fills,"positive_paid_receipts":fills,"active_receipts":fills,"passive_receipts":0,
        "actual_independent_paid_aggregate":{"entrant_paid_fee_minor":fills},
        "risk_support_diagnostics":{"market_grid":grid(721),"decision_grid":grid(181),
            "complete_grid_quote_mark_mdd":{"market":None if held else 0,"decision":None if held else 0},
            "complete_grid_hypothetical_full_exit_mdd_not_realized":{"market":None if held else 0,"decision":None if held else 0}},
        "market_wide_diagnostics":{"pooled_counts_and_paid_totals":{"actual_trade_count":100,"actual_volume_shares":1000,
            "traded_symbol_window_cells":80,"two_sided_points":120,"public_symbol_window_points":14400}},
        "resources":{"independently_verified_sealed_database_bytes":1000000,"host_recorded_elapsed_wall_seconds":100}}

class ComparisonTests(unittest.TestCase):
    def test_same_economic_seed_nonce_and_wire_distinction(self):
        a=frozen_fixture();b=frozen_fixture(nonce="b"*64)
        self.assertEqual(m.economic_identity(*a),m.economic_identity(*b))
        self.assertNotEqual(m.wire_id(a[0],a[1]),m.wire_id(b[0],b[1]))
    def test_different_seed_or_typed_script_never_group(self):
        a=m.economic_identity(*frozen_fixture())[0]
        self.assertNotEqual(a,m.economic_identity(*frozen_fixture(seed=8))[0])
        self.assertNotEqual(a,m.economic_identity(*frozen_fixture(headline="different rumor"))[0])
    def test_fee_clock_tampered_links_refused(self):
        for args in ({"fee":6},{"budget":3}):
            with self.subTest(args=args),self.assertRaises(m.Reject):m.economic_identity(*frozen_fixture(**args))
        pre,seal,files=frozen_fixture();files["stimulus.json"]["events"][0]["headline"]="tampered"
        with self.assertRaises(m.Reject):m.economic_identity(pre,seal,files)
        pre,seal,files=frozen_fixture();files["local-admission-envelope.json"]["bound_config_fingerprint"]="0"*64
        with self.assertRaises(m.Reject):m.economic_identity(pre,seal,files)
    def test_hold_and_nonflat_do_not_invent_returns(self):
        h=m.comparison_row("HOLD",result_fixture(),100000000,"wire-a","hash")
        self.assertEqual(h["actual_cash_only_return_percent"],0)
        self.assertIsNone(h["market_grid"]["held_quote_coverage"])
        self.assertEqual(h["verified_own_receipts"],0)
        nf=m.comparison_row("nonflat",result_fixture(pnl=123,flat=False,held=9,fills=2),100000000,"wire-b","hash")
        self.assertIsNone(nf["actual_cash_only_return_percent"])
        self.assertIsNone(nf["hypothetical_exit_equity_minor"])
        self.assertIsNone(nf["complete_grid_quote_mark_mdd"]["market"])
        self.assertEqual(nf["market_grid"]["held_quote_coverage"],0)
        invalid=result_fixture(pnl=123,flat=False);invalid["actual_financial_outcomes"]["actual_cash_only_pnl_minor"]=123
        with self.assertRaises(m.Reject):m.comparison_row("invalid",invalid,100000000,"wire-b","hash")
    def test_actual_ack_and_paid_consistency_required(self):
        for key,val in (("actual_terminal_ack",False),("actual_decisions",179),("ranking_eligible",True)):
            v=result_fixture();v[key]=val
            with self.subTest(key=key),self.assertRaises(m.Reject):m.comparison_row("bad",v,100000000,"wire","hash")
        v=result_fixture(fills=2);v["actual_financial_outcomes"]["actual_paid_fee_minor"]=999
        with self.assertRaises(m.Reject):m.comparison_row("bad",v,100000000,"wire","hash")
    def test_local_cash_sort_only_and_failures_separate(self):
        entries=[]
        for alias,pnl,flat,g,verified in (("low",100,True,"g1",True),("high",200,True,"g1",True),
            ("notflat",1000000,False,"g1",True),("other-seed",9000000,True,"g2",True),
            ("unknown",8000000,True,"g3",False)):
            row=m.comparison_row(alias,result_fixture(pnl=pnl,flat=flat,held=1),100000000,"wire-"+alias,"hash")
            entries.append({"group_id":g,"semantic_group_verified":verified,"economic_scope":{"seed":g},"row":row})
        v=m.assemble(entries,[{"id":"failed","status":"failed-retained"}])
        g={g["group_id"]:g for g in v["groups"]}
        self.assertEqual(g["g1"]["cash_return_desc_session_ids"],["high","low"])
        self.assertEqual(g["g1"]["nonflat_not_sorted_session_ids"],["notflat"])
        self.assertTrue(g["g1"]["commitment_salts_may_differ"])
        self.assertEqual(g["g3"]["cash_return_desc_session_ids"],[])
        self.assertEqual(v["technical_or_unverified_sessions"],[{"id":"failed","status":"failed-retained"}])
        self.assertFalse(v["ranking_eligible"]);self.assertNotIn("global_rank",v)
    def test_input_duplicate_identity_and_path(self):
        item={"id":"one","session_path":"C:\\owner\\session","precommit_sha256":"a"*64,"activation_sha256":"b"*64}
        def doc(items):return m.canonical({"version":m.INPUT_VERSION,"sessions":items})
        self.assertEqual(m.input_manifest(doc([item])),[item])
        for bad in ([item,item],[item,{**item,"id":"two"}],[item,{**item,"id":"two","session_path":"D:\\other"}],
                    [{**item,"id":"C:\\private"}]):
            with self.assertRaises(m.Reject):m.input_manifest(doc(bad))
        with self.assertRaises(m.Reject):m.input_manifest(b'{"version":"x","version":"y","sessions":[]}')

if __name__=="__main__":unittest.main()
