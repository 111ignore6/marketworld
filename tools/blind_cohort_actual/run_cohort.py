"""One two-arm research cohort. No reroll, no official board or full-hour claim."""
import argparse, hashlib, json, os, pathlib, secrets, subprocess, sys, time
from blind_cohort import CohortBarrier, canonical, digest, VERSION
from marketworld.scenarios.blind_operator import create_exclusive
from marketworld.scenarios.blind_operator_plan import create_manifest, load_manifest, provenance, sha
from marketworld.scenarios.product_research import canonical as plan_canonical, digest as plan_digest
from verify_arm import verify_arm
P=pathlib.Path(__file__).resolve().parent
BASE=pathlib.Path('/workspace/scratch/e4da45c6e76e/mw-blind-source-workflow-v1/test-package')
SOURCE_NAMES=('a.py','b.py','b-original.py','host.py','probe.py','blind_cohort.py','verify_arm.py','run_cohort.py')
BWRAP=pathlib.Path('/usr/bin/bwrap')
A_HASH='509187297044f0880b93053c7091e006319da8efc16d1e17ec1e86d8ebf6ca0e'
B_HASH='ecbd2c3aac78be1b1e15a4fa6e7259c78a49f3cd158c37e9e7779d4d85c3d351'
B_ORIG='898ad4159f7867dabc37e3f70dd98aa485622b8bbb2c14fbb0b4c7d876a4e57e'
BWRAP_FLAGS=['--die-with-parent','--unshare-user','--unshare-pid','--unshare-ipc','--unshare-uts','--cap-drop','ALL','--ro-bind','/usr','/usr','--ro-bind','/opt','/opt','--ro-bind','/lib','/lib','--ro-bind','/lib64','/lib64','--ro-bind','/etc/ld.so.cache','/etc/ld.so.cache','--proc','/proc','--dev','/dev','--tmpfs','/tmp','--dir','/workspace','--chdir','/tmp','--clearenv']

def read(p): return json.loads(p.read_bytes())
def source_identity():
    assert sha(P/'a.py')==A_HASH and sha(P/'b.py')==B_HASH and sha(P/'b-original.py')==B_ORIG
    old=(P/'b-original.py').read_bytes(); assert old.count(b'auth=False')==2 and old.replace(b'auth=False',b'auth=True')==(P/'b.py').read_bytes()
    return {'protocol':'two-arm-blind-actual-research-v1','source_branch':'3de7cde64173d84b413587f72e649c6e60d30efb','guarded_base':'a3a798a6e93e80b353c571a52ade60783bb87320','guarded_product_zip_sha256':'637f83f5f9e72c744879b10857609d2690b85973d4ca85e770b325c88d888676','file_sha256':{n:sha(P/n) for n in SOURCE_NAMES},'provenance':provenance(),'bwrap_sha256':sha(BWRAP),'bwrap_flags':BWRAP_FLAGS,'host_parallelism':2,'cohort_count':1,'real_hour':False,'formal_rank':False,'known_prior_seed_reused':False}

def invocation(arm):
    return {'arm_id':arm,'artifact_sha256':sha(P/(arm+'.py')),'runner':'bwrap-mount-user-ipc-pid-uts-no-caps','shared_network':True,'bwrap_flags':BWRAP_FLAGS,'readonly_single_client':'/client.py','own_variables_only':['MW_PRODUCT_URL','MW_PRODUCT_ENTRANT_TOKEN'],'python_sha256':sha(pathlib.Path(sys.executable)),'python_flags':['-I','-B','/client.py'],'budget':{'market_windows':720,'decisions':180,'decision_seconds':2},'no_tuning':True}

def isolated(script,url,token,extra=None):
    args=[str(BWRAP),*BWRAP_FLAGS,'--ro-bind',str(P/script),'/client.py','--setenv','MW_PRODUCT_URL',url,'--setenv','MW_PRODUCT_ENTRANT_TOKEN',token]
    for k,v in (extra or {}).items():args+=['--setenv',k,v]
    return args+[str(pathlib.Path(sys.executable).resolve()),'-I','-B','/client.py']

