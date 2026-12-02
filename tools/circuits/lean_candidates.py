#!/usr/bin/env python3
"""Validate a circuit witness or render a Lean candidate."""

import argparse
import hashlib
import json
import re
from pathlib import Path


KERNEL_SEARCH_OPTIONS = "set_option maxRecDepth 100000 in\nset_option maxHeartbeats 0 in\n"


def natural(value, name):
    if type(value) is not int or value < 0:
        raise ValueError(f"{name} must be a nonnegative integer")
    return value


def grid(rows, cols, table):
    natural(rows, "rows")
    natural(cols, "cols")
    if not rows or not cols or rows * cols > 64:
        raise ValueError("expected a nonempty grid of at most 64 cells")
    full = (1 << (rows * cols)) - 1
    if natural(table, "table") > full:
        raise ValueError("table does not fit the grid")
    return full


def input_words(rows, cols):
    inputs = [0] * (rows + cols)
    for row in range(rows):
        for col in range(cols):
            cell = 1 << (cols * row + col)
            inputs[row] |= cell
            inputs[rows + col] |= cell
    return inputs


def validate_witness(witness):
    """Replay every gate on all one-hot input pairs and enforce both budgets."""
    if witness["status"] != "witness":
        raise ValueError("expected a witness result")
    rows, cols, table = (witness[key] for key in ("rows", "cols", "table"))
    full = grid(rows, cols, table)
    gates, output = witness["gates"], natural(witness["output"], "output")
    gate_budget = natural(witness["gate_budget"], "gate budget")
    not_budget = natural(witness["not_budget"], "NOT budget")
    if not isinstance(gates, list) or len(gates) > gate_budget:
        raise ValueError("invalid gates or gate budget exceeded")
    wires = input_words(rows, cols)
    nots = 0
    arities = {"&": 2, "|": 2, "!": 1}
    for gate in gates:
        if not isinstance(gate, list) or not gate or not isinstance(gate[0], str):
            raise ValueError("invalid gate")
        op, *args = gate
        if op not in arities or len(args) != arities[op]:
            raise ValueError("invalid operation or arity")
        if any(natural(arg, "operand") >= len(wires) for arg in args):
            raise ValueError("gate operand must name an earlier wire")
        if op == "!":
            nots += 1
            wires.append(full ^ wires[args[0]])
        elif op == "&":
            wires.append(wires[args[0]] & wires[args[1]])
        else:
            wires.append(wires[args[0]] | wires[args[1]])
    if nots > not_budget:
        raise ValueError("NOT budget exceeded")
    if output >= len(wires) or wires[output] != table:
        raise ValueError("output wire does not realize the table")


def module_name(name):
    if not re.fullmatch(r"[A-Za-z][A-Za-z0-9_]*", name):
        raise ValueError("expected a single ASCII Lean module basename")
    return f"PEqualNP.Outside.{name}"


def lean_upper(witness, name):
    """Render a concrete existential upper bound using the project definitions."""
    validate_witness(witness)
    module = module_name(name)
    rows, cols, table = (witness[key] for key in ("rows", "cols", "table"))
    ops = {"&": "and", "|": "or", "!": "not"}
    gates = ", ".join(f"⟨.{ops[op]}, {args}⟩" for op, *args in witness["gates"])
    output = witness["output"]
    budget, nots = witness["gate_budget"], witness["not_budget"]
    table_expr = f"(fun (i : Fin {rows}) (j : Fin {cols}) => Nat.testBit {table} ({cols} * i.val + j.val))"
    fan_in_proof = "simp [witness] at hg"
    if witness["gates"]:
        patterns = " | ".join("rfl" for _ in witness["gates"])
        fan_in_proof += f"\n    rcases hg with {patterns} <;> simp"
    return f"""import Mathlib
import PEqualNP.Defs
import PEqualNP.Defs.NotBracket

namespace {module}

def witness : PEqualNP.CircuitLowerBounds.Circuit := ⟨[{gates}], {output}⟩

end {module}

set_option maxRecDepth 100000 in
open PEqualNP.CircuitLowerBounds PEqualNP.MetaComplexity PEqualNP.Represents {module} in
theorem {module} :
    ∃ C : Circuit,
      FanInTwo C ∧ NestedCover.ReadsBack {rows + cols} C ∧
      PEqualNP.NotBracket.notCount C ≤ {nots} ∧ C.size ≤ {budget} ∧
      Represents {table_expr} C := by
  refine ⟨witness, ?_, ?_, by decide +kernel, by decide +kernel, ?_⟩
  · intro g hg
    {fan_in_proof}
  · unfold NestedCover.ReadsBack NestedCover.gateAt
    decide +kernel
  · unfold Represents
    decide +kernel
"""


