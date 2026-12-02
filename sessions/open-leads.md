# Proof lead ledger

Dates are Pacific time. Each table promises one active row and column. All gates have fan-in at most two. AND/OR/NOT permits unrestricted NOT unless stated otherwise. “Excluded” records completed native search under its reductions. The 14-gate and 12-gate candidates below stopped before a full local checker verdict.

| Date | Unit, table and model | Best witness recorded | Largest excluded budget | Disposition and next step |
| --- | --- | --- | --- | --- |
| 2026-12-01 | `L-meta-124625`, 6×6 `1242729864`, AND/OR/NOT with at most one NOT | 14 gates, from JusLarsen's monotone result. [Merged witness source](https://github.com/open-goat/pequalnp-proofs/pull/134295/files) | 13 gates across all 49 viable supports, with at most one NOT and independently with unrestricted NOT | A December 2 preflight at 00:58 UTC found the unit open with no holder or matching public filing. Lean checked the compressed representation and first twelve declarations. Full compilation was stopped at about 14 GB resident. Recheck availability, then subdivide the expensive supports. [Checked one-NOT method on another table](https://github.com/open-goat/pequalnp-proofs/pull/136812) |
| 2026-12-01 | `L-meta-123963`, 5×5 `22658402`, AND/OR/NOT | 12 gates, replayed on all 25 inputs. [Witness JSON](witnesses/L-meta-123963.json) | 11 gates across all 36 viable supports, 47,946,786 native calls | Set aside after a matching 12-gate PR opened. The Lean core compiled in 18 seconds and the first support was stopped after five minutes. If the lead reopens, benchmark a finer split or compact certificate. [Matching PR](https://github.com/open-goat/pequalnp-proofs/pull/137049) · [Merged search proof used as a template](https://github.com/open-goat/pequalnp-proofs/pull/135893) |
| 2026-12-01 | `L-meta-123961`, 5×5 `22658371`, AND/OR/NOT | 12 gates | Unestablished | Search at budget 11. |
| 2026-12-01 | `L-meta-123970`, 5×5 `22658503`, AND/OR/NOT | 12 gates | Unestablished | Search at budget 11. |
| 2026-12-01 | `L-meta-123973`, 5×5 `22658507`, AND/OR/NOT | 13 gates | 12 gates across all 36 viable supports in about 199 seconds | Benchmark a Lean lower-bound certificate. |
| 2026-12-01 | `L-meta-124001`, 5×5 `23776747`, AND/OR/NOT | Unrecorded here | 11 gates | Search at budget 12. |
| 2026-12-01 | `L-meta-123965`, 5×5 `22658410`, AND/OR/NOT | Unrecorded here | 11 gates | Search at budget 12. |
| 2026-12-01 | `L-meta-123950`, 5×5 `22657383`, AND/OR/NOT | Unrecorded here | 11 gates | Search at budget 12. |
| 2026-12-01 | `L-meta-124074`, 5×5 `29080773`, AND/OR/NOT | Unrecorded here | 11 gates | Search at budget 12. |
| 2026-12-01 | `L-meta-124040`, 5×5 `26955239`, AND/OR/NOT | Unrecorded here | 11 gates | Search at budget 12. |

Rerun `python3 tools/candidate-preflight.py UNIT` before starting work. The first four 5×5 leads were reported offerable without open PRs at 00:28 UTC on December 2. The matching PR for `L-meta-123963` opened at 00:31:53 UTC. [Desk board](https://pequalnp.com/desk/board)

Replay the published witness with `python3 tools/circuits/lean_candidates.py verify sessions/witnesses/L-meta-123963.json`.
