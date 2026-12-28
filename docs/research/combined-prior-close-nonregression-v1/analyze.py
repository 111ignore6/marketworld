import pathlib,json,math,statistics,hashlib,sys
ROOT=pathlib.Path('/tmp/mw-anchor-nonregression')
P=ROOT/sys.argv[1]
plan=json.loads((pathlib.Path('/tmp/mw-sizing-nonregression-a/precommit.json')).read_text())
def mean(v):return statistics.mean(v) if v else None
def corr(a,b):
    if len(a)<2 or max(a)==min(a) or max(b)==min(b):return None
    return statistics.correlation(a,b)
def ledger(path):
    with path.open() as f:
        h=json.loads(next(f));raw=list(f)
    return h,{int(x['day'])-120:x for x in map(json.loads,raw)},hashlib.sha256(''.join(raw).encode()).hexdigest()
def arm(seed,s):
    root=P/f'{seed}-{s}'; path=P/f'{seed}-{s}.trace.jsonl'
    with path.open() as f:head=json.loads(next(f)); obs=[json.loads(x) for x in f]
    l,days,body_sha=ledger(root/'private-network-ledger.jsonl');r=json.loads((root/'report.json').read_text())
    assert len(obs)==180 and [x['round'] for x in obs]==list(range(1,181))
    assert r['recovery_verified'] and r['network_accounting']['independent_recovery_verified'] and r['traded_prehistory']['recovery_verified']
    assert len(days)==150 and r['entrant_actions']==0
    return head,obs,days,body_sha,r
def metric(x,s,kind):
    q=next(z for z in x['quotes'] if z['instrument_id']==s)
    if kind=='ref':return dict(x['world']['reference_ticks'])[s]
    if kind=='last':return q['last_price_ticks']
    if kind=='mid':
        b=q['best_bid'];a=q['best_ask']
        return (b[0]+a[0])/2 if b and a else None
    if kind=='volume':return q['cumulative_volume']
    if kind=='active':return q['last_trade_tick']==x['tick']
    if kind=='spread':
        b=q['best_bid'];a=q['best_ask']
        return 2*(a[0]-b[0])/(a[0]+b[0])*10000 if b and a else None
    raise ValueError(kind)
def pair(n,t,syms,sel,lag=0):
    scores={}
    selected=[i for i,x in enumerate(n) if sel((x['world']['day'],x['world']['window']))]
    for kind in ['ref','last','mid']:
        vals=[]
        for i in selected:
            for s in syms:
                a,b=metric(n[i],s,kind),metric(t[i],s,kind)
                if a and b:vals.append(math.log(b/a)*10000)
        scores[kind+'_paired_log_bps_mean']=mean(vals)
        scores[kind+'_paired_log_bps_neg_fraction']=sum(v<0 for v in vals)/len(vals) if vals else None
    for kind in ['last','mid']:
        for lag in [0,1,6]:
            a=[];b=[]
            for i in selected:
                if i+lag>=len(n):continue
                for s in syms:
                    nr,tr=metric(n[i],s,'ref'),metric(t[i],s,'ref')
                    nq,tq=metric(n[i+lag],s,kind),metric(t[i+lag],s,kind)
                    if nr and tr and nq and tq:a.append(math.log(tr/nr));b.append(math.log(tq/nq))
            scores[f'corr_ref_{kind}_lag{lag}']=corr(a,b)
    for name,rows in [('normal',n),('test',t)]:
        scores[name+'_active_trade_fraction']=mean([metric(rows[i],s,'active') for i in selected for s in syms])
        scores[name+'_spread_bps_mean']=mean([v for i in selected for s in syms if (v:=metric(rows[i],s,'spread')) is not None])
        scores[name+'_target_volume_delta']=sum(metric(rows[selected[-1]],s,'volume')-metric(rows[selected[0]],s,'volume') for s in syms) if selected else None
    scores['observations']=len(selected)*len(syms)
    return scores
def cash_min(days):
    return min([x['closing']['cash_minor'] for d in days.values() for x in d['flows']]+[d['closing_external_cash_minor'] for d in days.values()])
def flow(day,s):
    return next(x for x in day['flows'] if x['symbol']==s)