def pair_points(pairs):
    """Pack the positive endpoints first, followed by the negative endpoints."""
    return [positive for positive, _ in pairs] + [negative for _, negative in pairs]


def pair_data(rows, cols, table):
    """Order positive/negative pairs by Hamming distance and then cell index."""
    grid(rows, cols, table)
    positive = [cell for cell in range(rows * cols) if (table >> cell) & 1]
    negative = [cell for cell in range(rows * cols) if not ((table >> cell) & 1)]
    if not positive or not negative:
        raise ValueError("pair encoding requires a nonconstant table")
    pairs = [(divmod(p, cols), divmod(n, cols)) for p in positive for n in negative]
    pairs.sort(key=lambda pair: (sum(p != n for p, n in zip(*pair)), pair))
    words = [0] * (rows + cols)
    for index, (row, col) in enumerate(pair_points(pairs)):
        words[row] |= 1 << index
        words[rows + col] |= 1 << index
    count = len(pairs)
    return {"pairs": pairs, "input_words": words, "goal": (1 << count) - 1,
            "domain": (1 << (2 * count)) - 1}


def splice_root_checks(template, budget, roots, batch_size):
    """Compute root coverage and per-batch rejections inside the Lean kernel."""
    marker = "-- INSERT ROOT CHECKS"
    if template.count(marker) != 1 or marker not in template.splitlines():
        raise ValueError(f"template needs exactly one standalone {marker!r} marker")
    natural(budget, "budget")
    if (not natural(batch_size, "batch size") or not isinstance(roots, list) or
            any(not isinstance(root, list) for root in roots)):
        raise ValueError("expected a positive batch size and a list of root lists")
    labels = ["[" + ", ".join(hex(natural(word, "word")) for word in root) + "]" for root in roots]
    defs, batch_names, checks = [], [], []
    for i, start in enumerate(range(0, len(labels), batch_size)):
        name = f"rootBatch_{i}"
        batch_names.append(name)
        defs.append(f"def {name} : List (List ℕ) := [{', '.join(labels[start:start + batch_size])}]")
        checks.append(f"{KERNEL_SEARCH_OPTIONS}theorem {name}_ok : "
                      f"{name}.all (fun l => !nopt {budget} l) = true := by\n"
                      "  decide +kernel")
    root_list = " ++ ".join(batch_names) or "[]"
    coverage = KERNEL_SEARCH_OPTIONS + f"theorem roots_eq_list : ROOTS = ({root_list}) := by\n  decide +kernel"
    if len(batch_names) > 1:
        rules = ", ".join(["List.all_append", *(f"{name}_ok" for name in batch_names),
                           "Bool.true_and"])
        combine_proof = f"simp only [{rules}]"
    elif batch_names:
        combine_proof = f"exact {batch_names[0]}_ok"
    else:
        combine_proof = "rfl"
    combined = (KERNEL_SEARCH_OPTIONS + f"theorem roots_ok : ROOTS.all (fun l => !nopt {budget} l) = true := by\n"
                f"  rw [roots_eq_list]\n  {combine_proof}")
    return template.replace(marker, "\n\n".join([*defs, coverage, *checks, combined]))


