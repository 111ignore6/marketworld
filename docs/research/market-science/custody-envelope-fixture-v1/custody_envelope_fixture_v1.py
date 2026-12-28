"""Opt-in source-only envelope fixture. No market, filesystem, key generation or I/O.

Uses established cryptography primitives; this is not a standardized transport
format or a durable lease implementation. Never use this fixture for actual
secret custody before independent native, recovery and security review.
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import threading
from dataclasses import asdict, dataclass
from typing import Any

import cryptography
from cryptography.exceptions import InvalidSignature, InvalidTag
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ed25519, padding, rsa
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

VERSION = "marketworld-private-custody-envelope-fixture-v1"
SUITE = "RSA3072-OAEP-SHA256+A256GCM+Ed25519"
DEPENDENCY = "50.0.0"
MAX_PAYLOAD = 1024 * 1024
MAX_WIRE = 2 * 1024 * 1024
DOMAIN = b"marketworld-custody-fixture-v1\x00"
if cryptography.__version__ != DEPENDENCY:
    raise RuntimeError("custody fixture dependency mismatch")

class EnvelopeRejected(ValueError):
    """Generic public failure; does not expose private payload or credentials."""

def reject() -> None:
    raise EnvelopeRejected("custody envelope rejected") from None

def canonical(value: Any) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True,
                      allow_nan=False).encode("ascii")

def digest(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()

def _valid_digest(value: Any, n: int = 64) -> bool:
    return type(value) is str and re.fullmatch(r"[0-9a-f]{" + str(n) + "}", value) is not None

def _strict_object(raw: bytes) -> dict[str, Any]:
    def hook(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
        out: dict[str, Any] = {}
        for k, v in pairs:
            if k in out: reject()
            out[k] = v
        return out
    if type(raw) is not bytes or not 0 < len(raw) <= MAX_WIRE: reject()
    try:
        obj = json.loads(raw.decode("ascii"), object_pairs_hook=hook,
                         parse_constant=lambda _: reject())
        if type(obj) is not dict or canonical(obj) != raw: reject()
        return obj
    except (ValueError, TypeError, UnicodeError, RecursionError, OverflowError):
        reject()
    raise AssertionError("unreachable")

def _exact_keys(obj: Any, keys: set[str]) -> None:
    if type(obj) is not dict or set(obj) != keys: reject()

def _b64(data: bytes) -> str:
    return base64.b64encode(data).decode("ascii")

def _unb64(value: Any, *, exact: int | None = None, maximum: int | None = None) -> bytes:
    if type(value) is not str: reject()
    try:
        raw = base64.b64decode(value, validate=True)
        if _b64(raw) != value: reject()
        if exact is not None and len(raw) != exact: reject()
        if maximum is not None and len(raw) > maximum: reject()
        return raw
    except (ValueError, UnicodeError, TypeError):
        reject()
    raise AssertionError("unreachable")

def fingerprint(key: rsa.RSAPublicKey | ed25519.Ed25519PublicKey) -> str:
    if isinstance(key, rsa.RSAPublicKey):
        if key.key_size != 3072 or key.public_numbers().e != 65537: reject()
    elif not isinstance(key, ed25519.Ed25519PublicKey):
        reject()
    return digest(key.public_bytes(serialization.Encoding.DER,
                                   serialization.PublicFormat.SubjectPublicKeyInfo))

@dataclass(frozen=True)
class Context:
    cohort_sha256: str
    arm_sha256: str
    manifest_sha256: str
    prior_head_sha256: str
    reservation_sha256: str
    source_lock_sha256: str
    receiver_preflight_sha256: str
    repository: str
    workflow_sha: str
    run_id: int
    run_attempt: int
    job_id: int
    arm_sequence: int
    valid_after: int
    valid_before: int
    purpose: str
    recipient_sha256: str
    sender_sha256: str

    def __post_init__(self) -> None:
        v = asdict(self)
        for name, value in v.items():
            if name.endswith("_sha256") and not _valid_digest(value): reject()
        if not _valid_digest(self.workflow_sha, 40): reject()
        if (type(self.repository) is not str or
            re.fullmatch(r"[a-zA-Z0-9_.-]{1,100}/[a-zA-Z0-9_.-]{1,100}", self.repository) is None):
            reject()
        for name in ("run_id", "run_attempt", "job_id", "arm_sequence", "valid_after", "valid_before"):
            value = v[name]
            if type(value) is not int or not 0 < value < 2**63: reject()
        if not self.valid_after < self.valid_before: reject()
        if self.purpose not in ("private-arm-input", "private-arm-evidence"): reject()
        if self.recipient_sha256 == self.sender_sha256: reject()

    def check_time(self, now: int) -> None:
        if type(now) is not int or not self.valid_after <= now < self.valid_before: reject()

def _oaep() -> padding.OAEP:
    return padding.OAEP(mgf=padding.MGF1(algorithm=hashes.SHA256()),
                        algorithm=hashes.SHA256(), label=DOMAIN+b"keywrap")

def _aad(context: Context) -> bytes:
    return DOMAIN+b"aad\x00"+canonical({"version": VERSION, "suite": SUITE,
                                      "context": asdict(context)})

def _signature_message(metadata: dict[str, Any]) -> bytes:
    return DOMAIN+b"signature\x00"+canonical(metadata)

def seal(context: Context, payload: bytes, receiver: rsa.RSAPublicKey,
         signer: ed25519.Ed25519PrivateKey) -> bytes:
    if type(context) is not Context or type(payload) is not bytes or not 0 < len(payload) <= MAX_PAYLOAD:
        reject()
    if not isinstance(receiver, rsa.RSAPublicKey) or not isinstance(signer, ed25519.Ed25519PrivateKey):
        reject()
    if fingerprint(receiver) != context.recipient_sha256 or fingerprint(signer.public_key()) != context.sender_sha256: reject()
    key = AESGCM.generate_key(bit_length=256)
    nonce = os.urandom(12)
    # A fresh independently generated key per single-shot message. No reuse or chunking.
    ciphertext = AESGCM(key).encrypt(nonce, payload, _aad(context))
    wrapped_key = receiver.encrypt(key, _oaep())
    metadata = {"context": asdict(context), "version": VERSION, "suite": SUITE,
                "nonce": _b64(nonce), "wrapped_key": _b64(wrapped_key),
                "ciphertext_sha256": digest(ciphertext), "ciphertext_bytes": len(ciphertext)}
    return canonical({"metadata": metadata, "ciphertext": _b64(ciphertext),
                      "signature": _b64(signer.sign(_signature_message(metadata)))})

def _verified(raw: bytes, expected: Context, signer: ed25519.Ed25519PublicKey,
              *, now: int) -> tuple[dict[str, Any], bytes, bytes, bytes]:
    if type(expected) is not Context or not isinstance(signer, ed25519.Ed25519PublicKey): reject()
    expected.check_time(now)
    obj = _strict_object(raw)
    _exact_keys(obj, {"metadata", "ciphertext", "signature"})
    m = obj["metadata"]
    _exact_keys(m, {"context","version","suite","nonce","wrapped_key","ciphertext_sha256","ciphertext_bytes"})
    if (m["version"] != VERSION or m["suite"] != SUITE or
        canonical(m["context"]) != canonical(asdict(expected)) or
        fingerprint(signer) != expected.sender_sha256): reject()
    nonce = _unb64(m["nonce"], exact=12)
    wrapped = _unb64(m["wrapped_key"], exact=384)
    signature = _unb64(obj["signature"], exact=64)
    ciphertext = _unb64(obj["ciphertext"], maximum=MAX_PAYLOAD+16)
    if (type(m["ciphertext_bytes"]) is not int or m["ciphertext_bytes"] != len(ciphertext)
        or len(ciphertext) < 17 or not _valid_digest(m["ciphertext_sha256"])
        or digest(ciphertext) != m["ciphertext_sha256"]): reject()
    try:
        signer.verify(signature, _signature_message(m))
    except InvalidSignature:
        reject()
    return m, nonce, wrapped, ciphertext

def verify_public(raw: bytes, expected: Context, signer: ed25519.Ed25519PublicKey,
                  *, now: int) -> dict[str, Any]:
    """Verify signed public envelope metadata only; no claim of decryption or actual provenance."""
    m, _, _, _ = _verified(raw, expected, signer, now=now)
    return m

class InMemoryOnce:
    """Test-only, nonpersistent, single process. NOT a lease authority."""
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._used: set[tuple[str,str,str]] = set()

    def consume(self, context: Context) -> None:
        identity = (context.cohort_sha256,context.arm_sha256,context.purpose)
        with self._lock:
            if identity in self._used: reject()
            self._used.add(identity)

def open_once(raw: bytes, expected: Context, receiver: rsa.RSAPrivateKey,
              signer: ed25519.Ed25519PublicKey, replay: InMemoryOnce, *, now: int) -> bytes:
    """Fixture returns authenticated bytes once; durable admission remains external and absent."""
    if not isinstance(receiver, rsa.RSAPrivateKey) or type(replay) is not InMemoryOnce: reject()
    if type(expected) is not Context or fingerprint(receiver.public_key()) != expected.recipient_sha256: reject()
    _, nonce, wrapped, ciphertext = _verified(raw, expected, signer, now=now)
    try:
        key = receiver.decrypt(wrapped, _oaep())
        if len(key) != 32: reject()
        plaintext = AESGCM(key).decrypt(nonce, ciphertext, _aad(expected))
    except (ValueError, InvalidTag):
        reject()
    # Complete authentication before any return; exactly one caller receives plaintext.
    replay.consume(expected)
    return plaintext
