# PR63 integrated native first actual — RED

Actual workflow [52335644712](https://github.com/111ignore6/marketworld/actions/runs/52335644712), exact workflow head 838d7c7ff9194705a5f42ecc1df30e8caa7fe98b. Precommit e6c8527e98782230eb5e7ea331d0486a15f9bb57fd1f72da1af685b203ef363d. Previous preflight never started a market; corrected strict raw-byte provenance gate passed before this actual.

Safe artifact 18067017615 (495 bytes) downloaded, SHA256 65d92a3a529e850574475febd3a6daa2fdce0f1f793f1acbfb953a0928436962, ZIP CRC checked. Base64 of exact ZIP retained; standalone JSON for readability (ZIP authoritative).

Participant emitted 183 rows, last decision round180, then exited with urllib URLError WinError10048. No terminal or ACK row, no completed independent re-audit, no result/score claim. No raw participant trace/DB uploaded; standalone trace SHA in JSON is a commitment, not a replay artifact. Cannot infer final decision acceptance or complete market closure solely from last emitted round.

B's frozen transport uses fresh urllib requests and 25ms not-ready polling. TCP ephemeral endpoint exhaustion is a plausible explanation, not proven without actual OS counter evidence; other local address/port causes are possible. No market behavior or solver policy changes and no additional whole run authorized. Prior preflight/diagnostic preserved separately in evidence/pr63-integrated-one-native-red-v1.
