# Nominal final demand + authorized physical shock (isolated generator candidate)

This docs-only branch builds on exact previously qualified nominal-demand research source (8af7f3d19ab0a2c9de178ee102d801c8530e586d; archive SHA256 6d39d6b0d41a3cfceb087b1eaf765535ae3d9bb27435c8dea76244722a89aae0). It does not change runtime/default, product, legacy world IDs, or competition policy. Explicit new profile economic-network-accounting-v2-nominal-physical-v1-research only normal fixed schedule, dynamic asks + nominal demand, optional typed PhysicalShock validated under existing constraints. Old nominal/physical combined path remains rejected. New private ledger header binds exact shock or null; verifier accepts trusted expected shock and independently replays, exact ledger bytes, rejects wrong expected shock and tamper. New projection distinct exact type; old writers reject. Prior compatibility caveat: legacy nominal writer opens exclusive file before checking exact type, leaving empty file on reject; observed and retained below, no legacy change.

Independent nominal willingness reconstruction incorporates committed shock demand rate before multiplying by genesis ask, not assuming stock price target. Separate independent capacity check uses committed capacity multiplier and each firm's prior reconciled closing stock as next opening stock; independent service rate schedule uses committed shock target/date; actual paid quantities, settlement, finite cash, service payment and production independently reconciled by prior accounting audit. Existing one-pass wallet allocation and stylized unit elasticity unchanged. No general service schedule, stochastic schedule, supplier substitution or market default change.

## Evidence, generator-only
Exact source network_world.py SHA256 be87ac7eb337a8ca474348d7f96ee22da8701f4f506896b6749158eb54581021; network_accounting.py unchanged exact prior nominee SHA256 6e04f8e6dec8aa5b1bfd1aea852325ccb24e36cf136c2b27ac3295ef6ba1c0f5; incremental.diff a3ea19b1d87df19b5e9d036eb2c12756352e753fc19c56d1fba807ab535a2df6; fixture.py 02e2dcde7a970659305e6d1667c20f8d342a87b8f514a812f7ce73f6cbb1ee86.

Fixture seed47183, five firms, 120 history +30 days,6 windows/day, consumer industry physical cap6000/demand7500/service13000, accepted-after4/effective5/release5 window0/duration4. Same prior ledger days125 and public windows30, exact old nominal baseline truth/history/trading. Both conserved730649370 minor. Baseline/shock final paid595987674→596462131, production646136→646582, intercompany paid844283219→844989911, service paid264563475→265037844. Not directional evaluation. A shock may take physical effect before announced release by old authorized contract: truth prefix must stop before effective day; public observations can show ordinary lagged disclosures before announcement. This fixture tests simultaneous effective and release day, not delayed disclosure. Exact regenerated ledger and SHA verified; wrong descriptor, changed bytes and corrupted capacity rejected; old writer guards retain no eligibility. 

First fixture failed FileExistsError on new writer because the old nominal writer left zero-byte file after expected rejection. Test-only correction asserts zero-length and removes fixture file after rejection; second run passed all checks. No change candidate source. First output and success trace below are transcribed directly from actual command results, not reruns. No actual stock trading/matching, Windows-native acceptance or formal ranking. No security/plan adapter claim.

```
First generator invocation, exit1:
matched old baseline; prior truth days125/public windows30 exact; event changes truth and public
all monetary conservation [both initial and final 730649370 minor]
Traceback... fixture.py line31 write_nominal_physical_ledger(yes,p)
FileExistsError: [Errno 17] File exists: '/tmp/tmp2qfwcvbr/ledger'
Second invocation, fixture-only correction, exit0:
matched old baseline; prior truth days125/public windows30 exact; event changes truth and public
all monetary conservation [both initial and final 730649370 minor]
legacy guard/writers fail closed; exact committed shock verification, wrong descriptor, tampered bytes/cap rejected
```

Reproduction: obtain exact guarded source packages (ZIP SHA256 637f83f5f9e72c744879b10857609d2690b85973d4ca85e770b325c88d888676), copy only marketworld source to separate environment with compatible native dependencies; overlay these two documented modules and run fixture.py with that environment on PYTHONPATH. Do not overwrite product or use research profile as official trial. patch.py applies incremental source change to exact prior nominal network_world.py; supplied full source authoritative. No raw private ledger, credentials, or hidden market plan included.
