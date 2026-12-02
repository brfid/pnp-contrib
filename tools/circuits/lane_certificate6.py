#!/usr/bin/env python3
"""Specialize the 6×6 subrectangle-lane lower bound of L-meta-124908 to another table.

TheLarkInn's merged proof of L-meta-124908 runs foudres's lane engine (from L-meta-124063) on a
6×6 grid. It refutes every circuit below the value with unrestricted NOT gates, so the same
certificate serves the unrestricted, one-NOT and two-NOT statements of a table when a witness
at the value obeys the statement's NOT bound. This reuses the node planner and kernel splitting
of `lane_certificate.py`; Lean checks every node.
"""

import argparse
import hashlib
import json
import re
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import lane_certificate as lc  # noqa: E402
from lean_candidates import validate_witness  # noqa: E402

DONOR_UNIT = 124908
DONOR_TABLE = 13113017070
DONOR_COMMIT = "3cd15bbafc5114d4f48465544e3eeaa1fb69fa96"
DONOR_SHA256 = "1b00be8df413f5d5ab103bdec242ca38f5d89b338ce74889d01fedc749e8b058"
MAX_BUDGET = 30          # the donor's checkNode accepts budgets up to 30


def configure():
    lc.N = 6
    lc.NM = 36
    lc.CELL_FULL = (1 << 36) - 1
    lc.INP_ALL = [sum(1 << (6 * r + c) for c in range(6)) for r in range(6)] + \
                 [sum(1 << (6 * r + c) for r in range(6)) for c in range(6)]


def statement_parts(template, value):
    """The desk statement with the value, and the counts of witness facts and hypotheses."""
    statement = template.replace("@@VALUE@@", str(value))
    exists, forall = statement.split(") ∧\n(∀", 1)
    facts = exists.count(" ∧") + 1          # conjuncts of the existential, including Represents
    hyps = forall.count(" →")               # hypotheses before the size conclusion
    return statement, facts, hyps


def not_count(witness):
    return sum(1 for g in witness["gates"] if g[0] == "!")


def needed(nodes):
    """Nodes the full-grid refutation depends on through its lanes, in proof order."""
    lanes = {mask: [m for m, _ in ls] for mask, _, ls in nodes}
    keep, todo = set(), [lc.CELL_FULL]
    while todo:
        mask = todo.pop()
        if mask not in keep:
            keep.add(mask)
            todo += lanes[mask]
    return [node for node in nodes if node[0] in keep]


