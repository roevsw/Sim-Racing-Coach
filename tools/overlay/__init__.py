"""The overlay's own tools: the formula dialect, the forms it is written in, and sample states.

`ncalc.py` parses and evaluates one formula; `formulas.py` is the catalogue the generator writes the
files from; `samples.py` is a state of the world for a formula to be evaluated against. Nothing here
is imported by the app at run time — the overlays are SimHub's files, not Sim Coach's — so this folder
costs a running Sim Coach nothing.
"""
