# Windows synthetic transport diagnostic — exact no-market scope

Run [52337142916](https://github.com/111ignore6/marketworld/actions/runs/52337142916), source f357b9b248c9435d605c207f863145eb63516631. Both isolated native jobs passed. ZIP bytes downloaded and SHA/CRC verified.

- Fresh exact frozen B call/wait: 6155 HTTP requests, 6155 connections, sampled peak TIME_WAIT4345, no error, terminal synthetic ready.
- Persistent same 25ms polling, synthetic 6s rotations: 6605 requests, 29 connections, sampled peak TIME_WAIT21, no error.
- Dynamic port range 49152 +16384 on both hosted workers. ~99.53% fewer absolute connections despite more requests, ~99.52% lower sampled TIME_WAIT peak.
- **WinError10048 not reproduced.** Original market run lacked OS TCP counters and private trace was not retained outside operator workspace; do not infer exact cause from synthetic replication. Server deliberately rotated connections every six seconds; actual production BoundedH11 uses a header-acquisition timeout, not six-second absolute connection lifetime. Probe is conservative transport stress, not production equivalence. No market, actual strategy nor participant commitments changed.

Original native failure retained separately: evidence/pr63-integrated-first-actual-red-v1. Both original ZIP hashes are in artifact metadata:
persistent 18066827837 SHA256 9c0478e4838db31f1d66366d40a38ac745eb88765a50ce76f012cec022213d41;
fresh 18065739545 SHA256 c47ac312542552f9fb734753ca3807b6f75d4c862a81562f4c51e1c7be88671b.
