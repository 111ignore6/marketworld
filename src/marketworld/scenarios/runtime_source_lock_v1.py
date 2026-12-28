"""Opt-in static runtime admission for a frozen installed MarketWorld wheel.

No market, database, profile or default action. The external lock is generated
AFTER complete source/wheel freeze; never place lock bytes inside the package.
Retained artifacts and installed metadata are distinct evidence. Dependency
wheel bytes are verified, not inferred from installed version metadata.
"""
from __future__ import annotations

import hashlib
import importlib.metadata
import json
import os
import platform
import re
import stat
import sys
import zipfile
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import asdict, dataclass
from email.parser import BytesParser
from pathlib import Path
from typing import Any, BinaryIO

VERSION = "marketworld-runtime-source-lock-v1-research"
def _target() -> dict[str,Any]:
    return {"implementation":"cpython","version":[3,12,10],"system":"Windows",
            "machine":"x86_64","isolated":True,"dont_write_bytecode":True}
PACKAGE = "marketworld"
SOURCE_PREFIX = "src/marketworld/"
WHEEL_PREFIX = "marketworld/"
FORCED_SOURCE = "scenarios/reference-liquidity-halt-v1.json"
FORCED_DESTINATION = FORCED_SOURCE
MAX_LOCK_BYTES = 4 * 1024 * 1024
MAX_METADATA_BYTES = 2 * 1024 * 1024
MAX_MEMBER_BYTES = 64 * 1024 * 1024
MAX_ARTIFACT_BYTES = 1024 * 1024 * 1024
MAX_PACKAGE_FILES = 4096
MAX_ARCHIVE_ENTRIES = 100_000
_CHUNK = 1024 * 1024
_HEX64 = re.compile(r"[0-9a-f]{64}\Z")
_HEX40 = re.compile(r"[0-9a-f]{40}\Z")
_COMPONENT = re.compile(r"[A-Za-z0-9_.-]+\Z")
_NAME = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*\Z")
_VERSION = re.compile(r"[A-Za-z0-9.!+_-]{1,128}\Z")
_REQ = re.compile(r"([a-z0-9]+(?:-[a-z0-9]+)*)==([A-Za-z0-9.!+_-]{1,128}) --hash=sha256:([0-9a-f]{64})\Z")
_RESERVED = {"con","prn","aux","nul",*(f"com{i}" for i in range(1,10)),
             *(f"lpt{i}" for i in range(1,10))}


def _require(ok: bool, detail: str) -> None:
    if not ok:
        raise ValueError(detail)


def _canonical(value: Any) -> bytes:
    return json.dumps(value,sort_keys=True,separators=(",",":"),ensure_ascii=True,allow_nan=False).encode("ascii")


