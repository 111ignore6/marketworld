"""Opt-in runner entrypoint fail-closed preflight; no source/market I/O."""
from __future__ import annotations

import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from marketworld.scenarios import bound_operator_runtime as runtime
from marketworld.scenarios.bound_policy_core import digest
from marketworld.scenarios.endogenous_local_participant import FrozenEndogenousLocalAdmission


class EntrypointTests(unittest.TestCase):
    def test_default_entrypoint_never_selects_local_completion(self) -> None:
        # Route selection itself, not a real market.
        callback = lambda _: None
        supplied = object()
        with patch.object(runtime, "_run_bound_operator", return_value={"synthetic": True}) as run:
            assert runtime.run_bound_operator(Path("not-opened"), supplied,
                                              trusted_announce=callback) == {"synthetic": True}
            run.assert_called_once_with(Path("not-opened"), supplied,
                                        trusted_announce=callback, local_inputs=None)

    def test_bad_local_admission_fails_before_output_or_bearer(self) -> None:
        raw = b"{}"
        frozen = FrozenEndogenousLocalAdmission(raw, digest(raw), raw, digest(raw))
        with patch.object(runtime, "_prepare", return_value=SimpleNamespace()), \
             patch.object(runtime, "prepare_endogenous_local_admission",
                          side_effect=ValueError("synthetic wrong committed source")), \
             patch.object(Path, "mkdir") as mkdir:
            with self.assertRaises(ValueError):
                runtime.run_endogenous_local_participant(
                    Path("must-not-be-created"), object(), local_inputs=frozen,
                    trusted_announce=lambda _: self.fail("unexpected credential announcement"))
            mkdir.assert_not_called()


if __name__ == "__main__":
    unittest.main()
