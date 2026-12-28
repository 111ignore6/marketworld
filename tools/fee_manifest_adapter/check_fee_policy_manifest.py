"""Pure adapter and exact legacy identity tests; no database or market opened."""
from __future__ import annotations

import copy
import json
from pathlib import Path

from marketworld.storage.fee_policy_manifest import (
    FeeExecutionEditionV2, FeePolicyInitManifestV2, build_fee_execution_edition,
    canonical_edition, canonical_manifest, manifest_to_config, parse_execution_manifest,
    verify_bound_config,
)
from legacy_reference import FIXTURE, canonical, reference, sha
from marketworld.market.fee_policy import ACCOUNT_CARRY_FEE_POLICY, LEGACY_FEE_POLICY
from marketworld.participants.service import RunManager
from marketworld.runs.checkpoint import config_fingerprint
from marketworld.storage.v10_init import InitManifest


def main() -> None:
    old = json.loads((Path(__file__).resolve().parent / "legacy-reference.json").read_text())
    legacy = InitManifest.model_validate(FIXTURE)
    assert reference() == old
    legacy_bytes = canonical_manifest(legacy)
    parsed = parse_execution_manifest(legacy_bytes)
    assert type(parsed) is InitManifest and canonical_manifest(parsed) == legacy_bytes
    legacy_config = manifest_to_config(parsed)
    assert legacy_config.fee_policy == LEGACY_FEE_POLICY
    assert sha(legacy_bytes) == old['manifest_canonical_sha256']
    assert config_fingerprint(legacy_config) == old['config_fingerprint']
    assert sha(canonical(RunManager._config_payload(legacy_config))) == old['run_create_config_sha256']
    assert 'fee_policy' not in RunManager._config_payload(legacy_config)
    assert parse_execution_manifest(json.dumps(FIXTURE, indent=2).encode()) == legacy

    v2 = FeePolicyInitManifestV2(schema_version=2, fee_policy=ACCOUNT_CARRY_FEE_POLICY,
                                 genesis=legacy)
    assert not isinstance(v2, InitManifest) and not hasattr(v2, 'instruments')
    manifest_bytes = canonical_manifest(v2)
    assert sha(manifest_bytes) != sha(legacy_bytes)
    assert parse_execution_manifest(manifest_bytes) == v2
    manifest_config = manifest_to_config(v2)
    assert manifest_config.fee_policy == ACCOUNT_CARRY_FEE_POLICY
    payload = RunManager._config_payload(manifest_config)
    assert payload['fee_policy'] == ACCOUNT_CARRY_FEE_POLICY
    old_payload = RunManager._config_payload(legacy_config)
    assert {k:v for k,v in payload.items() if k != 'fee_policy'} == old_payload
    assert config_fingerprint(manifest_config) != config_fingerprint(legacy_config)
    exogenous = old['known_plan_ids']['v2-scripted']
    source = sha(b'pure-fixture-external-source-hash-not-attestation')
    edition = build_fee_execution_edition(v2, economic_plan_sha256=exogenous,
                                             actual_source_sha256=source)
    edition_bytes = canonical_edition(edition)
    expected = sha(edition_bytes)
    assert expected not in old['known_plan_ids'].values()
    kwargs = dict(manifest_bytes=manifest_bytes, edition_bytes=edition_bytes,
                  expected_edition_sha256=expected,
                  expected_economic_plan_sha256=exogenous,
                  expected_actual_source_sha256=source)
    genesis_config = verify_bound_config(**kwargs)
    replay_config = verify_bound_config(**kwargs)
    assert genesis_config == replay_config == manifest_config
    assert edition.execution_manifest_sha256 == sha(manifest_bytes)
    assert edition.configuration_fingerprint == config_fingerprint(genesis_config)
    assert edition.ranking_eligible is False
    checks = []
    def refuses(name, func):
        try: func()
        except (ValueError, TypeError, AttributeError): checks.append(name)
        else: raise AssertionError(f'admitted invalid case {name}')

    base = json.loads(manifest_bytes)
    for field in ('schema_version','fee_policy','genesis'):
        changed=copy.deepcopy(base);changed.pop(field)
        refuses('missing_'+field,lambda changed=changed:parse_execution_manifest(canonical(changed)))
    for name,field,value in (
        ('old_explicit_version','schema_version',1),('unknown_version','schema_version',99),
        ('bool_version','schema_version',True),('float_version','schema_version',2.0),
        ('mixed_legacy_policy','fee_policy',LEGACY_FEE_POLICY),('unknown_policy','fee_policy','other'),
        ('null_policy','fee_policy',None),('nested_policy','unused',None),
    ):
        changed=copy.deepcopy(base)
        if name=='nested_policy':changed['genesis']['fee_policy']=ACCOUNT_CARRY_FEE_POLICY
        else:changed[field]=value
        refuses(name,lambda changed=changed:parse_execution_manifest(canonical(changed)))
    mixed=copy.deepcopy(FIXTURE);mixed['fee_policy']=ACCOUNT_CARRY_FEE_POLICY
    refuses('legacy_plus_policy_no_version',lambda:parse_execution_manifest(canonical(mixed)))
    for name,value in [('missing_rate',None),('bool_rate',True),('negative_rate',-1),('float_rate',5.0),('excess_rate',10001)]:
        changed=copy.deepcopy(base)
        if value is None:changed['genesis'].pop('fee_bps')
        else:changed['genesis']['fee_bps']=value
        refuses(name,lambda changed=changed:parse_execution_manifest(canonical(changed)))
    changed=copy.deepcopy(base);changed['genesis']['instruments'][0]['lot_size']=2
    refuses('nonunit_lot',lambda:parse_execution_manifest(canonical(changed)))
    refuses('legacy_parser_does_not_admit_v2',lambda:InitManifest.model_validate_json(manifest_bytes))
    refuses('noncanonical_v2',lambda:parse_execution_manifest(manifest_bytes+b'\n'))
    refuses('duplicate_v2_field',lambda:parse_execution_manifest(manifest_bytes[:-1]+b',"fee_policy":"account-carry-fee-v1"}'))
    refuses('wrong_external_edition',lambda:verify_bound_config(**{**kwargs,'expected_edition_sha256':'0'*64}))
    refuses('wrong_external_source',lambda:verify_bound_config(**{**kwargs,'expected_actual_source_sha256':'0'*64}))
    refuses('wrong_external_economic_plan',lambda:verify_bound_config(**{**kwargs,'expected_economic_plan_sha256':'0'*64}))
    refuses('legacy_manifest_in_carry_edition',lambda:verify_bound_config(**{**kwargs,'manifest_bytes':legacy_bytes}))
    changed=copy.deepcopy(base);changed['genesis']['fee_bps']=6
    refuses('changed_manifest_fee',lambda:verify_bound_config(**{**kwargs,'manifest_bytes':canonical(changed)}))
    changed=copy.deepcopy(base);changed['genesis']['seed']+=1
    refuses('changed_manifest_seed',lambda:verify_bound_config(**{**kwargs,'manifest_bytes':canonical(changed)}))
    changed=copy.deepcopy(base);changed['genesis']['participants'][0]['cash_minor']+=1
    refuses('changed_manifest_cash',lambda:verify_bound_config(**{**kwargs,'manifest_bytes':canonical(changed)}))
    record=json.loads(edition_bytes)
    for name,field,value in (
        ('wrong_manifest_hash','execution_manifest_sha256','0'*64),
        ('wrong_config_hash','configuration_fingerprint','1'*64),
        ('wrong_reserve_rule','reserve_rule','floor'),('wrong_scope','carry_scope','per-order'),
        ('wrong_settlement_order','settlement_order','random'),('wrong_engine','engine','v10'),
        ('forced_rank','ranking_eligible',True),('integer_rank','ranking_eligible',0),
        ('wrong_fee_rate','fee_bps',6),('float_denominator','fee_denominator',10000.0),
    ):
        changed=copy.deepcopy(record);changed[field]=value;raw=canonical(changed)
        # Even with an independently recomputed external digest, inconsistent/unsupported edition is denied.
        refuses(name,lambda raw=raw:verify_bound_config(**{**kwargs,'edition_bytes':raw,'expected_edition_sha256':sha(raw)}))
    changed=copy.deepcopy(record);changed.pop('fee_policy');raw=canonical(changed)
    refuses('missing_edition_policy',lambda:verify_bound_config(**{**kwargs,'edition_bytes':raw,'expected_edition_sha256':sha(raw)}))
    refuses('legacy_manifest_cannot_build_carry_edition',lambda:build_fee_execution_edition(legacy,economic_plan_sha256=exogenous,actual_source_sha256=source))
    refuses('bool_rank_direct_model',lambda:FeeExecutionEditionV2.model_validate({**record,'ranking_eligible':0}))
    refuses('raw_float_manifest_direct_model',lambda:FeePolicyInitManifestV2.model_validate({**base,'schema_version':2.0}))
    print(json.dumps({'scope':'pure adapter/edition config only; no market, no DB, no product wiring','legacy_exact_original_reference':old,'legacy_config_payload_unchanged':True,'new_config_payload_diff_only_fee_policy':True,'legacy_parser_rejects_v2':True,'v2_is_not_legacy_subclass':True,'manifest_sha256':sha(manifest_bytes),'edition_sha256':expected,'config_fingerprint':config_fingerprint(genesis_config),'explicit_policy':genesis_config.fee_policy,'fee_bps':genesis_config.fee_bps,'genesis_replay_config_equal':True,'ranking_eligible':False,'negative_cases_rejected':checks},sort_keys=True))

if __name__=='__main__': main()
