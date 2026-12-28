import json,collections
from pathlib import Path
from contextlib import closing
from marketworld.scenarios.paced_http_full_runtime import _specs,HISTORY,ROLE,build_roster,RUN_ID
from marketworld.scenarios.economic_world import WorldConfig
from marketworld.scenarios.network_world import generate_network_world
from marketworld.storage.hybrid_recovery import _HybridReadStore
out=[]
for s in [1201,1301,1409,1511]:
 cfg=WorldConfig(s,'normal',firms=20,background_traders=100,windows_per_day=24);w=generate_network_world(cfg)
 roles={r.participant_id:r.role for r in build_roster(_specs(w,HISTORY),100,s,liquidity_profile='notional-v1',listed_shares={f.symbol:f.shares for f in w.firms},background_role_allocation_policy=ROLE)}
 for arm in ('hold','full'):
  with closing(_HybridReadStore(Path('/tmp/mw-b-ladder/participation-results')/str(s)/('x16-'+arm+'.sqlite3'))) as store:
   rows=collections.Counter((roles[r['participant_id']],r['tick'],r['event_type'],r['payload'].get('side'),r.get('response',{}).get('error_code')) for r in store.iter_timeline(RUN_ID,include_trades=False) if r['tick']>120 and not r['accepted'] and r['participant_id'] in roles)
   out.append({'seed':s,'arm':arm,'rejects':[{'role':k[0],'tick':k[1],'event':k[2],'side':k[3],'error':k[4],'count':n} for k,n in sorted(rows.items())]})
print(json.dumps(out,indent=2,sort_keys=True))

