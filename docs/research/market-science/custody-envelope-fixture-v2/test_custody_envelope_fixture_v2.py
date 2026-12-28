"""Synthetic test-only executable; no keys or ciphertext files are written."""
import base64
import concurrent.futures
import hashlib
import json
import unittest
from unittest.mock import patch

from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import rsa, ed25519, padding
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from custody_envelope_fixture_v2 import (
    Context, EnvelopeRejected, InMemoryOnce, fingerprint, seal, open_once,
    verify_public, canonical, MAX_PAYLOAD, PurposeKeyRegistry, try_open_private, MAX_TTL,
)

class EnvelopeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.root = ed25519.Ed25519PrivateKey.generate()
        cls.runner_sign = ed25519.Ed25519PrivateKey.generate()
        cls.runner = rsa.generate_private_key(public_exponent=65537,key_size=3072)
        cls.custody = rsa.generate_private_key(public_exponent=65537,key_size=3072)
        cls.wrong = rsa.generate_private_key(public_exponent=65537,key_size=3072)
        cls.context = dict(cohort_sha256="a"*64, arm_sha256="b"*64,
                           manifest_sha256="c"*64, prior_head_sha256="d"*64,
                           reservation_sha256="e"*64, source_lock_sha256="f"*64,
                           receiver_preflight_sha256="2"*64,
                           repository="fictional/repository", workflow_sha="1"*40,
                           run_id=17, run_attempt=1, job_id=19, arm_sequence=3,
                           valid_after=900, valid_before=1100, purpose="private-arm-input",
                           recipient_sha256=fingerprint(cls.runner.public_key()),
                           sender_sha256=fingerprint(cls.root.public_key()))
        cls.payload=b"FICTIONAL-PROBE-PAYLOAD-ONLY::no actual secrets"
        cls.registry=PurposeKeyRegistry(input_recipient=fingerprint(cls.runner.public_key()), input_sender=fingerprint(cls.root.public_key()), evidence_recipient=fingerprint(cls.custody.public_key()), evidence_sender=fingerprint(cls.runner_sign.public_key()))
    def make(self, **changes):
        return Context(**(self.context | changes))
    def accept(self, raw, context=None, gate=None, now=1000, key=None, signer=None):
        return open_once(raw, context or self.make(), key or self.runner,
                         signer or self.root.public_key(), gate or InMemoryOnce(), self.registry, now=now)
    def test_roundtrip_and_public_only_schema(self):
        c=self.make()
        raw=seal(c,self.payload,self.runner.public_key(),self.root,self.registry)
        obj=json.loads(raw)
        self.assertEqual(set(obj),{"metadata","ciphertext","signature"})
        self.assertEqual(set(obj["metadata"]),{"context","version","suite","nonce","wrapped_key","ciphertext_sha256","ciphertext_bytes"})
        self.assertEqual(obj["metadata"]["context"],self.context)
        self.assertNotIn(self.payload,raw)
        self.assertNotIn(hashlib.sha256(self.payload).hexdigest().encode(),raw)
        self.assertNotIn(b"PRIVATE KEY",raw)
        self.assertEqual(verify_public(raw,c,self.root.public_key(),self.registry,now=1000)["context"],self.context)
        self.assertEqual(self.accept(raw),self.payload)
        self.assertNotEqual(raw,seal(c,self.payload,self.runner.public_key(),self.root,self.registry))
    def test_context_substitution_and_signer_or_receiver_rejected(self):
        raw=seal(self.make(),self.payload,self.runner.public_key(),self.root,self.registry)
        for name,value in (("run_id",18),("run_attempt",2),("job_id",20),("receiver_preflight_sha256","0"*64),("arm_sha256","0"*64),
                           ("prior_head_sha256","0"*64),("reservation_sha256","0"*64),
                           ("manifest_sha256","0"*64),("purpose","private-arm-evidence"),
                           ("recipient_sha256",fingerprint(self.wrong.public_key())),
                           ("sender_sha256",fingerprint(self.runner_sign.public_key()))):
            with self.subTest(name=name), self.assertRaises(EnvelopeRejected):
                self.accept(raw,self.make(**{name:value}))
        with self.assertRaises(EnvelopeRejected): self.accept(raw,key=self.wrong)
        with self.assertRaises(EnvelopeRejected): self.accept(raw,signer=self.runner_sign.public_key())
        with self.assertRaises(EnvelopeRejected): self.accept(raw,now=1100)
        with self.assertRaises(EnvelopeRejected): self.accept(raw,now=899)
    def test_tampering_and_noncanonical(self):
        raw=seal(self.make(),self.payload,self.runner.public_key(),self.root,self.registry)
        variants=[raw+b"\n",raw.replace(b'"signature":',b'"signature":"bad","signature":',1),raw[:-1]]
        for field in ("ciphertext","signature"):
            o=json.loads(raw);v=o[field];o[field]=("A" if v[0]!="A" else "B")+v[1:]
            variants.append(canonical(o))
        for field in ("nonce","wrapped_key","ciphertext_sha256","suite"):
            o=json.loads(raw);v=o["metadata"][field];o["metadata"][field]=("A" if v[0]!="A" else "B")+v[1:]
            variants.append(canonical(o))
        o=json.loads(raw);o["metadata"]["context"]["extra"]="forged";variants.append(canonical(o))
        for variant in variants:
            with self.subTest(case=variants.index(variant)),self.assertRaises(EnvelopeRejected):
                self.accept(variant)
    def test_one_success_only_even_reencrypted(self):
        c=self.make();raw=seal(c,self.payload,self.runner.public_key(),self.root,self.registry);gate=InMemoryOnce()
        self.assertEqual(self.accept(raw,gate=gate),self.payload)
        for item in (raw,seal(c,self.payload,self.runner.public_key(),self.root,self.registry)):
            with self.assertRaises(EnvelopeRejected): self.accept(item,gate=gate)
        gate=InMemoryOnce()
        def attempt():
            try: self.accept(raw,gate=gate);return True
            except EnvelopeRejected:return False
        with concurrent.futures.ThreadPoolExecutor(max_workers=4) as ex:
            self.assertEqual(sum(ex.map(lambda _:attempt(),range(4))),1)
    def test_independent_primitive_replay_and_valid_signature_corrupt_aead(self):
        c=self.make();raw=seal(c,self.payload,self.runner.public_key(),self.root,self.registry)
        o=json.loads(raw); m=o["metadata"]; d=b"marketworld-custody-fixture-v2\x00"
        def cj(x):return json.dumps(x,sort_keys=True,separators=(",",":"),ensure_ascii=True,allow_nan=False).encode("ascii")
        self.root.public_key().verify(base64.b64decode(o["signature"]),d+b"signature\x00"+cj(m))
        enc=base64.b64decode(o["ciphertext"]);self.assertEqual(hashlib.sha256(enc).hexdigest(),m["ciphertext_sha256"])
        cek=self.runner.decrypt(base64.b64decode(m["wrapped_key"]),padding.OAEP(mgf=padding.MGF1(algorithm=hashes.SHA256()),algorithm=hashes.SHA256(),label=d+b"keywrap"))
        aad=d+b"aad\x00"+cj({"version":m["version"],"suite":m["suite"],"context":m["context"]})
        self.assertEqual(AESGCM(cek).decrypt(base64.b64decode(m["nonce"]),enc,aad),self.payload)
        enc=enc[:-1]+bytes([enc[-1]^1]);o["ciphertext"]=base64.b64encode(enc).decode()
        m["ciphertext_sha256"]=hashlib.sha256(enc).hexdigest()
        o["signature"]=base64.b64encode(self.root.sign(d+b"signature\x00"+cj(m))).decode()
        broken=cj(o);gate=InMemoryOnce()
        verify_public(broken,c,self.root.public_key(),self.registry,now=1000) # signature and digest alone are insufficient
        with self.assertRaises(EnvelopeRejected):self.accept(broken,gate=gate)
        # Authenticated corrupt ciphertext has burned this synthetic slot.
        with self.assertRaises(EnvelopeRejected): self.accept(raw,gate=gate)
        self.assertEqual(self.accept(raw,gate=InMemoryOnce()),self.payload) # nonpersistent limitation
    def test_burn_before_decrypt_and_no_public_traceback(self):
        c=self.make(); raw=seal(c,self.payload,self.runner.public_key(),self.root,self.registry)
        gate=InMemoryOnce()
        self.assertEqual(self.accept(raw,gate=gate),self.payload)
        with patch("custody_envelope_fixture_v2._decrypt_authenticated",side_effect=AssertionError("duplicate reached decrypt")):
            try: self.accept(raw,gate=gate)
            except EnvelopeRejected as e:
                tb=e.__traceback__
                while tb:
                    if tb.tb_frame.f_code.co_name=="open_once":
                        for k in ("key","cek","plaintext","payload"):
                            self.assertNotIn(k,tb.tb_frame.f_locals)
                    tb=tb.tb_next
            else: self.fail("duplicate accepted")
            result=try_open_private(raw,c,self.runner,self.root.public_key(),gate,self.registry,now=1000)
            self.assertEqual(result,(False,None))
        gate=InMemoryOnce()
        from custody_envelope_fixture_v2 import _decrypt_authenticated
        with patch("custody_envelope_fixture_v2._decrypt_authenticated",wraps=_decrypt_authenticated) as decrypt:
            def attempt():
                return try_open_private(raw,c,self.runner,self.root.public_key(),gate,self.registry,now=1000)
            with concurrent.futures.ThreadPoolExecutor(max_workers=4) as ex: out=list(ex.map(lambda _:attempt(),range(4)))
            self.assertEqual(decrypt.call_count,1)
            self.assertEqual(out.count((True,self.payload)),1)
            self.assertEqual(out.count((False,None)),3)
    def test_distinct_registered_roles_and_ttl(self):
        with self.assertRaises(EnvelopeRejected):
            PurposeKeyRegistry(input_recipient=fingerprint(self.runner.public_key()),input_sender=fingerprint(self.root.public_key()),evidence_recipient=fingerprint(self.runner.public_key()),evidence_sender=fingerprint(self.root.public_key()))
        wrong=self.make(purpose="private-arm-evidence")
        with self.assertRaises(EnvelopeRejected):
            seal(wrong,self.payload,self.runner.public_key(),self.root,self.registry)
        # Create independent *validly signed and authenticated* opposite-purpose
        # packet using the old input key pair, bypassing the new sealing API.
        d=b"marketworld-custody-fixture-v2\x00"; key=AESGCM.generate_key(bit_length=256)
        import os
        nonce=os.urandom(12); o=json.loads(seal(self.make(),self.payload,self.runner.public_key(),self.root,self.registry));m=o["metadata"]
        m["context"]["purpose"]="private-arm-evidence";m["nonce"]=base64.b64encode(nonce).decode()
        m["wrapped_key"]=base64.b64encode(self.runner.public_key().encrypt(key,padding.OAEP(mgf=padding.MGF1(algorithm=hashes.SHA256()),algorithm=hashes.SHA256(),label=d+b"keywrap"))).decode()
        cj=lambda x:json.dumps(x,sort_keys=True,separators=(",",":"),ensure_ascii=True,allow_nan=False).encode("ascii")
        aad=d+b"aad\x00"+cj({"version":m["version"],"suite":m["suite"],"context":m["context"]})
        enc=AESGCM(key).encrypt(nonce,self.payload,aad)
        self.assertEqual(AESGCM(key).decrypt(nonce,enc,aad),self.payload)
        o["ciphertext"]=base64.b64encode(enc).decode();m["ciphertext_sha256"]=hashlib.sha256(enc).hexdigest();m["ciphertext_bytes"]=len(enc)
        o["signature"]=base64.b64encode(self.root.sign(d+b"signature\x00"+cj(m))).decode()
        self.root.public_key().verify(base64.b64decode(o["signature"]),d+b"signature\x00"+cj(m))
        with patch("custody_envelope_fixture_v2._decrypt_authenticated",side_effect=AssertionError("wrong role reached decrypt")):
            with self.assertRaises(EnvelopeRejected): self.accept(cj(o),wrong)
        with self.assertRaises(EnvelopeRejected):
            self.make(valid_before=900+MAX_TTL+1)
        self.assertEqual(self.make(valid_before=900+MAX_TTL).valid_before,900+MAX_TTL)
    def test_signed_invalid_key_wrap_burns_and_unsigned_tamper_does_not(self):
        c=self.make();raw=seal(c,self.payload,self.runner.public_key(),self.root,self.registry)
        gate=InMemoryOnce();o=json.loads(raw);m=o["metadata"];m["wrapped_key"]=base64.b64encode(bytes(384)).decode()
        invalid_unsigned=canonical(o)
        with self.assertRaises(EnvelopeRejected): self.accept(invalid_unsigned,gate=gate)
        # With an authenticated exact-context invalid wrap, recipient burns first.
        o["signature"]=base64.b64encode(self.root.sign(b"marketworld-custody-fixture-v2\x00signature\x00"+canonical(m))).decode()
        self.assertEqual(try_open_private(canonical(o),c,self.runner,self.root.public_key(),gate,self.registry,now=1000),(False,None))
        with patch("custody_envelope_fixture_v2._decrypt_authenticated",side_effect=AssertionError("burned slot reached decrypt")):
            with self.assertRaises(EnvelopeRejected): self.accept(raw,gate=gate)
    def test_return_direction_and_invalid_size(self):
        c=self.make(purpose="private-arm-evidence",
                    recipient_sha256=fingerprint(self.custody.public_key()),
                    sender_sha256=fingerprint(self.runner_sign.public_key()))
        raw=seal(c,self.payload,self.custody.public_key(),self.runner_sign,self.registry)
        self.assertEqual(self.accept(raw,c,key=self.custody,signer=self.runner_sign.public_key()),self.payload)
        with self.assertRaises(EnvelopeRejected):self.accept(raw)
        with self.assertRaises(EnvelopeRejected):seal(c,b"x"*(MAX_PAYLOAD+1),self.custody.public_key(),self.runner_sign,self.registry)
if __name__=="__main__":unittest.main(verbosity=2)
