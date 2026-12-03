# Bipartite circuit tools

Each input selects one row and one column. Bit `cols * i + j` gives the table’s output on row `i` and column `j`. Number the row wires first, then the column wires, then one wire per gate.

## Search and replay

From the toolkit root, find a circuit for the 2×2 diagonal and generate its Lean upper bound. Pass rows, columns, table, gate budget and NOT budget to the search.

```sh
mkdir -p .local
c++ -std=c++20 -O3 tools/circuits/search.cpp -o .local/circuit-search
.local/circuit-search 2 2 9 3 0 > .local/witness.json
python3 tools/circuits/lean_candidates.py verify .local/witness.json
python3 tools/circuits/lean_candidates.py upper .local/witness.json DiagonalUpper > .local/DiagonalUpper.lean
```

The search supports nonconstant tables with at least two rows and two columns, up to 16 input wires, 64 cells and 31 gates. It uses binary AND/OR and unary NOT on earlier wires. Its JSON reports a circuit (`witness`) or completion of the reduced native search (`exhausted`). An optional sixth argument is a bit mask over the input wires, rows first, that roots may use.

`verify` and `upper` check gate arities, wire order, both budgets and the output on every promised input. For a desk unit, use its required module basename and allowed imports.

## Lower candidates from a public donor

For table `6243879941`, brfid’s checked proof combined koolkao’s live-wire search with b-chase’s monotone witness. The `donor` command reuses the lower-bound search and checks the original file’s SHA-256 before specializing it. [Pinned proof source](https://raw.githubusercontent.com/open-goat/pequalnp-proofs/cab9c39fcc48118a0fa5b0fdf4b0649d1a35f141/lean/PEqualNP/Outside/V_meta_124799__k13.lean)

```sh
mkdir -p .local
donor="${PNP_PROOFS_DIR:-.local/pequalnp-proofs}/lean/PEqualNP/Outside/V_meta_124799__k13.lean"
python3 tools/circuits/lean_candidates.py donor "$donor" 5 5 16385 1 OneGateLower > .local/OneGateLower.lean
python3 tools/circuits/lean_candidates.py donor "$donor" 6 6 6243879941 9 HardBranch --root 0 > .local/HardBranch.lean
```

The first candidate excludes circuits of at most one gate if Lean checks every root. The second selects a single zero-based root to time. The generator supports 2–6 rows and 2–6 columns. [Measure a branch](../README.md#measuring-a-lean-branch)

`--not-budget 1` adds the one-NOT and earlier-wire hypotheses to the full statement. The search allows unrestricted NOTs, so some one-NOT lower bounds need a different argument. Keep the original credits and Apache license when redistributing derived sources. [License](../../LICENSE)

## Twelve-gate 5×5 minima from subrectangle lanes

For a 5×5 table whose minimum is 12, `lane_certificate.py` specializes foudres's merged proof of `L-meta-124063` to the new table. It refutes every subrectangle whose minimum is at least five and exceeds that of each smaller subrectangle, from small to large, then refutes 11 gates on the full grid. Each refutation's live-wire search is pruned by lanes holding the lower bounds proved earlier in the file. On the donor's own table, the plan reproduces its certificate apart from root splitting. [Pinned donor source](https://raw.githubusercontent.com/open-goat/pequalnp-proofs/04367cc34145d6a0a89e31216da6b6f3beea9028/lean/PEqualNP/Outside/V_meta_124063__k12.lean)

```sh
c++ -std=c++20 -O3 tools/circuits/search.cpp -o .local/circuit-search
.local/circuit-search 5 5 23776751 12 12 > .local/witness.json
.local/circuit-search 5 5 23776751 11 11
python3 tools/circuits/lane_certificate.py minima .local/circuit-search 23776751 .local/minima.json
donor="${PNP_PROOFS_DIR:-.local/pequalnp-proofs}/lean/PEqualNP/Outside/V_meta_124063__k12.lean"
python3 tools/circuits/lane_certificate.py generate "$donor" 124002 23776751 12 .local/minima.json .local/witness.json > .local/V_meta_124002__k12.lean
```

Confirm that the 11-gate search reports `exhausted` before generating. `lane_sim.py` replays the donor's search in Python to count its work. A node whose simulated work exceeds `--max-cost` (default 40,000 steps) is split into one kernel check per group of roots, and a heavy root into checks over its children through the donor's `expand_refute`. A single kernel check of a whole heavy node can use more than 10 GB. The minima come from native search, and Lean rechecks each one. The generator rejects other values, because the donor's checker caps the refuted budget at 11. Credit foudres when filing a proof made this way.

## Six-by-six lane certificates and sibling transfers

`lane_certificate6.py` applies the same planner to TheLarkInn's merged 6×6 lane proof of `L-meta-124908` (foudres's engine). Its certificate refutes circuits below the value with unrestricted NOT gates, so it serves the unrestricted, one-NOT and two-NOT statements of a table when a witness at the value obeys the statement's NOT bound. `generate` takes the saved desk row instead of the unit and table. Its output can exceed the 524,288-byte upload limit: the donor needs about 108 stages, while this planner keeps every essential subrectangle. Thin the node and lane choice before filing. [Merged donor, PR 138115](https://github.com/open-goat/pequalnp-proofs/pull/138115)

```sh
python3 tools/circuits/lane_certificate6.py minima .local/circuit-search 17335651080 .local/minima.json
python3 tools/circuits/lane_certificate6.py generate "$donor6" .local/row.json 13 .local/minima.json .local/witness.json > .local/V.lean
```

When the desk reposts a table without its NOT bound and an accepted bounded-NOT proof of that table uses the lane engine, `sibling_transfer.py SOURCE UNIT` rewrites the source for the new unit. It replaces the final statement with the desk template and drops the NOT witness lemma and its import. Credit the source's author when filing.

`demi_certificate.py` specializes Demi Plessas's merged input-split proof of `L-meta-125483` (TheLarkInn's 6×6 form of foudres's engine) and plans its lanes by native search. `lane_sim_fast.cpp` counts the same steps as `lane_sim.Sim` about 15 times faster; pass the built binary with `--fast`. Lean memory tracks the largest single lemma, so keep `--node-cap` near its default of 180,000 steps on a 16 GiB machine. Many open cap-14 tables have an input set that no rectangular lane dismisses, and their plans are too heavy. [Merged donor](https://github.com/open-goat/pequalnp-proofs/blob/main/lean/PEqualNP/Outside/V_meta_125483__k14.lean)

## Other proof templates

```sh
python3 tools/circuits/lean_candidates.py pairs 2 2 9
python3 tools/circuits/lean_candidates.py roots template.lean roots.json 2 --batch-size 1 > .local/LowerCandidate.lean
```

`pairs` prints ordered positive/negative cell pairs and packed input, goal and domain words. For `roots`, supply the exact enumeration as JSON arrays of nonnegative integers. The pinned template must define `ROOTS : List (List ℕ)` and `nopt : ℕ → List ℕ → Bool`, with `-- INSERT ROOT CHECKS` on its own line. Lean checks coverage and batch rejection. The template connects those checks to the circuit model.

The native search derives from the contribution tools `search5.cpp` and `search6.cpp`. The pair and root generators generalize the `value1` and `transfer` methods. [Upstream circuit definitions](https://github.com/open-goat/pequalnp-proofs/tree/main/lean/PEqualNP/Defs)
