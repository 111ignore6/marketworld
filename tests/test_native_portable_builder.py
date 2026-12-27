"""Platform-neutral admission tests; do not execute fabricated extension bytes."""
from __future__ import annotations

import hashlib
import importlib.util
from pathlib import Path
from zipfile import ZipFile, ZipInfo

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "tools" / "build_windows.py"
spec = importlib.util.spec_from_file_location("build_windows", SCRIPT)
assert spec is not None and spec.loader is not None
builder = importlib.util.module_from_spec(spec)
spec.loader.exec_module(builder)
EXTENSION = "marketworld_block_kernel/marketworld_block_kernel.pyd"


def wheel(root: Path, extra=None, *, tag="cp312-abi3-win_amd64") -> tuple[Path, str]:
    source = root / builder.NATIVE_WHEEL_NAME
    info = builder.NATIVE_DIST_INFO
    with ZipFile(source, "w") as zip:
        zip.writestr(f"{info}/METADATA", "Name: marketworld-block-kernel\nVersion: 0.4.1\n")
        zip.writestr(f"{info}/WHEEL", f"Wheel-Version: 1.0\nTag: {tag}\n")
        zip.writestr(f"{info}/RECORD", "")
        zip.writestr("marketworld_block_kernel/__init__.py", "")
        zip.writestr(EXTENSION, b"fixture, not executable native code")
        if isinstance(extra, str) and ("\\" in extra or "\x00" in extra):
            # ZipInfo normalizes Windows separators and truncates NUL on write.
            # Construct a raw malformed archive name in both local and central
            # headers, retaining equal byte length and real CRC.
            safe = extra.replace("\\", "/").replace("\x00", "_")
            zip.writestr(safe, b"fixture")
        elif extra is not None:
            zip.writestr(extra, b"fixture")
    if isinstance(extra, str) and ("\\" in extra or "\x00" in extra):
        blob = source.read_bytes()
        assert blob.count(safe.encode()) == 2
        source.write_bytes(blob.replace(safe.encode(), extra.encode()))
        with ZipFile(source) as malformed:
            assert malformed.infolist()[-1].orig_filename == extra
    return source, hashlib.sha256(source.read_bytes()).hexdigest()


def test_native_wheel_staged_exactly(tmp_path: Path) -> None:
    source, digest = wheel(tmp_path)
    staged, manifest = builder.stage_native_wheel(source, digest.upper(), tmp_path / "staged")
    assert staged.read_bytes() == source.read_bytes()
    assert manifest["sha256"] == digest
    assert manifest["extensions"] == {
        EXTENSION: hashlib.sha256(b"fixture, not executable native code").hexdigest(),
    }
    assert manifest["tag"] == "cp312-abi3-win_amd64"
    assert manifest["abi"]["COMPACT_HEX_ENCODE_API"] == 1


def test_wrong_hash_fails_before_install(tmp_path: Path) -> None:
    source, _ = wheel(tmp_path)
    with pytest.raises(ValueError, match="SHA256 mismatch"):
        builder.stage_native_wheel(source, "0" * 64, tmp_path / "staged")


def test_wrong_tag_fails(tmp_path: Path) -> None:
    source, digest = wheel(tmp_path, tag="cp312-cp312-win_amd64")
    with pytest.raises(ValueError, match="metadata"):
        builder.stage_native_wheel(source, digest, tmp_path / "staged")


@pytest.mark.parametrize("name", [
    "../escape", "C:/escape", "marketworld_block_kernel/../escape",
    "marketworld_block_kernel/.. /escape", "marketworld_block_kernel\\escape",
    "marketworld/injected.py", "MARKETWORLD_BLOCK_KERNEL/marketworld_block_kernel.PYD",
    "marketworld_block_kernel/escape\x00suffix",
])
def test_invalid_wheel_member_rejected(tmp_path: Path, name: str) -> None:
    source, digest = wheel(tmp_path, name)
    with pytest.raises(ValueError, match="wheel"):
        builder.stage_native_wheel(source, digest, tmp_path / "staged")


def test_symlink_wheel_member_rejected(tmp_path: Path) -> None:
    entry = ZipInfo("marketworld_block_kernel/link")
    entry.create_system = 3
    entry.external_attr = 0o120777 << 16
    source, digest = wheel(tmp_path, entry)
    with pytest.raises(ValueError, match="member"):
        builder.stage_native_wheel(source, digest, tmp_path / "staged")


def test_native_builder_requires_digest_and_wheel_together(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="together"):
        builder.build(tmp_path / "unused.zip", False, native_wheel=Path("missing.whl"))
    with pytest.raises(ValueError, match="together"):
        builder.build(tmp_path / "unused.zip", False, native_wheel_sha256="0" * 64)
