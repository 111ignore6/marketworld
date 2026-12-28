# StageA exact patched native Windows source/runtime freeze: GREEN, no market

[Actual run 52363025494](https://github.com/111ignore6/marketworld/actions/runs/52363025494), workflow head 7a0873ea91ff57ad91bbce481e19abdbb13b335b, host f6158007caf538964c08d5460d023205e730ce3a tree faa3960c25491fb981dc41af1d69197c29ce1cb3. Native actual clean CPython3.12.10 x64 -I -B offline no-pip runtime, 20 exact dependency wheels with hash lock, separate actual offline builder graph 6 wheels, both pip checks clean. Host wheel built once. All 297 raw source/wheel/installed package bytes equal. Installed source gate passed and sealed exact source lock. No exchange, DB, operator private inputs, market or score.

Retained binary bundle [artifact 18076524963](https://github.com/111ignore6/marketworld/actions/runs/52363025494/artifacts/18076524963), 10,995,194 bytes, SHA256 28283a2cf8e4794644bbd335c1b908c98da4d6b7dd7cf714bfe465ad57e8f41d, expires 2027-03-28. Independently retrieved, raw SHA/CRC verified all 38 members; exact SHA and byte lengths of each of 37 manifest-listed members verified, no extras. Host package source ZIP/wheel nested CRC and actual 297 member byte hashes independently compared, including explicitly declared Hatchling forced-include `scenarios/reference-liquidity-halt-v1.json` (296 ordinary src files plus one). First independent comparator erroneously omitted forced-include and failed safely; corrected comparator matched all 297 without changes to artifacts. Source lock internal 297 maps also exactly match; host and 20 dependency wheel hashes and raw WHEEL/METADATA hashes independently verify against source lock; six builder and 20 runtime wheel versions and raw SHA match exact lock lines, nested CRC valid. Runtime lock target exact isolated CPython; no ambient tooling metadata. Source gate recorded actual installed inventory and package equality, not independently reinstalling here.

Exact safe manifest and raw lock SHA256:

- freeze-manifest.json: f3621d58d392dd39ed14d160e4dc5aa6a8050ed27ca76abe9ffb5b6a00e410f0
- expected-artifacts.json: 1f4bf2f338afb3e889e55957656f3561e10e156ec36d9fbb2abf080f78e22a34
- runtime-source-lock.json: 2f043d87fb23cd1c96840be30f6b6e3811b4d92b29b88d9b570e89266d949eaa
- runtime-win-cp312-hashes.txt: e71afbb5bab082075688fc431eed842754dd49a8b94c2ce3146357d0fa2ad0af
- builder-lock.txt: 78b644fd06b1457ea88172baf4dc1fdfd1d4a849ac0c755127e49ee31252f95f
- safe-dependency-closure.json: 7d64d21051c192d1adc19df7d8a373a3c898f6523aa550ea453f2bf50c4085c8
- safe-preimport.json: 5c22ce0e3cebae8a153eb40a8254592ef62fe16b8899fde8b6ce495968212558
- safe-source-admission.json: e7b5116cb65701fbd7b34511be7e70a15d3ad026b9b09e84e8303ca80468f22d
- builder-installed-inventory.json: b3b326127f7cfcf98ab0355137322c3e626fb7b1f6085838b5e3677bac2a4bff

Prior original PowerShell, incomplete runtime dependency, Windows ctime and driver fixture RED evidence remains preserved. Stage12 native focused ctime patch proof archive 95f4019a039af89960b5428eac3908a4faba35a4. Root must approve retained artifact for separate no-market B0 commitment derivation, then independently approve exact B0 inputs before any actual. No blind rerun or market has happened.
