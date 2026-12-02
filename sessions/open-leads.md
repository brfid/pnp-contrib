# Proof lead ledger

## December 1, 2026 (Pacific)

Each input selects one row and one column. All circuits use AND/OR/NOT with fan-in at most two. Exclusions record native search under its reductions. Recheck availability before resuming a lead. [Contribution guide](../AGENTS.md#choose-a-unit) · [Desk board](https://pequalnp.com/desk/board)

### 6×6 with at most one NOT

**`L-meta-124625`, table `1242729864`.** JusLarsen’s monotone result supplies a 14-gate witness. Native search exhausted budget 13 across all 49 viable supports, once with at most one NOT and independently with unrestricted NOT. [Merged witness](https://github.com/open-goat/pequalnp-proofs/pull/134295/files)

Lean checked the compressed representation and the first twelve declarations. Compilation stopped at about 14 GB resident, before a full verdict. At 00:58 UTC on December 2, preflight found the unit open with no holder or matching public filing. The next proof step is to subdivide the expensive supports. [Checked method on another table](https://github.com/open-goat/pequalnp-proofs/pull/136812)

### 5×5 with unrestricted NOT

| Unit | Table | Witness gates | Largest excluded budget | Disposition or next step |
| --- | --- | --- | --- | --- |
| `L-meta-123963` | `22658402` | 12 | 11 | Set aside after a matching 12-gate PR. [PR 137049](https://github.com/open-goat/pequalnp-proofs/pull/137049) |
| `L-meta-123961` | `22658371` | 12 | Unestablished | Search at budget 11. |
| `L-meta-123970` | `22658503` | 12 | Unestablished | Search at budget 11. |
| `L-meta-123973` | `22658507` | 13 | 12 across all 36 viable supports in about 199 seconds | Benchmark a Lean lower-bound certificate. |
| `L-meta-124001` | `23776747` | Unrecorded | 11 | Search at budget 12. |
| `L-meta-123965` | `22658410` | Unrecorded | 11 | Search at budget 12. |
| `L-meta-123950` | `22657383` | Unrecorded | 11 | Search at budget 12. |
| `L-meta-124074` | `29080773` | Unrecorded | 11 | Search at budget 12. |
| `L-meta-124040` | `26955239` | Unrecorded | 11 | Search at budget 12. |

At 00:28 UTC on December 2, the first four 5×5 units appeared offerable with no open PRs. The matching PR for `L-meta-123963` opened at 00:31:53 UTC.

For `L-meta-123963`, the witness replayed on all 25 inputs. Native exclusion took 47,946,786 calls across all 36 viable supports. The Lean core compiled in 18 seconds. The first support was stopped after five minutes, before a full verdict. If the lead reopens, benchmark a finer split or a compact certificate. [Witness JSON](witnesses/L-meta-123963.json) · [Merged proof used as a template](https://github.com/open-goat/pequalnp-proofs/pull/135893)

```sh
python3 tools/circuits/lean_candidates.py verify sessions/witnesses/L-meta-123963.json
```
