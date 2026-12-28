"""Independent synthetic custody audit. No key, plaintext, ciphertext or traceback logs."""
from __future__ import annotations
import base64, hashlib, json, os, threading, traceback
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace,asdict
from unittest.mock import patch
import cryptography
from cryptography.hazmat.backends.openssl.backend import backend
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ed25519,rsa,padding
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
import custody_envelope_fixture_v2 as m

def main():
    sender=ed25519.Ed25519PrivateKey.generate()
    evidence_sender=ed25519.Ed25519PrivateKey.generate()
    recipient=rsa.generate_private_key(65537,3072)
    evidence_recipient=rsa.generate_private_key(65537,3072)
    registry=m.PurposeKeyRegistry(m.fingerprint(recipient.public_key()),m.fingerprint(sender.public_key()),m.fingerprint(evidence_recipient.public_key()),m.fingerprint(evidence_sender.public_key()))
    context=m.Context(cohort_sha256="a"*64,arm_sha256="b"*64,manifest_sha256="c"*64,prior_head_sha256="d"*64,reservation_sha256="e"*64,source_lock_sha256="f"*64,receiver_preflight_sha256="0"*64,repository="fictional/review",workflow_sha="1"*40,run_id=1,run_attempt=1,job_id=1,arm_sequence=1,valid_after=10,valid_before=20,purpose="private-arm-input",recipient_sha256=registry.input_recipient,sender_sha256=registry.input_sender)
    marker=os.urandom(32).hex().encode("ascii")  # ephemeral fictional canary, never written or logged
    raw=m.seal(context,marker,recipient.public_key(),sender,registry)
    original_decrypt=m._decrypt_authenticated
    counts={"preauth_rejected_without_burn":0,"authenticated_failure_burned":0}
    denied=[]
    def call(blob=raw,c=context,gate=None,now=15,reg=registry,rec=recipient,signer=sender.public_key()):
        return m.open_once(blob,c,rec,signer,gate if gate is not None else m.InMemoryOnce(),reg,now=now)
    def safe(blob=raw,c=context,gate=None,now=15,reg=registry,rec=recipient,signer=sender.public_key()):
        return m.try_open_private(blob,c,rec,signer,gate if gate is not None else m.InMemoryOnce(),reg,now=now)
    def refuse(label,fn):
        try:fn()
        except m.EnvelopeRejected as e:
            assert str(e)=="custody envelope rejected"
            denied.append(label)
            return e
        else:raise AssertionError("unexpected admission "+label)
    def b64(data):return base64.b64encode(data).decode("ascii")
    def cj(value):return json.dumps(value,sort_keys=True,separators=(",",":"),ensure_ascii=True,allow_nan=False).encode("ascii")
    domain=b"marketworld-custody-fixture-v2\x00"
    def resign(obj):
        obj["signature"]=b64(sender.sign(domain+b"signature\x00"+cj(obj["metadata"])))
        return cj(obj)
    def validate_public(blob,c=context,reg=registry,now=15):
        return m.verify_public(blob,c,sender.public_key(),reg,now=now)
    def preauth(label,blob,c=context,now=15):
        gate=m.InMemoryOnce()
        with patch.object(m,"_decrypt_authenticated",wraps=original_decrypt) as spy:
            refuse(label,lambda:call(blob,c,gate,now))
            assert spy.call_count==0
            assert call(raw,context,gate)==marker and spy.call_count==1
        counts["preauth_rejected_without_burn"]+=1
    # All prior independent v1 malformed length/base64/canonical/time tests.
    for field,n in (("nonce",11),("nonce",13),("wrapped_key",383),("wrapped_key",385)):
        o=json.loads(raw);o["metadata"][field]=b64(b"x"*n)
        preauth(field+"_length_"+str(n),resign(o))
    for n in (0,16,m.MAX_PAYLOAD+17):
        o=json.loads(raw);b=b"x"*n;o["ciphertext"]=b64(b)
        o["metadata"].update(ciphertext_sha256=hashlib.sha256(b).hexdigest(),ciphertext_bytes=n)
        preauth("signed_ciphertext_length_"+str(n),resign(o))
    o=json.loads(raw);o["metadata"]["ciphertext_bytes"]=True;preauth("bool_length",resign(o))
    o=json.loads(raw);o["metadata"]["wrapped_key"]+="=";preauth("noncanonical_b64",resign(o))
    preauth("duplicate_context_key",raw.replace(b'"arm_sequence":1',b'"arm_sequence":1,"arm_sequence":1'))
    preauth("bool_clock",raw,now=True);preauth("exclusive_expiry",raw,now=20)
    preauth("wrong_context_same_once_identity",raw,c=replace(context,run_attempt=2))
    o=json.loads(raw);o["metadata"]["wrapped_key"]=b64(bytes(384));preauth("unsigned_invalid_wrap",cj(o))
    o=json.loads(raw);o["metadata"]["context"]["run_attempt"]=2;preauth("unsigned_context_changed",cj(o))
    assert call(now=10)==marker
    refuse("ttl_above_300",lambda:replace(context,valid_before=311))
    assert replace(context,valid_before=310).valid_before==310
    # Signed cross-purpose packet constructed independently; all cryptographic
    # primitives are valid under the old pair, but approved registry must deny.
    other=replace(context,purpose="private-arm-evidence")
    refuse("registry_duplicate_keys",lambda:m.PurposeKeyRegistry(registry.input_recipient,registry.input_sender,registry.input_recipient,registry.input_sender))
    refuse("seal_wrong_registered_pair",lambda:m.seal(other,marker,recipient.public_key(),sender,registry))
    cek=AESGCM.generate_key(bit_length=256);nonce=os.urandom(12)
    oaep=padding.OAEP(mgf=padding.MGF1(hashes.SHA256()),algorithm=hashes.SHA256(),label=domain+b"keywrap")
    aad=domain+b"aad\x00"+cj({"version":m.VERSION,"suite":m.SUITE,"context":asdict(other)})
    ct=AESGCM(cek).encrypt(nonce,marker,aad)
    metadata={"context":asdict(other),"version":m.VERSION,"suite":m.SUITE,"nonce":b64(nonce),"wrapped_key":b64(recipient.public_key().encrypt(cek,oaep)),"ciphertext_sha256":hashlib.sha256(ct).hexdigest(),"ciphertext_bytes":len(ct)}
    opposite=resign({"metadata":metadata,"ciphertext":b64(ct),"signature":""})
    # Independent primitive validation without printing anything.
    parsed=json.loads(opposite);sender.public_key().verify(base64.b64decode(parsed["signature"]),domain+b"signature\x00"+cj(metadata))
    independent_cek=recipient.decrypt(base64.b64decode(metadata["wrapped_key"]),oaep)
    assert AESGCM(independent_cek).decrypt(nonce,ct,aad)==marker
    gate=m.InMemoryOnce()
    with patch.object(m,"_decrypt_authenticated",wraps=original_decrypt) as spy:
        refuse("cross_purpose_old_context",lambda:call(opposite,gate=gate))
        refuse("cross_purpose_expected_changed",lambda:call(opposite,other,gate))
        refuse("cross_purpose_public_verify",lambda:validate_public(opposite,other))
        assert spy.call_count==0
        assert call(gate=gate)==marker and spy.call_count==1
    # Approved receiver/signing pair for evidence remains a distinct valid purpose.
    ectx=replace(context,purpose="private-arm-evidence",recipient_sha256=registry.evidence_recipient,sender_sha256=registry.evidence_sender)
    eraw=m.seal(ectx,marker,evidence_recipient.public_key(),evidence_sender,registry)
    assert call(eraw,ectx,gate,rec=evidence_recipient,signer=evidence_sender.public_key())==marker
    # Signed invalid wrap / invalid tag / valid OAEP with wrong 16-byte CEK
    # must burn at first helper *before* actual decrypt. Verify valid packet retry
    # is refused without another decrypt and public verify doesn't burn.
    o=json.loads(raw);o["metadata"]["wrapped_key"]=b64(bytes(384));bad_wrap=resign(o)
    o=json.loads(raw);bad=base64.b64decode(o["ciphertext"]);bad=bad[:-1]+bytes([bad[-1]^1]);o["ciphertext"]=b64(bad);o["metadata"]["ciphertext_sha256"]=hashlib.sha256(bad).hexdigest();bad_tag=resign(o)
    o=json.loads(raw);o["metadata"]["wrapped_key"]=b64(recipient.public_key().encrypt(b"z"*16,oaep));bad_size=resign(o)
    helper_entered_after_burn=True
    for label,blob in (("signed_invalid_wrap",bad_wrap),("signed_invalid_tag",bad_tag),("signed_wrong_cek_length",bad_size)):
        validate_public(blob)
        gate=m.InMemoryOnce()
        def audited_decrypt(*args):
            nonlocal helper_entered_after_burn
            with gate._lock:
                helper_entered_after_burn &= (context.cohort_sha256,context.arm_sha256,context.purpose) in gate._used
            return original_decrypt(*args)
        with patch.object(m,"_decrypt_authenticated",side_effect=audited_decrypt) as spy:
            assert safe(blob,gate=gate)==(False,None)
            assert spy.call_count==1
            refuse(label+"_burned_no_retry",lambda:call(raw,gate=gate))
            assert safe(raw,gate=gate)==(False,None) and spy.call_count==1
        counts["authenticated_failure_burned"]+=1
    assert helper_entered_after_burn
    # Ordinary direct retry traceback has only encrypted data + trusted objects,
    # never prior plaintext or CEK. Inspect booleans, no local values printed.
    gate=m.InMemoryOnce();assert call(gate=gate)==marker
    def trace_flags(e):
        flags={"decrypt_helper_frame":False,"plaintext_or_cek_in_open_frame":False,"exception_context_present":e.__context__ is not None}
        tb=e.__traceback__
        while tb:
            f=tb.tb_frame
            if f.f_code.co_name=="_decrypt_authenticated":flags["decrypt_helper_frame"]=True
            if f.f_code.co_name=="open_once":
                loc=f.f_locals
                flags["plaintext_or_cek_in_open_frame"]|=(any(k in loc for k in ("key","cek","plaintext","payload")) or loc.get("result")==marker)
            tb=tb.tb_next
        flags["ordinary_trace_contains_marker"]=marker.decode() in "".join(traceback.format_exception(type(e),e,e.__traceback__))
        return flags
    with patch.object(m,"_decrypt_authenticated",side_effect=AssertionError("duplicate decrypt reached")) as spy:
        err=refuse("duplicate_direct_open",lambda:call(gate=gate));dup_flags=trace_flags(err)
        assert not any(dup_flags.values()) and spy.call_count==0
        assert safe(gate=gate)==(False,None)
    gate=m.InMemoryOnce();err=refuse("signed_bad_tag_direct",lambda:call(bad_tag,gate=gate));tag_flags=trace_flags(err)
    assert not any(tag_flags.values())
    # Inject unexpected helper exception: private public boundary must not
    # propagate traceback or exception object, and authenticated burn stays.
    # This is an injected exceptional path, not a native crypto backend defect.
    gate=m.InMemoryOnce()
    with patch.object(m,"_decrypt_authenticated",side_effect=RuntimeError("fictional injected private helper failure")) as spy:
        assert safe(raw,gate=gate)==(False,None) and spy.call_count==1
        assert safe(raw,gate=gate)==(False,None) and spy.call_count==1
    unexpected_failure_sanitized_and_burned=True
    # 8 simultaneous original/re-encrypted deliveries of exact same slot.
    gate=m.InMemoryOnce();barrier=threading.Barrier(8)
    reencrypted=m.seal(context,marker,recipient.public_key(),sender,registry)
    assert reencrypted!=raw
    with patch.object(m,"_decrypt_authenticated",wraps=original_decrypt) as spy:
        def task(i):
            barrier.wait()
            result=safe(raw if i%2==0 else reencrypted,gate=gate)
            return result==(True,marker),result==(False,None)
        with ThreadPoolExecutor(max_workers=8) as ex: outcomes=list(ex.map(task,range(8)))
        concurrent_decrypt=spy.call_count
    assert concurrent_decrypt==1 and sum(x for x,y in outcomes)==1 and sum(y for x,y in outcomes)==7
    # Valid authenticated delivery followed by application failure stays burned.
    gate=m.InMemoryOnce()
    try:
        assert call(gate=gate)==marker
        raise RuntimeError("fictional local post-open failure")
    except RuntimeError: pass
    refuse("post_open_failure_no_retry",lambda:call(gate=gate))
    # Documented residuals: local reset and caller-chosen clock/registry not a
    # durable trust authority, exact ciphertext length exposed.
    assert call(gate=m.InMemoryOnce(),now=15)==marker
    assert call(gate=m.InMemoryOnce(),now=15)==marker
    swap=m.PurposeKeyRegistry(registry.evidence_recipient,registry.evidence_sender,registry.input_recipient,registry.input_sender)
    assert call(opposite,other,reg=swap)==marker
    assert validate_public(raw)["ciphertext_bytes"]-16==len(marker)
    result={"scope":"synthetic ephemeral keys only; no real seed/key/ciphertext/trace values exported; no market/native launch",
      "source_sha256":hashlib.sha256(open(m.__file__,"rb").read()).hexdigest(),
      "cryptography":cryptography.__version__,"openssl":backend.openssl_version_text(),
      "counts":counts,"rejections":denied,"concurrent_duplicate":{"attempts":8,"helper_calls":concurrent_decrypt,"private_successes":1,"sanitized_failures":7},
      "unexpected_helper_failure_sanitized_and_burned":unexpected_failure_sanitized_and_burned,"authenticated_helper_entered_after_burn":helper_entered_after_burn,"duplicate_trace_flags":dup_flags,"signed_bad_tag_trace_flags":tag_flags,
      "residuals":{"fresh_gate_allows_replay":True,"caller_changed_registry_with_distinct_roles_can_reauthorize":True,"caller_time_is_trusted_not_external_clock":True,"plaintext_length_exactly_revealed":True,"no_durable_burn_or_OS_isolation_test":True}}
    print(json.dumps(result,sort_keys=True,indent=2))
if __name__=="__main__":main()
