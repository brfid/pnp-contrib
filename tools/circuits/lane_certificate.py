#!/usr/bin/env python3
"""Specialize foudres's 5×5 subrectangle-lane lower bound to another table.

The donor proves a 12-gate minimum by refuting every subrectangle that needs at least five
gates, from small to large. Each refutation runs a pruned live-wire search whose lanes carry
lower bounds of smaller subrectangles proved earlier in the same file. Lean checks every
node, so the node and lane choice here only affects speed.
"""

import argparse
import hashlib
import itertools
import json
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from lean_candidates import validate_witness  # noqa: E402
from lane_sim import KidSim, Sim  # noqa: E402

DONOR_UNIT = 124063
DONOR_TABLE = 26988014
DONOR_COMMIT = "04367cc34145d6a0a89e31216da6b6f3beea9028"
DONOR_SHA256 = "760816a9ebac3fee505c4dabf6ffc08badd3cecd28456e0fbddef246e9e1520c"
N = 5
NM = N * N
CELL_FULL = (1 << NM) - 1
INP_ALL = [sum(1 << (N * r + c) for c in range(N)) for r in range(N)] + \
          [sum(1 << (N * r + c) for r in range(N)) for c in range(N)]
KERNEL_OPTIONS = "set_option maxRecDepth 100000 in\nset_option maxHeartbeats 0 in"
MIN_NODE = 5       # subrectangles needing fewer gates are left to the search itself
LANE_SLACK = 3     # lanes keep lower bounds of at least K - 3
MAX_LANES = 32


def popcount(x):
    return bin(x).count("1")


def rect_mask(rows, cols):
    return sum(1 << (N * r + c) for r in rows for c in cols)


def subtable(table, rows, cols):
    return sum(1 << (len(cols) * i + j)
               for i, r in enumerate(rows) for j, c in enumerate(cols)
               if table >> (N * r + c) & 1)


def rectangles(table):
    """Nonconstant subrectangles with at least two rows and columns, except the full grid."""
    for nr in range(2, N + 1):
        for rows in itertools.combinations(range(N), nr):
            for nc in range(2, N + 1):
                for cols in itertools.combinations(range(N), nc):
                    if nr == nc == N:
                        continue
                    sub = subtable(table, rows, cols)
                    if 0 < sub < (1 << (nr * nc)) - 1:
                        yield rect_mask(rows, cols), nr, nc, sub


def native_minimum(search, rows, cols, table, cap):
    for budget in range(1, cap + 1):
        result = json.loads(subprocess.run(
            [str(search), str(rows), str(cols), str(table), str(budget), str(budget)],
            capture_output=True, text=True, check=True).stdout)
        if result["status"] == "witness":
            return budget
        if result["status"] != "exhausted":
            raise ValueError(f"unexpected search status {result['status']}")
    return None


def minima(search, table, cap, jobs, cache=None):
    """Exact unrestricted-NOT minimum of each subrectangle, or None above the cap."""
    cache = dict(cache or {})
    todo = sorted((r for r in rectangles(table) if str(r[0]) not in cache), key=lambda r: r[1] * r[2])
    with ThreadPoolExecutor(jobs) as pool:
        for (mask, *_), value in zip(todo, pool.map(
                lambda r: native_minimum(search, r[1], r[2], r[3], cap), todo)):
            cache[str(mask)] = value
    return cache


def mk_pairs(mask, target):
    pos = [b for b in range(NM) if mask >> b & 1 and target >> b & 1]
    neg = [b for b in range(NM) if mask >> b & 1 and not target >> b & 1]
    return [(p, q) for p in pos for q in neg]


def enc(bits):
    return sum(1 << i for i, bit in enumerate(bits) if bit)


def pack_flat(tt, lanes, full):
    return sum(64 ** lane for lane, (m, _) in enumerate(lanes) if (tt & m) == (m if full else 0))


def packed_guard(count):
    return sum(32 * 64 ** lane for lane in range(count))


def packed_binit(budget, lanes):
    return sum((32 + budget - lb) * 64 ** lane for lane, (_, lb) in enumerate(lanes))


def input_wires(mask, lanes, pairs):
    """The donor's mkInpw: distinct nonconstant restricted inputs with their packed fields."""
    seen = []
    for y in (x & mask for x in INP_ALL):
        if y not in (0, mask) and y not in seen:
            seen.append(y)
    wires = []
    for w in seen:
        lo = enc([w >> p & 1 for p, _ in pairs])
        hi = enc([w >> q & 1 for _, q in pairs])
        s1 = lo ^ hi
        a, b = pack_flat(w, lanes, False), pack_flat(w, lanes, True)
        wires.append((w, lo, hi, lo & s1, s1, a, b, a | b))
    return wires


