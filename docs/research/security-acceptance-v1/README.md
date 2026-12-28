# Security acceptance: research-only director transport

Parent is exact PR41 0e2215f65a596ce6aa812deeca306de55c6354da. Stable production paths are unchanged. This is a local API admission and bounded connection experiment, not a sandbox.

- Original PR41 kept two incomplete-header handlers alive after 2.3 seconds. A separate local experiment closes the sockets deliberately; cleanup emitted BrokenPipeError. The new server bounds concurrency to eight handlers, sets 2 s socket inactivity timeout before parsing and 6 s total connection lifetime checked every accept/poll cycle. Excess connections are closed, not parsed; expected disconnects are not application failures. This cap does not guarantee service availability against sustained saturation or arbitrary local code.
- Authorization requires one ASCII bearer field. POST rejects duplicate Content-Length, Transfer-Encoding and oversized body, duplicate JSON fields; the existing decision/event scope, exact retry and CAS semantics remain intact.
- The Linux pre-final patch actually ran 20 companies /100 background actors /8 windows. Participant's private synthetic rumor is not in public view. Unauthorized operator/entrant capability use is rejected. One accepted marketable order and identical retry commit one action; stale, altered, foreign order and malformed submissions fail closed. Read-only recovery passed. Journal copy tampering rejected; rebuilding a whole altered journal yields an internally valid chain but a different independently held original commitment.
- A minimal-environment same-user child reads and writes a fabricated operator sentinel. This is deliberately a *negative isolation proof*. No real credentials or private operator files tested. The existing trusted local simulator is not disabled. Contest entrants should connect only via scoped HTTP and be hosted on separate OS principal/VM/hardware with private operator storage, restrictive host ACL/network policy and independently held manifest/head commitments. Local loopback is not a remote secure deployment; any relay must terminate mutually trusted transport and restrict operator routes. No Windows account ACL/VM sandbox claim.
- Existing Linux suite: 42 selected actual scope/control/artifact/lock/HTTP tests passed. Native workflow separately tests this final source, raw safe result only (no tokens or journals). Crossing two existing HTTP bridge credentials must fail.

Run after installing dependencies:
`python -B tools/director_information/security_acceptance.py <new-disposable-output-dir>`

No official scoring, no external paid model, no change to prior branches. Actual full market integration/hostile entrant isolation/remote load/restart still unverified. 
