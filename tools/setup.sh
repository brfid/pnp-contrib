#!/usr/bin/env bash
# Prepare a contributor checkout and its pinned Lean dependencies.
set -euo pipefail
root=$(cd "$(dirname "$0")/.." && pwd -P)
proofs=${PNP_PROOFS_DIR:-"$root/.local/pequalnp-proofs"}
for tool in git gh curl python3 node lake; do
    command -v "$tool" >/dev/null || { echo "Install $tool before setup (see README.md)." >&2; exit 1; }
done
login=$(gh api --hostname github.com user --jq .login)
upstream=https://github.com/open-goat/pequalnp-proofs.git
if [[ ! -e "$proofs" ]]; then
    mkdir -p "$(dirname "$proofs")"
    git clone --origin upstream --depth 1 --single-branch --branch main "$upstream" "$proofs"
    git -C "$proofs" config remote.pushDefault origin
fi
cd "$proofs"
if [[ "$(git rev-parse --show-toplevel)" != "$(pwd -P)" || ! -f tools/pnp.sh || ! -f lean/lean-toolchain ]]; then
    echo "Select a pequalnp-proofs checkout with PNP_PROOFS_DIR." >&2
    exit 1
fi
if ! git remote get-url origin >/dev/null 2>&1; then
    git remote add origin "https://github.com/$login/pequalnp-proofs.git"
fi
if ! git remote get-url upstream >/dev/null 2>&1; then
    git remote add upstream "$upstream"
fi
git remote -v
git status --short --branch
cat lean/lean-toolchain
tools/pnp.sh setup
cd lean
lake build checklemma +PEqualNP.Defs