def disj_pair(m60, ws):
    cuts = 0
    for w in ws:
        cuts |= w[3]
    return cuts == m60 or disj_go(m60, ws, 0, 0)


def disj_go(m60, ws, r0, sa):
    if not ws or (r0 | sa) == m60:
        return (r0 | sa) == m60
    w, tail = ws[0], ws[1:]
    suffix = 0
    for x in tail:
        suffix |= x[4]
    r1, s1 = r0 | w[3], sa | (w[2] & w[4])
    first = lambda: (r1 | sa | suffix) == m60 and disj_go(m60, tail, r1, sa)
    second = lambda: (r0 | s1 | suffix) == m60 and disj_go(m60, tail, r0, s1)
    if r1 == r0:
        return second()
    if s1 == sa:
        return first()
    return first() or second()


def sublists(xs):
    """Lean's List.sublists order."""
    out = [[]]
    for x in xs:
        out = out + [l + [x] for l in out]
    return out


def ok_root(l, m60, guard, binit, budget):
    """The donor's okRoot filter."""
    if not l or len(l) > budget + 1:
        return False
    if max(binit - sum(w[7] for w in l), 0) & guard != guard:
        return False
    cuts = 0
    for w in l:
        cuts |= w[4] if len(l) != budget + 1 else w[3]
    return cuts == m60 and (len(l) != budget or disj_pair(m60, l))


def roots(wires, m60, guard, binit, budget):
    return [(l, max(binit - sum(w[7] for w in l), 0))
            for l in sublists(wires) if ok_root(l, m60, guard, binit, budget)]


def plan(table, value, mins):
    """Certificate nodes in proof order: (mask, budget, lanes)."""
    mins = {int(k): v for k, v in mins.items() if v}
    if any(v >= value for v in mins.values()):
        raise ValueError("a subrectangle needs at least the claimed value")
    def proper(mask):
        return [m for m in mins if m & mask == m and m != mask]
    essential = sorted((m for m, v in mins.items()
                        if v >= MIN_NODE and all(mins[s] < v for s in proper(m))),
                       key=lambda m: (popcount(m), m))
    nodes = []
    for mask in essential + [CELL_FULL]:
        budget = value - 1 if mask == CELL_FULL else mins[mask] - 1
        lanes = [m for m in essential if m & mask == m and m != mask and mins[m] >= budget - LANE_SLACK]
        lanes.sort(key=lambda m: (-mins[m], popcount(m), m))
        nodes.append((mask, budget, [(m, mins[m]) for m in lanes[:MAX_LANES]]))
    return nodes


def slice_expr(name, start, count, total):
    """Lean term for name[start:start+count], ending with a plain drop for the last slice."""
    if start == 0 and count >= total:
        return f"({name})"
    if start == 0:
        return f"(({name}).take {count})"
    if start + count >= total:
        return f"(({name}).drop {start})"
    return f"((({name}).drop {start}).take {count})"


def chain(name, fn, pieces, proofs):
    """Combine slice proofs covering name in order into a proof of (name).all fn."""
    if len(pieces) == 1:
        return proofs[0]
    term = proofs[-1]
    for (start, count), proof in reversed(list(zip(pieces[1:-1], proofs[1:-1]))):
        term = f"(all_next {name} {fn} {start} {count} {proof} {term})"
    return f"all_first {name} {fn} {pieces[0][1]} {proofs[0]} {term}"


def group(costs, limit):
    """Consecutive (start, count) groups whose summed cost stays within limit when possible."""
    groups, start, acc = [], 0, 0
    for i, cost in enumerate(costs):
        if i > start and acc + cost > limit:
            groups.append((start, i - start))
            start, acc = i, 0
        acc += cost
    groups.append((start, len(costs) - start))
    return groups


