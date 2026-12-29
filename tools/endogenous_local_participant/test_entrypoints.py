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

    def test_protected_inventory_requires_exact_actor_files_and_rejects_mismatch(self) -> None:
        # No disk path is opened. The fixed final inventory must include all
        # actual replay inputs and refuse a mismatched actor audit digest.
        root = Path("must-not-open")
        def record(_: Path, name: str) -> dict:
            return {"name":name,"bytes":123,"sha256":digest(name.encode())}
        rows = [record(root,n) for n in runtime.LOCAL_ACTOR_AUDIT_FILES]
        with patch.object(runtime,"_protected_file_record",side_effect=record), \
             patch.object(runtime,"_write_record") as writer:
            safe = runtime._local_final_inventory(root,rows)
            assert safe["raw_public_upload"] is False
            assert safe["protected_file_count"] == len(runtime.LOCAL_PROTECTED_FILES)
            inventory = writer.call_args.args[1]
            assert set(r["name"] for r in inventory["files"]) == set(runtime.LOCAL_PROTECTED_FILES)
            assert "full.sqlite3" in runtime.LOCAL_PROTECTED_FILES
            assert "private-full-local-participant-evidence.json" in runtime.LOCAL_PROTECTED_FILES
            writer.reset_mock()
            poison = [{**rows[0],"sha256":"0"*64},*rows[1:]]
            with self.assertRaises(RuntimeError):
                runtime._local_final_inventory(root,poison)
            writer.assert_not_called()
            with self.assertRaises(RuntimeError):
                runtime._local_final_inventory(root,rows[1:])
            writer.assert_not_called()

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
