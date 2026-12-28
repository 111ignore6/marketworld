"""External artifact provenance helpers. No MarketWorld import, market, or DB."""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import stat
import zipfile
from email.parser import BytesParser
from pathlib import Path

HEX = re.compile(r"[0-9a-f]{64}\Z")
GIT = re.compile(r"[0-9a-f]{40}\Z")
FORCED = "scenarios/reference-liquidity-halt-v1.json"
MANIFEST_NAME = "freeze-manifest.json"
BUFFER = 1024 * 1024


def require(ok: bool, detail: str) -> None:
    if not ok:
        raise ValueError(detail)


def canonical(value: object) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False).encode("ascii")


def hash_file(path: Path) -> str:
    info = path.lstat()
    require(stat.S_ISREG(info.st_mode) and not path.is_symlink() and not getattr(info, "st_file_attributes", 0) & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0), "artifact is not a real regular file")
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while chunk := handle.read(BUFFER):
            digest.update(chunk)
    after = path.lstat()
    require((info.st_size,info.st_mtime_ns,info.st_ino)==(after.st_size,after.st_mtime_ns,after.st_ino), "artifact changed during read")
    return digest.hexdigest()


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def safe_name(name: str) -> str:
    require(name and not name.startswith("/") and "\\" not in name and ":" not in name, "unsafe relative member")
    parts=name.split("/")
    require(all(p not in ("",".","..") and not p.endswith((" ",".")) for p in parts), "invalid relative path")
    return name


def read_zip_package(path: Path, source: bool) -> dict[str,str]:
    prefix="src/marketworld/" if source else "marketworld/"
    files={}
    folded=set()
    metadata_roots=set()
    with zipfile.ZipFile(path) as archive:
        for item in archive.infolist():
            name=item.filename
            if item.is_dir():
                safe_name(name.rstrip("/"));continue
            safe_name(name)
            mode=(item.external_attr>>16)&0xffff
            require(not stat.S_ISLNK(mode), "archive symlink")
            if name.startswith(prefix):
                relative=safe_name(name[len(prefix):])
            elif source and name==FORCED:
                relative=FORCED
            else:
                if not source:
                    root,sep,remainder=name.partition("/")
                    require(sep and root.endswith(".dist-info"),"unexpected host wheel top-level payload")
                    metadata_roots.add(root)
                    require(remainder in ("METADATA","WHEEL","RECORD","entry_points.txt","top_level.txt")
                            or remainder.startswith(("LICENSE","COPYING","licenses/")),"unexpected host wheel metadata")
                    require(not remainder.casefold().endswith((".py",".pyc",".pyo",".pth",".dll",".so",".pyd",".exe",".bat",".cmd",".ps1",".sh")),"executable host metadata")
                continue
            require(relative.casefold() not in folded, "duplicate package member")
            require(not any(p.casefold()=="__pycache__" or p.casefold().endswith((".pyc",".pyo")) for p in relative.split("/")), "package cache prohibited")
            folded.add(relative.casefold())
            files[relative]=sha(archive.read(item))
    require("__init__.py" in files and FORCED in files and bool(files), "incomplete raw package")
    if not source:require(len(metadata_roots)==1,"host wheel metadata namespace")
    return files


def walk_regular(root: Path, *, ignore_manifest: bool=False) -> dict[str,dict[str,object]]:
    require(root.is_dir() and not root.is_symlink(), "invalid bundle root")
    entries={}
    for path in sorted(root.rglob("*")):
        relative=safe_name(path.relative_to(root).as_posix())
        info=path.lstat()
        require(not path.is_symlink() and not getattr(info,"st_file_attributes",0)&getattr(stat,"FILE_ATTRIBUTE_REPARSE_POINT",0), "bundle link/reparse")
        if path.is_dir():
            continue
        if ignore_manifest and relative==MANIFEST_NAME:
            continue
        require(relative not in entries and relative.casefold() not in {n.casefold() for n in entries}, "duplicate casefolded bundle member")
        entries[relative]={"sha256":hash_file(path),"bytes":info.st_size}
    return entries


