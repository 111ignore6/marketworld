"""Strict native Windows raw source/wheel/installed runtime provenance; no DB/market."""
from __future__ import annotations
import hashlib,importlib.metadata,json,pathlib,platform,re,sys,zipfile
from email.parser import BytesParser
import marketworld

def sha(p):return hashlib.sha256(pathlib.Path(p).read_bytes()).hexdigest()
def digest(raw):return hashlib.sha256(raw).hexdigest()
def canonical(x):return json.dumps(x,sort_keys=True,separators=(',',':'),allow_nan=False).encode()
def normalize(n):return re.sub(r'[-_.]+','-',n).lower()
def package_files(root):return {p.relative_to(root).as_posix():p for p in root.rglob('*') if p.is_file() and '__pycache__' not in p.parts and p.suffix!='.pyc'}

host,wheel,wheelhouse,harness,out=map(pathlib.Path,sys.argv[1:])
assert platform.system()=='Windows' and platform.machine().lower() in ('amd64','x86_64') and sys.version_info[:3]==(3,12,10)
source=host/'src/marketworld';live=pathlib.Path(marketworld.__file__).resolve().parent
identity=json.loads((harness/'source-identity.json').read_bytes());expected=json.loads((harness/'source-package-sha256.json').read_bytes());plan=json.loads((harness/'preregistered.json').read_bytes())
assert sha(harness/'source-identity.json')==plan['source_sha256']
assert identity['source_commit']=='1174b045d76af86ec52c3ee3825d998d043d22f6' and identity['source_tree']=='ee5022d83baa2a3efdc2f8a974a81418f6cfdc1c'
assert sha(harness/'source-package-sha256.json')==identity['source_package_sha256']=='ca283c1d4f15f8498bceed384ddcaaf4a249472970982447465c35f45a1e592c' and len(expected)==288
assert sha(harness/'driver.py')==identity['driver_sha256'] and sha(pathlib.Path(__file__))==identity['native_preflight_sha256']
actual=package_files(source);actual['scenarios/reference-liquidity-halt-v1.json']=host/'scenarios/reference-liquidity-halt-v1.json'
assert set(actual)==set(expected)==set(package_files(live))
with zipfile.ZipFile(wheel) as z:
 assert z.testzip() is None
 members=[n.removeprefix('marketworld/') for n in z.namelist() if n.startswith('marketworld/') and not n.endswith('/')]
 assert len(members)==len(set(members)) and set(members)==set(expected)
 for name in expected:
  raw=actual[name].read_bytes();assert digest(raw)==expected[name] and raw==z.read('marketworld/'+name)==(live/name).read_bytes(),name
lock=harness/'runtime-win-cp312-hashes.txt';assert sha(lock)==identity['runtime_hash_lock_sha256']=='54889ddff7bdfe8f2d4801b83bae2ecbf668ce87c690d45116bdc3577533783c'
locked={}
for line in lock.read_text().splitlines():
 if not line:continue
 left,expected_hash=line.split(' --hash=sha256:');name,v=left.split('==');locked[normalize(name)]=(v,expected_hash)
assert len(locked)==19
wheels={}
for w in sorted(wheelhouse.glob('*.whl')):
 with zipfile.ZipFile(w) as z:
  assert z.testzip() is None
  names=[n for n in z.namelist() if n.endswith('.dist-info/METADATA')];assert len(names)==1
  meta=BytesParser().parsebytes(z.read(names[0]))
 n=normalize(meta['Name']);v=meta['Version'];assert n not in wheels and (v,sha(w))==locked[n]
 assert importlib.metadata.version(n)==v
 wheels[n]={'filename':w.name,'version':v,'sha256':sha(w)}
assert set(wheels)==set(locked)
assert importlib.metadata.version('marketworld')=='0.1.0'
result={'scope':'native raw package/wheel/installed bytes and exact locked runtime wheel provenance before market; no actual run','verified_source_sha256':plan['source_sha256'],'source_package_file_sha256':identity['source_package_sha256'],'source_package_files_checked':len(expected),'all_raw_source_wheel_installed_equal':True,'host_wheel_sha256':sha(wheel),'locked_runtime_wheels':wheels,'runtime_hash_lock_sha256':sha(lock),'all_locked_versions_installed':True,'actual_python':sys.version,'platform':platform.platform(),'installed_distribution_inventory':{normalize(d.metadata['Name']):d.version for d in importlib.metadata.distributions()}}
out.write_bytes(canonical(result)+b'\n');print('native preflight exact all raw package and runtime wheel hashes verified')
