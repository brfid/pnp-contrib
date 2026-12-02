# pnp-contrib

Tools and working instructions for contributing checked Lean theorems to the [P vs NP project](https://github.com/open-goat/pequalnp-proofs).

Start Codex or Claude Code in this directory. Both use the same [contribution instructions](AGENTS.md). Other agents and human contributors can read that file directly.

## First run

On macOS or Linux, keep this repository and the proofs checkout on a local disk outside synced folders. The board screen needs Python 3.9+, Git, curl and the GitHub CLI signed in with `gh auth login`.

```sh
python3 tools/screen-board.py
```

Use `--no-witness-index` before a proofs checkout is available. For a fresh proof environment, install Node.js and Lean’s `elan` with `lake` on your path. Setup clones upstream under `.local/pequalnp-proofs`, configures the URL for your fork, fetches the pinned Mathlib cache and builds the checker. Set `PNP_PROOFS_DIR` to reuse an existing checkout. Refresh its upstream tools on a clean branch. An upstream working tree alone occupied about 12 GiB in December 2026. Allow additional space for Lean and Mathlib.

```sh
bash tools/setup.sh
```

On a prepared machine with `.local/env.sh`, run `source .local/env.sh` in Bash or Zsh to activate Lean. Before submitting, check that the proofs checkout’s `origin` points to your GitHub fork of `open-goat/pequalnp-proofs`. [Upstream contributor guide](https://pequalnp.com/join.txt)

## Working files

| Path | Purpose |
| --- | --- |
| [Tools](tools/README.md) | Screen the desk, check a shortlist, measure a proof branch and verify a candidate. |
| [Circuit tools](tools/circuits/README.md) | Search one-hot truth tables, replay witnesses and generate Lean candidates. |
| [Open leads](sessions/open-leads.md) | Witnesses, exclusion budgets and the next unresolved proof step. |
| `.local/` | Ignored checkouts, research receipts and machine-specific settings. |

With a C++20 compiler installed, run the offline tests from the root.

```sh
python3 -m unittest discover -s tests
```

Licensed under [Apache 2.0](LICENSE).
