"""Independent synthetic adversarial review; never prints any key or plaintext."""
import json, base64, traceback, hashlib
from dataclasses import replace
from cryptography.hazmat.primitives.asymmetric import ed25519,rsa
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
import custody_envelope_fixture_v1 as m
sign=ed25519.Ed25519PrivateKey.generate()
rec=rsa.generate_private_key(65537,3072)
ctx=m.Context(cohort_sha256="a"*64,arm_sha256="b"*64,manifest_sha256="c"*64,
    prior_head_sha256="d"*64,reservation_sha256="e"*64,source_lock_sha256="f"*64,
    receiver_preflight_sha256="0"*64,repository="fixture/review",workflow_sha="1"*40,
    run_id=1,run_attempt=1,job_id=1,arm_sequence=1,valid_after=10,valid_before=20,
    purpose="private-arm-input",recipient_sha256=m.fingerprint(rec.public_key()),
    sender_sha256=m.fingerprint(sign.public_key()))
payload=b"synthetic-not-real-custody"
raw=m.seal(ctx,payload,rec.public_key(),sign)
def openx(blob=raw,c=ctx,gate=None,now=15):
    return m.open_once(blob,c,rec,sign.public_key(),gate or m.InMemoryOnce(),now=now)
def resign(o):
    o["signature"]=base64.b64encode(sign.sign(m._signature_message(o["metadata"]))).decode()
    return m.canonical(o)
def reject(label, fn):
    try:fn()
    except m.EnvelopeRejected as e:
        assert str(e)=="custody envelope rejected"
        print("REJECTED",label)
    else:raise AssertionError(label)
for field,n in (("nonce",11),("nonce",13),("wrapped_key",383),("wrapped_key",385)):
    o=json.loads(raw);o["metadata"][field]=base64.b64encode(b"x"*n).decode()
    reject(field+" length "+str(n),lambda o=o:openx(resign(o)))
for n in (0,16,m.MAX_PAYLOAD+17):
    o=json.loads(raw);b=b"x"*n;o["ciphertext"]=base64.b64encode(b).decode()
    o["metadata"]["ciphertext_sha256"]=hashlib.sha256(b).hexdigest();o["metadata"]["ciphertext_bytes"]=len(b)
    reject("signed ciphertext length "+str(n),lambda o=o:openx(resign(o)))
o=json.loads(raw);o["metadata"]["ciphertext_bytes"]=True
reject("bool length",lambda:openx(resign(o)))
o=json.loads(raw);o["metadata"]["wrapped_key"]+="="
reject("noncanonical b64 length",lambda:openx(resign(o)))
reject("nested duplicate context field",lambda:openx(raw.replace(b'"arm_sequence":1',b'"arm_sequence":1,"arm_sequence":1')))
reject("externally expected bool clock",lambda:openx(now=True))
reject("expiry exact upper bound",lambda:openx(now=20))
assert openx(now=10)==payload
print("ACCEPTED lower boundary inclusive")
# Cross-purpose swaps must fail under expected old context, but key role reuse
# is allowed when caller constructs a new valid context and signs anew.
other=replace(ctx,purpose="private-arm-evidence")
other_raw=m.seal(other,payload,rec.public_key(),sign)
reject("cross-purpose ciphertext under old context",lambda:openx(other_raw))
gate=m.InMemoryOnce()
assert openx(gate=gate)==payload
assert openx(other_raw,other,gate)==payload
print("OBSERVED same RSA/signing keys accepted opposite purpose with separately expected signed context")
# Reset/restart and stale caller-supplied time are not blocked by local gate.
assert openx(gate=m.InMemoryOnce(),now=15)==payload
assert openx(gate=m.InMemoryOnce(),now=15)==payload
print("OBSERVED fresh replay gate permits same ciphertext; caller-supplied now controls expiry")
# Signed but corrupt RSA wrap should fail before consume; genuine payload still accepted.
o=json.loads(raw);o["metadata"]["wrapped_key"]=base64.b64encode(b"\x00"*384).decode()
g=m.InMemoryOnce()
reject("valid signature incorrect RSA ciphertext",lambda:openx(resign(o),gate=g))
assert openx(gate=g)==payload
# Critical in-process diagnostic residual: duplicate rejection happens after
# successful decrypt; exception frame locals retain plaintext and key bytes.
try:openx(gate=g)
except m.EnvelopeRejected as e:
    exposed_plain=False;exposed_key=False;plain_message=False
    tb=e.__traceback__
    while tb:
        loc=tb.tb_frame.f_locals
        if tb.tb_frame.f_code.co_name=="open_once":
            exposed_plain=loc.get("plaintext")==payload
            exposed_key=type(loc.get("key")) is bytes and len(loc["key"])==32
        tb=tb.tb_next
    assert exposed_plain and exposed_key and str(e)=="custody envelope rejected"
    # Ordinary formatter doesn't display local values. Do not print traceback:
    # diagnostic tooling that captures locals would expose decrypted bytes.
    normal="".join(traceback.format_exception(type(e),e,e.__traceback__))
    assert payload.decode() not in normal
    print("OBSERVED duplicate generic exception message but local traceback retains plaintext and content key; ordinary traceback no literal payload")
else:raise AssertionError("duplicate should reject")
# Public verification discloses exact plaintext length (16-byte GCM tag known).
assert m.verify_public(raw,ctx,sign.public_key(),now=15)["ciphertext_bytes"]-16==len(payload)
print("OBSERVED ciphertext length exact plaintext length")
# No maximum TTL is implemented; upstream must set bounded validity.
long=replace(ctx,valid_before=2**63-1)
longraw=m.seal(long,payload,rec.public_key(),sign)
assert openx(longraw,long,now=2**63-2)==payload
print("OBSERVED very long caller-authorized validity accepted; trusted upstream TTL policy required")
# Application failure after decryption consumes slot in process; no retry.
g=m.InMemoryOnce()
try:
    assert openx(gate=g)==payload
    raise RuntimeError("fictional post-open application failure")
except RuntimeError:pass
reject("post-open failure cannot retry same gate",lambda:openx(gate=g))
print("SYNTHETIC ONLY; no real keys/seed/network")
