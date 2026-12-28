"""Inert check of original safe native profile ZIPs; no market execution."""
import hashlib
import json
from pathlib import Path
from zipfile import ZipFile

ROOT=Path(__file__).resolve().parent
for name,profile,src,dig in (
 ('v1','v1','41a1cded8287e7d2974463ab8dd43c52f64ccb69','06b901505af28b87d1c0a0b8172d65a795b22693352e8b6bad092ae4a3d0c35b'),
 ('v2','v2-scripted','74eda85bca03d752fc34a44c4915662cd6279ace','b02b2b3730c56a2f8b07bc543162c2d5b0c21da265728e90cb4999f39bc5a171')):
    path=ROOT/f'native-{name}.zip'
    assert hashlib.sha256(path.read_bytes()).hexdigest()==dig
    with ZipFile(path) as z:
        assert z.testzip() is None
        assert set(z.namelist())=={'safe-summary.json','status.json'}
        assert z.read('safe-summary.json')==(ROOT/f'native-{name}-summary.json').read_bytes()
        status=json.loads(z.read('status.json').decode('utf-8-sig'))
        assert status['source']==src and status['status']=='independent_full_verified' and status['profile']==profile
print('exact safe original V1/V2 ZIP, CRC, member and source identity verified')
