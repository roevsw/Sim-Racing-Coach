"""Analysis: where the time went, what was done differently, and what caused a mistake (CONTRACT §7).

Nothing here talks to a game. Every function takes rows read from a recorded session folder — the
distance-indexed samples that `core/csvio.read_raw` returns — so the whole module runs on a replay or
on the driver's own file with no game running, which is the rule the project is built on (§3 of the
specification).

Modules
-------
`analysis.report`  composes the others into one JSON object the page and the API serve.
`analysis.corners` detects and numbers the corners (v0.3).
`analysis.timeloss` measures the loss in each corner zone against the reference lap (v0.3).
`analysis.mistakes` explains a lock-up, a spin, a wide line and the rest, with the evidence (v0.3).
"""
