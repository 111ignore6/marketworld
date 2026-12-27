import json
import sys
from pathlib import Path

from marketworld.evaluation.research_durable import artifact_commitment, durable_research

p = Path(sys.argv[1])
# Pre-audit capture of trusted operator-owned artifacts, not cryptographic external endorsement.
c = artifact_commitment(p)
Path(p.name + "-commitment.json").write_text(json.dumps(c, indent=2) + "\n")
r = durable_research(p, c)
Path(p.name + "-research.json").write_text(json.dumps(r, indent=2) + "\n")
print(
    json.dumps(
        {
            "provenance": r["provenance"],
            "legacy": r["legacy_v1_metrics"],
            "diff": r["metric_differences_candidate_minus_legacy"],
            "execution": r["research_report"]["terminal_execution"],
        }
    )
)