def node_lean(index, mask, budget, lanes, table, max_cost=None):
    target = table & mask
    pairs = mk_pairs(mask, target)
    m60 = (1 << len(pairs)) - 1
    guard, binit = packed_guard(len(lanes)), packed_binit(budget, lanes)
    wires = input_wires(mask, lanes, pairs)
    fields = ",".join(f"⟨{w[0]},{hex(w[1])},{hex(w[2])},{hex(w[3])},{hex(w[4])},{w[5]},{w[6]},{w[7]}⟩"
                      for w in wires)
    lanes_text = "[" + ",".join(f"({m},{lb})" for m, lb in lanes) + "]"
    rs, fn, fk = f"rs_{index}", f"(fn_{index} {budget})", f"(fn_{index} {budget - 1})"
    lines = [
        f"def inpw_{index} : List W := [{fields}]",
        f"abbrev fn_{index} (k : ℕ) (s : St) : Bool := !noptF {mask} {target} {mask ^ target} {hex(m60)} {guard} k s.ls s.pz s.ws",
        f"abbrev {rs} : List St := (inpw_{index}.sublists.filter (okRoot {hex(m60)} {guard} {binit} {budget})).map (fun l => ⟨0, Nat.sub {binit} (sumC l), l⟩)",
        KERNEL_OPTIONS,
        f"lemma chk_{index} : checkNode {mask} {target} {mask ^ target} {hex(m60)} {guard} {binit} {budget} {lanes_text} inpw_{index} = true := by decide +kernel",
    ]
    def decide(name, stmt):
        return [KERNEL_OPTIONS, f"lemma {name} : {stmt} = true := by decide +kernel"]
    if max_cost is None or budget < 4:
        return lines + decide(f"ok_{index}", f"({rs}).all {fn}")
    sim_args = (mask, target, mask ^ target, m60, guard)
    root_list = roots(wires, m60, guard, binit, budget)
    costs = []
    for l, pz in root_list:
        sim = Sim(*sim_args)
        if sim.nopt(budget, 0, pz, l):
            raise ValueError(f"node {index} admits a circuit within budget {budget}")
        costs.append(sim.pairs)
    if sum(costs) <= max_cost:
        return lines + decide(f"ok_{index}", f"({rs}).all {fn}")
    pieces, proofs = [], []
    for start, count in group(costs, max_cost):
        part = f"ok_{index}_r{start}"
        sl = slice_expr(rs, start, count, len(root_list))
        pieces.append((start, count))
        proofs.append(part)
        if count > 1 or costs[start] <= max_cost:
            lines += decide(part, f"{sl}.all {fn}")
            continue
        l, pz = root_list[start]
        kids = KidSim(*sim_args).kids(budget - 1, 0, pz, l)
        kid_costs = []
        for ls, kpz, ws in kids:
            sim = Sim(*sim_args)
            sim.nopt(budget - 1, ls, kpz, ws)
            kid_costs.append(sim.pairs)
        kname = f"kids_{index}_{start}"
        lines.append(f"def {kname} : List St := {sl}.flatMap (kidsL {mask} {hex(m60)} {guard} {budget - 1})")
        kpieces = group(kid_costs, max_cost)
        kproofs = []
        for kstart, kcount in kpieces:
            kpart = f"{kname}_p{kstart}"
            kproofs.append(kpart)
            lines += decide(kpart, f"{slice_expr(kname, kstart, kcount, len(kids))}.all {fk}")
        lines += [f"lemma {kname}_ok : ({kname}).all {fk} = true :=",
                  f"  {chain(kname, fk, kpieces, kproofs)}",
                  f"lemma {part} : {sl}.all {fn} = true :=",
                  f"  expand_refute {mask} {target} {mask ^ target} {hex(m60)} {guard} {budget - 3} {sl} (by decide +kernel) {kname}_ok"]
    lines += [f"lemma ok_{index} : ({rs}).all {fn} = true :=",
              f"  {chain(rs, fn, pieces, proofs)}"]
    return lines


def ball(names):
    term = "(ball_nil)"
    for name in reversed(names):
        term = f"(ball_cons {name} {term})"
    return term


