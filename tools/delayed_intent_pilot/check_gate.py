"""Pure gate regression; actual V14 validation is separate."""
from driver import Gate,S,PROTOCOL
r={'protocol':PROTOCOL,'round':1,'origin':{'market_revision':10,'snapshot_sha256':'x'},'ticket':'t','apply_window':4,'snapshot':{'own_orders':[]}}
pub=S
g=lambda:Gate(r,pub,18*S,20*S)
hold={k:r[k] for k in ('protocol','round','origin','ticket','apply_window')}; hold['actions']=[]
def reject(f,term):
 try:f()
 except ValueError as e:assert term in str(e),e
 else:raise AssertionError('expected rejection')
reject(lambda:g().apply(4,18*S),'missing')
reject(lambda:g().submit(hold,0),'late response')
reject(lambda:g().submit(hold,13*S),'late response')
reject(lambda:g().submit(dict(hold,origin={'market_revision':11}),2*S),'wrong origin')
reject(lambda:g().submit(dict(hold,apply_window=3),2*S),'wrong origin')
reject(lambda:g().submit(dict(hold,actions=[{'kind':'cancel','generation':1,'order_id':'never'}]),2*S),'origin generation')
x=g();assert x.submit(hold,2*S)=='received';assert x.submit(hold,14*S)=='already_received'
reject(lambda:x.submit(dict(hold,actions=[{'kind':'limit'}]),2*S),'altered')
reject(lambda:x.apply(3,18*S),'outside fixed')
reject(lambda:x.apply(4,17*S),'outside fixed')
assert x.apply(4,18*S)==[]
reject(lambda:x.apply(4,18*S),'duplicate apply')
print("13 gate assertions passed")

