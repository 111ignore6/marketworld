"""Specific pure runtime-admission counterexamples; no DB or market.

Pass optional exact previously preserved package/map/hash-lock paths for
read-only 277-file comparison, never pretend this is the new frozen build.
"""
from __future__ import annotations

import hashlib
import io
import json
import stat
import sys
import warnings
import zipfile
from dataclasses import asdict,replace
from pathlib import Path

from marketworld.scenarios.runtime_source_lock_v1 import (
    DistributionMetadataV1, ExpectedRuntimeArtifactsV1, RuntimeArtifactsV1,
    RuntimeSourceLockV1, WheelIdentityV1, _canonical, _metadata_data,
    _normalize_file_map, _package_archive_map, _parse_requirements, _zip_entries, _host_wheel_layout,
    parse_runtime_source_lock_v1, verify_package_tree, verify_runtime_source_lock_v1,
)

def sha(x):
    return hashlib.sha256(x).hexdigest()

def deny(fn):
    try:
        fn()
    except (ValueError,OSError,TypeError):
        return True
    raise AssertionError("runtime tamper accepted")

def zip_bytes(entries):
    raw=io.BytesIO()
    with warnings.catch_warnings():
        warnings.simplefilter("ignore",UserWarning)
        with zipfile.ZipFile(raw,"w") as archive:
            for name,data in entries:
                archive.writestr(name,data)
    return raw.getvalue()

def entries_check(entries,source=True):
    with zipfile.ZipFile(io.BytesIO(zip_bytes(entries))) as z:
        return _package_archive_map(z,_zip_entries(z),source=source)

raw_source=[
    ("src/marketworld/__init__.py",b"x=1\n"),
    ("src/marketworld/model.py",b"def model():\n    return 3\n"),
    ("src/marketworld/control/terminal.js",b"const value=3;\n"),
    ("scenarios/reference-liquidity-halt-v1.json",b"{}"),
]
raw_wheel=[
    ("marketworld/__init__.py",b"x=1\n"),
    ("marketworld/model.py",b"def model():\n    return 3\n"),
    ("marketworld/control/terminal.js",b"const value=3;\n"),
    ("marketworld/scenarios/reference-liquidity-halt-v1.json",b"{}"),
]
source_map=entries_check(raw_source)
wheel_map=entries_check(raw_wheel,False)
assert source_map==wheel_map
assert entries_check([*raw_source[:1],(raw_source[1][0],raw_source[1][1].replace(b"\n",b"\r\n")),*raw_source[2:]])!=wheel_map
assert entries_check([r for r in raw_wheel if not r[0].endswith(".js")],False)!=source_map
assert entries_check([*raw_wheel,("marketworld/unlisted.py",b"evil=1\n")],False)!=source_map
symlink=zipfile.ZipInfo("src/marketworld/link.py")
symlink.create_system=3
symlink.external_attr=(stat.S_IFLNK|0o777)<<16
bad_archive={
    "path_traversal":("src/marketworld/x/../evil.py",b"x"),
    "absolute_path":("/src/marketworld/evil.py",b"x"),
    "windows_ads":("src/marketworld/x.py:ads",b"x"),
    "backslash":("src/marketworld/x\\evil.py",b"x"),
    "case_ancestor_alias":("src/MARKETWORLD/unlisted.py",b"x"),
    "exact_duplicate":raw_source[1],
    "package_bytecode":("src/marketworld/__pycache__/model.cpython-312.pyc",b"x"),
    "cache_empty_directory":("src/marketworld/__pycache__/",b""),
    "reserved_device_name":("src/marketworld/CON.py",b"x"),
    "symlink_archive_member":(symlink,b"model.py"),
    "forced_fixture_duplicate":("src/marketworld/scenarios/reference-liquidity-halt-v1.json",b"{}"),
}
negative={}
for name,entry in bad_archive.items():
    negative[name]=deny(lambda item=entry:entries_check([*raw_source,item]))
negative["case_file_collision"]=deny(lambda:entries_check(
    [*raw_source,("src/marketworld/control/TERMINAL.js",b"x")]))
negative["implicit_directory_case_collision"]=deny(lambda:entries_check(
    [*raw_source,("src/marketworld/Control/more.py",b"x")]))
negative["file_directory_collision"]=deny(lambda:entries_check(
    [*raw_source,("src/marketworld/model.py/extra.py",b"x")]))
source_metadata=b"Metadata-Version: 2.1\nName: marketworld\nVersion: 0.1.0\n\n"
dep_metadata=b"Metadata-Version: 2.1\nName: fastapi\nVersion: 0.169.1\n\n"
wheel_metadata=b"Wheel-Version: 1.0\nRoot-Is-Purelib: true\nTag: py3-none-any\n\n"
host_entries=[*raw_wheel,("marketworld-0.1.0.dist-info/METADATA",source_metadata),
              ("marketworld-0.1.0.dist-info/WHEEL",wheel_metadata),
              ("marketworld-0.1.0.dist-info/RECORD",b"")]
def layout_check(entries):
    with zipfile.ZipFile(io.BytesIO(zip_bytes(entries))) as z:
        _host_wheel_layout(_zip_entries(z))
layout_check(host_entries)
negative["host_extra_pth"]=deny(lambda:layout_check([*host_entries,("bootstrap.pth",b"import evil")]))
negative["host_extra_module"]=deny(lambda:layout_check([*host_entries,("spy.py",b"x")]))
negative["host_data_script"]=deny(lambda:layout_check([*host_entries,("marketworld-0.1.0.data/scripts/sneaky",b"x")]))
host=WheelIdentityV1("marketworld-0.1.0-py3-none-any.whl","b"*64,
    _metadata_data(source_metadata,wheel_metadata))
