"""No market: compare exact Git blobs, Windows archive members and installed wheel."""
import hashlib,json,subprocess,sys,zipfile,platform
from pathlib import Path
import marketworld
pre=json.loads(Path(sys.argv[1]).read_bytes());archive=Path(sys.argv[2]);out=Path(sys.argv[3]);corrected=sys.argv[4]=="corrected"
root=Path(marketworld.__file__).parent
def sha(b):return hashlib.sha256(b).hexdigest()
rows={}
with zipfile.ZipFile(archive) as z:
 for n,v in pre["exact_source_sha256"].items():
  rel=n[3:] if n.startswith("../") else "scenarios/"+n
  path="src/marketworld/"+rel
  raw=subprocess.check_output(["git","cat-file","blob",pre["host_source_commit"]+":"+path])
  arc=z.read(path);installed=(root/rel).read_bytes()
  rows[n]={"expected":v,"git_blob":sha(raw),"archive":sha(arc),"installed":sha(installed),
           "archive_crlf_matches_raw":arc.replace(b"\r\n",b"\n")==raw,
           "installed_crlf_matches_raw":installed.replace(b"\r\n",b"\n")==raw}
  assert sha(raw)==v
result={"platform":platform.platform(),"mode":sys.argv[4],"market_started":False,
        "exact_matching_installed":all(x["installed"]==x["expected"] for x in rows.values()),
        "exact_matching_archive":all(x["archive"]==x["expected"] for x in rows.values()),
        "mismatches":{k:v for k,v in rows.items() if v["archive"]!=v["expected"] or v["installed"]!=v["expected"]},
        "source_map":rows}
out.write_text(json.dumps(result,indent=2,sort_keys=True)+"\n",encoding="utf8");print(json.dumps(result,sort_keys=True),flush=True)
if corrected:assert result["exact_matching_installed"] and result["exact_matching_archive"]
