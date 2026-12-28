"""Two actual loopback transports with synthetic unequal feed positions, no market."""
from __future__ import annotations

import hashlib
import json
import os
import sys
import tempfile
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from blind_cohort import CohortBarrier, ENTRANT_ROUTES, VERSION, ScopedBlindArmBridge, canonical, digest
from marketworld.scenarios.blind_operator_plan import create_manifest
from marketworld.scenarios.paced_http_product import ProductPacedSessionBridge
from marketworld.scenarios.product_research import canonical as plan_canonical, digest as plan_digest


def refused(fn):
    try:
        fn()
    except ValueError:
        return
    raise AssertionError('expected rejection')


def call(url, path, method='GET', token=None):
    headers = {'Authorization':'Bearer '+token} if token else {}
    if method=='POST':
        headers['X-MarketWorld-Terminal-Ack']='v1'
    req=Request(url+path, data=b'' if method=='POST' else None, headers=headers,method=method)
    try:
        with urlopen(req,timeout=5) as r:
            return r.status,r.read()
    except HTTPError as e:
        return e.code,e.read()


def main():
    os.umask(0o077)
    with tempfile.TemporaryDirectory(prefix='mw-synthetic-blind-cohort-') as d:
        root=Path(d)
        # Actual canonical private plan creation/validation but NO matching market.
        plan=create_manifest()
        raw=plan_canonical(plan)+b'\n'
        commitment=plan_digest(plan)
        for name in ('a','b','legacy'):
            (root/name).mkdir()
        a=ScopedBlindArmBridge(root/'a','economic-network-accounting-v2',commitment)
        b=ScopedBlindArmBridge(root/'b','economic-network-accounting-v2',commitment)
        legacy=ProductPacedSessionBridge(root/'legacy','economic-network-accounting-v2',commitment)
        a.market_feed=[{'synthetic_window':1}]
        b.market_feed=[{'synthetic_window':i} for i in range(1,9)]
        cross=0
        noauth=0
        with a,b,legacy:
            assert a.url!=b.url and a.token!=b.token
            assert call(legacy.url,'/market-feed')[0]==200
            for target,other in ((a,b),(b,a)):
                for method,path in sorted(ENTRANT_ROUTES):
                    code,body=call(target.url,path,method,other.token)
                    assert code==401 and b'synthetic_window' not in body,(path,code)
                    cross+=1
                    code,body=call(target.url,path,method)
                    assert code==401 and b'synthetic_window' not in body,(path,code)
                    noauth+=1
                for path in ('/operator/state','/operator/events','/private-accelerated-plan.json','/board','/docs','/participant','/market-feed/','/%6fperator/state'):
                    assert call(target.url,path,token=target.token)[0]==404,path
                assert call(target.url,'/contract',token=target.token)[0]==200
            _,a_feed=call(a.url,'/market-feed',token=a.token)
            _,b_feed=call(b.url,'/market-feed',token=b.token)
            assert json.loads(a_feed)['latest_market_window']==1
            assert json.loads(b_feed)['latest_market_window']==8
            assert call(a.url,'/market-feed?after=8',token=a.token)[0]==409
        reg={"version":VERSION,"plan_commitment":commitment,"source_sha256":digest(b'synthetic source fixture'),"fact_entitlement":"same-authorized-fact","budget":{"market_windows":720,"decisions":180,"decision_seconds":2},"ranking_eligible":False,"arms":[{"arm_id":aid,"artifact_sha256":digest(aid.encode()),"invocation_sha256":digest((aid+' invocation').encode()),"capability_sha256":digest(br.token.encode())} for aid,br in [('a',a),('b',b)]]}
        registration=canonical(reg)
        expected=digest(registration)
        refused(lambda:CohortBarrier(root/'wrong.db','0'*64,registration))
        ledger=CohortBarrier(root/'cohort.db',expected,registration)
        refused(lambda:ledger.reveal(raw))
        refused(lambda:ledger.start('a',b.token,reg['arms'][0]['artifact_sha256'],reg['arms'][0]['invocation_sha256']))
        for arm,br in zip(reg['arms'],(a,b),strict=True):
            ledger.start(arm['arm_id'],br.token,arm['artifact_sha256'],arm['invocation_sha256'])
        refused(lambda:ledger.start('a',a.token,reg['arms'][0]['artifact_sha256'],reg['arms'][0]['invocation_sha256']))
        # Actual independent synthetic fixture verifier: reconstruct exact terminal/prefix descriptor from expected fixture, not a real market replay.
        descriptors={'a':canonical({'fixture':'terminal','actions':[1,2]}),'b':canonical({'fixture':'failed','actions':[1]})}
        def verifier(aid,state,evidence,registration):
            assert evidence==descriptors[aid]
            return {'arm_id':aid,'evidence_sha256':digest(evidence),'plan_commitment':registration['plan_commitment'],'independent_verification':True,'full_replay':state=='TERMINAL','failure_prefix_verified':state=='FAILED','synthetic_fixture_only':True}
        ledger.seal('a','TERMINAL',descriptors['a'])
        refused(lambda:ledger.reveal(raw))
        refused(lambda:ledger.verify(verifier))
        ledger.seal('b','FAILED',descriptors['b'])
        refused(lambda:ledger.seal('b','TERMINAL',descriptors['b']))
        refused(lambda:ledger.reveal(raw))
        refused(lambda:ledger.verify(lambda *args:{'independent_verification':False}))
        ledger=CohortBarrier(root/'cohort.db',expected)
        refused(lambda:ledger.reveal(raw))
        ledger.verify(verifier)
        bad=dict(plan);bad['salt_hex']='0'*64
        refused(lambda:ledger.reveal(plan_canonical(bad)+b'\n'))
        publication=json.loads(ledger.reveal(raw))
        assert publication['manifest']==plan and publication['research_only'] is True and publication['ranking_eligible'] is False and publication['score_eligible'] is False and publication['all_terminal'] is False
        assert [(x['arm_id'],x['status']) for x in publication['arms']]==[('a','TERMINAL'),('b','FAILED')]
        refused(lambda:ledger.reveal(raw))
        # No actual plan/seed/token/manifest/URL in published test output.
        print(json.dumps({'scope':'actual loopback HTTP transports, synthetic feed/terminal/failure proof fixtures; NO actual markets or economic replay','actual_http_cross_token_denied':cross,'actual_http_missing_token_denied':noauth,'actual_future_cursor_denied':True,'actual_own_arm_unequal_feed_synthetic_positions':[1,8],'old_demo_public_feed_unmodified':True,'unknown_operator_private_board_static_routes_denied':True,'cohort_wrong_registration_and_wrong_capability_denied':True,'cohort_early_reveal_and_replay_denied':True,'cohort_mutated_plan_denied':True,'cohort_repeat_reveal_and_restart_denied':True,'cohort_failed_arm_retained':True,'cohort_failed_proof_transaction_rolled_back':True,'cohort_research_disclosure_after_all_independent_fixture_checks':True,'ranking_eligible':False,'score_eligible':False,'actual_economic_replay':False,'actual_os_identity_or_network_isolation':False},sort_keys=True))

if __name__=='__main__':
    main()