def generate(donor_bytes, unit, table, value, mins, witness, max_cost=40000):
    if hashlib.sha256(donor_bytes).hexdigest() != DONOR_SHA256:
        raise ValueError("donor bytes differ from the pinned revision")
    if value != 12:
        raise ValueError("the donor's search is checked for budgets up to 11, so value must be 12")
    if not 0 < table < CELL_FULL or table == DONOR_TABLE:
        raise ValueError("expected a nonconstant table other than the donor's")
    validate_witness(witness)
    if (witness["rows"], witness["cols"], witness["table"]) != (N, N, table) or len(witness["gates"]) > value:
        raise ValueError("witness does not match the table and value")
    donor = donor_bytes.decode("utf-8")
    old, new = f"V_meta_{DONOR_UNIT}__k12", f"V_meta_{unit}__k{value}"
    head = donor[:donor.index("\ndef inpw_0 ")]
    tail = donor[donor.index("\ntheorem refute_core"):donor.index(f"namespace PEqualNP.Outside.{old}.Wit")]
    if head.count(str(DONOR_TABLE)) != 2 or tail.count(str(DONOR_TABLE)) != 1:
        raise ValueError("unexpected donor layout")
    head = head.replace(old, new).replace(str(DONOR_TABLE), str(table))
    tail = tail.replace(old, new).replace(str(DONOR_TABLE), str(table))
    body, names = [head, ""], {}
    for index, (mask, budget, lanes) in enumerate(plan(table, value, mins)):
        final = mask == CELL_FULL
        body += node_lean(index, mask, budget, lanes, table, max_cost)
        name = "main_refute" if final else f"sub_{index}"
        subject = "CELL_FULL" if final else str(mask)
        body += [f"lemma {name} : SubRefute {subject} {budget} :=",
                 f"  prove_submat chk_{index} {ball([names[m] for m, _ in lanes])} ok_{index}"]
        names[mask] = name
    ops = {"|": "or", "&": "and", "!": "not"}
    gates = ",\n      ".join(f"⟨GateOp.{ops[g[0]]}, [{', '.join(map(str, g[1:]))}]⟩" for g in witness["gates"])
    rep = f"PEqualNP.Represents.Represents (fun (i : Fin 5) (j : Fin 5) => Nat.testBit {table} (5 * i.val + j.val)) C"
    statement = f"""namespace PEqualNP.Outside.{new}.Wit
open PEqualNP.CircuitLowerBounds

def wit : Circuit :=
  ⟨[{gates}], {witness['output']}⟩

lemma legal : PEqualNP.MetaComplexity.FanInTwo wit := by
  simp [PEqualNP.MetaComplexity.FanInTwo, wit]

lemma earlier : PEqualNP.MetaComplexity.NestedCover.ReadsBack 10 wit := by decide

end PEqualNP.Outside.{new}.Wit

open PEqualNP.Outside.{new}.Wit in
theorem PEqualNP.Outside.{new} : (∃ C : PEqualNP.CircuitLowerBounds.Circuit,
  PEqualNP.MetaComplexity.FanInTwo C ∧
  PEqualNP.MetaComplexity.NestedCover.ReadsBack 10 C ∧
  C.size ≤ {value} ∧
  {rep}) ∧
(∀ C : PEqualNP.CircuitLowerBounds.Circuit,
  PEqualNP.MetaComplexity.FanInTwo C →
  PEqualNP.MetaComplexity.NestedCover.ReadsBack 10 C →
  {rep} →
  {value} ≤ C.size) := by
  refine ⟨⟨wit, legal, earlier, by decide, by decide +kernel⟩, ?_⟩
  intro C hf _ hr
  by_contra hlt
  exact PEqualNP.Outside.{new}_aux.refute_core C
    (fun g hg => ⟨(hf g hg).1, (hf g hg).2⟩)
    (by omega) hr
"""
    return "\n".join(body) + tail + "\n" + statement


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    sub = commands.add_parser("minima", help="exact minima of every subrectangle by native search")
    sub.add_argument("search", type=Path, help="compiled tools/circuits/search.cpp")
    sub.add_argument("table", type=int)
    sub.add_argument("out", type=Path, help="JSON cache, extended in place")
    sub.add_argument("--cap", type=int, default=11)
    sub.add_argument("--jobs", type=int, default=4)
    sub = commands.add_parser("generate", help="write the specialized proof")
    sub.add_argument("donor", type=Path)
    sub.add_argument("unit", type=int, help="number of the L-meta unit")
    sub.add_argument("table", type=int)
    sub.add_argument("value", type=int)
    sub.add_argument("minima", type=Path)
    sub.add_argument("witness", type=Path)
    sub.add_argument("--max-cost", type=int, default=40000,
                     help="simulated work per kernel declaration before a node is split")
    args = parser.parse_args()
    try:
        if args.command == "minima":
            cache = json.loads(args.out.read_text()) if args.out.exists() else {}
            cache = minima(args.search, args.table, args.cap, args.jobs, cache)
            args.out.write_text(json.dumps(cache, indent=0, sort_keys=True) + "\n")
            print(f"{len(cache)} subrectangles; largest minimum {max(v or 0 for v in cache.values())}")
        else:
            print(generate(args.donor.read_bytes(), args.unit, args.table, args.value,
                           json.loads(args.minima.read_text()),
                           json.loads(args.witness.read_text()), args.max_cost), end="")
    except (KeyError, OSError, TypeError, ValueError, subprocess.CalledProcessError) as exc:
        parser.exit(2, f"{parser.prog}: {exc}\n")


if __name__ == "__main__":
    main()
