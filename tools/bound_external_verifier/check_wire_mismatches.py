from pathlib import Path
SOURCE=Path(__file__).with_name("verify_bound_external.py").read_text(encoding="utf-8")
import copy,hashlib,types
ns={"__name__":"verifier","__file__":"verify_bound_external.py"}
exec(compile(SOURCE,"verify_bound_external.py","exec"),ns)
C=ns["canonical"]; D=ns["digest"]; R=ns["Reject"]; U=ns["unwrap"]
def reject(label, callback):
    try: callback()
    except R as e:
        print(label, str(e))
    else: raise AssertionError(label)
p={"admission_commitment":"a"*64,"public_contract_core_sha256":"b"*64,"core_sha256":"c"*64}
def wrapped(body):
    pd=D(body)
    outer={"version":ns["OUTER"],"admission_commitment":p["admission_commitment"],
           "public_contract_core_sha256":p["public_contract_core_sha256"],"payload_sha256":pd}
    return {**body,"admission_receipt_version":ns["OUTER"],
            "admission_commitment":p["admission_commitment"],
            "public_contract_core_sha256":p["public_contract_core_sha256"],
            "admission_payload_sha256":pd,"admission_receipt_sha256":D(outer)}
w=wrapped({"round":1,"tick":121}); assert U(w,p)=={"round":1,"tick":121}
bad={**w,"tick":125}; reject("changed origin without wrapper update",lambda:U(bad,p))
old=ns["terminal_digest"](w,p)
new=wrapped({"round":1,"tick":125})
assert ns["terminal_digest"](new,p)!=old
print("rehashed outer still changes inner terminal digest")
a={"kind":"contract"};h={"kind":"history"};r={"kind":"ready"}
ds=[{"kind":"decision","body":{"round":i},"private_fill_pages":[],"private_fill_retries":[]} for i in range(1,181)]
trace=[a,h,r,*ds,{"kind":"terminal"},{"kind":"ack"}]
assert len(ns["read_trace"](trace)[0])==180
reject("missing decision",lambda:ns["read_trace"]([*trace[:100],*trace[101:]]))
reject("duplicate decision",lambda:ns["read_trace"]([*trace[:100],trace[99],*trace[100:]]))
snap={"snapshot_id":"s","round":1,"observed_revision":4,"committed_head":10,"page_count":2,
      "pages_sha256":"", "fee_state_sha256":"f"*64,"committed_head_sha256":"b"*64}
pages=[{"fills":[],"has_more":True,"next_sequence":8,"next_trade_index":0},
       {"fills":[],"has_more":False,"next_sequence":11,"next_trade_index":0}]
snap["pages_sha256"]=D(pages)
state={**{k:snap[k] for k in ("fee_state_sha256","committed_head_sha256","committed_head")},"market_revision":4,"next_cursor":[11,0]}
ww={"round":1,"execution_fee_state":state,"execution_updates":{**pages[0],"snapshot":snap}}
cov={**snap,"first_page_served":True,"continuation_pages_served":1,"final_cursor":[11,0]}
dec={"status":202,"receipt":{"status":"received"}}
log={"status":200,"cursor":[8,0],"value":wrapped({**snap,**pages[1],"page":2})}
ns["verify_window_pages"](ww,dec,[log],pages,cov,p,set())
reject("missing continuation despite accepted decision",lambda:ns["verify_window_pages"](ww,dec,[],pages,cov,p,set()))
bad={**log,"cursor":[9,0]}
reject("wrong continuation cursor",lambda:ns["verify_window_pages"](ww,dec,[bad],pages,cov,p,set()))
wrong={**cov,"final_cursor":[10,0]}
reject("ASGI coverage mismatch",lambda:ns["verify_window_pages"](ww,dec,[log],pages,wrong,p,set()))
print("verifier source sha256",hashlib.sha256(SOURCE.encode()).hexdigest())
