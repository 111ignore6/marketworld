"""Narrow Windows stat semantics diagnostic; no MarketWorld market/DB/import."""
from __future__ import annotations
import ctypes
import hashlib
import importlib.util
import json
import msvcrt
import os
import platform
import stat
import subprocess
import sys
from ctypes import wintypes
from pathlib import Path

FIELDS=("st_dev","st_ino","st_mode","st_size","st_mtime_ns","st_ctime_ns","st_birthtime_ns","st_atime_ns","st_nlink","st_file_attributes","st_reparse_tag")
STAMP=("st_dev","st_ino","st_mode","st_size","st_mtime_ns","st_ctime_ns")
FLAGS=os.O_RDONLY|getattr(os,"O_BINARY",0)|getattr(os,"O_NOFOLLOW",0)

class BY_HANDLE_FILE_INFORMATION(ctypes.Structure):
    _fields_=[("dwFileAttributes",wintypes.DWORD),("ftCreationTime",wintypes.FILETIME),
              ("ftLastAccessTime",wintypes.FILETIME),("ftLastWriteTime",wintypes.FILETIME),
              ("dwVolumeSerialNumber",wintypes.DWORD),("nFileSizeHigh",wintypes.DWORD),
              ("nFileSizeLow",wintypes.DWORD),("nNumberOfLinks",wintypes.DWORD),
              ("nFileIndexHigh",wintypes.DWORD),("nFileIndexLow",wintypes.DWORD)]

get_info=ctypes.WinDLL("kernel32",use_last_error=True).GetFileInformationByHandle
get_info.argtypes=[wintypes.HANDLE,ctypes.POINTER(BY_HANDLE_FILE_INFORMATION)]
get_info.restype=wintypes.BOOL

def info(fd):
    result=BY_HANDLE_FILE_INFORMATION()
    if not get_info(wintypes.HANDLE(msvcrt.get_osfhandle(fd)),ctypes.byref(result)):
        raise ctypes.WinError(ctypes.get_last_error())
    return {"volume_serial":result.dwVolumeSerialNumber,
            "file_index":result.nFileIndexHigh<<32|result.nFileIndexLow,
            "size":result.nFileSizeHigh<<32|result.nFileSizeLow,
            "attributes":result.dwFileAttributes,
            "last_write_100ns":result.ftLastWriteTime.dwHighDateTime<<32|result.ftLastWriteTime.dwLowDateTime,
            "creation_100ns":result.ftCreationTime.dwHighDateTime<<32|result.ftCreationTime.dwLowDateTime}

def fields(s):return {k:getattr(s,k,None) for k in FIELDS}
def stamp(s):return {k:getattr(s,k) for k in STAMP}
def difference(a,b):return {k:[a[k],b[k]] for k in STAMP if a[k]!=b[k]}
def sha(b):return hashlib.sha256(b).hexdigest()

def inspect(path,module):
    before=path.lstat();nofollow=os.stat(path,follow_symlinks=False)
    fd=os.open(path,FLAGS)
    try:
        fst0=os.fstat(fd);id0=info(fd)
        with os.fdopen(fd,"rb",closefd=False) as stream:raw=stream.read()
        fst1=os.fstat(fd);id1=info(fd)
        after=path.lstat();after_nofollow=os.stat(path,follow_symlinks=False)
        other=os.open(path,FLAGS)
        try:id_path_reopened=info(other)
        finally:os.close(other)
    finally:os.close(fd)
    second=path.read_bytes()
    try:
        with module._regular(path,module.MAX_ARTIFACT_BYTES) as handle:handle.read(1)
        actual_gate={"accepted":True}
    except Exception as exc:actual_gate={"accepted":False,"error_type":type(exc).__name__,"error":str(exc)}
    return {"lstat_before":fields(before),"stat_nofollow_before":fields(nofollow),
            "fstat_before":fields(fst0),"fstat_after":fields(fst1),
            "lstat_after":fields(after),"stat_nofollow_after":fields(after_nofollow),
            "path_fd_stamp_differences":difference(stamp(before),stamp(fst0)),
            "nofollower_fd_stamp_differences":difference(stamp(nofollow),stamp(fst0)),
            "same_handle_stamp_stable":stamp(fst0)==stamp(fst1),"path_stamp_stable":stamp(before)==stamp(after),
            "native_handle_before":id0,"native_handle_after":id1,"native_reopened_path":id_path_reopened,
            "native_ids_same":(id0["volume_serial"],id0["file_index"])==(id1["volume_serial"],id1["file_index"])==(id_path_reopened["volume_serial"],id_path_reopened["file_index"]),
            "sha256":sha(raw),"second_content_sha256":sha(second),"content_stable":raw==second,
            "actual_strict_gate":actual_gate}