def prepare(root):
    root.mkdir(mode=0o700); private=root/'private';private.mkdir(mode=0o700)
    src=source_identity(); private_plan=create_manifest(); plan_hash=plan_digest(private_plan)
    create_exclusive(private/'manifest.json',plan_canonical(private_plan)+b'\n')
    arms=[]
    for aid in ('a','b'):
        ar=root/aid;ar.mkdir(mode=0o700)
        token=secrets.token_urlsafe(32)
        create_exclusive(ar/'arm-token',token.encode())
        create_exclusive(ar/'sentinel',secrets.token_bytes(32))
        arms.append({'arm_id':aid,'artifact_sha256':sha(P/(aid+'.py')),'invocation_sha256':digest(canonical(invocation(aid))),'capability_sha256':digest(token.encode())})
    public={'version':VERSION,'plan_commitment':plan_hash,'source_sha256':digest(canonical(src)),'arms':arms,'fact_entitlement':'same-authorized-fact','budget':{'market_windows':720,'decisions':180,'decision_seconds':2},'ranking_eligible':False}
    raw=canonical(public); expected=digest(raw)
    create_exclusive(root/'public-registration.json',raw)
    create_exclusive(root/'public-source.json',canonical(src))
    CohortBarrier(root/'cohort.sqlite3',expected,raw)
    print(json.dumps({'cohort_commitment':expected,'plan_commitment':plan_hash,'source_sha256':public['source_sha256'],'client_artifact_sha256':{x['arm_id']:x['artifact_sha256'] for x in arms},'ranking_eligible':False},sort_keys=True),flush=True)


def descriptor(ar, codes):
    # All preserved artifacts are private. Only their descriptor/digest is used before all verification.
    return canonical({'exit_codes':codes,'files':{str(p.relative_to(ar)):sha(p) for p in sorted(ar.rglob('*')) if p.is_file() and p.name not in ('arm-token','sentinel')}})


