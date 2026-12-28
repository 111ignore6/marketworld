"""Synthetic test-only executable; no keys or ciphertext files are written."""
import base64
import concurrent.futures
import hashlib
import json
import unittest

from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import rsa, ed25519, padding
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from custody_envelope_fixture_v1 import (
    Context, EnvelopeRejected, InMemoryOnce, fingerprint, seal, open_once,
    verify_public, canonical, MAX_PAYLOAD,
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
                           valid_after=900, valid_before=2000, purpose="private-arm-input",
                           recipient_sha256=fingerprint(cls.runner.public_key()),
                           sender_sha256=fingerprint(cls.root.public_key()))
        cls.payload=b"FICTIONAL-PROBE-PAYLOAD-ONLY::no actual secrets"
    def make(self, **changes):
        return Context(**(self.context | changes))
    def accept(self, raw, context=None, gate=None, now=1000, key=None, signer=None):
        return open_once(raw, context or self.make(), key or self.runner,
                         signer or self.root.public_key(), gate or InMemoryOnce(), now=now)
    def test_roundtrip_and_public_only_schema(self):
        c=self.make()
        raw=seal(c,self.payload,self.runner.public_key(),self.root)
        obj=json.loads(raw)
        self.assertEqual(set(obj),{"metadata","ciphertext","signature"})
        self.assertEqual(set(obj["metadata"]),{"context","version","suite","nonce","wrapped_key","ciphertext_sha256","ciphertext_bytes"})
        self.assertEqual(obj["metadata"]["context"],self.context)
        self.assertNotIn(self.payload,raw)
        self.assertNotIn(hashlib.sha256(self.payload).hexdigest().encode(),raw)
        self.assertNotIn(b"PRIVATE KEY",raw)
        self.assertEqual(verify_public(raw,c,self.root.public_key(),now=1000)["context"],self.context)
        self.assertEqual(self.accept(raw),self.payload)
        self.assertNotEqual(raw,seal(c,self.payload,self.runner.public_key(),self.root))
    def test_context_substitution_and_signer_or_receiver_rejected(self):
        raw=seal(self.make(),self.payload,self.runner.public_key(),self.root)
        for name,value in (("run_id",18),("run_attempt",2),("job_id",20),("receiver_preflight_sha256","0"*64),("arm_sha256","0"*64),
                           ("prior_head_sha256","0"*64),("reservation_sha256","0"*64),
                           ("manifest_sha256","0"*64),("purpose","private-arm-evidence"),
                           ("recipient_sha256",fingerprint(self.wrong.public_key())),
                           ("sender_sha256",fingerprint(self.runner_sign.public_key()))):
            with self.subTest(name=name), self.assertRaises(EnvelopeRejected):
                self.accept(raw,self.make(**{name:value}))
        with self.assertRaises(EnvelopeRejected): self.accept(raw,key=self.wrong)
        with self.assertRaises(EnvelopeRejected): self.accept(raw,signer=self.runner_sign.public_key())
        with self.assertRaises(EnvelopeRejected): self.accept(raw,now=2000)
        with self.assertRaises(EnvelopeRejected): self.accept(raw,now=899)
    def test_tampering_and_noncanonical(self):
        raw=seal(self.make(),self.payload,self.runner.public_key(),self.root)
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
        c=self.make();raw=seal(c,self.payload,self.runner.public_key(),self.root);gate=InMemoryOnce()
        self.assertEqual(self.accept(raw,gate=gate),self.payload)
        for item in (raw,seal(c,self.payload,self.runner.public_key(),self.root)):
            with self.assertRaises(EnvelopeRejected): self.accept(item,gate=gate)
        gate=InMemoryOnce()
        def attempt():
            try: self.accept(raw,gate=gate);return True
            except EnvelopeRejected:return False
        with concurrent.futures.ThreadPoolExecutor(max_workers=4) as ex:
            self.assertEqual(sum(ex.map(lambda _:attempt(),range(4))),1)
    def test_independent_primitive_replay_and_valid_signature_corrupt_aead(self):
        c=self.make();raw=seal(c,self.payload,self.runner.public_key(),self.root)
        o=json.loads(raw); m=o["metadata"]; d=b"marketworld-custody-fixture-v1\x00"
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
        verify_public(broken,c,self.root.public_key(),now=1000) # signature and digest alone are insufficient
        with self.assertRaises(EnvelopeRejected):self.accept(broken,gate=gate)
        self.assertEqual(self.accept(raw,gate=gate),self.payload)
    def test_return_direction_and_invalid_size(self):
        c=self.make(purpose="private-arm-evidence",
                    recipient_sha256=fingerprint(self.custody.public_key()),
                    sender_sha256=fingerprint(self.runner_sign.public_key()))
        raw=seal(c,self.payload,self.custody.public_key(),self.runner_sign)
        self.assertEqual(self.accept(raw,c,key=self.custody,signer=self.runner_sign.public_key()),self.payload)
        with self.assertRaises(EnvelopeRejected):self.accept(raw)
        with self.assertRaises(EnvelopeRejected):seal(c,b"x"*(MAX_PAYLOAD+1),self.custody.public_key(),self.runner_sign)
if __name__=="__main__":unittest.main(verbosity=2)
