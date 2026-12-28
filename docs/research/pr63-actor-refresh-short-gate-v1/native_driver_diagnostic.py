"""Native no-market diagnosis of frozen driver checkout conversion."""
import hashlib,json,pathlib,subprocess,sys
out=pathlib.Path(sys.argv[1]);archive=pathlib.Path(sys.argv[2])
name="docs/research/pr63-actor-refresh-short-gate-v1/driver.py.txt"
commit="d5569a9b3d18fd6d2521af38f70c3620bc63ca97"
def stat(data): return {"sha256":hashlib.sha256(data).hexdigest(),"bytes":len(data),"lf":data.count(b"\n"),"crlf":data.count(b"\r\n")}
blob=subprocess.check_output(["git","cat-file","blob",f"{commit}:{name}"])
checked=pathlib.Path(name).read_bytes()
raw=(archive/name).read_bytes()
result={"scope":"no market; native driver bytes only","raw_blob":stat(blob),"checkout":stat(checked),"raw_archive":stat(raw),"checkout_exact_crlf_translation":checked==blob.replace(b"\n",b"\r\n"),"archive_exact_blob":raw==blob}
out.write_text(json.dumps(result,sort_keys=True,indent=2)+"\n",encoding="utf8")
print(json.dumps(result,sort_keys=True))
assert stat(blob)["sha256"]=="e45910ab12a1b915112e686117e0303267afba2de1fd2d298adc0e601bf794cf"
assert raw==blob
assert checked!=blob and checked==blob.replace(b"\n",b"\r\n")
