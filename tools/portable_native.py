"""Explicit portable Rust block-encoder entry, not the default economic launcher."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
from collections.abc import Sequence
from importlib.metadata import version
from pathlib import Path
from typing import Any


class NativePortableError(RuntimeError):
    """A fixed, credential-free preflight failure code."""


def _sha(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def native_runtime(app: Path) -> tuple[Any, dict[str, Any]]:
    from marketworld.storage.block_kernel import native_column_kernel
    from marketworld.storage.locator_kernel import native_locator_kernel

    runtime = (app / "runtime").resolve()
    vendor = runtime / "packages"
    if (
        os.name != "nt" or Path(sys.executable).resolve() != runtime / "python.exe"
        or any(not Path(entry).resolve().is_relative_to(runtime) for entry in sys.path)
        or os.getenv("MARKETWORLD_BLOCK_KERNEL") != "rust"
        or os.getenv("MARKETWORLD_LOCATOR_KERNEL") != "python"
    ):
        raise NativePortableError("embedded_runtime_required")
    manifest = json.loads((app / "NATIVE-WHEEL.json").read_text(encoding="utf-8"))
    if manifest.get("filename") != "marketworld_block_kernel-0.4.1-cp312-abi3-win_amd64.whl":
        raise NativePortableError("wheel_filename_mismatch")
    if _sha(app / "native-wheel" / manifest["filename"]) != manifest["sha256"]:
        raise NativePortableError("wheel_sha256_mismatch")
    expected = {
        "WIRE_VERSION": 1, "BLOCK_API": 2, "COMPACT_HEX_API": 1, "COMPACT_HEX_ENCODE_API": 1,
    }
    if manifest.get("abi") != expected or version("marketworld-block-kernel") != "0.4.1":
        raise NativePortableError("manifest_abi_mismatch")
    extensions = manifest.get("extensions", {})
    if not isinstance(extensions, dict) or len(extensions) != 1:
        raise NativePortableError("extension_manifest_mismatch")
    # Check installed executable bytes before importing the native module.
    for name, digest in extensions.items():
        path = (vendor / name).resolve()
        if (
            not path.is_relative_to(vendor) or path.suffix.lower() != ".pyd"
            or path.relative_to(vendor).as_posix() != name or _sha(path) != digest
        ):
            raise NativePortableError("extension_sha256_mismatch")
    native = native_column_kernel()
    if native is None or native_locator_kernel() is not None:
        raise NativePortableError("backend_mismatch")
    if any(getattr(native, key, None) != value for key, value in expected.items()):
        raise NativePortableError("native_abi_mismatch")
    loaded = set()
    for name, module in tuple(sys.modules.items()):
        if name == "marketworld_block_kernel" or name.startswith("marketworld_block_kernel."):
            filename = getattr(module, "__file__", None)
            if filename and Path(filename).suffix.lower() == ".pyd":
                path = Path(filename).resolve()
                if not path.is_relative_to(vendor):
                    raise NativePortableError("extension_outside_runtime")
                loaded.add(path.relative_to(vendor).as_posix())
    if loaded != set(extensions):
        raise NativePortableError("loaded_extension_mismatch")
    for name, digest in extensions.items():
        if _sha(vendor / name) != digest:
            raise NativePortableError("loaded_extension_sha256_mismatch")
    return native, {
        "wheel_sha256": manifest["sha256"], "version": "0.4.1", "abi": expected,
        "tag": manifest["tag"], "embedded_runtime": True, "isolated_sys_path": True,
        "native_extension_sha256": manifest["extensions"],
        "block_backend": "rust", "locator_backend": "python",
    }


def main(argv: list[str] | None = None) -> None:
    app = Path(__file__).resolve().parent
    parser = argparse.ArgumentParser(
        description=__doc__, add_help=False, allow_abbrev=False,
    )
    parser.add_argument("--native-proof", type=Path, help=argparse.SUPPRESS)
    parser.add_argument("--bundled-execution-probe", action="store_true")
    opts, remainder = parser.parse_known_args(argv)
    try:
        native, evidence = native_runtime(app)
    except Exception as exc:
        failure = {
            "status": "failed", "stage": "native_preflight", "error_type": type(exc).__name__,
            "error_code": str(exc) if isinstance(exc, NativePortableError) else "preflight_error",
        }
        print(json.dumps(failure), file=sys.stderr)
        if opts.native_proof is not None:
            with opts.native_proof.open("x", encoding="utf-8") as proof:
                json.dump(failure, proof, indent=2)
        raise SystemExit(1) from None
    if opts.bundled_execution_probe:
        if any(
            item == "--entrant-command" or item.startswith("--entrant-command=")
            or item == "--http-entrant-session" or item.startswith("--http-entrant-session=")
            for item in remainder
        ):
            parser.error("bundled execution probe conflicts with explicit entrant transport")
        remainder += ["--entrant-command", json.dumps([
            sys.executable, "-I", "-S", str(app / "entrants" / "economic_execution_probe.py"),
        ])]
    from marketworld.scenarios.economic_trial import main as economic_main

    if opts.native_proof is None:
        economic_main(remainder)
        return
    # Evidence is an explicit operator diagnostic, separate from trial storage.
    # Never overwrite an existing file and never publish raw decisions, keys or paths.
    with opts.native_proof.open("x", encoding="utf-8") as proof:
        counters = {"compact_encode_calls": 0, "compact_encode_rows": 0,
                    "compact_decode_calls": 0}
        encode, decode = native.encode_columns, native.decode_columns

        def measured_encode(
            rows: Sequence[Sequence[Any]], columns: int, compact_hex_identifiers: bool = False,
        ) -> Any:
            result = (
                encode(rows, columns, True) if compact_hex_identifiers else encode(rows, columns)
            )
            if compact_hex_identifiers:
                counters["compact_encode_calls"] += 1
                counters["compact_encode_rows"] += len(rows)
            return result

        def measured_decode(*args: Any, **kwargs: Any) -> Any:
            result = decode(*args, **kwargs)
            if (
                (len(args) >= 4 and args[3] is True)
                or kwargs.get("compact_hex_identifiers") is True
            ):
                counters["compact_decode_calls"] += 1
            return result

        native.encode_columns, native.decode_columns = measured_encode, measured_decode
        status = "failed"
        try:
            economic_main(remainder)
            status = "completed"
        finally:
            native.encode_columns, native.decode_columns = encode, decode
            json.dump({**evidence, **counters, "status": status}, proof, indent=2)


if __name__ == "__main__":
    main()
