# Contribution tools

Run these commands from the repository root. `PNP_PROOFS_DIR` selects the proofs checkout. The default is `.local/pequalnp-proofs`. For the gates, input format and Lean generator, see the [circuit tools](circuits/README.md).

| Command | Inputs and output |
| --- | --- |
| `bash tools/setup.sh` | Creates or reuses the proofs checkout and builds its pinned checker. |
| `python3 tools/screen-board.py` | Joins the live board, open PRs and filenames on public main. Ranks available units using compatible literal circuits found in the local checkout. Use `--json --limit 0` for all rows and source errors. |
| `python3 tools/candidate-preflight.py UNIT [UNIT ...]` | Checks units, explicit pairs, value suffixes, PR file paths and historical checker verdicts. Returns JSON. Inspect each unit's status and errors. |
| `python3 tools/measure.py --branches N --seconds S --memory-mib M -- COMMAND` | Runs one hard branch. Reports wall time, estimated time for N similar branches and peak RSS to stderr. Stops the process group if either budget is reached. |
| `python3 tools/check-proof.py UNIT FILE` | Runs the proofs checkout's guards and checker against the public desk row. Use the repository-relative Lean file path. |

## Measuring a Lean branch

Save one representative declaration in a standalone Lean file, or generate the [example branch](circuits/README.md#lower-candidates-from-a-public-donor). Run the measurement from the toolkit root with the local Lean environment active.

```sh
measure="$PWD/tools/measure.py"
branch="$PWD/.local/HardBranch.lean"
cd "${PNP_PROOFS_DIR:-.local/pequalnp-proofs}/lean"
lake env python3 "$measure" --branches 36 --seconds 900 -- lean "$branch"
```

In this example, 36 similar branches share 900 seconds, leaving five minutes of the ordinary checker budget for assembly and verification. Supply counts and a reserve from the actual proof. The tool samples total process-group RSS and includes the OS-reported child peak. Shared pages can count twice and brief overlap can escape sampling. Measure grouped declarations as the certificate grows.
