# Contribution tools

Run these commands from the toolkit root. [Checkout setup](../README.md#prepare-a-proofs-checkout) · [Contribution workflow](../AGENTS.md)

## Screening results

`python3 tools/screen-board.py` ranks offerable units using the board, open PRs, filenames on upstream `main` and literal circuit witnesses at local `HEAD`. Each witness names its source file and definition. Use `--family meta` to narrow the list or `--json --limit 0` for all rows. Source errors give exit 1.

`python3 tools/candidate-preflight.py UNIT [UNIT ...]` checks each unit and its explicit pairs. It searches PR titles, head branches and desk references, then inspects changed paths and value suffixes. For a closed PR, `previously accepted` requires a complete file list containing the theorem and a project checker acceptance at the PR head. Even on exit 0, inspect each unit’s `status`, `errors` and any `pair_cautions`. Compare the exact statement and value. A clear result describes public evidence at the recorded time.

## Measuring a Lean branch

With the local Lean environment active, save a representative declaration as `.local/HardBranch.lean`. [Example branch](circuits/README.md#lower-candidates-from-a-public-donor)

```sh
measure="$PWD/tools/measure.py"
branch="$PWD/.local/HardBranch.lean"
cd "${PNP_PROOFS_DIR:-.local/pequalnp-proofs}/lean"
lake env python3 "$measure" --branches 36 --seconds 900 -- lean "$branch"
```

Here 36 similar branches share 900 seconds, reserving five minutes for assembly and checking. Adjust the branch count, time and `--memory-mib` to fit the proof. The tool reports wall time, projected total and peak RSS to stderr and stops the process group at either limit. RSS includes group samples and the OS-reported child peak. Shared pages can count twice and brief overlap can escape sampling. Measure grouped declarations as their memory use can accumulate.

## Checking a proof

`python3 tools/check-proof.py UNIT FILE` takes a path relative to the proofs checkout, such as `lean/PEqualNP/Outside/L_pcx_085.lean`. It runs the upstream gap, import and closure guards, then checks the theorem and its axioms. Acceptance requires the checker’s manifest to match the source SHA-256.

Exit 0 means accepted, 1 rejected and 2 incomplete. With `--row ROW.json`, the verdict applies to that saved statement. Use the current desk row for a submission.
