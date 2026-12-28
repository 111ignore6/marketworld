# Local actual manual participant qualification

Exact tool tree 3df00e636a59bc1a2fc8c824e4177cd71aa9b919, PR39 head 6f01b037b64f6258791507f0239be1bab40cd1fe, base PR38 2f8a261cb507e2b6414170fe8bff6b4038fbcb6d recorded as git HEAD during local staged source execution. Local ZIP size 22575, SHA256 4a9c884161ec940a4cc089fb95d087d57399889808117997972d5e689d7e1d83. Contains both successful exact staged source traces and two aborted test attempts' raw private pilot journals + failure notes. Native run 52268238653 pending at archive creation.

20 firms, 100 backgrounds, seed42, actual eight-window reference-history market, explicit 18s manual input periods not official 5s. 89 separate CLI commands accepted/rejected with scoped views. Actual market actions buy 10 F01 at1363, passive buy1@1 with verified remaining1, cancel (all tick3), sell10@1362 on corrected scoped rumor tick5. Delta -22 minor units, zero position. Hold1+5 distinct from untouched ticks2/4/6/7/8; actual order transport receipt records native action, duplicate unchanged receipt, invalid role/altered id/stale/extra correction headline/after hold rejected. Independent recreation has byte-identical journal (29 rows, e88e19689953e76f188d5bf8ba2c141fe2664ab3c266a8194072159db41f5abe), actual state fingerprint 99ad1b0bda5e0d26d99cc61ab358d5ff77c798de38910df615fceb3f4bd92da3, read-only recovery. DB 671744 bytes. Original PR38 matched behavioral regression unchanged.

First test revealed actual passive submit receipt did not supply remaining quantity (null), even with accepted resting order; corrected follow-up response derives it from exact own order state. Second test polling deadline shorter than the deliberately long manual windows; fixed test client horizon only. Earlier PR38 first user extra correction headline request 409 generic; exact typed request worked after correction, no claim engine failed. New error explicitly states correction generates headline, no extra headline field.

No private future facts, multiple entrants, scoped background roles, full hour, official ranking, paid models or LLM differentiation. Protocol and actual exchange pilot, no production integration. Source SHA1s:
- .github/workflows/windows-director-manual-participant.yml fed296dcc751b8729f0d79521971d9c9a5f6a1db
- tools/director_information/README.md ed404a65cfa008cb49839febbb4f1bd4e4bce2b0
- tools/director_information/client.py ed24b667762e6d45a70b4c708cf2234dd36f30b7
- tools/director_information/participant_acceptance.py 762379723858884ebedaff5d1e06165596acd09b
- tools/director_information/participant_pilot.py 9d3806242acbded14df99bd065a1a42d1661dcf3
- tools/director_information/pilot.py 802fcee5295459513b75eb2714762c670ce6981e
