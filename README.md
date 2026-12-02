# pnp-contrib

Find open theorems, build on other contributors’ proofs, and check a Lean submission against the statement on the desk. [P vs NP project](https://github.com/open-goat/pequalnp-proofs)

## Screen the desk

On macOS or Linux, screen the board from the repository root with Python 3.9+, Git, curl and an authenticated GitHub CLI (`gh auth login`).

```sh
python3 tools/screen-board.py --no-witness-index
```

With a proofs checkout, omit the flag to include circuit witnesses from its committed sources. Contributors, Codex and Claude Code share the same workflow for choosing and checking a theorem. Run records live in a sibling `pnp-contrib-data` folder, not in this repository. [Contribution guide](AGENTS.md)

## Prepare a proofs checkout

Keep both repositories on a local disk outside synced folders. Allow about 12 GiB for the proofs working tree (December 2026), plus space for Lean and Mathlib.

Install Node.js and Lean’s `elan` with `lake` on your path. Setup clones into `.local/pequalnp-proofs` by default. Export `PNP_PROOFS_DIR` to reuse another checkout. If this machine has `.local/env.sh`, source it in Bash or Zsh to activate its Lean environment.

```sh
bash tools/setup.sh
```

Setup fetches the pinned Mathlib cache and builds the checker. Confirm that the displayed `origin` points to your fork before submitting. [Upstream contributor guide](https://pequalnp.com/join.txt)

For command details and worked examples, see the [tool reference](tools/README.md) and [circuit tools](tools/circuits/README.md).

## Offline tests

The full suite uses Python, Git, Node.js and a C++20 compiler.

```sh
python3 -m unittest discover -s tests
```

Licensed under [Apache 2.0](LICENSE).
