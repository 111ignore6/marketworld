"""Inert check of original safe native profile ZIPs; no market execution."""
import hashlib
import json
import subprocess
import sys
from pathlib import Path
from zipfile import ZipFile

ROOT=Path(__file__).resolve().parent
OUT=Path(sys.argv[1]);OUT.mkdir()
MEMBER={"v1":"21e5cd396541394f3e7bade8fcbedab693296be9368308dd7264bcb8da603c82","v2":"ffd1457688db13b796d2462c2bec980c0a244a4c64132a5ff7f27b07d11f2013"}
for name,profile,src,dig in (
 ('v1','v1','41a1cded8287e7d2974463ab8dd43c52f64ccb69','06b901505af28b87d1c0a0b8172d65a795b22693352e8b6bad092ae4a3d0c35b'),
 ('v2','v2-scripted','74eda85bca03d752fc34a44c4915662cd6279ace','b02b2b3730c56a2f8b07bc543162c2d5b0c21da265728e90cb4999f39bc5a171')):
    path=ROOT/f'native-{name}.zip'
    assert hashlib.sha256(path.read_bytes()).hexdigest()==dig
    with ZipFile(path) as z:
        assert z.testzip() is None
        assert set(z.namelist())=={'safe-summary.json','status.json'}
        member=z.read('safe-summary.json')
        assert hashlib.sha256(member).hexdigest()==MEMBER[name]
        (OUT/f'native-{name}-summary.json').write_bytes(member)
        status=json.loads(z.read('status.json').decode('utf-8-sig'))
        assert status['source']==src and status['status']=='independent_full_verified' and status['profile']==profile
raw=subprocess.check_output(['git','show','HEAD:tools/paced_http_full/precommit.json'])
assert hashlib.sha256(raw).hexdigest()=='ea7a334d637850810a96ba74f0c5391c7d1907b53663b084978858d83f0bd7c8'
(OUT/'precommit.json').write_bytes(raw)
print('exact original V1/V2 ZIP SHA, CRC and pinned raw member SHA, source identity, raw Git precommit verified')
