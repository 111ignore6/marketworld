"""Focused actual authored fixture byte-format regression (no market or DB)."""
from __future__ import annotations
import argparse
import hashlib
from pathlib import Path

VERIFIER_SHA256="f7e1d5d4480c0f3bf64ac7e91d130ae062568ee2b5790dd3ac79a964de80a304"
FIXTURE_SHA256="2f6d211acd96bdb3643d51b59734061c552ac0a53025ad5d4d0f7f4137e918f5"

def digest(b):
    return hashlib.sha256(b).hexdigest()

def check_bytes(verifier,fixture):
    assert digest(verifier)==VERIFIER_SHA256
    assert digest(fixture)==FIXTURE_SHA256 and len(fixture)==1264
    ns={"__name__":"_frozen_file_format_probe","__file__":"verify_bound_external.py"}
    exec(compile(verifier,"verify_bound_external.py","exec"),ns)
    check=ns["verify_frozen_file"]
    reject=ns["Reject"]
    canonical=ns["canonical"](ns["parse"](fixture))
    assert len(canonical)==1263 and fixture==canonical+b"\n" and fixture!=canonical
    print("actual authored fixture: exact 1264 bytes; old compact-only equality false")
    check("stimulus_sha256",fixture,FIXTURE_SHA256)
    print("actual authored fixture: corrected exact LF grammar accepted")
    def denies(key,raw,commit,label,expected):
        try:
            check(key,raw,commit)
        except reject as e:
            assert str(e)==expected
            print(label+": "+str(e))
        else:
            raise AssertionError(label)
    for name,wrong in (("missing LF",canonical),("extra LF",fixture+b"\n"),
                       ("CRLF",canonical+b"\r\n")):
        denies("stimulus_sha256",wrong,digest(wrong),name+" with rehashed bytes","operator-frozen-file-encoding")
    denies("stimulus_sha256",fixture,"0"*64,"wrong externally expected SHA","operator-frozen-file-digest")
    # Duplicate a REAL key from this known engineering fixture, with freshly
    # recomputed digest. Do not print any fixture field/seed data.
    duplicate=b'{"version":"duplicate",'+fixture[1:]
    denies("stimulus_sha256",duplicate,digest(duplicate),"duplicate field with rehashed bytes","duplicate-json-key")
    for key in ns["FILE_COMMITS"].values():
        if key=="stimulus_sha256":
            continue
        # This checks only the independent byte-grammar policy, not whether
        # the stimulus JSON would be a valid core, fee, source or contract.
        check(key,canonical,digest(canonical))
        denies(key,fixture,FIXTURE_SHA256,"unexpected LF at "+key,"operator-frozen-file-encoding")
    print("No market, DB, runtime install or SDK invocation.")

def main():
    p=argparse.ArgumentParser()
    p.add_argument("--verifier",type=Path,required=True)
    p.add_argument("--stimulus",type=Path,required=True)
    a=p.parse_args()
    check_bytes(a.verifier.read_bytes(),a.stimulus.read_bytes())

if __name__=="__main__":
    main()
