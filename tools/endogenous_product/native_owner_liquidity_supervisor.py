"""Use the delivered original native Windows Job supervisor for one offline diagnostic.

No market host is started; the original owner root is read-only. The existing
1 GiB tree RSS / primary workspace / DB sample cap and time-limit apply only
to this separate bridge+evaluator process tree, never to primary deadlines.
"""
from __future__ import annotations

import json
from pathlib import Path
import runpy
import sys


def main():
    bridge, runner_file, session, logs, report, pre, act, diag, freeze_sha = sys.argv[1:]
    original = runpy.run_path(bridge)["original_runner"](Path(runner_file))
    h = original.launch_helpers()
    life = h._helper(original.HERE/"prior_native_driver.py",h.LIFECYCLE_HELPER_SHA,"_mw_liquidity_native_lifecycle")
    life._native_target()
    if life.LIMIT_BYTES != h.GIB:
        raise ValueError("native resource cap differs")
    root=Path(session)
    argv=[sys.executable,"-I","-B","-X","utf8",bridge,"diagnose-liquidity",
          "--product-runner",runner_file,"--session",session,"--precommit-sha256",pre,
          "--activation-sha256",act,"--diagnostic-root",diag,"--diagnostic-precommit-sha256",freeze_sha]
    result=original.owner_child(h,life,argv,root,Path(logs),"liquidity",1850,lambda:False)
    with Path(report).open("xb") as f:
        f.write(json.dumps(result,sort_keys=True,separators=(",",":"),allow_nan=False).encode())
    return 0 if result["failure"] is None and result["actual_process_exit_code"]==0 else 1


if __name__=="__main__":
    raise SystemExit(main())
