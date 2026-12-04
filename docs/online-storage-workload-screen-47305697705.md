# Online storage workload screen — run 47305697705

- Workflow: [run 47305697705](https://github.com/111ignore6/marketworld/actions/runs/47305697705) (2026-12-04).
- Source commit: `7d8bab702321e2399867d719c304f5f064174698`; aggregation code: `ed054af987fdafdd71119e9d56866ab5e575b04f`.
- Scope: 100k actions per cell; 5 workloads × 2 identifier profiles × 2 OS × 2 codecs × 2 alternating repeats = 80 certification reports, summarized as 40 comparison cells.
- The original cross-platform aggregation job failed because its clean runner lacked checkout/PYTHONPATH. Every candidate job produced reports; the current strict aggregator accepted all 80 reports without filling missing metrics.
- This is a 100k screening run. It is not a million-action certification. Each cell contains two repetitions. The source predates the profiler sampling fix in `d58d0d6`, so retain its storage/correctness evidence and remeasure timings before final performance ranking.
- Every report includes measured peak RSS and sampled workspace. Missing RSS, incomplete cells, mixed commits, non-exact recovery, or source mutation are hard failures in the aggregator.

## Complete 40-cell comparison

| OS | Workload | IDs | Codec | V8 family (B) | V14 family (B) | V14 reduction | V14 ≥80% | V16 family (B) | V16 reduction | V16 ≥80% | V14 median recovery (s) | V16 median recovery (s) | Peak RSS (B) | Workspace (B) |
|---|---|---|---|---:|---:|---:|:---:|---:|---:|:---:|---:|---:|---:|---:|
| Linux | matched | short | zstd-5 | 32,247,808 | 4,747,264 | 85.28% | yes | 5,611,520 | 82.60% | yes | 6.584 | 6.090 | 285,800,448 | 52,854,688 |
| Linux | matched | short | zstd-19 | 32,247,808 | 4,358,144 | 86.49% | yes | 5,222,400 | 83.81% | yes | 6.415 | 5.838 | 285,417,472 | 52,340,374 |
| Windows | matched | short | zstd-5 | 32,247,808 | 4,747,264 | 85.28% | yes | 5,611,520 | 82.60% | yes | 11.064 | 10.153 | 1,920,835,584 | 52,283,679 |
| Windows | matched | short | zstd-19 | 32,247,808 | 4,358,144 | 86.49% | yes | 5,222,400 | 83.81% | yes | 10.941 | 10.082 | 1,921,265,664 | 51,750,659 |
| Linux | matched | long | zstd-5 | 66,940,928 | 12,644,352 | 81.11% | yes | 13,500,416 | 79.83% | no | 17.108 | 15.985 | 290,979,840 | 110,868,150 |
| Linux | matched | long | zstd-19 | 66,940,928 | 12,623,872 | 81.14% | yes | 13,479,936 | 79.86% | no | 17.503 | 16.070 | 290,746,368 | 110,841,577 |
| Windows | matched | long | zstd-5 | 66,940,928 | 12,644,352 | 81.11% | yes | 13,500,416 | 79.83% | no | 17.022 | 16.075 | 1,929,576,448 | 110,859,784 |
| Windows | matched | long | zstd-19 | 66,940,928 | 12,623,872 | 81.14% | yes | 13,479,936 | 79.86% | no | 16.611 | 15.555 | 1,927,657,472 | 110,833,209 |
| Linux | resting | short | zstd-5 | 27,955,200 | 5,644,288 | 79.81% | no | 6,475,776 | 76.84% | no | 9.938 | 9.157 | 497,422,336 | 47,820,047 |
| Linux | resting | short | zstd-19 | 27,955,200 | 5,251,072 | 81.22% | yes | 6,082,560 | 78.24% | no | 9.867 | 9.236 | 496,994,304 | 47,305,996 |
| Windows | resting | short | zstd-5 | 27,955,200 | 5,644,288 | 79.81% | no | 6,475,776 | 76.84% | no | 7.735 | 7.196 | 2,030,280,704 | 47,760,326 |
| Windows | resting | short | zstd-19 | 27,955,200 | 5,251,072 | 81.22% | yes | 6,082,560 | 78.24% | no | 7.366 | 6.897 | 2,029,004,800 | 47,246,310 |
| Linux | resting | long | zstd-5 | 72,265,728 | 30,097,408 | 58.35% | no | 30,957,568 | 57.16% | no | 8.123 | 8.133 | 535,189,504 | 140,092,477 |
| Linux | resting | long | zstd-19 | 72,265,728 | 28,831,744 | 60.10% | no | 29,683,712 | 58.92% | no | 8.361 | 7.983 | 536,778,752 | 141,360,813 |
| Windows | resting | long | zstd-5 | 72,265,728 | 30,097,408 | 58.35% | no | 30,957,568 | 57.16% | no | 14.883 | 13.609 | 2,071,355,392 | 143,227,004 |
| Windows | resting | long | zstd-19 | 72,265,728 | 28,831,744 | 60.10% | no | 29,683,712 | 58.92% | no | 14.564 | 13.592 | 2,070,179,840 | 141,564,038 |
| Linux | cancel | short | zstd-5 | 32,669,696 | 4,726,784 | 85.53% | yes | 5,566,464 | 82.96% | yes | 8.317 | 7.277 | 269,512,704 | 53,587,923 |
| Linux | cancel | short | zstd-19 | 32,669,696 | 4,472,832 | 86.31% | yes | 5,312,512 | 83.74% | yes | 8.341 | 7.256 | 269,451,264 | 53,280,736 |
| Windows | cancel | short | zstd-5 | 32,669,696 | 4,726,784 | 85.53% | yes | 5,566,464 | 82.96% | yes | 9.340 | 8.821 | 1,897,283,584 | 51,854,925 |
| Windows | cancel | short | zstd-19 | 32,669,696 | 4,472,832 | 86.31% | yes | 5,312,512 | 83.74% | yes | 9.298 | 8.263 | 1,896,435,712 | 51,533,405 |
| Linux | cancel | long | zstd-5 | 62,062,592 | 14,852,096 | 76.07% | no | 15,704,064 | 74.70% | no | 4.440 | 4.012 | 269,772,800 | 107,319,399 |
| Linux | cancel | long | zstd-19 | 62,062,592 | 14,069,760 | 77.33% | no | 14,921,728 | 75.96% | no | 4.400 | 3.685 | 269,715,456 | 106,301,547 |
| Windows | cancel | long | zstd-5 | 62,062,592 | 14,852,096 | 76.07% | no | 15,704,064 | 74.70% | no | 9.121 | 8.113 | 1,902,084,096 | 105,730,842 |
| Windows | cancel | long | zstd-19 | 62,062,592 | 14,069,760 | 77.33% | no | 14,921,728 | 75.96% | no | 9.111 | 8.152 | 1,901,756,416 | 104,690,084 |
| Linux | multi | short | zstd-5 | 32,206,848 | 4,759,552 | 85.22% | yes | 5,623,808 | 82.54% | yes | 12.231 | 11.305 | 285,765,632 | 52,828,058 |
| Linux | multi | short | zstd-19 | 32,206,848 | 4,349,952 | 86.49% | yes | 5,214,208 | 83.81% | yes | 12.245 | 11.288 | 285,683,712 | 52,289,442 |
| Windows | multi | short | zstd-5 | 32,206,848 | 4,759,552 | 85.22% | yes | 5,623,808 | 82.54% | yes | 7.156 | 6.386 | 1,916,360,704 | 52,257,034 |
| Windows | multi | short | zstd-19 | 32,206,848 | 4,349,952 | 86.49% | yes | 5,214,208 | 83.81% | yes | 6.873 | 6.332 | 1,916,585,984 | 51,699,452 |
| Linux | multi | long | zstd-5 | 66,940,928 | 12,795,904 | 80.88% | yes | 13,635,584 | 79.63% | no | 15.084 | 14.154 | 290,160,640 | 111,054,451 |
| Linux | multi | long | zstd-19 | 66,940,928 | 12,623,872 | 81.14% | yes | 13,479,936 | 79.86% | no | 15.096 | 14.164 | 290,283,520 | 110,841,572 |
| Windows | multi | long | zstd-5 | 66,940,928 | 12,795,904 | 80.88% | yes | 13,635,584 | 79.63% | no | 9.441 | 9.385 | 1,924,323,328 | 111,046,100 |
| Windows | multi | long | zstd-19 | 66,940,928 | 12,623,872 | 81.14% | yes | 13,479,936 | 79.86% | no | 10.173 | 9.362 | 1,924,907,008 | 110,833,183 |
| Linux | mixed | short | zstd-5 | 31,260,672 | 5,120,000 | 83.62% | yes | 5,955,584 | 80.95% | yes | 11.816 | 10.673 | 300,845,056 | 51,668,529 |
| Linux | mixed | short | zstd-19 | 31,260,672 | 4,866,048 | 84.43% | yes | 5,705,728 | 81.75% | yes | 11.681 | 10.633 | 301,043,712 | 51,324,490 |
| Windows | mixed | short | zstd-5 | 31,260,672 | 5,120,000 | 83.62% | yes | 5,955,584 | 80.95% | yes | 6.408 | 5.704 | 1,928,704,000 | 50,185,693 |
| Windows | mixed | short | zstd-19 | 31,260,672 | 4,866,048 | 84.43% | yes | 5,705,728 | 81.75% | yes | 6.454 | 5.948 | 1,929,728,000 | 49,823,193 |
| Linux | mixed | long | zstd-5 | 64,737,280 | 14,393,344 | 77.77% | no | 15,249,408 | 76.44% | no | 9.161 | 8.535 | 307,517,440 | 105,451,850 |
| Linux | mixed | long | zstd-19 | 64,737,280 | 14,372,864 | 77.80% | no | 15,228,928 | 76.48% | no | 9.173 | 8.574 | 307,040,256 | 105,425,240 |
| Windows | mixed | long | zstd-5 | 64,737,280 | 14,393,344 | 77.77% | no | 15,249,408 | 76.44% | no | 17.922 | 16.624 | 1,949,722,624 | 103,544,636 |
| Windows | mixed | long | zstd-19 | 64,737,280 | 14,372,864 | 77.80% | no | 15,228,928 | 76.48% | no | 17.493 | 16.470 | 1,949,097,984 | 103,517,970 |

## Readout

- V14 misses the 80% file-family reduction threshold in 14/40 cells; V16 misses it in 24/40. Neither candidate passes this screen across the matrix.
- Each cell reports medians over two repetitions. Detailed per-repeat throughput, P50/P95/P99 commit latency, seal/recovery times, candidate RSS/workspace, and stage profiles are in the retained JSON summary and full-profile archive.
- The original workflow failure is an aggregation environment defect; it does not turn the 80 successful per-cell reports into a passed CI workflow. The corrected comparison workflow still needs its own successful run.
- A later focused 100k long-ID/resting/Zstd5 run shows V14 lab checkpoint 80.93% below V8 and V16 default layout 63.77% below V8. That separate single-cell result does not overturn this matrix.

## Retained evidence

- [Strict summary JSON](online-storage-workload-screen-47305697705-summary.json) — 80 reports accepted, 40 cells, full per-cell metrics.
- [Full stage profiles](online-storage-workload-screen-47305697705-profiles.json.gz) — unabridged profile detail retained from the local reaggregation. SHA-256: `fe256125006601bf3cdbe572d911720bc197ffa3a5ce00745e5a867d551c8b53`.
- [Raw reports archive](online-storage-workload-screen-47305697705-reports.tar.gz) — all 80 original certification reports plus a manifest.
- [SHA-256 manifest](online-storage-workload-screen-47305697705-manifest.json) — report-level hashes, dimensions, and archive provenance.

Raw source reports total 3,461,063 bytes; the compressed report archive is 467,042 bytes. Automated privacy scan found no Windows user paths, Linux home-directory paths, common token formats, or secret assignments. The scan is a useful filter, not a general guarantee; these are synthetic benchmark reports.

The archived source reports can be re-run through the strict aggregator with `PYTHONPATH=src python -m marketworld.benchmarks.online_storage_workload_screen --input <unpacked-reports> --output <summary.json>`. Reports are kept with their original contents so that no measured field is synthesized or dropped.