def _sha(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def _check_sha(value: Any, *, git: bool = False) -> str:
    _require(type(value) is str and bool((_HEX40 if git else _HEX64).fullmatch(value)), "invalid exact digest")
    return value


def _strict_keys(value: Any, keys: set[str]) -> dict[str,Any]:
    _require(type(value) is dict and set(value)==keys,"unexpected/missing runtime lock fields")
    return value


def _unique(pairs: list[tuple[str,Any]]) -> dict[str,Any]:
    result: dict[str,Any] = {}
    for name,value in pairs:
        _require(name not in result,"duplicate JSON key in runtime lock")
        result[name]=value
    return result


def _relative(value: Any, *, package: bool) -> tuple[str,...]:
    """Validated relative POSIX member; never resolve archive paths on disk."""
    _require(type(value) is str and 0<len(value)<=1024 and not value.startswith("/")
             and "\\" not in value and ":" not in value,"invalid relative file path")
    parts=tuple(value.split("/"))
    for part in parts:
        _require(bool(part) and part not in (".","..")
                 and not part.endswith((" ",".")) and not any(ord(c)<32 or ord(c)==127 for c in part)
                 and not any(c in '<>"|?*' for c in part)
                 and part.split(".")[0].casefold() not in _RESERVED,"unsafe Windows path component")
        if package:
            _require(bool(_COMPONENT.fullmatch(part)),"package paths require portable ASCII")
            _require(part.casefold()!="__pycache__" and not part.casefold().endswith((".pyc",".pyo")),
                     "bytecode/cache entries prohibited; install --no-compile")
    return parts


class _Paths:
    """Detect exact duplicate, case alias, and file/ancestor directory conflicts."""

    def __init__(self) -> None:
        self.nodes: dict[str,tuple[str,bool]] = {}
        self.explicit: set[str] = set()

    def add(self,name: str,is_dir: bool,*,package: bool) -> None:
        parts=_relative(name,package=package)
        _require(name not in self.explicit,"duplicate exact archive/package path")
        self.explicit.add(name)
        for i in range(1,len(parts)+1):
            path="/".join(parts[:i])
            directory=is_dir or i<len(parts)
            prior=self.nodes.get(path.casefold())
            _require(prior is None or prior==(path,directory),"case-fold or file/directory path collision")
            self.nodes[path.casefold()]=(path,directory)


def _normalize_name(value: Any) -> str:
    _require(type(value) is str and 0<len(value)<=128 and value.isascii(),"invalid distribution name")
    name=re.sub(r"[-_.]+","-",value).lower()
    _require(bool(_NAME.fullmatch(name)),"invalid normalized distribution name")
    return name


def _version(value: Any) -> str:
    _require(type(value) is str and bool(_VERSION.fullmatch(value)),"invalid exact metadata version")
    return value


@dataclass(frozen=True,slots=True)
class ExpectedRuntimeArtifactsV1:
    """Caller-retained exact artifact expectations, not proofs derived from install."""

    source_commit: str
    source_tree: str
    source_zip_sha256: str
    host_wheel_sha256: str
    runtime_hash_lock_sha256: str

    def __post_init__(self) -> None:
        _check_sha(self.source_commit,git=True)
        _check_sha(self.source_tree,git=True)
        for value in (self.source_zip_sha256,self.host_wheel_sha256,self.runtime_hash_lock_sha256):
            _check_sha(value)


@dataclass(frozen=True,slots=True)
class RuntimeArtifactsV1:
    source_zip: Path
    host_wheel: Path
    wheelhouse: Path
    runtime_hash_lock: Path


@dataclass(frozen=True,slots=True)
class DistributionMetadataV1:
    name: str
    version: str
    metadata_sha256: str
    wheel_metadata_sha256: str

    def __post_init__(self) -> None:
        _require(_normalize_name(self.name)==self.name,"distribution name must be normalized")
        _version(self.version)
        _check_sha(self.metadata_sha256)
        _check_sha(self.wheel_metadata_sha256)

    def record(self) -> dict[str,str]:
        return asdict(self)


@dataclass(frozen=True,slots=True)
class WheelIdentityV1:
    filename: str
    sha256: str
    metadata: DistributionMetadataV1

    def __post_init__(self) -> None:
        _require(len(_relative(self.filename,package=False))==1
                 and bool(_COMPONENT.fullmatch(self.filename)) and self.filename.endswith(".whl"),
                 "invalid wheel filename")
        _check_sha(self.sha256)
        _require(type(self.metadata) is DistributionMetadataV1,"exact wheel metadata required")

    def record(self) -> dict[str,Any]:
        return {"filename":self.filename,"sha256":self.sha256,"metadata":self.metadata.record()}


@dataclass(frozen=True,slots=True)
class RuntimeSourceLockV1:
    expected: ExpectedRuntimeArtifactsV1
    files: tuple[tuple[str,str],...]
    host: WheelIdentityV1
    dependencies: tuple[WheelIdentityV1,...]
    tooling_metadata_only: tuple[DistributionMetadataV1,...]

    @property
    def source_package_sha256(self) -> str:
        return _sha(_canonical(dict(self.files)))

    def record(self) -> dict[str,Any]:
        return {"version":VERSION,"target":_target(),"artifacts":asdict(self.expected),
                "source_package_files":dict(self.files),"source_package_sha256":self.source_package_sha256,
                "host_wheel":self.host.record(),
                "runtime_wheels":[dep.record() for dep in self.dependencies],
                "tooling_metadata_only":[dep.record() for dep in self.tooling_metadata_only]}

    @property
    def lock_sha256(self) -> str:
        return _sha(_canonical(self.record()))


@dataclass(frozen=True,slots=True)
class RuntimeSourceAdmissionV1:
    lock_sha256: str
    source_commit: str
    source_tree: str
    source_zip_sha256: str
    host_wheel_sha256: str
    runtime_hash_lock_sha256: str
    source_package_sha256: str
    package_files_checked: int
    runtime_wheels_checked: int
    metadata_inventory_sha256: str
    # Exact artifact/package bytes and installed metadata, NOT dependency file
    # bytes, interpreter/OS attestation, hostile-host protection or ranking.
    scope: str = "retained-artifacts-and-raw-package-wheel-installed-equality-plus-installed-metadata-v1"


def _metadata_record(value: Any) -> DistributionMetadataV1:
    values=_strict_keys(value,{"name","version","metadata_sha256","wheel_metadata_sha256"})
    return DistributionMetadataV1(**values)


def _wheel_record(value: Any) -> WheelIdentityV1:
    fields=_strict_keys(value,{"filename","sha256","metadata"})
    return WheelIdentityV1(fields["filename"],fields["sha256"],_metadata_record(fields["metadata"]))


def _normalize_file_map(value: Any) -> tuple[tuple[str,str],...]:
    _require(type(value) is dict and 0<len(value)<=MAX_PACKAGE_FILES,"invalid exact package file map")
    registry=_Paths()
    result=[]
    for name,sha in value.items():
        registry.add(name,False,package=True)
        result.append((name,_check_sha(sha)))
    _require("__init__.py" in value and FORCED_DESTINATION in value,"missing package or forced fixture")
    return tuple(sorted(result))


def _validate_lock(lock: RuntimeSourceLockV1) -> None:
    _require(type(lock.expected) is ExpectedRuntimeArtifactsV1 and type(lock.host) is WheelIdentityV1,
             "invalid artifact lock")
    _require(lock.files==_normalize_file_map(dict(lock.files)),"file map must be unique and sorted")
    _require(lock.host.sha256==lock.expected.host_wheel_sha256 and lock.host.metadata.name==PACKAGE,
             "host wheel identity differs")
    _require(1<=len(lock.dependencies)<=128 and len(lock.tooling_metadata_only)<=128,
             "invalid dependency inventory bounds")
    names=[dep.metadata.name for dep in lock.dependencies]
    files=[dep.filename.casefold() for dep in lock.dependencies]
    tools=[dep.name for dep in lock.tooling_metadata_only]
    _require(all(type(dep) is WheelIdentityV1 for dep in lock.dependencies)
             and all(type(dep) is DistributionMetadataV1 for dep in lock.tooling_metadata_only)
             and names==sorted(set(names)) and tools==sorted(set(tools))
             and len(files)==len(set(files)) and len(set(names+tools+[PACKAGE]))==len(names)+len(tools)+1,
             "duplicate or unsorted distribution/wheel inventory")
    _require(lock.host.filename.casefold() not in files,"host also listed as dependency")


def parse_runtime_source_lock_v1(raw: bytes,expected_lock_sha256: str) -> RuntimeSourceLockV1:
    """Pure canonical parser ONLY; no installed-runtime admission."""
    _check_sha(expected_lock_sha256)
    _require(type(raw) is bytes and 0<len(raw)<=MAX_LOCK_BYTES and _sha(raw)==expected_lock_sha256,
             "external runtime lock digest differs")
    value=json.loads(raw.decode("ascii"),object_pairs_hook=_unique)
    data=_strict_keys(value,{"version","target","artifacts","source_package_files","source_package_sha256",
                             "host_wheel","runtime_wheels","tooling_metadata_only"})
    _require(data["version"]==VERSION and _canonical(data["target"])==_canonical(_target()),
             "runtime lock version/target differs")
    expected=ExpectedRuntimeArtifactsV1(**_strict_keys(data["artifacts"],
             {"source_commit","source_tree","source_zip_sha256","host_wheel_sha256","runtime_hash_lock_sha256"}))
    _require(type(data["runtime_wheels"]) is list and type(data["tooling_metadata_only"]) is list,
             "invalid exact distribution lists")
    lock=RuntimeSourceLockV1(expected,_normalize_file_map(data["source_package_files"]),
         _wheel_record(data["host_wheel"]),tuple(_wheel_record(x) for x in data["runtime_wheels"]),
         tuple(_metadata_record(x) for x in data["tooling_metadata_only"]))
    _validate_lock(lock)
    _require(data["source_package_sha256"]==lock.source_package_sha256
             and _canonical(lock.record())==raw,"noncanonical or inconsistent runtime lock")
    return lock


def _no_links(path: Path) -> os.stat_result:
    """Reject symlink/junction/reparse in every traversed path component."""
    _require(isinstance(path,Path),"explicit filesystem path required")
    absolute=path.absolute()
    _require(".." not in absolute.parts,"parent traversal in local path")
    for item in reversed(absolute.parents):
        info=item.lstat()
        _require(stat.S_ISDIR(info.st_mode)
                 and not stat.S_ISLNK(info.st_mode)
                 and not (getattr(info,"st_file_attributes",0)&stat.FILE_ATTRIBUTE_REPARSE_POINT),
                 "symlink/reparse/non-directory ancestor refused")
    info=absolute.lstat()
    _require(not stat.S_ISLNK(info.st_mode)
             and not (getattr(info,"st_file_attributes",0)&stat.FILE_ATTRIBUTE_REPARSE_POINT),
             "symlink/reparse path refused")
    return info


def _stamp(info: os.stat_result) -> tuple[int,...]:
    return (info.st_dev,info.st_ino,info.st_mode,info.st_size,info.st_mtime_ns,info.st_ctime_ns)


@contextmanager
def _regular(path: Path,maximum: int) -> Iterator[BinaryIO]:
    initial=_no_links(path)
    _require(stat.S_ISREG(initial.st_mode) and initial.st_size<=maximum,"not a bounded regular file")
    flags=os.O_RDONLY|getattr(os,"O_BINARY",0)|getattr(os,"O_NOFOLLOW",0)
    fd=os.open(path,flags)
    with os.fdopen(fd,"rb") as stream:
        descriptor=os.fstat(stream.fileno())
        if os.name!="nt":
            # POSIX path and descriptor stat expose the same ctime domain.
            _require(_stamp(descriptor)==_stamp(initial),"file changed before read")
            yield stream
            _require(_stamp(os.fstat(stream.fileno()))==_stamp(initial)==_stamp(_no_links(path)),
                     "file changed during read")
            return

        # On the supported CPython 3.12.10 Windows runtime, actual native
        # evidence showed lstat.st_ctime_ns = birth time whereas fstat.st_ctime_ns
        # = last-write time for the same stable file. Do NOT compare those two
        # domains. Compare every common identity/mode/size/mtime field, require
        # a real nonzero file identity, and retain the full timestamp comparison
        # within each individual stat API. No path or content checks relaxed.
        path_stamp=_stamp(initial)
        descriptor_stamp=_stamp(descriptor)
        _require(initial.st_dev!=0 and initial.st_ino!=0
                 and descriptor.st_dev!=0 and descriptor.st_ino!=0
                 and descriptor_stamp[:-1]==path_stamp[:-1],
                 "file identity or common metadata changed before read")
        _require(_stamp(_no_links(path))==path_stamp,
                 "file path changed before read")
        yield stream
        _require(_stamp(os.fstat(stream.fileno()))==descriptor_stamp
                 and _stamp(_no_links(path))==path_stamp,
                 "file changed during read")
        # Reopen the guarded pathname while the original descriptor is still
        # held. A full same-API descriptor identity comparison protects against
        # accidentally accepting another file; keep final non-reparse/path and
        # original-descriptor checks. This remains static trusted-host
        # verification, not a hostile concurrent filesystem sandbox.
        reopened=os.open(path,flags)
        try:
            _require(_stamp(os.fstat(reopened))==descriptor_stamp,
                     "file path reopened a different identity or metadata")
            _require(_stamp(_no_links(path))==path_stamp
                     and _stamp(os.fstat(stream.fileno()))==descriptor_stamp,
                     "file changed during read")
        finally:
            os.close(reopened)


def _stream_sha(stream: BinaryIO,maximum: int) -> str:
    h=hashlib.sha256()
    count=0
    while block:=stream.read(_CHUNK):
        count+=len(block)
        _require(count<=maximum,"artifact/member exceeds size cap")
        h.update(block)
    return h.hexdigest()


def _file_sha(path: Path,maximum: int=MAX_ARTIFACT_BYTES) -> str:
    with _regular(path,maximum) as f:
        return _stream_sha(f,maximum)


def _file_bytes(path: Path,maximum: int) -> bytes:
    with _regular(path,maximum) as f:
        data=f.read(maximum+1)
        _require(len(data)<=maximum,"metadata/lock exceeds size cap")
        return data


@contextmanager
def _verified_zip(path: Path,expected: str) -> Iterator[zipfile.ZipFile]:
    with _regular(path,MAX_ARTIFACT_BYTES) as raw:
        _require(_stream_sha(raw,MAX_ARTIFACT_BYTES)==expected,"retained artifact SHA256 differs")
        raw.seek(0)
        with zipfile.ZipFile(raw) as z:
            yield z


def _zip_entries(z: zipfile.ZipFile) -> dict[str,zipfile.ZipInfo]:
    """No extraction; validate namespace/type before reading any member."""
    entries=z.infolist()
    _require(0<len(entries)<=MAX_ARCHIVE_ENTRIES,"invalid archive entry count")
    registry=_Paths()
    actual={}
    for item in entries:
        # zipfile truncates NUL in filename; orig_filename detects ambiguity.
        _require(item.orig_filename==item.filename,"ambiguous archive member")
        is_dir=item.is_dir()
        name=item.filename.removesuffix("/") if is_dir else item.filename
        registry.add(name,is_dir,package=False)
        kind=stat.S_IFMT(item.external_attr>>16)
        _require(kind in (0,stat.S_IFDIR if is_dir else stat.S_IFREG)
                 and not (item.flag_bits&1),"symlink/special/encrypted archive member refused")
        if not is_dir:
            _require(item.file_size<=MAX_ARTIFACT_BYTES,"archive member exceeds size cap")
            actual[name]=item
    return actual


def _member_sha(z: zipfile.ZipFile,item: zipfile.ZipInfo,maximum: int) -> str:
    _require(item.file_size<=maximum,"package member exceeds size cap")
    with z.open(item) as f:
        return _stream_sha(f,maximum)


def _member_bytes(z: zipfile.ZipFile,item: zipfile.ZipInfo,maximum: int) -> bytes:
    _require(item.file_size<=maximum,"metadata member exceeds size cap")
    with z.open(item) as f:
        data=f.read(maximum+1)
        _require(len(data)==item.file_size<=maximum,"metadata member size differs")
        return data


def _package_archive_map(
    z: zipfile.ZipFile,entries: dict[str,zipfile.ZipInfo],*,source: bool
) -> tuple[tuple[str,str],...]:
    prefix=SOURCE_PREFIX if source else WHEEL_PREFIX
    selected={n.removeprefix(prefix):item for n,item in entries.items() if n.startswith(prefix)}
    if source:
        _require(FORCED_SOURCE in entries and FORCED_DESTINATION not in selected,"forced fixture absent or duplicate")
        selected[FORCED_DESTINATION]=entries[FORCED_SOURCE]
    _require(0<len(selected)<=MAX_PACKAGE_FILES,"invalid package archive inventory")
    explicit_dirs=set()
    for item in z.infolist():
        if item.is_dir() and item.filename.startswith(prefix):
            directory=item.filename.removesuffix("/").removeprefix(prefix)
            if directory and directory != prefix.removesuffix("/"):
                _relative(directory,package=True)
                explicit_dirs.add(directory)
    source_dirs={"/".join(n.split("/")[:i]) for n in selected for i in range(1,len(n.split("/")))}
    _require(explicit_dirs<=source_dirs,"unlisted empty package directory in archive")
    registry=_Paths()
    files={}
    for name,item in selected.items():
        registry.add(name,False,package=True)
        files[name]=_member_sha(z,item,MAX_MEMBER_BYTES)
    return _normalize_file_map(files)


def _metadata_data(meta: bytes,wheel_meta: bytes) -> DistributionMetadataV1:
    message=BytesParser().parsebytes(meta)
    names=message.get_all("Name",[])
    versions=message.get_all("Version",[])
    _require(len(names)==len(versions)==1,"missing/ambiguous wheel distribution metadata")
    wheel=BytesParser().parsebytes(wheel_meta)
    wheel_versions=wheel.get_all("Wheel-Version",[])
    purelib=wheel.get_all("Root-Is-Purelib",[])
    _require(len(wheel_versions)==1 and wheel_versions[0].startswith("1.")
             and len(purelib)==1 and purelib[0].lower() in ("true","false")
             and bool(wheel.get_all("Tag",[])),"invalid raw wheel metadata")
    return DistributionMetadataV1(_normalize_name(names[0]),_version(versions[0]),_sha(meta),_sha(wheel_meta))


def _host_wheel_layout(entries: dict[str,zipfile.ZipInfo]) -> None:
    """This hatch wheel must install only MarketWorld and its own metadata.

    A top-level .py/.pth or wheel .data payload is outside the controlled package
    namespace; a package-only equality check would otherwise miss it.
    """
    metadata_roots={n.split("/")[0] for n in entries if n.split("/")[0].endswith(".dist-info")}
    _require(len(metadata_roots)==1,"host wheel requires one metadata namespace")
    meta=next(iter(metadata_roots))
    _require({meta+"/METADATA",meta+"/WHEEL",meta+"/RECORD"}<=set(entries),"incomplete host wheel metadata")
    for name in entries:
        if name.startswith(WHEEL_PREFIX):
            continue
        _require(name.startswith(meta+"/"),"unlisted host wheel top-level or data payload")
        remainder=name.removeprefix(meta+"/")
        allowed=(remainder in ("METADATA","WHEEL","RECORD","entry_points.txt","top_level.txt")
                 or remainder.startswith(("LICENSE","COPYING","licenses/")))
        _require(allowed and not remainder.casefold().endswith((".py",".pyc",".pyo",".pth",".dll",".so",".pyd",".exe",".bat",".cmd",".ps1",".sh",".com",".msi",".dylib")),
                 "unlisted executable/metadata host wheel member")


def _wheel_metadata(z: zipfile.ZipFile,entries: dict[str,zipfile.ZipInfo]) -> DistributionMetadataV1:
    candidates=[n for n in entries if len(n.split("/"))==2
                and n.split("/")[0].endswith(".dist-info") and n.endswith("/METADATA")]
    _require(len(candidates)==1,"missing/ambiguous wheel METADATA")
    stem=candidates[0].removesuffix("/METADATA")
    wheel=stem+"/WHEEL"
    _require(wheel in entries,"missing wheel metadata")
    return _metadata_data(_member_bytes(z,entries[candidates[0]],MAX_METADATA_BYTES),
                          _member_bytes(z,entries[wheel],MAX_METADATA_BYTES))


def _parse_requirements(raw: bytes) -> dict[str,tuple[str,str]]:
    """Strict exact single binary SHA per normalized distribution/version."""
    _require(type(raw) is bytes and 0<len(raw)<=MAX_LOCK_BYTES,"invalid runtime hash lock bytes")
    text=raw.decode("ascii")
    _require(text.endswith("\n") and "\r" not in text,"runtime hash lock must be raw LF")
    result={}
    for line in text.split("\n")[:-1]:
        match=_REQ.fullmatch(line)
        _require(match is not None,"invalid runtime dependency hash-lock line")
        assert match is not None
        name,version,sha=match.groups()
        _require(name not in result,"duplicate dependency hash lock")
        result[name]=(version,sha)
    _require(1<=len(result)<=128 and list(result)==sorted(result),"runtime hash lock must be nonempty sorted")
    return result


def build_runtime_source_lock_v1(
    artifacts: RuntimeArtifactsV1,expected: ExpectedRuntimeArtifactsV1,
    *,tooling_metadata_only: tuple[DistributionMetadataV1,...]=(),
) -> bytes:
    """Operator freeze from independently pinned retained artifacts, NOT install.

    Call after code/host wheel and binary dependencies are frozen. Explicitly
    declared extra tooling metadata only; no implicit ambient inventory.
    """
    _require(type(artifacts) is RuntimeArtifactsV1 and type(expected) is ExpectedRuntimeArtifactsV1
             and type(tooling_metadata_only) is tuple,"exact artifact and tooling records required")
    with _verified_zip(artifacts.source_zip,expected.source_zip_sha256) as z:
        source=_package_archive_map(z,_zip_entries(z),source=True)
    with _verified_zip(artifacts.host_wheel,expected.host_wheel_sha256) as z:
        entries=_zip_entries(z)
        _host_wheel_layout(entries)
        wheel=_package_archive_map(z,entries,source=False)
        metadata=_wheel_metadata(z,entries)
    _require(source==wheel,"raw source and host wheel package files differ")
    host=WheelIdentityV1(artifacts.host_wheel.name,expected.host_wheel_sha256,metadata)
    raw=_file_bytes(artifacts.runtime_hash_lock,MAX_LOCK_BYTES)
    _require(_sha(raw)==expected.runtime_hash_lock_sha256,"binary hash lock artifact differs")
    locked=_parse_requirements(raw)
    info=_no_links(artifacts.wheelhouse)
    _require(stat.S_ISDIR(info.st_mode),"wheelhouse must be real directory")
    wheels=[]
    for file in sorted(artifacts.wheelhouse.iterdir(),key=lambda x:x.name):
        _require(file.name.endswith(".whl"),"wheelhouse contains unlisted non-wheel entry")
        sha=_file_sha(file)
        # External requirements contain EXACT artifact SHA; do not load arbitrary
        # wheels just to inspect version. Each SHA must be positively declared.
        _require(sha in {v[1] for v in locked.values()},"unlocked wheel artifact")
        with _verified_zip(file,sha) as z:
            metadata=_wheel_metadata(z,_zip_entries(z))
        _require(locked.get(metadata.name)==(metadata.version,sha),"wheel name/version/hash lock differs")
        wheels.append(WheelIdentityV1(file.name,sha,metadata))
    _require(_stamp(info)==_stamp(_no_links(artifacts.wheelhouse)),"wheelhouse changed during read")
    _require({w.metadata.name for w in wheels}==set(locked) and len(wheels)==len(locked),
             "missing/duplicate required binary wheel")
    lock=RuntimeSourceLockV1(expected,source,host,tuple(sorted(wheels,key=lambda w:w.metadata.name)),
                              tuple(sorted(tooling_metadata_only,key=lambda m:m.name)))
    _validate_lock(lock)
    return _canonical(lock.record())


def _walk_package(root: Path) -> tuple[tuple[str,str],...]:
    registry=_Paths()
    files={}
    explicit_dirs=set()
    def visit(folder: Path,prefix: str) -> None:
        before=_no_links(folder)
        _require(stat.S_ISDIR(before.st_mode),"package path is not a real directory")
        for child in sorted(folder.iterdir(),key=lambda p:p.name):
            name=prefix+child.name
            info=_no_links(child)
            if stat.S_ISDIR(info.st_mode):
                registry.add(name,True,package=True)
                explicit_dirs.add(name)
                visit(child,name+"/")
            else:
                _require(stat.S_ISREG(info.st_mode),"special installed package file refused")
                registry.add(name,False,package=True)
                files[name]=_file_sha(child,MAX_MEMBER_BYTES)
                _require(len(files)<=MAX_PACKAGE_FILES,"excess installed package files")
        _require(_stamp(before)==_stamp(_no_links(folder)),"package directory changed while reading")
    visit(root,"")
    # Reject unlisted empty subdirectories too: source allowlist is complete.
    expected_dirs={p for name in files for p in (
        "/".join(name.split("/")[:i]) for i in range(1,len(name.split("/")))
    )}
    _require(explicit_dirs==expected_dirs,"unlisted empty installed package directory")
    return _normalize_file_map(files)


def verify_package_tree(root: Path,expected: tuple[tuple[str,str],...]) -> None:
    """Private full package readback; no import/market; no ignored caches."""
    _require(expected==_normalize_file_map(dict(expected)),"noncanonical expected package map")
    actual=_walk_package(root)
    _require(actual==expected,"missing, mutated, or unlisted installed package file")


def _installed_metadata(dist: importlib.metadata.Distribution) -> DistributionMetadataV1:
    listing=dist.files
    _require(listing is not None,"wheel-only installed metadata RECORD required")
    assert listing is not None
    candidates=[p for p in listing if len(p.parts)==2 and p.parts[0].endswith(".dist-info")
                and p.parts[1]=="METADATA"]
    _require(len(candidates)==1,"missing/ambiguous installed METADATA record")
    meta=candidates[0]
    stem=meta.parts[0]
    wheel=[p for p in listing if p.parts==(stem,"WHEEL")]
    _require(len(wheel)==1,"missing/ambiguous installed WHEEL record")
    _relative(meta.as_posix(),package=False)
    _relative(wheel[0].as_posix(),package=False)
    result=_metadata_data(_file_bytes(Path(dist.locate_file(meta)),MAX_METADATA_BYTES),
                          _file_bytes(Path(dist.locate_file(wheel[0])),MAX_METADATA_BYTES))
    names=dist.metadata.get_all("Name",[])
    _require(len(names)==1 and _normalize_name(names[0])==result.name and dist.version==result.version,
             "installed metadata discovery does not agree with actual metadata bytes")
    return result


def capture_declared_tooling_metadata_v1(names: tuple[str,...]) -> tuple[DistributionMetadataV1,...]:
    """Operator freeze helper for an explicit extra-tooling list; does NOT discover/allow extras.

    Metadata-only evidence, no wheel-origin claim. Intended for the trusted
    frozen staging interpreter before building external runtime-lock bytes.
    """
    _require(type(names) is tuple and all(_normalize_name(n)==n for n in names)
             and list(names)==sorted(set(names)) and PACKAGE not in names,
             "tooling names must be explicit, normalized and unique")
    found={}
    for dist in importlib.metadata.distributions():
        declared=dist.metadata.get_all("Name",[])
        if len(declared) != 1:
            continue  # actual complete inventory verifier rejects unidentified metadata
        name=_normalize_name(declared[0])
        if name in names:
            _require(name not in found,"duplicate declared tooling distribution")
            found[name]=_installed_metadata(dist)
    _require(set(found)==set(names),"missing declared tooling distribution")
    return tuple(found[name] for name in names)


def _verify_metadata_inventory(lock: RuntimeSourceLockV1,root: Path) -> str:
    expected={d.name:d for d in (
        lock.host.metadata,*(w.metadata for w in lock.dependencies),*lock.tooling_metadata_only
    )}
    actual={}
    for dist in importlib.metadata.distributions():
        names=dist.metadata.get_all("Name",[])
        _require(len(names)==1,"unidentifiable installed distribution")
        name=_normalize_name(names[0])
        _require(name in expected and name not in actual,"unlisted or duplicate installed distribution")
        metadata=_installed_metadata(dist)
        _require(metadata==expected[name],"installed distribution metadata/version differs")
        if name==PACKAGE:
            actual_root=Path(dist.locate_file(PACKAGE)).absolute()
            _no_links(actual_root)
            _require(os.path.samefile(root,actual_root),"installed metadata points at another package")
        actual[name]=metadata
    _require(set(actual)==set(expected),"missing locked installed distribution")
    return _sha(_canonical([actual[n].record() for n in sorted(actual)]))


def _actual_package_root() -> Path:
    # No resolve() that could silently follow a junction/symlink.
    root=Path(__file__).absolute().parent.parent
    _no_links(root)
    module=sys.modules.get(PACKAGE)
    loaded=getattr(module,"__file__",None)
    namespace=getattr(module,"__path__",None)
    _require(type(loaded) is str and namespace is not None,"actual installed package origin unavailable")
    loaded_path=Path(loaded).absolute()
    _no_links(loaded_path)
    paths=tuple(namespace)
    _require(len(paths)==1,"actual package namespace has multiple roots")
    namespace_root=Path(paths[0]).absolute()
    _no_links(namespace_root)
    _require(os.path.samefile(root,namespace_root)
             and os.path.samefile(root/"__init__.py",loaded_path),
             "actual running MarketWorld import origin differs")
    return root


def _verify_target() -> None:
    machine=platform.machine().lower()
    if machine in ("amd64","x86_64"):
        machine="x86_64"
    actual={"implementation":sys.implementation.name,"version":list(sys.version_info[:3]),
            "system":platform.system(),"machine":machine,"isolated":bool(sys.flags.isolated),
            "dont_write_bytecode":bool(sys.dont_write_bytecode)}
    _require(actual==_target(),"runtime target/isolated no-bytecode mode differs")


def verify_runtime_source_lock_v1(
    lock_bytes: bytes,expected_lock_sha256: str,*,artifacts: RuntimeArtifactsV1,
    expected_artifacts: ExpectedRuntimeArtifactsV1,
) -> RuntimeSourceAdmissionV1:
    """Strict installed runtime check for the future prepared admission.

    No DB/market start. Caller must provide precommitted lock from a trusted
    isolated freeze and retain original source+wheel bytes. Static readback
    cannot certify hostile concurrent writers, dependency payload installation,
    interpreter/OS integrity or code already executed during interpreter startup.
    """
    lock=parse_runtime_source_lock_v1(lock_bytes,expected_lock_sha256)
    _require(type(expected_artifacts) is ExpectedRuntimeArtifactsV1 and lock.expected==expected_artifacts,
             "external source/wheel/artifact commitments differ")
    _verify_target()
    rebuilt=build_runtime_source_lock_v1(artifacts,expected_artifacts,
                                        tooling_metadata_only=lock.tooling_metadata_only)
    _require(rebuilt==lock_bytes,"retained artifact/source/package/metadata lock differs")
    root=_actual_package_root()
    verify_package_tree(root,lock.files)
    inventory=_verify_metadata_inventory(lock,root)
    # Final package readback spots ordinary drift during metadata verification;
    # external immutable provisioning/ACL remains mandatory against races.
    verify_package_tree(root,lock.files)
    return RuntimeSourceAdmissionV1(
        lock.lock_sha256,lock.expected.source_commit,lock.expected.source_tree,
        lock.expected.source_zip_sha256,lock.expected.host_wheel_sha256,
        lock.expected.runtime_hash_lock_sha256,lock.source_package_sha256,
        len(lock.files),len(lock.dependencies),inventory,
    )
