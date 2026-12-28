import json,pathlib,statistics,collections,hashlib
p=pathlib.Path('/tmp/mw-anchor-nonregression');q=pathlib.Path('/tmp/mw-sizing-nonregression-a')
load=lambda f:json.loads(f.read_text())
aggs={v:load(root/(name+'.aggregate.json')) for v,root,name in [('old',q,'original'),('sizing',q,'candidate'),('both',p,'candidate')]}
rows={v:{r['seed']:r for r in d['results']} for v,d in aggs.items()}
pairs=[];causal=[];totals=collections.defaultdict(collections.Counter);adverse=collections.defaultdict(collections.Counter)
for seed,r in rows['both'].items():
 for scenario,w in r['core'].items():
  old=rows['old'][seed]['core'][scenario];sizing=rows['sizing'][seed]['core'][scenario]
  stem=f'{seed}-{scenario}'
  prov=load(p/'candidate'/(stem+'.provenance-summary.json'))
  assert prov['verified']==600
  row={'seed':seed,'scenario':scenario,'history_same':len({x["audit"]["traded_history_sha256"] for x in [old,sizing,w]})==1,'ledger_same':len({x["ledger_body_sha256"] for x in [old,sizing,w]})==1,'reference_same':len({x["reference_path_sha256"] for x in [old,sizing,w]})==1,'roster_same':len({x["audit"]["roster_sha256"] for x in [old,sizing,w]})==1,'finite':min(w['audit']['min_trade_settled_cash_minor'],w['audit']['min_trade_settled_inventory'],w['company_external_cash_min'])>=0,'recovery':w['recovery'] and w['audit']['all_accounts_terminal_exact'],'no_new_rejects':w['background_rejected']<=old['background_rejected'],'two_sided':w['full_two_sided']>=.95,'spread':w['median_spread_bps']<=2*old['median_spread_bps'],'direction':prov['stats']}
  for v,root,name,x in [('old',q,'original',old),('sizing',q,'candidate',sizing),('both',p,'candidate',w)]:
   role=load(root/name/(stem+'.signed.json'))['by_role']
   a=x['audit']
   row[v]={'volume':a['formal_volume'],'mean_qty':a['trade_quantities']['mean'],'median_qty':a['trade_quantities']['median'],'full_two_sided':x['full_two_sided'],'median_spread_bps':x['median_spread_bps'],'active':x['active_trade_fraction'],'rejected':x['background_rejected'],'role_signed':role,'database_bytes':x['db_bytes']}
   totals[v].update({k:role['momentum'].get(k,0) for k in ['submit_buy','submit_sell','fill_qty_buy','fill_qty_sell','buy_only_actors','sell_only_actors','members']})
  for period,c in prov['stats'].items():adverse[period].update(c)
  pairs.append(row)
 c={'seed':seed}
 for v in rows:
  x=rows[v][seed];s=x['supply']['post_release']['last_paired_log_bps_mean'];u=x['rumor']['during']['last_paired_log_bps_mean'];corr=x['rumor']['after_correction']['last_paired_log_bps_mean']
  c[v]={'supply':s,'rumor':u,'correction':corr,'correction_ok':abs(corr)<50 and abs(corr)<=.25*abs(u),'supply_output':x['supply']['outcome_day5_12'],'rumor_exogenous_equal':x['rumor']['ledger_same_after_header'] and x['rumor']['full_reference_same']}
 causal.append(c)
result={'pairs':pairs,'causal':causal,'totals':totals,'signal_stats':adverse,'issues':{v:d['issues'] for v,d in aggs.items()},'gates':{k:sum(bool(r[k]) for r in pairs) for k in ['history_same','ledger_same','reference_same','roster_same','finite','recovery','no_new_rejects','two_sided','spread']}}
print(json.dumps(result,indent=2))