def core(a):
    h,obs,days,sha,r=a
    audit=json.loads((P/f"{h['seed']}-{h['scenario']}.audit.json").read_text())
    spreads=[v for x in obs for q in x['quotes'] if (v:=metric(x,q['instrument_id'],'spread')) is not None]
    active=[int(metric(x,q['instrument_id'],'active')) for x in obs for q in x['quotes']]
    assert audit['quote_trade_marks_verified']==3600 and audit['all_accounts_terminal_exact']
    return dict(db_bytes=r['database_bytes'],wall_seconds=r['wall_seconds'],full_two_sided=r['two_sided_instrument_windows']/r['instrument_windows'],background_fills=r['background_fills_on_actions'],background_submitted=r['background_submitted'],background_accepted=r['background_accepted'],background_rejected=r['background_rejected'],company_external_cash_min=cash_min(days),ledger_body_sha256=sha,reference_path_sha256=hashlib.sha256(json.dumps([x['world']['reference_ticks'] for x in obs],separators=(',',':')).encode()).hexdigest(),ref_paths=len(obs),recovery=True,median_spread_bps=statistics.median(spreads) if spreads else None,mean_spread_bps=mean(spreads),active_trade_fraction=mean(active),audit=audit)

results=[];issues=[]
for seed in plan['seeds']:
    try:a={s:arm(seed,s) for s in plan['scenarios']}
    except Exception as e:issues.append({'seed':seed,'error':repr(e)});continue
    h,n,nd,nsha,nr=a['normal']; _,s,sd,ssha,sr=a['supply_crisis'];_,u,ud,usha,ur=a['information_noise']
    m=[sym for sym,sec in h['industry'].items() if sec=='materials']; e=[sym for sym,sec in h['industry'].items() if sec=='energy']
    cap=[];output=[];bind=lower=at_limit=0;pay=[]
    for day in range(5,13):
      for sym in m:
        x,y=flow(nd[day],sym),flow(sd[day],sym)
        nc,sc=dict(nd[day]['capacity_limits'])[sym],dict(sd[day]['capacity_limits'])[sym]
        xo,yo=x['output_produced_units'],y['output_produced_units']
        cap.append([nc,sc]); output.append([xo,yo]);bind+=xo>sc;lower+=yo<xo;at_limit+=sc>0 and yo==sc
      pay.append([nd[day]['total_intercompany_payment_minor'],sd[day]['total_intercompany_payment_minor']])
    snd=dict(outcome_day5_12={'binding_baseline_production_gt_test_cap':bind,'actual_lower_output':lower,'test_at_nonzero_cap':at_limit,'firm_days':len(cap),'normal_cap_total':sum(x[0] for x in cap),'shock_cap_total':sum(x[1] for x in cap),'normal_output_total':sum(x[0] for x in output),'shock_output_total':sum(x[1] for x in output),'normal_intercompany_payments':sum(x[0] for x in pay),'shock_intercompany_payments':sum(x[1] for x in pay)},prefix=pair(n,s,m,lambda z:z[0]<5),post_release=pair(n,s,m,lambda z:7<=z[0]<=14),post=pair(n,s,m,lambda z:15<=z[0]<30),release_events=[(x['world']['day'],x['world']['window'],[z['event_id'] for z in x['world']['news']]) for x in s if x['world']['news']])
    rum=dict(ledger_same_after_header=nsha==usha,full_reference_same=all(x['world']['reference_ticks']==y['world']['reference_ticks'] for x,y in zip(n,u)),prefix=pair(n,u,e,lambda z:z<(2,4)),during=pair(n,u,e,lambda z:(2,4)<=z<(5,2)),after_correction=pair(n,u,e,lambda z:(5,2)<=z<=(10,5)),late=pair(n,u,e,lambda z:11<=z[0]<30),release_events=[(x['world']['day'],x['world']['window'],[z['event_id'] for z in x['world']['news']]) for x in u if x['world']['news']])
    results.append(dict(seed=seed,core={k:core(v) for k,v in a.items()},supply=snd,rumor=rum))
print(json.dumps({'issues':issues,'results':results},indent=2))