DONOR_COMMIT = "cab9c39fcc48118a0fa5b0fdf4b0649d1a35f141"
DONOR_SHA256 = "9b8d6807c222ad3ee5910dc274f7c16c47abbc2b681b5c041082de26ecb9e6fe"


def lean_word(value):
    """Assemble a big Nat from 64-bit limbs for kernel reduction."""
    limbs = []
    while value > (1 << 64) - 1:
        limbs.append(value & ((1 << 64) - 1))
        value >>= 64
    term = hex(value)
    for limb in reversed(limbs):
        term = f"Nat.lor (Nat.shiftLeft ({term}) 64) {hex(limb)}"
    return term


def donor_lower(donor_bytes, rows, cols, table, budget, name, not_budget=None, root=None):
    """Specialize the pinned donor's unrestricted-NOT refutation core."""
    if hashlib.sha256(donor_bytes).hexdigest() != DONOR_SHA256:
        raise ValueError("donor bytes differ from the pinned revision")
    if not 2 <= rows <= 6 or not 2 <= cols <= 6:
        raise ValueError("donor requires 2 through 6 rows and columns")
    natural(budget, "gate budget")
    if not_budget is not None:
        natural(not_budget, "NOT budget")
    if root is not None:
        natural(root, "root index")
    module = module_name(name)
    donor = donor_bytes.decode("utf-8")
    data = pair_data(rows, cols, table)
    pairs = data["pairs"]
    count = len(pairs)
    words = [data["goal"], 1 << count, data["domain"],
             data["domain"] ^ data["goal"], *data["input_words"]]
    points = pair_points(pairs)

    # Keep the circuit-to-live-state bridge, and replace the old table and projection certificate.
    core = donor[:donor.index("\ntheorem all_step ")]
    core = re.sub(r"(?m)^def bigNat_\d+ : Nat := .*\n", "", core)
    core = core.replace(
        "namespace PEqualNP.Outside.V_meta_124799__k13_aux\n",
        f"namespace {module}\n" + "".join(
            f"def bigNat_{i} : Nat := {lean_word(word)}\n" for i, word in enumerate(words)),
    )
    core = core.replace("def P : ℕ := 288", f"def P : ℕ := {count}")
    core = re.sub(r"(?m)^def rows2P .*", f"def rows2P : List (Fin 6 × Fin 6) := {points}", core)
    core = core.replace("Fin 6 × Fin 6", f"Fin {rows} × Fin {cols}")
    core = re.sub(r"(?m)^def INP2P : List ℕ := .*",
                  "def INP2P : List ℕ := [" +
                  ", ".join(f"bigNat_{i+4}" for i in range(rows + cols)) + "]", core)
    core = core.replace("l.length (12 + 1)", f"l.length ({budget} + 1)")
    core = core.replace("l.length 12 then", f"l.length {budget} then")
    core = core.replace("w.length = 12", f"w.length = {rows + cols}")
    core = core.replace("List.range 12", f"List.range {rows + cols}")
    core = core.replace("6243879941", str(table)).replace("6 * p.1.val", f"{cols} * p.1.val")
    core = core.replace("-- The monotone witness is from b-chase's",
                        "-- The donor's omitted monotone witness is from b-chase's")
    core = core.replace("-- This proof restricts the Boolean tables and accounts for the gates the restriction removes.",
                        f"-- Modified from brfid's V_meta_124799__k13 (PR 136812, {DONOR_COMMIT}).\n"
                        "-- Apache-2.0. Table and search budget specialized; projection certificate replaced.")

    if root is not None:
        return core + f"""
end CircP
end {module}

{KERNEL_SEARCH_OPTIONS}open {module} in
theorem {module} :
    ((ROOTS.drop {root}).take 1).length = 1 ∧
    ((ROOTS.drop {root}).take 1).all (fun l => !nopt {budget} l) = true := by
  decide +kernel
"""

    bridge = donor[donor.index("theorem refute_core "):donor.index("\n\ndef witC ")]
    bridge = bridge.replace("C.size ≤ 12", f"C.size ≤ {budget}")
    bridge = bridge.replace("fun u v : Fin 6", f"fun (u : Fin {rows}) (v : Fin {cols})")
    bridge = bridge.replace("6243879941", str(table)).replace("6 * u.val", f"{cols} * u.val")
    bridge = bridge.replace("i < 12", f"i < {rows + cols}")
    bridge = bridge.replace("hF 12 X2P", f"hF {rows + cols} X2P")
    bridge = bridge.replace("M60 12", f"M60 {budget}")
    bridge = bridge.replace("12 + 1", f"{budget} + 1")
    limit_options = (f"  NestedCover.ReadsBack {rows + cols} C →\n"
                     f"  PEqualNP.NotBracket.notCount C ≤ {not_budget} →\n"
                     if not_budget is not None else "")
    assumptions = " _ _" if not_budget is not None else ""
    return core + f"""
{KERNEL_SEARCH_OPTIONS}theorem roots_ok : ROOTS.all (fun l => !nopt {budget} l) = true := by
  decide +kernel

lemma roots_no_live : ∀ l ∈ ROOTS, l.Nodup → ¬live bopP uopP M60 {budget} l.toFinset := by
  intro l hl hnd hlive
  have h1 := nopt_complete {budget} l hnd hlive
  have h2 := List.all_eq_true.mp roots_ok l hl
  rw [h1] at h2
  exact Bool.noConfusion h2

{bridge}
end CircP
end {module}

open PEqualNP.CircuitLowerBounds PEqualNP.MetaComplexity PEqualNP.Represents {module} in
theorem {module} :
    ∀ C : Circuit, FanInTwo C →
{limit_options}    Represents (fun (i : Fin {rows}) (j : Fin {cols}) => Nat.testBit {table} ({cols} * i.val + j.val)) C →
    {budget + 1} ≤ C.size := by
  intro C hF{assumptions} hrep
  by_contra! h
  exact refute_core C (fun g hg => ⟨(hF g hg).1, (hF g hg).2, by simp [NT]⟩) (by omega) hrep
"""


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    for command in ("verify", "upper"):
        sub = commands.add_parser(command)
        sub.add_argument("witness", type=Path)
        if command == "upper":
            sub.add_argument("name")
    sub = commands.add_parser("pairs")
    sub.add_argument("rows", type=int)
    sub.add_argument("cols", type=int)
    sub.add_argument("table", type=int)
    sub = commands.add_parser("roots")
    sub.add_argument("template", type=Path)
    sub.add_argument("roots", type=Path)
    sub.add_argument("budget", type=int)
    sub.add_argument("--batch-size", type=int, default=1)
    sub = commands.add_parser("donor")
    sub.add_argument("donor_file", type=Path)
    sub.add_argument("rows", type=int)
    sub.add_argument("cols", type=int)
    sub.add_argument("table", type=int)
    sub.add_argument("budget", type=int)
    sub.add_argument("name")
    sub.add_argument("--not-budget", type=int, choices=[1])
    sub.add_argument("--root", type=int, help="only check this zero-based root for benchmarking")
    args = parser.parse_args()

    try:
        if args.command == "donor":
            print(donor_lower(args.donor_file.read_bytes(), args.rows, args.cols, args.table,
                              args.budget, args.name, args.not_budget, args.root), end="")
        elif args.command == "roots":
            print(splice_root_checks(args.template.read_text(), args.budget,
                                     json.loads(args.roots.read_text()), args.batch_size), end="")
        elif args.command == "pairs":
            print(json.dumps(pair_data(args.rows, args.cols, args.table)))
        else:
            witness = json.loads(args.witness.read_text())
            if args.command == "verify":
                validate_witness(witness)
                print("Witness replay passed.")
            else:
                print(lean_upper(witness, args.name), end="")
    except (KeyError, OSError, TypeError, ValueError) as exc:
        parser.exit(2, f"{parser.prog}: {exc}\n")


if __name__ == "__main__":
    main()