dep=WheelIdentityV1("fastapi-0.169.1-py3-none-any.whl","c"*64,
    _metadata_data(dep_metadata,wheel_metadata))
assert dep.metadata!=_metadata_data(dep_metadata.replace(b"0.169.1",b"0.170.0"),wheel_metadata)
assert dep.metadata!=_metadata_data(dep_metadata.replace(b"\n\n",b"\nRequires-Dist: unexpected\n\n"),wheel_metadata)
expected=ExpectedRuntimeArtifactsV1("1"*40,"2"*40,"a"*64,host.sha256,"d"*64)
lock=RuntimeSourceLockV1(expected,source_map,host,(dep,),())
raw=_canonical(lock.record())
assert parse_runtime_source_lock_v1(raw,sha(raw))==lock
# Raw externally expected lock digest is separate from canonical artifact values.
negative["wrong_lock_digest"]=deny(lambda:parse_runtime_source_lock_v1(raw,"0"*64))
negative["duplicate_json_key"]=deny(lambda:parse_runtime_source_lock_v1(
    raw.replace(b'"version":',b'"version":"forged","version":',1),
    sha(raw.replace(b'"version":',b'"version":"forged","version":',1))))
negative["noncanonical_bytes"]=deny(lambda:parse_runtime_source_lock_v1(raw+b"\n",sha(raw+b"\n")))
for name,mutator in [
 ("package_hash_mismatch",lambda r:r.update(source_package_sha256="0"*64)),
 ("target_drift",lambda r:r["target"].update(version=[3,12,11])),
 ("extra_schema_field",lambda r:r.update(unexpected=True)),
 ("dependency_name_duplicate",lambda r:r["runtime_wheels"].append(r["runtime_wheels"][0])),
]:
    record=lock.record()
    mutator(record)
    bad=_canonical(record)
    negative[name]=deny(lambda b=bad:parse_runtime_source_lock_v1(b,sha(b)))
negative["wrong_expected_artifacts_before_target"]=deny(lambda:verify_runtime_source_lock_v1(
    raw,sha(raw),artifacts=RuntimeArtifactsV1(*(Path("never-open") for _ in range(4))),
    expected_artifacts=replace(expected,host_wheel_sha256="0"*64)))
sample_lock=b"fastapi==0.169.1 --hash=sha256:"+b"c"*64+b"\n"
assert _parse_requirements(sample_lock)=={"fastapi":("0.169.1","c"*64)}
negative["duplicate_wheel_requirement"]=deny(lambda:_parse_requirements(sample_lock+sample_lock))
negative["wheel_requirement_option"]=deny(lambda:_parse_requirements(b"--find-links https://bad.invalid\n"+sample_lock))
negative["dependency_hash_lock_crlf"]=deny(lambda:_parse_requirements(sample_lock.replace(b"\n",b"\r\n")))
negative["dependency_hash_lock_non_lf_separator"]=deny(lambda:_parse_requirements(sample_lock[:-1]+b"\x0b"+sample_lock))

previous=None
if len(sys.argv)==4:
    # Exact authorized prior source/package fixture, no new files or runtime built.
    root,map_path,requirements=map(Path,sys.argv[1:])
    previous_map_raw=map_path.read_bytes()
    previous_lock_raw=requirements.read_bytes()
    assert sha(previous_map_raw)=="fc3681704a4f356b8e675208b26ea6402c5b6dc53e01d96edd1a703ec4017027"
    assert sha(previous_lock_raw)=="54889ddff7bdfe8f2d4801b83bae2ecbf668ce87c690d45116bdc3577533783c"
    previous_map=_normalize_file_map(json.loads(previous_map_raw))
    verify_package_tree(root,previous_map)
    locked=_parse_requirements(previous_lock_raw)
    assert len(previous_map)==277 and len(locked)==19 and locked["fastapi"][0]=="0.169.1"
    wrong=dict(previous_map);wrong["api/admission.py"]="0"*64
    negative["actual_readback_mutated_expected_hash"]=deny(lambda:verify_package_tree(root,_normalize_file_map(wrong)))
    omitted=dict(previous_map);omitted.pop("api/admission.py")
    negative["actual_readback_unlisted_module"]=deny(lambda:verify_package_tree(root,_normalize_file_map(omitted)))
    extra=dict(previous_map);extra["missing_probe.py"]="0"*64
    negative["actual_readback_missing_expected_file"]=deny(lambda:verify_package_tree(root,_normalize_file_map(extra)))
    previous={"source_map_sha256":sha(previous_map_raw),"actual_prior_package_files_verified":len(previous_map),
              "exact_previous_binary_requirements_sha256":sha(previous_lock_raw),"locked_dependency_count":len(locked),
              "fastapi":locked["fastapi"][0],"not_new_stage4_runtime_lock":True}

print(json.dumps({"synthetic_zip_source_wheel_equality":True,"crlf_and_resource_and_unlisted_file_map_drift_detected":True,
    "installed_metadata_same_version_changed_raw_bytes_distinguishable":True,
    "negative_gates":sorted(negative),"previous_exact_readonly_package":previous,
    "actual_new_runtime_target_or_artifact_admission":False,"market_or_database":False},sort_keys=True,indent=2))
