# Linux process-crash persistence diagnostic (fictional roster)

Actual disposable filesystem result, **not Windows or real blind study
qualification**. Exact combined source
`3c957954f161088ff759214ed07c674510b982af`, census source SHA256
`834c79a7054640f57c451070564c0f20a751addc22f0b1e0b5fa4330670413a2`,
existing fictional typed roster fixture SHA256
`60702b7470de2c6ce2b667aeac0308bd64b71fee0aae70837250833500508026`.
Driver SHA256 `02ac9db47ab45ca6bdedd1864b3bc00d3244ab5c24530e9bfa58999276814ae3`, actual local cloud Linux/Python
3.12.16. One run, actual exit0, about 2.0s. See `safe-result.json`.

Earlier source fixture only emulated persistence by replacing snapshot/write
methods with in-memory values. This diagnostic calls the original
`BlindCohortJournalV1.reserve_attempt()`, `_append()`, `snapshot()`,
`claim_host_entry()`, `seal()`, `_records()` and real `_exclusive()`.
Only the production constructor is bypassed (it intentionally requires actual
global burn reservations and typed private study inputs); the exact existing
published fictional typed roster setup is executed until just before its pure
replay tests, using fictional burn receipt digests. No actual seed generation,
nominal model, market, participant, admission, database, global burn
reservation or user machine. Only one disposable /tmp directory, removed
afterward. No source mutation.

Each of two OS-process races has two children independently entering the actual
method and arriving at the actual exclusive write call. A test wrapper
synchronizes them just before calling the real original writer unchanged. The
original writer opens `xb`, writes, flushes, calls actual file `os.fsync()` and
closes; the winning child self-SIGKILLs immediately after that function returns,
before the outer method can acknowledge. The other child attempting the exact
same filename receives actual `FileExistsError` (exit74). No synthetic file,
fake return, pretended fsync, or simulated in-memory snapshot. The only hook is
the scheduling/crash boundary, not an alternate writer.

Observed:
- Actual prelaunch reservation race: both reached the original write call;
  child exit statuses -9 / 74; exact retained event 1285 bytes
  SHA256 `125c58bbff21a331a0ce5bfb956ad524807a7b25c083ac9eca4279b1ece0d5f5`. Original
  stale external zero-head rejected; actual replay after explicitly assigning
  retained event digest as **fictional fixture external anchor** shows exactly
  one reserved attempt, zero launches.
- Actual one-use host claim race: both reached write; statuses -9 / 74; exact
  retained claim 461 bytes SHA256
  `8dd7ea970c2af070ad4d48ad1ead863ce4ecf8782b9a164a9263e429917c602d`. Actual claim binds
  exact fictional attempt, anchor, intended root and winning native process
  PID. Fresh third process with unmodified writer denied FileExistsError;
  no new output/launch.
- Stale external head at host claim rejected, same-arm and sibling reservation
  rejected while outstanding, seal/reveal rejected; actual event/claim bytes
  remain identical and no extra records appear. The disposable fixture was
  removed successfully.

Failure handling demonstrated only while the Linux kernel/filesystem remains
alive across abrupt child-process death. Source writer syncs **file** but not
parent directory metadata, so this evidence does not establish directory-entry
persistence across machine/OS/power failure (nor prove such a crash loses it).
A claim could be lost if filesystem metadata were not durable before a machine
crash; actual external durable head/claim witness or platform-specific
directory/write-through durability must be qualified separately. Also does not
establish malicious-operator resistance, ACL, cross-user/Windows behavior, LPAC,
egress, global material burn or real external custody. No source change or
launch authorization; no real hidden study starts. Preserve the prior actual
native RED and all earlier scope limits.
