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

The search supports nonconstant tables with at least two rows and two columns, up to 16 input wires, 64 cells and 31 gates. It uses binary AND/OR and unary NOT on earlier wires. Its JSON reports a circuit (`witness`) or completion of the reduced native search (`exhausted`).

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

## Other proof templates

```sh
python3 tools/circuits/lean_candidates.py pairs 2 2 9
python3 tools/circuits/lean_candidates.py roots template.lean roots.json 2 --batch-size 1 > .local/LowerCandidate.lean
```

`pairs` prints ordered positive/negative cell pairs and packed input, goal and domain words. For `roots`, supply the exact enumeration as JSON arrays of nonnegative integers. The pinned template must define `ROOTS : List (List ℕ)` and `nopt : ℕ → List ℕ → Bool`, with `-- INSERT ROOT CHECKS` on its own line. Lean checks coverage and batch rejection. The template connects those checks to the circuit model.

The native search derives from the contribution tools `search5.cpp` and `search6.cpp`. The pair and root generators generalize the `value1` and `transfer` methods. [Upstream circuit definitions](https://github.com/open-goat/pequalnp-proofs/tree/main/lean/PEqualNP/Defs)
