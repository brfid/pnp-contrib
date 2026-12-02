#!/usr/bin/env python3
"""Run the upstream local grader on a trusted proof in a prepared checkout."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

from pnp_public import OUTSIDE, UNIT, get_desk


def run_node(proofs, script, *args):
    env = os.environ.copy()
    env.pop("PEQUALNP_REPO_ROOT", None)
    return subprocess.run(
        ["node", proofs / script, *args],
        cwd=proofs / "lean",
        env=env,
        stdout=subprocess.PIPE,
        text=True,
        encoding="utf-8",
        errors="replace",
    )


def guard(proofs, mode, *args):
    result = run_node(proofs, ".github/scripts/outside-guard.mjs", mode, *args)
    lines = result.stdout.rstrip("\n").splitlines()
    if result.returncode or not lines or lines[-1] != f"GUARD OK: {mode}":
        print(result.stdout, end="", file=sys.stderr)
        raise ValueError(f"{mode} guard did not pass (exit {result.returncode})")
    print(result.stdout, end="", flush=True)


def report_verdict(result, unit, kind, module, digest):
    lines = result.stdout.rstrip().splitlines()
    final = lines[-1] if lines else ""
    if result.returncode == 1 and final.startswith("REJECTED"):
        print(result.stdout, end="")
        print(f"LOCAL REJECTED {unit} SHA-256 {digest}")
        return 1
    if result.returncode or not final.startswith(f"ACCEPTED ({kind}): {module};"):
        print(result.stdout, end="", file=sys.stderr)
        raise ValueError(f"checker did not return an acceptance or rejection (exit {result.returncode})")

    manifest_line = next((line for line in lines if line.startswith("MANIFEST ")), "")
    if not manifest_line:
        raise ValueError("checker did not report the checked source manifest")
    manifest = json.loads(manifest_line.removeprefix("MANIFEST "))
    rests_on = manifest.get("rests_on") if isinstance(manifest, dict) else None
    if not isinstance(rests_on, list) or {"module": module, "sha256": digest} not in rests_on:
        raise ValueError("checker source manifest did not match the proof SHA-256")

    print(result.stdout, end="")
    print(f"LOCAL ACCEPTED {unit} SHA-256 {digest}")
    return 0


def verify(unit, filename, proofs, row):
    relative = Path(filename)
    if relative.parent.as_posix() != OUTSIDE or relative.suffix != ".lean":
        raise ValueError(f"proof must be a repository-relative {OUTSIDE}/FILE.lean path")
    source = proofs / relative
    if source.resolve(strict=True) != source:
        raise ValueError("proof and its parent directories must not be symlinks")
    original = source.read_bytes()
    digest = hashlib.sha256(original).hexdigest()

    with tempfile.TemporaryDirectory(prefix="pnp-check-") as directory:
        inputs = Path(directory)
        gap_data = inputs / "row.json"
        if row is None:
            gap_data.write_text(json.dumps(get_desk("row", unit)), encoding="utf-8")
            print("Statement source: current public desk response", flush=True)
        else:
            gap_data.write_bytes(row.read_bytes())
            print("Statement source: saved public row (historical or caller-supplied)", flush=True)

        # Let the gap guard choose check/refute from the row, or validate the requested reduction.
        wanted = ["reduce"] if relative.name.startswith("R_") else []
        guard(proofs, "gap", gap_data, unit, relative.as_posix(), inputs, *wanted)
        kind_path = inputs / "checker.kind"
        if not kind_path.exists():  # Earlier guards recorded check/refute/reduce in gap.kind.
            kind_path = inputs / "gap.kind"
        kind = kind_path.read_text(encoding="utf-8").strip()
        if kind not in {"check", "refute", "reduce"}:
            raise ValueError("gap guard returned an unrecognized checker kind")
        snapshot = inputs / "proof.lean"
        snapshot.write_bytes(original)
        imports = inputs / "imports.json"
        guard(proofs, "imports", snapshot, imports, relative.as_posix(), kind)
        guard(proofs, "closure", proofs, imports, relative.as_posix(), inputs, kind)
        if source.read_bytes() != original:
            raise ValueError("proof changed before the checker ran")

        result = run_node(proofs, "tools/check-lean.mjs", source, inputs / "statement.txt", kind)
        if source.read_bytes() != original:
            raise ValueError("proof changed while the checker ran")

    module = ".".join(relative.with_suffix("").parts[1:])
    return report_verdict(result, unit, kind, module, digest)


def main():
    parser = argparse.ArgumentParser(
        description=__doc__,
        epilog="A saved row checks its recorded statement and says nothing about current desk eligibility. "
               "Lean can execute code during compilation. Use this on trusted source, in a prepared proofs checkout.",
    )
    parser.add_argument("unit")
    parser.add_argument("proof", metavar=f"{OUTSIDE}/FILE.lean")
    default = Path(__file__).resolve().parent.parent / ".local" / "pequalnp-proofs"
    parser.add_argument("--proofs", type=Path, default=os.environ.get("PNP_PROOFS_DIR") or default,
                        help="proofs checkout (default PNP_PROOFS_DIR or .local/pequalnp-proofs)")
    parser.add_argument("--row", type=Path, help="saved public desk row JSON instead of a live read")
    args = parser.parse_args()
    if not UNIT.fullmatch(args.unit):
        parser.error("unit must be a desk ID such as L-meta-123963")
    try:
        return verify(args.unit, args.proof, args.proofs.expanduser().resolve(), args.row)
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        print(f"LOCAL CHECK INCOMPLETE: {exc}", file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        print("LOCAL CHECK INCOMPLETE: interrupted", file=sys.stderr)
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