def run(root, expected):
    regraw=(root/'public-registration.json').read_bytes(); reg=json.loads(regraw); assert digest(regraw)==expected
    src=source_identity();assert (root/'public-source.json').read_bytes()==canonical(src) and digest(canonical(src))==reg['source_sha256']
    private=root/'private'/'manifest.json'; pcommit=reg['plan_commitment'];load_manifest(private,pcommit,private=True)
    ledger=CohortBarrier(root/'cohort.sqlite3',expected)
    try:ledger.reveal(private.read_bytes())
    except ValueError:pass
    else:raise AssertionError('premature reveal accepted')
    hosts={};clients={};files=[];details={};exit_codes={};sealed=set();started=set()
    def openfile(path,mode):
        h=path.open(mode);files.append(h);return h
    try:
        for arm in reg['arms']:
            aid=arm['arm_id']; ar=root/aid;token=(ar/'arm-token').read_text(); assert digest(canonical(invocation(aid)))==arm['invocation_sha256']
            ledger.start(aid,token,sha(P/(aid+'.py')),arm['invocation_sha256']);started.add(aid)
            hosts[aid]=subprocess.Popen([sys.executable,'-B',str(P/'host.py'),str(private),pcommit,str(ar/'market'),str(ar/'arm-token'),arm['capability_sha256']],stdout=subprocess.PIPE,stderr=openfile(ar/'host.stderr','xb'),text=True,env={**os.environ,'PYTHONPATH':str(BASE)})
        for aid,host in hosts.items():
            first=json.loads(host.stdout.readline());assert first['plan_commitment']==pcommit and first['entrant_token']==(root/aid/'arm-token').read_text();details[aid]=(first['url'],first['entrant_token'])
        for aid in ('a','b'):
            other='b' if aid=='a' else 'a';url,token=details[aid]
            subprocess.run(isolated('probe.py',url,token,{'MW_OTHER_URL':details[other][0],'MW_OWN_SENTINEL':str(root/aid/'sentinel'),'MW_OTHER_SENTINEL':str(root/other/'sentinel'),'MW_PLAN_PATH':str(private)}),stdout=openfile(root/aid/'probe.json','xb'),stderr=openfile(root/aid/'probe.stderr','xb'),check=True,timeout=90)
        # No entrant receives any other arm URL or any seed/salt/plan/manifest values.
        for aid in ('a','b'):
            url,token=details[aid];clients[aid]=subprocess.Popen(isolated(aid+'.py',url,token),stdout=openfile(root/aid/'client.jsonl','xb'),stderr=openfile(root/aid/'client.stderr','xb'))
        print('Both scoped hosts and mount/PID probes passed; actual cohort clients launched.',flush=True)
        deadline=time.monotonic()+1100
        while len(sealed)<2:
            assert time.monotonic()<deadline,'cohort deadline'
            for aid in ('a','b'):
                if aid in sealed:continue
                h,c=hosts[aid],clients[aid]
                if c.poll() not in (None,0) and h.poll() is None:h.terminate()
                if h.poll() not in (None,0) and c.poll() is None:c.terminate()
                if h.poll() is not None and c.poll() is not None:
                    codes={'host':h.returncode,'client':c.returncode};exit_codes[aid]=codes
                    result='TERMINAL' if codes=={'host':0,'client':0} else 'FAILED'
                    ledger.seal(aid,result,descriptor(root/aid,codes));sealed.add(aid)
                    print('Arm sealed',aid,result,flush=True)
            time.sleep(.1)
    finally:
        for p in (*clients.values(),*hosts.values()):
            if p.poll() is None:p.terminate()
        for p in (*clients.values(),*hosts.values()):
            if p.poll() is None:
                try:p.wait(timeout=15)
                except subprocess.TimeoutExpired:p.kill();p.wait(timeout=10)
        for h in files:h.close()
        # Even orchestration failure retains every *attempted* registered arm; no retry/replacement.
        for aid in ('a','b'):
            if aid not in started:
                arm=next(a for a in reg['arms'] if a['arm_id']==aid)
                ledger.start(aid,(root/aid/'arm-token').read_text(),arm['artifact_sha256'],arm['invocation_sha256']);started.add(aid)
            if aid not in sealed:
                ledger.seal(aid,'FAILED',descriptor(root/aid,{'failure':'attempt not completed or orchestration error'}));sealed.add(aid)
    # Any failed arm has no full replay verified: refuse all reveal/board, retain private artifacts.
    if exit_codes!={'a':{'host':0,'client':0},'b':{'host':0,'client':0}}:
        raise RuntimeError('at least one arm failure; no cohort reveal (failure-prefix replay not qualified)')
    proofs={}
    def independent(aid,state,evidence,registration):
        assert state=='TERMINAL' and descriptor(root/aid,exit_codes[aid])==evidence
        result=verify_arm(root/aid,aid,private,pcommit)
        assert descriptor(root/aid,exit_codes[aid])==evidence
        result['evidence_sha256']=digest(evidence);proofs[aid]=result
        return result
    ledger.verify(independent)
    for key in ('initial_history_sha256','common_public_world_sha256','private_fact_sha256','baseline_ledger_sha256','physical_ledger_sha256'):
        assert proofs['a'][key]==proofs['b'][key],f'common committed path mismatch: {key}'
    # Only now are both actual physical paths, accounts/fills/transcripts/ACK and common economics verified.
    release=ledger.reveal(private.read_bytes())
    create_exclusive(root/'cohort-revealed.json',release+b'\n')
    safe={'cohort_commitment':expected,'plan_commitment':pcommit,'actual_two_isolated_mount_pid_720_180':True,'shared_network_scope':True,'all_private_and_public_routes_arm_scoped':True,'research_only':True,'score_eligible':False,'ranking_eligible':False,'independent_arm_results':proofs,'no_further_cohort_runs':True}
    create_exclusive(root/'safe-summary.json',canonical(safe)+b'\n')
    print('All actual independent replay, receipts, fees and common private path verified; research-only cohort revealed.',flush=True)

if __name__=='__main__':
    os.umask(0o077)
    p=argparse.ArgumentParser();p.add_argument('mode',choices=('prepare','run'));p.add_argument('root',type=pathlib.Path);p.add_argument('--expected')
    args=p.parse_args()
    if args.mode=='prepare':prepare(args.root.resolve())
    else:run(args.root.resolve(),args.expected)