def generate(donor_bytes, unit, table, value, mins, witness, template, max_cost=40000):
    if hashlib.sha256(donor_bytes).hexdigest() != DONOR_SHA256:
        raise ValueError("donor bytes differ from the pinned revision")
    if not 2 <= value <= MAX_BUDGET + 1:
        raise ValueError("value outside the donor's checked budgets")
    if not 0 < table < lc.CELL_FULL or table == DONOR_TABLE:
        raise ValueError("expected a nonconstant 6×6 table other than the donor's")
    validate_witness(witness)
    if (witness["rows"], witness["cols"], witness["table"]) != (6, 6, table) or len(witness["gates"]) > value:
        raise ValueError("witness does not match the table and value")
    bound = re.search(r"notCount C ≤ (\d+)", template)
    if bound and not_count(witness) > int(bound.group(1)):
        raise ValueError("witness uses more NOT gates than the statement allows")
    if f"Nat.testBit {table} " not in template:
        raise ValueError("template is for another table")
    donor = donor_bytes.decode("utf-8")
    old, new = f"V_meta_{DONOR_UNIT}__k13", f"V_meta_{unit}__k{value}"
    head = donor[:donor.index("\ndef bank")]
    core = donor[donor.index("\ntheorem refute_core"):donor.index("\nend CircP")]
    if head.count(str(DONOR_TABLE)) != 2 or core.count(str(DONOR_TABLE)) != 1:
        raise ValueError("unexpected donor layout")
    for text, count in (("(hs : C.size ≤ 12)", 1), ("12 X_FULL", 1), ("exact stage4095 hb", 1)):
        if core.count(text) != count:
            raise ValueError("unexpected refute_core layout")
    budget = value - 1
    head = head.replace(old, new).replace(str(DONOR_TABLE), str(table))
    core = (core.replace(str(DONOR_TABLE), str(table))
            .replace("(hs : C.size ≤ 12)", f"(hs : C.size ≤ {budget})")
            .replace("12 X_FULL", f"{budget} X_FULL")
            .replace("exact stage4095 hb", "exact main_refute hb"))
    if "import PEqualNP.Defs.NotBracket" in head and not bound:
        head = head.replace("import PEqualNP.Defs.NotBracket\n", "", 1)
    body, names = [head, ""], {}
    for index, (mask, nbudget, lanes) in enumerate(needed(lc.plan(table, value, mins))):
        final = mask == lc.CELL_FULL
        body += lc.node_lean(index, mask, nbudget, lanes, table, max_cost)
        name = "main_refute" if final else f"sub_{index}"
        subject = "CELL_FULL" if final else str(mask)
        body += [f"lemma {name} : SubRefute {subject} {nbudget} :=",
                 f"  prove_submat chk_{index} {lc.ball([names[m] for m, _ in lanes])} ok_{index}"]
        names[mask] = name
    statement, facts, hyps = statement_parts(template, value)
    ops = {"|": "or", "&": "and", "!": "not"}
    gates = ",\n    ".join(f"⟨GateOp.{ops[g[0]]}, [{', '.join(map(str, g[1:]))}]⟩" for g in witness["gates"])
    decides = ", ".join(["by decide +kernel"] * (facts - 1))
    holes = " ".join(["_"] * (hyps - 2))
    tail = f"""
end CircP

def witness : Circuit :=
  ⟨[{gates}], {witness['output']}⟩

theorem witnessFan : PEqualNP.MetaComplexity.FanInTwo witness := by
  simp [PEqualNP.MetaComplexity.FanInTwo, witness]

end PEqualNP.Outside.{new}

open PEqualNP.Outside.{new} in
theorem PEqualNP.Outside.{new} : {statement} := by
  refine ⟨⟨witness, witnessFan, {decides}⟩, ?_⟩
  intro C hf {holes} hr
  by_contra small
  exact refute_core C (fun g hg => ⟨(hf g hg).1, (hf g hg).2⟩) (by omega) hr
"""
    return "\n".join(body) + core + tail


def main():
    configure()
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    sub = commands.add_parser("minima", help="exact minima of every subrectangle by native search")
    sub.add_argument("search", type=Path, help="compiled tools/circuits/search.cpp")
    sub.add_argument("table", type=int)
    sub.add_argument("out", type=Path, help="JSON cache, extended in place")
    sub.add_argument("--cap", type=int, default=12)
    sub.add_argument("--jobs", type=int, default=4)
    sub = commands.add_parser("generate", help="write the specialized proof")
    sub.add_argument("donor", type=Path)
    sub.add_argument("row", type=Path, help="desk row JSON for the unit")
    sub.add_argument("value", type=int)
    sub.add_argument("minima", type=Path)
    sub.add_argument("witness", type=Path)
    sub.add_argument("--max-cost", type=int, default=40000,
                     help="simulated work per kernel declaration before a node is split")
    args = parser.parse_args()
    try:
        if args.command == "minima":
            cache = json.loads(args.out.read_text()) if args.out.exists() else {}
            cache = lc.minima(args.search, args.table, args.cap, args.jobs, cache)
            args.out.write_text(json.dumps(cache, indent=0, sort_keys=True) + "\n")
            print(f"{len(cache)} subrectangles; largest minimum {max(v or 0 for v in cache.values())}")
        else:
            row = json.loads(args.row.read_text())
            row = row["gaps"][0] if "gaps" in row else row
            unit = int(row["id"].rsplit("-", 1)[1])
            table = int(re.search(r"Nat\.testBit (\d+) ", row["template"]).group(1))
            print(generate(args.donor.read_bytes(), unit, table, args.value,
                           json.loads(args.minima.read_text()), json.loads(args.witness.read_text()),
                           row["template"], args.max_cost), end="")
    except (KeyError, OSError, TypeError, ValueError, subprocess.CalledProcessError) as exc:
        parser.exit(2, f"{parser.prog}: {exc}\n")


if __name__ == "__main__":
    main()
