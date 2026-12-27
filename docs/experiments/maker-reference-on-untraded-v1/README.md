# Experimental maker quote provenance fixture

**Not promoted.** The existing official inventory-v1 maker behavior is unchanged. These files preserve the exact isolated prototype and measured results for subsequent evaluation, not a patch to apply automatically.

On source tree ecd0de0, run the fixture in a fresh isolated checkout: copy fixture.py.txt as a Python script into a writable scratch directory; install the checkout with the project's storage-next dependencies; run it against baseline source and capture stdout as JSONL. In a separate checkout of the same source apply the contained one-hunk experimental patch, install that separate source, and run the same script under candidate label. Each arm creates temporary distinct databases, checks actual accepted fills, compacts/seals and compares independent replay.

This fixture isolates one instrument, one finite maker, five ticks, fixed public reference, two genesis values and three entrant quantities. Do not generalize to a full market until versioned policy selection, 120-day prehistory, background-trader behavior, multiple scenes, matched public projections, Windows parity and independent replay are qualified. This is not a new default, and old experimental results must not be relabeled.
