"""FRED macro series and the in-house market sentiment composite.

See PRD.md §8.3 and §8.5, and Phase 3 step 8's spec,
``docs/superpowers/specs/2026-11-17-phase-3-step-8-composite.md``.

* :mod:`.risk_free` -- ``DGS3MO``, the risk-free rate (decision 19).
* :mod:`.components` and :mod:`.composite` -- pure: the seven raw values,
  then windows, z-scores, integer scores, the as-of rule and the composite.
* :mod:`.store` -- ``composite_component_value``, which holds raw values
  only; everything shown is derived from them on read.
* :mod:`.fred_macro`, :mod:`.prices`, :mod:`.put_call` -- the three context
  jobs that fill the store (VIX and junk, the four price components, and
  SPY's put/call). None is a rule 9 producer.
"""
