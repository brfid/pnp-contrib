#!/usr/bin/env python3
"""Transfer an accepted bounded-NOT lane certificate to a sibling unit with the same table.

Several 6×6 bounded-NOT proofs on main refute every fan-in-two AND/OR/NOT circuit below the
value with foudres's subrectangle-lane search, which places no limit on NOT gates. Only the
final theorem adds the NOT bound. When the desk posts the same table without that bound at the
same value, the certificate carries over: this rewrites the namespace and the final statement
from the desk template, and drops the NOT-count hypothesis, its witness lemma and its import.
Lean rechecks everything, so a wrong match fails the check rather than proving a false claim.
"""

import argparse
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from pnp_public import get_desk  # noqa: E402


def transfer(source, old_name, new_name, template, value):
    """Return the transferred Lean source, or raise ValueError when the layout differs."""
    if source.count(f"theorem PEqualNP.Outside.{old_name} :") != 1:
        raise ValueError("final theorem not found")
    text = source.replace(old_name, new_name)
    head, rest = text.split(f"theorem PEqualNP.Outside.{new_name} :", 1)
    old_statement, proof = rest.split(" := by", 1)
    if "notCount C" not in old_statement:
        raise ValueError("source statement has no NOT bound")
    statement = template.replace("@@VALUE@@", str(value))
    for line in old_statement.splitlines():
        if "notCount" in line:
            continue
        if line.strip() and line.strip().rstrip(" ∧→)").strip() not in statement:
            raise ValueError(f"target statement lacks source clause: {line.strip()}")
    bound = re.search(r"PEqualNP\.NotBracket\.notCount C ≤ (\d+) ∧", statement)
    if bound:
        # Bounded target: keep the NOT witness lemma with the target's bound; Lean's decide
        # rechecks that the source witness meets it.
        head, n = re.subn(r"(\nlemma oneNot : PEqualNP\.NotBracket\.notCount \w+ ≤ )\d+( := by decide\n)",
                          rf"\g<1>{bound.group(1)}\g<2>", head)
        if n != 1 or statement.count("notCount C") != 2:
            raise ValueError("NOT witness lemma or target NOT clauses not found")
        return head + f"theorem PEqualNP.Outside.{new_name} : {statement} := by" + proof
    if "notCount" in statement:
        raise ValueError("target statement bounds NOT gates in an unexpected form")
    proof, n = re.subn(r"((?:PEqualNP\.Outside\.\S+?_aux\.)?)oneNot, ", "", proof, count=1)
    if n != 1:
        raise ValueError("NOT witness argument not found in the final proof")
    proof, n = re.subn(r"intro C hf _ _ hr", "intro C hf _ hr", proof, count=1)
    if n != 1:
        raise ValueError("final intro pattern not found")
    head, n = re.subn(r"\nlemma oneNot : PEqualNP\.NotBracket\.notCount \w+ ≤ \d+ := by decide\n", "\n", head)
    if n != 1:
        raise ValueError("NOT witness lemma not found")
    head = head.replace("import PEqualNP.Defs.NotBracket\n", "", 1)
    out = head + f"theorem PEqualNP.Outside.{new_name} : {statement} := by" + proof
    if "NotBracket" in out:
        raise ValueError("NotBracket is still referenced")
    return out


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path, help="accepted bounded-NOT proof on main")
    parser.add_argument("unit", help="unrestricted sibling unit, such as L-meta-125214")
    parser.add_argument("--row", type=Path, help="saved desk row JSON instead of the live row")
    args = parser.parse_args()
    row = json.loads(args.row.read_text())["gaps"][0] if args.row else get_desk("row", args.unit)["gaps"][0]
    match = re.fullmatch(r"V_meta_(\d+)__k(\d+)", args.source.stem)
    if not match:
        sys.exit("source must be named V_meta_<unit>__k<value>.lean")
    value = int(match.group(2))
    if not 0 <= value <= row["value_max"]:
        sys.exit("value exceeds the unit's value_max")
    new = Path(row["file_form"].replace("<k>", str(value))).stem
    for module in re.findall(r"^import (\S+)", args.source.read_text(), re.M):
        if module not in row["imports"] and (module != "PEqualNP.Defs.NotBracket" or "notCount" in row["template"]):
            sys.exit(f"import {module} is not allowed for {args.unit}")
    try:
        print(transfer(args.source.read_text(), args.source.stem, new, row["template"], value), end="")
    except ValueError as error:
        sys.exit(f"sibling_transfer.py: {error}")


if __name__ == "__main__":
    main()
