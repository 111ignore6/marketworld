# Work-in-progress local unified research integration recovery checkpoint

Not executable release or qualification. The source files below are verbatim text snapshots, before scoring adapter integration and source tests. Some tests still expected the old plan-only contract and must be updated. No market run or pass asserted.

Exact PR31: 7499191d297dc031ef07d41f7595c9461d870083
Exact PR32 corrected: 119540bf33ecb3981f93c7c3851066298eb6e583
Exact PR33 corrected: f954e4ad16809e992b684d7beb8bfda09c67987b
Local merge sequence PR33 + PR31 then PR32: local commit 269221c680c134595d70ef1f1a4a91f28b2c52e5, tree baa216e30186bb26199f22f31b7a0c58094c1ba3, previous local merge parent 4e411604f7c1e3f57d6f45f79cb07d820b1a7eb0. Local commits not published. Recover by merging exact parents locally and restoring these text blobs to listed original paths. Other branch files take original merges. Network primitive independently reconciled evidence ff1e735e1758bf16b015c6879589ef90e58d17cf; scoring adapter still pending at this checkpoint.

- .gitattributes -> .gitattributes.txt, Git blob 3a049fb6b8c41a557ae6d0583daa3fa324833a13, 1743 bytes
- src/marketworld/control/economics.py -> src__marketworld__control__economics.py.txt, Git blob f072738ff08aec73ad46f08ff1a50ced2f567df7, 32980 bytes
- src/marketworld/scenarios/economic_matrix_dispatch.py -> src__marketworld__scenarios__economic_matrix_dispatch.py.txt, Git blob 566340f689fae8187e47c6d3a1efcf0f577a2123, 33804 bytes
- src/marketworld/scenarios/economic_trial.py -> src__marketworld__scenarios__economic_trial.py.txt, Git blob 88040fc1f89765d40aeaac10799163fbb33d3b68, 119095 bytes
- src/marketworld/scenarios/network_world.py -> src__marketworld__scenarios__network_world.py.txt, Git blob 106d986abf4403588db5dcc33c717076134e3725, 14239 bytes
- src/marketworld/scenarios/research_joint.py -> src__marketworld__scenarios__research_joint.py.txt, Git blob d93574473526344a41eca50a1e5b9f2d099a79d4, 3058 bytes
- src/marketworld/scenarios/research_edition_contract.py -> src__marketworld__scenarios__research_edition_contract.py.txt, Git blob 9605f7b9fd57750339bd069a0246243dcd0dfc8a, 14338 bytes
- src/marketworld/scenarios/run_unified_research.py -> src__marketworld__scenarios__run_unified_research.py.txt, Git blob 3e5dac166c06bb12af0bad686d3f2d6a18902abb, 2742 bytes
- tests/test_research_edition_contract.py -> tests__test_research_edition_contract.py.txt, Git blob 41c675c163f7a778d38b7329a7e7eacb0f338f6a, 7123 bytes
