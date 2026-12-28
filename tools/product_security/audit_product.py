"""Independently verify the synthetic copied product database, read-only."""
import hashlib,json,sys
from pathlib import Path
from contextlib import closing
from marketworld.storage.hybrid_recovery import _HybridReadStore

def main():
    p=Path(sys.argv[1]); before=hashlib.sha256(p.read_bytes()).hexdigest()
    actions=[]; fills=[]
    with closing(_HybridReadStore(p)) as store:
        assert store.verify_hash_chain("economic-trial")
        for row in store.iter_timeline("economic-trial",include_trades=True):
            if row["participant_id"]=="entrant" and row["event_type"] in ("submit_order","cancel_order"):
                actions.append(row)
            for f in row.get("trades",[]):
                if f["buyer_id"]=="entrant" or f["seller_id"]=="entrant":fills.append(f)
    assert len(actions)==1 and actions[0]["accepted"]
    assert len(fills)==1 and fills[0]["quantity"]==1
    assert before==hashlib.sha256(p.read_bytes()).hexdigest()
    print(json.dumps({"read_only_verified":True,"entrant_actions":len(actions),"filled_quantity":fills[0]["quantity"],"db_sha256":before}))
if __name__=="__main__":main()