def denial(module,path):
    try:module._no_links(path);return {"refused":False}
    except Exception as exc:return {"refused":True,"error_type":type(exc).__name__,"error":str(exc)}

def mutation(root):
    path=root/"mutation.txt";path.write_bytes(b"before")
    fd=os.open(path,FLAGS)
    try:
        fd0=os.fstat(fd);id0=info(fd);data0=path.read_bytes()
        replacement=root/"replacement.txt";replacement.write_bytes(b"after!")
        try:
            os.replace(replacement,path)
            other=os.open(path,FLAGS)
            try:id_new=info(other)
            finally:os.close(other)
            result={"replacement_permitted":True,"old_handle_identity":id0,"new_path_identity":id_new,
                    "native_file_id_changed":(id0["volume_serial"],id0["file_index"])!=(id_new["volume_serial"],id_new["file_index"]),
                    "path_content_changed":sha(path.read_bytes())!=sha(data0),
                    "old_handle_stamp_after":stamp(os.fstat(fd))}
        except OSError as exc:
            result={"replacement_permitted":False,"error_type":type(exc).__name__,"winerror":getattr(exc,"winerror",None)}
    finally:os.close(fd)
    return result

def main():
    assert platform.system()=="Windows" and sys.version_info[:3]==(3,12,10)
    source=Path(sys.argv[1]);module_path=Path(sys.argv[2]);root=Path(sys.argv[3]);out=Path(sys.argv[4])
    module_bytes=module_path.read_bytes()
    spec=importlib.util.spec_from_file_location("exact_lock_module_probe",module_path)
    assert spec is not None and spec.loader is not None
    module=importlib.util.module_from_spec(spec);sys.modules[spec.name]=module;spec.loader.exec_module(module)
    root.mkdir()
    simple=root/"simple.txt";simple.write_bytes(b"stable native stat fixture\n")
    symlink=root/"link.txt";junction=root/"junction";target=root/"target";target.mkdir();(target/"child.txt").write_bytes(b"child")
    try:
        os.symlink(simple,symlink)
        symlink_result={"created":True,"attributes":fields(symlink.lstat()),"guard":denial(module,symlink)}
    except OSError as exc:symlink_result={"created":False,"error_type":type(exc).__name__,"winerror":getattr(exc,"winerror",None)}
    # Disposable junction inside diagnostic root; no target contents modified.
    j=subprocess.run(["cmd","/c","mklink","/J",str(junction),str(target)],capture_output=True,timeout=10)
    if j.returncode==0:
        junction_result={"created":True,"attributes":fields(junction.lstat()),"guard":denial(module,junction),"nested_guard":denial(module,junction/"child.txt")}
        os.rmdir(junction)
    else:junction_result={"created":False,"exit_code":j.returncode}
    result={"scope":"native no-market stat semantics diagnostic only","platform":platform.platform(),"python":sys.version,"source_lock_module_sha256":sha(module_bytes),"open_flags":FLAGS,
            "source_zip":inspect(source,module),"simple_file":inspect(simple,module),
            "symlink":symlink_result,"junction":junction_result,"path_replacement":mutation(root)}
    out.write_text(json.dumps(result,indent=2,sort_keys=True)+"\n",encoding="utf8")
    print(json.dumps(result,sort_keys=True))

if __name__=="__main__":main()
