# Exact PR46 product loop compatibility native qualification

Source 074e0469c0f4f82d98f86d6c0654502b08e87aba (tree a3a62cbdc868e3ca012c16a6ee48825de85f65d5), run 52281880336. Both Windows x64 and Ubuntu x64 passed installed actual 20 issuers/100 backgrounds, continuous 120-day prehistory + 180 decisions, terminal ACK. PR45 default installed Linux uvloop incompatibility was real; this child explicitly uses asyncio for the product listener only. No change to legacy listener.

Exact raw GitHub artifact ZIPs (downloaded and checked SHA256 from API listing + ZIP CRC):
- Windows 18044576715: c17ddd5d472dde738cdfcc028be92b93dbbd20aba47e26a5a60515f287932979
- Ubuntu 18044473270: 8ecd0f28de83aee4a8fc079513076a5e5dbc4585b4b51dee4bd20ae7787f7785

Both contain 180 HTTP entrant trace entries, 360 journal rows, actual independently audited 60,788 durable actions, 11,187 trades, 61,253 sealed sequence, database 3,510,272 bytes, identical semantic ordered actions/trades digest f8b728e030e42a95fca50c1ea1deb773f9ac21163e9bc8492c0e77cd98859a23, public projection digest 2684e5077e7869d7c92de84f4ab8ba119d12ed017ca1853852bbb40ea9b08d20 and terminal state fingerprint. Raw chain heads differ intentionally with random registration; each verified in its run. Windows 109.19s, p95 546.43ms/p99 615.88ms; Ubuntu 85.33s, p95 407.90ms/p99 453.21ms. These are accelerated deterministic engineering rehearsals, not genuine LLM, real-hour, held-out, ranking or OS-isolation proof. Both final actual cash/equity unchanged 100,000,000 minor units, no forced liquidation, rank false. Retained ZIPs are the original sanitized artifact, not recompressed.
