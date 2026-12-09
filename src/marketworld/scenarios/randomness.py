"""Reproducible, domain-isolated pseudo-random streams for scenario generation."""

from hashlib import sha256
from random import Random


class SeededRandomStreams:
    """Derive stable independent RNG streams from one experiment seed.

    Stream seeds are derived with SHA-256 rather than Python's process-randomized
    hash(). Each subsystem gets its own stream, so adding draws in one subsystem
    does not shift the random sequence consumed by another subsystem.
    """

    def __init__(self, seed: int) -> None:
        if not 0 <= seed < 2**256:
            raise ValueError("seed must be an unsigned 256-bit integer")
        self._seed_bytes = seed.to_bytes(32, byteorder="big", signed=False)
        self._streams: dict[str, Random] = {}

    def stream(self, namespace: str) -> Random:
        if not namespace or namespace.strip() != namespace:
            raise ValueError("namespace must be non-empty and have no surrounding whitespace")
        existing = self._streams.get(namespace)
        if existing is not None:
            return existing

        material = (
            b"marketworld-rng-v1\x00"
            + self._seed_bytes
            + b"\x00"
            + namespace.encode("utf-8")
        )
        derived_seed = int.from_bytes(sha256(material).digest()[:16], byteorder="big")
        generator = Random(derived_seed)
        self._streams[namespace] = generator
        return generator

    @property
    def namespaces(self) -> tuple[str, ...]:
        return tuple(sorted(self._streams))
