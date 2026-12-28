# External path guard follow-up

Parent 7ea52011da1015e84b5c4ea53c8d28efb45a4a77. Independent review found that the earlier main() checked only that output was absent; opening a new file under the pair root after the final inventory check would mutate retained evidence. This source-only change leaves corrected metrics/host/nominal plan unchanged. External input files and wheelhouse must be guarded and resolved outside retained pair root; output parent exists, is guarded (all ancestors, no symlink/reparse), resolves outside root, output entry must not yet exist (including dangling symlink). Check again after verification and open the resolved path exclusively. Trusted neutral supervisor controls these directories; hostile concurrent OS namespace mutation beyond these checks is not claimed. Exact known arm version and pending verification flag also required, consistent with host f1733's published record.

Actual no-market CLI fixture invoked main() with an output under pair root while replay was mocked to fail if reached. It was rejected before replay and no file created. Direct nested path, normalized path, existing file, input inside retained root and symlink alias rejected; valid external new path accepted. All 12 source-only focused tests passed locally. Actual native independent workflow remains unrun.

Frozen SHA-256:
- unchanged metrics: 3db3902dcfb09e350c85b819d002c1fe7a5eb1b3cabbee738955705490a40929
- final verifier: 2ba88b5efaea90ab69f8aede64e6e13e8a821ce2986e01cdde8fed935481712a
- final verifier tests: 0e1a7ab50d8ba1928d8fff73d67db5f212adf871534ef32322fc2c798773b2ee
- unchanged metrics test: 8dd31e4d146fb8450b9983a93c67f6b40e4d513f7c963c6cc1cb12893cc2ba22
