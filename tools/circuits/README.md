# Bipartite circuit tools

A table has one active row and one active column. Bit `cols * i + j` gives the output on row `i` and column `j`. Row input wires come first, then column wires, then one wire per gate.

## Search and replay

From the toolkit root, this example finds and checks a circuit for the 2×2 diagonal. The five arguments give rows, columns, table, gate budget and NOT budget.

```sh
mkdir -p .local
c++ -std=c++20 -O3 tools/circuits/search.cpp -o .local/circuit-search
.local/circuit-search 2 2 9 3 0 > .local/witness.json
python3 tools/circuits/lean_candidates.py verify .local/witness.json
python3 tools/circuits/lean_candidates.py upper .local/witness.json L_meta_123457 > .local/L_meta_123457.lean
```

The native search handles nonconstant tables with at least two rows and columns, up to 16 input wires, 64 cells and 31 gates. It uses binary AND/OR and unary NOT on earlier wires. Its JSON reports a witness or completed native exhaustion under those reductions.

`verify` checks every gate, the output and both budgets on every promised input. `upper` renders the corresponding Lean existential bound. Use the required module basename and check that the desk permits its imports. The example module names are for local experiments.

## Lower candidates from a public donor

The generator specializes the checked search proof for table `6243879941`. It verifies the source hash and retains the original credits. Use the merged file in the proofs checkout, or download the [pinned source](https://raw.githubusercontent.com/open-goat/pequalnp-proofs/cab9c39fcc48118a0fa5b0fdf4b0649d1a35f141/lean/PEqualNP/Outside/V_meta_124799__k13.lean).

```sh
mkdir -p .local
donor="${PNP_PROOFS_DIR:-.local/pequalnp-proofs}/lean/PEqualNP/Outside/V_meta_124799__k13.lean"
python3 tools/circuits/lean_candidates.py donor "$donor" 5 5 16385 1 L_meta_123456 > .local/L_meta_123456.lean
python3 tools/circuits/lean_candidates.py donor "$donor" 6 6 6243879941 9 L_meta_123459 --root 0 > .local/HardBranch.lean
```

The first example generates a lower bound excluding circuits of at most one gate. The second emits one branch for [measurement](../README.md#measuring-a-lean-branch). Grids from 2×2 through 6×6 are supported. A full candidate asks Lean to reject every root under the new budget. `--root N` selects one zero-based root. `--not-budget 1` adds the one-NOT and earlier-wire hypotheses to the statement. The lower-bound search still allows unrestricted NOTs, so some one-NOT exclusions need a different argument. Redistribute derived proof sources with their credits and [Apache license](../../LICENSE).

## Other proof templates

```sh
python3 tools/circuits/lean_candidates.py pairs 2 2 9
python3 tools/circuits/lean_candidates.py roots template.lean roots.json 2 --batch-size 1 > .local/LowerCandidate.lean
```

`pairs` prints ordered positive/negative cell pairs and packed input, goal and domain words. `roots` takes a pinned template defining `ROOTS : List (List ℕ)` and `nopt : ℕ → List ℕ → Bool`. Place `-- INSERT ROOT CHECKS` on its own line. Supply the exact root enumeration as JSON arrays of nonnegative integers. The generated Lean declarations check coverage and batch rejection. The template must connect those checks to the circuit model.

The native search derives from the contribution tools `search5.cpp` and `search6.cpp`. The pair and root generators generalize the `value1` and `transfer` methods. [Upstream circuit definitions](https://github.com/open-goat/pequalnp-proofs/tree/main/lean/PEqualNP/Defs)
