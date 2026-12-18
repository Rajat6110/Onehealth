# Research methodology

## Questions

1. Does combining several surveillance streams improve detection over a single stream?
2. Does agent-based investigation reduce unsupported conclusions compared with statistics alone?
3. Does an independent verification agent improve evidence accuracy?
4. Does information-gain sampling reduce uncertainty more than random site selection?
5. Does detection generalise to districts held out from training?
6. Does the multi-agent design justify its runtime and LLM cost?
7. Is the system robust when one source is unavailable?

## Detection

Series are log1p-transformed and modelled with a harmonic seasonal regression fitted only on past
data, with a MAD-based robust scale. Detectors: robust z-score, EWMA, CUSUM, change-point, STL
residual, Isolation Forest, and a Poisson tail test for sparse counts. The ensemble alerts when at
least two detectors vote and the robust z exceeds 2. Multi-source evidence is combined with a
dependency-aware Bayesian log-odds model: within one dependency group (for example two assays from
the same plant) only the strongest likelihood ratio counts, so correlated sources are not counted
twice.

## Sampling

Each area has a belief p = P(activity elevated). A sample returns a binary result with assumed
sensitivity and specificity per site type. The optimiser maximises the exact expected reduction in
Shannon entropy plus a small coverage term, subject to budget, site count, availability and
required coverage, using cost-benefit greedy search or OR-Tools CP-SAT. Only registered candidate
sites can be proposed.

## Causality

Proximity in space or time is reported as association only. The geospatial agent describes
neighbouring signals but no part of the system infers a cause from them.