def write_build_lock(wheelhouse: Path, target: Path) -> None:
    """Capture one no-market builder graph before offline builder installation."""
    wheels=sorted(wheelhouse.iterdir())
    require(bool(wheels) and all(p.is_file() and p.suffix==".whl" for p in wheels), "builder wheelhouse incomplete")
    lines={}
    for path in wheels:
        with zipfile.ZipFile(path) as archive:
            require(archive.testzip() is None,"builder wheel CRC")
            metadata=[n for n in archive.namelist() if len(n.split("/"))==2 and n.endswith(".dist-info/METADATA")]
            require(len(metadata)==1,"builder wheel metadata ambiguous")
            meta=BytesParser().parsebytes(archive.read(metadata[0]))
        name=re.sub(r"[-_.]+","-",meta["Name"]).lower()
        version=meta["Version"]
        require(re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*",name) is not None and re.fullmatch(r"[A-Za-z0-9.!+_-]{1,128}",version) is not None and name not in lines,"builder wheel identity invalid")
        lines[name]=(f"{name}=={version} --hash=sha256:{hash_file(path)}")
    target.write_bytes(("\n".join(lines[n] for n in sorted(lines))+"\n").encode("ascii"))


def exact_artifacts(bundle: Path, commit: str, tree: str, expected_lock: str) -> dict[str,str]:
    require(GIT.fullmatch(commit) is not None and GIT.fullmatch(tree) is not None and HEX.fullmatch(expected_lock) is not None, "external source identifiers invalid")
    host=list((bundle/"host").glob("*.whl"))
    require(len(host)==1,"exactly one host wheel required")
    runtime_lock=bundle/"runtime-win-cp312-hashes.txt"
    require(hash_file(runtime_lock)==expected_lock,"runtime binary lock SHA mismatch")
    return {"source_commit":commit,"source_tree":tree,"source_zip_sha256":hash_file(bundle/"source.zip"),
            "host_wheel_sha256":hash_file(host[0]),"runtime_hash_lock_sha256":hash_file(runtime_lock)}


def preinstall(bundle: Path) -> dict[str,str]:
    host=list((bundle/"host").glob("*.whl"));require(len(host)==1,"host wheel count")
    source=read_zip_package(bundle/"source.zip",True)
    require(source==read_zip_package(host[0],False),"raw source/host wheel package mismatch before install")
    return source


def preimport(bundle: Path, package_root: Path) -> dict[str,object]:
    """Independent raw source/wheel/installed byte check before package import.

    Source-lock module performs additional strict path/layout/bounds/metadata
    validation after import. This is not a hostile-interpreter attestation.
    """
    host=list((bundle/"host").glob("*.whl"))
    require(len(host)==1, "host wheel count")
    source=preinstall(bundle)
    require(not any(p.name.casefold()=="__pycache__" for p in package_root.rglob("*")),"installed package cache directory")
    actual={name:str(rec["sha256"]) for name,rec in walk_regular(package_root).items()}
    require(all(not any(p.casefold()=="__pycache__" or p.casefold().endswith((".pyc",".pyo")) for p in n.split("/")) for n in actual),"installed package cache")
    require(source==actual,"raw source/wheel/installed package path/hash mismatch")
    return {"all_raw_package_files_equal":True,"package_files_checked":len(source),
            "package_sha256":sha(canonical(source))}


def seal_bundle(bundle: Path) -> str:
    manifest=bundle/MANIFEST_NAME
    require(not manifest.exists(),"bundle already sealed")
    body={"schema":"marketworld-native-bound-retained-artifact-bundle-v1","files":walk_regular(bundle)}
    raw=canonical(body)
    manifest.write_bytes(raw)
    return sha(raw)


def verify_bundle(bundle: Path, expected: str) -> dict:
    require(HEX.fullmatch(expected) is not None,"missing independent expected bundle commitment")
    raw=(bundle/MANIFEST_NAME).read_bytes()
    require(sha(raw)==expected,"bundle manifest SHA mismatch")
    obj=json.loads(raw)
    require(canonical(obj)==raw and set(obj)=={"schema","files"} and obj["schema"]=="marketworld-native-bound-retained-artifact-bundle-v1","manifest not canonical or invalid schema")
    require(walk_regular(bundle,ignore_manifest=True)==obj["files"],"retained bundle byte/path mismatch")
    return obj


def main() -> None:
    p=argparse.ArgumentParser();sub=p.add_subparsers(dest="action",required=True)
    a=sub.add_parser("build-lock");a.add_argument("wheelhouse",type=Path);a.add_argument("output",type=Path)
    a=sub.add_parser("expected");a.add_argument("bundle",type=Path);a.add_argument("source_commit");a.add_argument("source_tree");a.add_argument("runtime_lock_sha")
    a=sub.add_parser("preinstall");a.add_argument("bundle",type=Path)
    a=sub.add_parser("preimport");a.add_argument("bundle",type=Path);a.add_argument("package_root",type=Path);a.add_argument("output",type=Path)
    a=sub.add_parser("seal");a.add_argument("bundle",type=Path)
    a=sub.add_parser("verify");a.add_argument("bundle",type=Path);a.add_argument("expected_manifest_sha")
    x=p.parse_args()
    if x.action=="build-lock":write_build_lock(x.wheelhouse,x.output)
    elif x.action=="expected":
        output=x.bundle/"expected-artifacts.json";require(not output.exists(),"artifact expectation already frozen")
        output.write_bytes(canonical(exact_artifacts(x.bundle,x.source_commit,x.source_tree,x.runtime_lock_sha)))
    elif x.action=="preinstall":print(json.dumps({"preinstall_package_files":len(preinstall(x.bundle))},sort_keys=True))
    elif x.action=="preimport":
        result=preimport(x.bundle,x.package_root);x.output.write_bytes(canonical(result));print(json.dumps(result,sort_keys=True))
    elif x.action=="seal":print(seal_bundle(x.bundle))
    else:print(json.dumps({"bundle_verified":True,"members":len(verify_bundle(x.bundle,x.expected_manifest_sha)["files"])},sort_keys=True))


if __name__=="__main__":
    main()
