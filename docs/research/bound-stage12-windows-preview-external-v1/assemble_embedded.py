"""Source-only candidate: assemble exact locked wheels into official embeddable CPython.
No market/DB; no pip inside embed. Requires independently approved Python ZIP SHA.
Do not treat this as native qualification until Doctor passes on extracted Windows package.
"""
from __future__ import annotations
import argparse,hashlib,io,json,re,stat,zipfile
from pathlib import Path,PurePosixPath

STAGE_A_SHA="28283a2cf8e4794644bbd335c1b908c98da4d6b7dd7cf714bfe465ad57e8f41d"
MANIFEST_SHA="f3621d58d392dd39ed14d160e4dc5aa6a8050ed27ca76abe9ffb5b6a00e410f0"
RESERVED={"CON","PRN","AUX","NUL",*(f"COM{i}" for i in range(1,10)),*(f"LPT{i}" for i in range(1,10))}
def need(ok:object,label:str)->None:
    if not ok:raise ValueError(label)
def sha(raw:bytes)->str:return hashlib.sha256(raw).hexdigest()
def safe_name(name:str)->tuple[str,...]:
    need(bool(name) and not name.startswith(("/", "\\")) and "\\" not in name,"unsafe archive path")
    parts=tuple(name.rstrip("/").split("/"))
    need(all(p not in ("",".","..") and not p.endswith((" ",".")) and
             not any(c in p for c in ':<>|?*"') and all(ord(c)>=32 for c in p)
             and p.split(".")[0].upper() not in RESERVED for p in parts),"unsafe Windows archive member")
    return parts
def entries(raw:bytes,max_files:int,max_total:int)->dict[str,bytes]:
    need(len(raw)<=max_total,"archive exceeds size bound")
    out={};seen=set();total=0
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        need(len(z.infolist())<=max_files and sum(row.file_size for row in z.infolist())<=max_total,"archive member/expansion bound")
        need(z.testzip() is None,"archive CRC invalid")
        for row in z.infolist():
            parts=safe_name(row.filename);name="/".join(parts);kind=(row.external_attr>>16)&0o170000
            need(kind in (0,stat.S_IFREG,stat.S_IFDIR) and not (row.external_attr&0x400),"special/reparse archive member")
            key=name.casefold()
            if row.is_dir():continue
            need(key not in seen,"duplicate/casefold archive member")
            seen.add(key);total+=row.file_size;need(total<=max_total,"archive expansion exceeds bound")
            out[name]=z.read(row)
    # Reject file/ancestor collisions, including differently cased names.
    keys={n.casefold() for n in out}
    for n in out:
        parts=n.split("/")
        need(not any("/".join(parts[:i]).casefold() in keys for i in range(1,len(parts))),"archive file/ancestor collision")
    return out
def write_tree(root:Path,files:dict[str,bytes])->None:
    root.mkdir()
    for name,data in files.items():
        p=root.joinpath(*safe_name(name));p.parent.mkdir(parents=True,exist_ok=True)
        with p.open("xb") as f:f.write(data)
def verified_bundle(raw:bytes)->dict[str,bytes]:
    need(sha(raw)==STAGE_A_SHA,"exact StageA raw ZIP differs")
    files=entries(raw,100,128*1024*1024)
    m=files["freeze-manifest.json"];need(sha(m)==MANIFEST_SHA,"exact sealed manifest differs")
    records=json.loads(m)["files"]
    need(set(records)==set(files)-{"freeze-manifest.json"},"retained file set differs")
    for name,rec in records.items():
        need(rec=={"bytes":len(files[name]),"sha256":sha(files[name])},"retained member differs")
    return files
def verified_wheels(files:dict[str,bytes])->dict[str,bytes]:
    names=[n for n in files if (n.startswith(("host/","wheelhouse/")) and n.endswith(".whl"))]
    need(len(names)==21 and len([n for n in names if n.startswith("host/")])==1,"exact host/runtime wheel count")
    out={};seen=set()
    for wheel in sorted(names):
        member=entries(files[wheel],10000,128*1024*1024)
        for name,b in member.items():
            # Specific retained package layout inspected: 21 wheels have
            # no .data relocation or .pth; fail rather than guess semantics.
            parts=name.split("/")
            need(not any(p.endswith(".data") for p in parts) and not name.lower().endswith((".pth",".pyc",".pyo"))
                 and "__pycache__" not in parts,"unsupported wheel layout")
            key=name.casefold();need(key not in seen,"cross-wheel casefold collision")
            seen.add(key);out[name]=b
    keys={n.casefold() for n in out}
    for n in out:
        parts=n.split("/")
        need(not any("/".join(parts[:i]).casefold() in keys for i in range(1,len(parts))),"cross-wheel file/ancestor collision")
    return out
def main()->None:
    p=argparse.ArgumentParser()
    p.add_argument("--stage-a-zip",type=Path,required=True)
    p.add_argument("--python-embed-zip",type=Path,required=True)
    p.add_argument("--expected-python-embed-sha256",required=True)
    p.add_argument("--output",type=Path,required=True);x=p.parse_args()
    need(re.fullmatch("[0-9a-f]{64}",x.expected_python_embed_sha256) is not None,"independent official interpreter SHA required")
    raw=x.stage_a_zip.read_bytes();bundle=verified_bundle(raw);site=verified_wheels(bundle)
    py=x.python_embed_zip.read_bytes();need(sha(py)==x.expected_python_embed_sha256,"official interpreter archive differs")
    embed=entries(py,1000,128*1024*1024)
    for n in ("python.exe","python312.dll","python312.zip","python312._pth"):need(n in embed,"unexpected embedded runtime layout")
    # Preserve exact binaries. Replace only explicit embeddable search-path
    # file to exclude external environment/site and add controlled wheels.
    op=dict(embed);op["python312._pth"]=b"python312.zip\r\n.\r\nLib\\site-packages\r\n"
    participant=dict(embed);participant["python312._pth"]=b"python312.zip\r\n.\r\n"
    root=x.output.absolute();root.mkdir()
    (root/"retained-stage-a.zip").write_bytes(raw)
    write_tree(root/"bundle",bundle);write_tree(root/"runtime",op);write_tree(root/"participant-runtime",participant)
    (root/"runtime"/"Lib").mkdir();write_tree(root/"runtime"/"Lib"/"site-packages",site)
    (root/"assembly-provenance.json").write_text(json.dumps({"stage_a_sha256":STAGE_A_SHA,
        "python_embed_sha256":x.expected_python_embed_sha256,"wheel_count":21,"wheel_file_count":len(site),
        "scope":"source assembly only, native Doctor qualification pending"},sort_keys=True),encoding="utf-8")
if __name__=="__main__":main()
