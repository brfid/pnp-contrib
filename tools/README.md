# Contribution tools

Run these commands from the toolkit root. [Checkout setup](../README.md#prepare-a-proofs-checkout) · [Contribution workflow](../AGENTS.md)

## Screening results

`python3 tools/screen-board.py` ranks offerable units using the board, open PRs, filenames on upstream `main` and literal circuit witnesses at local `HEAD`. Each witness names its source file and definition. Use `--family meta` to narrow the list or `--json --limit 0` for all rows. Source errors give exit 1.

`python3 tools/candidate-preflight.py UNIT [UNIT ...]` checks each unit and its explicit pairs. It searches PR titles, head branches and desk references, then inspects changed paths and value suffixes. For a closed PR, `previously accepted` requires a complete file list containing the theorem and a project checker acceptance at the PR head. Even on exit 0, inspect each unit’s `status`, `errors` and any `pair_cautions`. Compare the exact statement and value. A clear result describes public evidence at the recorded time.

## M2 MacBook Air

From the toolkit root, source `.local/env.sh` if present. On the 16 GiB Air, select the proofs checkout’s queued Lake and one build slot in each run shell. The version check should report an `arm64-apple-darwin` target.

```sh
proofs_dir=$(cd "${PNP_PROOFS_DIR:-.local/pequalnp-proofs}" && pwd -P)
export PATH="$proofs_dir/tools/bin:$PATH"
export PEQUALNP_BUILD_SLOTS=1
(cd "$proofs_dir/lean" && lean --version)
```

Use the same `PEQUALNP_HOME` and slot count across workers. A `build-slots.conf` in that directory overrides the slot setting. `build-jobs.conf` controls Lean threads per queued build (three by default). The final `checklemma` process runs outside the queue, so let it finish before starting another heavy check. [Upstream build queue](https://github.com/open-goat/pequalnp-proofs/blob/main/tools/build.sh) · [Checker](https://github.com/open-goat/pequalnp-proofs/blob/main/tools/check-lean.mjs)

One agent can run independent native circuit searches concurrently. For a batch, try one process and then two on the same inputs. Keep the second if the batch finishes sooner and memory pressure stays green in Activity Monitor. Before estimating a long run on the fanless Air, repeat the timing under sustained load. Local measurements are in the December 1 session note in `pnp-contrib-data`. [MacBook Air design](https://www.apple.com/newsroom/2022/06/apple-unveils-all-new-macbook-air-supercharged-by-the-new-m2-chip/)

## Measuring a Lean branch

With the local Lean environment active, save a representative declaration as `.local/HardBranch.lean`. [Example branch](circuits/README.md#lower-candidates-from-a-public-donor)

```sh
measure="$PWD/tools/measure.py"
branch="$PWD/.local/HardBranch.lean"
cd "${PNP_PROOFS_DIR:-.local/pequalnp-proofs}/lean"
lake env python3 "$measure" --branches 36 --seconds 900 -- lean "$branch"
```

Here 36 similar branches share 900 seconds, reserving five minutes for assembly and checking. Adjust the branch count and time to fit the proof. Choose `--memory-mib` for the target runner and available local memory. The default is 6,656 MiB for a small runner. The tool reports wall time, projected total and peak RSS to stderr and stops the process group at either limit. RSS includes group samples and the OS-reported child peak. Shared pages can count twice and brief overlap can escape sampling. Measure grouped declarations as their memory use can accumulate.

## Checking a proof

`python3 tools/check-proof.py UNIT FILE` takes a path relative to the proofs checkout, such as `lean/PEqualNP/Outside/L_pcx_085.lean`. It runs the upstream gap, import and closure guards, then checks the theorem and its axioms. Acceptance requires the checker’s manifest to match the source SHA-256.

Exit 0 means accepted, 1 rejected and 2 incomplete. With `--row ROW.json`, the verdict applies to that saved statement. Use the current desk row for a submission.
