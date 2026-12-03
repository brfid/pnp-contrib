#!/usr/bin/env python3
"""Specialize Demi Plessas's 6×6 input-split lane proof of L-meta-125483 to another table.

Demi's merged proof runs foudres's lane engine (as adapted by TheLarkInn for 6×6) with two
additions: sub-refutations restricted to a subset of the twelve input wires, transported
between symmetric subrectangles by row and column permutations, and a final step split by the
exact set of input wires a minimal circuit reads. Most final roots fail the engine's root
filter outright, because one lane's restricted lower bound plus the number of read inputs that
are constant on that lane exceeds the budget. This planner chooses those lanes by native
search and simulates every remaining root; Lean checks every node.
"""

import argparse
import hashlib
import itertools
import json
import re
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import lane_certificate as lc  # noqa: E402
from lane_sim import Sim  # noqa: E402
from lean_candidates import validate_witness  # noqa: E402

DONOR_UNIT = 125483
DONOR_TABLE = 18192881768
DONOR_COMMIT = "1cc98c10da"
DONOR_SHA256 = "5fa5c9f4a44965e5237a79c77c15337a506bd52a89797f68f4a1066dc04ed1ec"
N = 6
NM = 36
FULL = (1 << NM) - 1
ROWS = [sum(1 << (N * r + c) for c in range(N)) for r in range(N)]
COLS = [sum(1 << (N * r + c) for r in range(N)) for c in range(N)]
INP = ROWS + COLS
ALL_INPUTS = (1 << 12) - 1
KOPT = "set_option maxRecDepth 100000 in\nset_option maxHeartbeats 0 in"


def configure_lc():
    lc.N, lc.NM, lc.CELL_FULL, lc.INP_ALL = N, NM, FULL, INP


def popcount(x):
    return bin(x).count("1")


def rows_of(m):
    return [r for r in range(N) if m & ROWS[r]]


def cols_of(m):
    return [c for c in range(N) if m & COLS[c]]


def touch(m):
    return sum(1 << i for i, x in enumerate(INP) if x & m not in (0, m))


def inp_a(am):
    return [x for i, x in enumerate(INP) if am >> i & 1]


def wires(mask, target, lanes, am):
    """mkInpwA: distinct nonconstant restricted inputs of am, in input order, with packed fields."""
    pairs = lc.mk_pairs(mask, target)
    seen = []
    for y in (x & mask for x in inp_a(am)):
        if y not in (0, mask) and y not in seen:
            seen.append(y)
    out = []
    for w in seen:
        lo = lc.enc([w >> p & 1 for p, _ in pairs])
        hi = lc.enc([w >> q & 1 for _, q in pairs])
        s1 = lo ^ hi
        a, b = lc.pack_flat(w, lanes, False), lc.pack_flat(w, lanes, True)
        out.append((w, lo, hi, lo & s1, s1, a, b, a | b))
    return out, (1 << len(pairs)) - 1


def perm_word(xs, w):
    for i, j in reversed(xs):
        if (w >> i & 1) != (w >> j & 1):
            w ^= (1 << i) | (1 << j)
    return w


def transpositions(pi):
    """xs with perm_word(xs, w) moving bit c of w to bit pi[c]."""
    xs, seen = [], set()
    for start in range(len(pi)):
        if start in seen or pi[start] == start:
            seen.add(start)
            continue
        cycle, c = [], start
        while c not in seen:
            seen.add(c)
            cycle.append(c)
            c = pi[c]
        # bit cycle[0] -> cycle[1] -> ... ; realize as successive swaps, innermost last in the list
        for k in range(len(cycle) - 1, 0, -1):
            xs.append((cycle[0], cycle[k]))
    for cand in (xs, list(reversed(xs))):
        if all(perm_word(cand, 1 << c) == 1 << pi[c] for c in range(len(pi))):
            return cand
    raise ValueError("transposition decomposition failed")


class Planner:
    def __init__(self, table, value, search, jobs=3, log=sys.stderr):
        self.T, self.V, self.K = table, value, value - 1
        self.search, self.jobs, self.log = str(search), jobs, log
        self.lo, self.hi = {}, {}       # canonical key -> bounds on the restricted minimum
        self.canon_cache = {}
        self.direct = {}                # (canon key, K) -> (name, mask, am, rows order, cols order)
        self.named = {}                 # (mask, am, K) -> name
        self.lines = []
        self.count = 0
        self.sim_cost = 0
        self.searches = 0
        self.timeouts = 0
        self.plans, self.est = {}, {}
        self.fast = None
        self.plan_mode = "greedy"
        self.direct_price = 4000
        self.node_cap = 180000
        self.over_price = 5000000
        self.transport_price = 1500
        self.prune_pool = 40
        self.timeout = 60
        self.lane_drop = 3
        self.lane_slack = 3
        self.max_lanes = 8
        self.max_cands = 24
        self.max_near = 24
        self.small = 500
        self.penalty = 150
        self.cheap_need = 9
        self.near_need = 11
        self.root_cap = 3000000
        self.near_trigger = 30000
        self.near_area = 25
        self.near_pool13 = 60
        self.near_pool12 = 30
        self.lane_price = 2000
        self.n_kill = 6

    # --- canonical forms and native minima -------------------------------------------------
    def canon(self, m, aeff):
        key = (m, aeff)
        if key in self.canon_cache:
            return self.canon_cache[key]
        R, C, T = rows_of(m), cols_of(m), self.T
        best = None
        for p in itertools.permutations(R):
            cols = sorted(((aeff >> (N + c) & 1, tuple(T >> (N * r + c) & 1 for r in p), c) for c in C),
                          key=lambda x: x[:2])
            k = (len(R), len(C), tuple(aeff >> r & 1 for r in p), tuple(x[:2] for x in cols))
            if best is None or k < best[0]:
                best = (k, p, tuple(x[2] for x in cols))
        self.canon_cache[key] = best
        return best

    def native(self, m, aeff, budget):
        R, C = rows_of(m), cols_of(m)
        sub = sum(1 << (len(C) * i + j) for i, r in enumerate(R) for j, c in enumerate(C)
                  if self.T >> (N * r + c) & 1)
        inmask = sum(1 << i for i, r in enumerate(R) if aeff >> r & 1) + \
            sum(1 << (len(R) + j) for j, c in enumerate(C) if aeff >> (N + c) & 1)
        self.searches += 1
        try:
            out = subprocess.run([self.search, str(len(R)), str(len(C)), str(sub), str(budget), str(budget),
                                  str(inmask)], capture_output=True, text=True, check=True,
                                 timeout=self.timeout).stdout
        except subprocess.TimeoutExpired:
            self.timeouts += 1
            return "unknown"
        res = json.loads(out)
        if res["status"] == "witness":
            return len(res["gates"])
        return None

    def at_least(self, m, aeff, t):
        """Is the minimum of m restricted to inputs aeff at least t?"""
        if t <= 0:
            return True
        key = self.canon(m, aeff)[0]
        if self.lo.get(key, 0) >= t:
            return True
        if self.hi.get(key, 99) < t:
            return False
        got = self.native(m, aeff, t - 1)
        if got == "unknown":
            return False
        if got is None:
            self.lo[key] = max(self.lo.get(key, 0), t)
            return True
        self.hi[key] = min(self.hi.get(key, 99), got)
        return False

    def load_cache(self, path):
        import ast
        if path and Path(path).exists():
            data = json.loads(Path(path).read_text())
            self.lo = {ast.literal_eval(k): v for k, v in data["lo"].items()}
            self.hi = {ast.literal_eval(k): v for k, v in data["hi"].items()}

    def save_cache(self, path):
        if path:
            Path(path).write_text(json.dumps({"lo": {repr(k): v for k, v in self.lo.items()},
                                              "hi": {repr(k): v for k, v in self.hi.items()}}))

    # --- lemma emission -------------------------------------------------------------------
    def fresh(self):
        self.count += 1
        return f"s{self.count}"

    def transport(self, m, am, k, rep):
        """SubRefuteFrom m (inpA am) k from a proved symmetric node."""
        name, m0, am0, p0, q0 = rep
        aeff = am & touch(m)
        _, p, q = self.canon(m, aeff)
        rho = dict(zip(p, p0))
        kap = dict(zip(q, q0))
        for src, dst in ((rho, None), (kap, None)):
            free_s = [x for x in range(N) if x not in src]
            free_d = [x for x in range(N) if x not in src.values()]
            src.update(zip(free_s, free_d))
        pi = [N * rho[c // N] + kap[c % N] for c in range(NM)]
        xs = transpositions(pi)
        T = self.T
        assert perm_word(xs, m) == m0 and perm_word(xs, T & m) == T & m0
        img = {perm_word(xs, x & m) for x in inp_a(am)} - {0, m0}
        assert img == {x & m0 for x in inp_a(am0)} - {0, m0}
        new = self.fresh()
        xs_text = "[" + ", ".join(f"({i},{j})" for i, j in xs) + "]"
        self.lines.append(
            f"lemma {new} : SubRefuteFrom {m} (inpA {am}) {k} := transportA (M' := {m0}) (A' := inpA {am0}) "
            f"{xs_text} (by decide +kernel) (by decide +kernel) (by decide +kernel) {name}")
        return new

    def prove(self, m, am, k):
        """Name of a lemma SubRefuteFrom m (inpA am) k."""
        if (m, am, k) in self.named:
            return self.named[m, am, k]
        aeff = am & touch(m)
        ck, p, q = self.canon(m, aeff)
        if (ck, k) not in self.direct:
            name = self.direct_node(m, aeff, k)
            self.direct[ck, k] = (name, m, aeff, p, q)
            self.named[m, aeff, k] = name
        rep = self.direct[ck, k]
        if (rep[1], rep[2]) == (m, am):
            name = rep[0]
        else:
            name = self.transport(m, am, k, rep)
        self.named[m, am, k] = name
        return name

    # --- lane planning ---------------------------------------------------------------------
    def subrects(self, m):
        R, C = rows_of(m), cols_of(m)
        out = []
        for nr in range(2, len(R) + 1):
            for rs in itertools.combinations(R, nr):
                for nc in range(2, len(C) + 1):
                    for cs in itertools.combinations(C, nc):
                        if nr == len(R) and nc == len(C):
                            continue
                        mm = sum(1 << (N * r + c) for r in rs for c in cs)
                        if 0 < self.T & mm < mm:
                            out.append(mm)
        return out

    def kill_lane(self, m, aeff, k, root_tts, lanes, cands, max_need=None):
        """A lane (m', lb) with more root wires constant on m' than k - lb, if one is found."""
        for mm, lb in lanes:
            flat = sum(1 for w in root_tts if w & mm in (0, mm))
            if flat > k - lb:
                return mm, lb
        best = []
        for mm in cands:
            flat = sum(1 for w in root_tts if w & mm in (0, mm))
            need = k + 1 - flat
            if need <= 0:
                need = 1
            best.append((need, popcount(mm), mm))
        best.sort()
        for need, _, mm in best:
            if need > k or (max_need is not None and need > max_need):
                break
            if self.at_least(mm, aeff & touch(mm), need):
                return mm, need
        return None

    def plan_node(self, m, aeff, k):
        """Lanes from near-maximal subrectangles whose restricted minimum is within two of k."""
        if k < 4:
            return []
        R, C = rows_of(m), cols_of(m)
        lanes = []
        for mm in self.subrects(m):
            if (len(R) - len(rows_of(mm))) + (len(C) - len(cols_of(mm))) > self.lane_drop:
                continue
            a2 = aeff & touch(mm)
            t = k - self.lane_slack
            if not self.at_least(mm, a2, t):
                continue
            while t < k and self.at_least(mm, a2, t + 1):
                t += 1
            lanes.append((mm, t))
        lanes.sort(key=lambda x: (-x[1], popcount(x[0]), x[0]))
        if self.plan_mode == "prune" and lanes:
            return self.prune_lanes(m, aeff, k, lanes[:self.prune_pool])
        cands = lanes[:self.max_cands]
        chosen, cost = [], self.node_cost(m, aeff, k, [])[0]
        while cost > self.small and len(chosen) < self.max_lanes:
            best = None
            for c in cands:
                if c in chosen:
                    continue
                cc = self.node_cost(m, aeff, k, chosen + [c], cap=cost)[0]
                key = (c[0], aeff & touch(c[0]))
                cached = (self.canon(*key)[0], c[1] - 1) in self.direct
                score = cc + (0 if cached else self.penalty * (c[1] - 2))
                if best is None or score < best[0]:
                    best = (score, cc, c)
            if best is None or best[0] >= cost * 0.9:
                break
            chosen.append(best[2])
            cost = best[1]
        return chosen

    def prune(self, m, aeff, k, pool, exact_root=False, cap=None):
        """Start from every candidate lane, then drop lanes or lower their bounds while the node's own
        search grows by less than the sub-node work saved."""
        cost = self.node_cost(m, aeff, k, pool, cap=cap, exact_root=exact_root)[0]
        if cost == float("inf"):
            return None
        est = lambda c: self.estimate(c[0], aeff, c[1] - 1)
        chosen, improved = list(pool), True
        while improved and chosen:
            improved = False
            for c in sorted(chosen, key=lambda c: -est(c)):
                alts = [None] + ([(c[0], c[1] - 1)] if c[1] > 2 else [])
                for alt in alts:
                    if alt is None and len(chosen) == 1 and exact_root:
                        continue
                    trial = [x for x in chosen if x != c] + ([alt] if alt else [])
                    allow = cost + est(c) - (est(alt) if alt else 0)
                    if allow <= cost:
                        continue
                    lim = int(allow) if cost > self.node_cap else min(int(allow), self.node_cap)
                    cc = self.node_cost(m, aeff, k, trial, cap=lim, exact_root=exact_root)[0]
                    if cc < allow and (cc <= self.node_cap or cc < cost):
                        chosen, cost, improved = trial, cc, True
                        break
                if improved:
                    break
        return chosen

    def prune_lanes(self, m, aeff, k, pool):
        return self.prune(m, aeff, k, pool)

    def planned(self, m, aeff, k):
        key = (m, aeff, k)
        if key not in self.plans:
            self.plans[key] = self.plan_node(m, aeff, k)
        return self.plans[key]

    def estimate(self, m, am, k):
        """Simulated work to prove SubRefuteFrom m (inpA am) k, counting nodes not yet emitted."""
        if (m, am, k) in self.named:
            return 0
        aeff = am & touch(m)
        key = (self.canon(m, aeff)[0], k)
        if key in self.direct:
            return self.transport_price
        if key not in self.est:
            lanes = self.planned(m, aeff, k)
            cost = self.node_cost(m, aeff, k, lanes)[0]
            over = self.over_price if cost > self.node_cap else 0
            self.est[key] = cost + over + self.direct_price + sum(self.estimate(mm, aeff, lb - 1) for mm, lb in lanes)
        return self.est[key]

    def node_cost(self, m, aeff, k, lanes, cap=None, exact_root=False):
        """Simulated work of a node's roots (or of the single root of all aeff wires); inf past cap."""
        T = self.T & m
        ws, m60 = wires(m, T, lanes, aeff)
        guard, binit = lc.packed_guard(len(lanes)), lc.packed_binit(k, lanes)
        if exact_root:
            roots = [(ws, max(binit - sum(w[7] for w in ws), 0))] if lc.ok_root(ws, m60, guard, binit, k) else []
        else:
            roots = lc.roots(ws, m60, guard, binit, k)
        if self.fast and roots:
            return self.fast_cost(m, T, m60, guard, k, roots, cap, aeff)
        total, n = 0, 0
        for l, pz in roots:
            sim = CappedSim(m, T, m ^ T, m60, guard, cap=None if cap is None else cap - total)
            try:
                found = sim.nopt(k, 0, pz, l)
            except Over:
                return float("inf"), n
            if found:
                raise ValueError(f"node {m} {aeff} {k} admits a circuit")
            total += sim.pairs
            n += 1
        return total, n

    def fast_cost(self, m, T, m60, guard, k, roots, cap, aeff):
        """node_cost through the compiled simulator: same count, same cap rule."""
        if cap is not None and cap < 0:
            return float("inf"), 0
        parts = [f"{m:x} {T:x} {m ^ T:x} {m60:x} {guard:x} {k:x} {0 if cap is None else cap + 1:x} {len(roots):x}"]
        for l, pz in roots:
            parts.append(f"0 {pz:x} {len(l):x}")
            parts.extend(" ".join(f"{v:x}" for v in w) for w in l)
        out = subprocess.run([self.fast], input="\n".join(parts), capture_output=True, text=True, check=True).stdout.split()
        if out[0] == "over":
            return float("inf"), 0
        if out[0] == "found":
            raise ValueError(f"node {m} {aeff} {k} admits a circuit")
        return int(out[1]), len(roots)

    def direct_node(self, m, aeff, k):
        lanes = self.planned(m, aeff, k)
        lane_names = [self.prove(mm, aeff, lb - 1) for mm, lb in lanes]
        cost, nroots = self.node_cost(m, aeff, k, lanes)
        self.sim_cost += cost
        T = self.T & m
        ws, m60 = wires(m, T, lanes, aeff)
        guard, binit = lc.packed_guard(len(lanes)), lc.packed_binit(k, lanes)
        i = self.count + 1
        name = f"s{i}"
        self.count = i
        lt = "[" + ",".join(f"({a},{b})" for a, b in lanes) + "]"
        g, b, m6 = guard, binit, hex(m60)
        print(f"{name} M={m} am={aeff} K={k} lanes={len(lanes)} roots={nroots} cost={cost}", file=self.log, flush=True)
        self.lines += [
            f"abbrev L{i} : List (ℕ × ℕ) := {lt}",
            f"abbrev I{i} : List W := mkInpwA {m} {T} L{i} (inpA {aeff})",
            f"abbrev f{i} (k : ℕ) (s : St) : Bool := !noptF {m} {T} {m ^ T} {m6} {g} k s.ls s.pz s.ws",
            f"abbrev r{i} : List St := (I{i}.sublists.filter (okRoot {m6} {g} {b} {k})).map (fun l => ⟨0, Nat.sub {b} (sumC l), l⟩)",
            f"lemma c{i} : checkNodeS {m} {T} {m ^ T} {m6} {g} {b} {k} L{i} = true := by decide +kernel",
            KOPT,
            f"lemma o{i} : r{i}.all (f{i} {k}) = true := by decide +kernel",
            f"lemma {name} : SubRefuteFrom {m} (inpA {aeff}) {k} := prove_submatAS c{i} {ball(lane_names)} o{i}",
        ]
        return name

    # --- final step --------------------------------------------------------------------------
    def all_masks(self):
        ws, m60 = wires(FULL, self.T, [], ALL_INPUTS)
        assert len(ws) == 12
        out = []
        for am in range(1, 1 << 12):
            l = [w for i, w in enumerate(ws) if am >> i & 1]
            if lc.ok_root(l, m60, 0, 0, self.K):
                out.append(am)
        return out

    def final(self):
        K, T = self.K, self.T
        masks = self.all_masks()
        cands = self.subrects(FULL)
        roots = []
        for am in masks:
            tts = inp_a(am)
            options = []
            for mm, need in self.kill_options(am, tts, cands):
                options.append((self.estimate(mm, am, need - 1), [(mm, need)]))
            best_kill = min((o[0] for o in options), default=float("inf"))
            near = self.near_lanes(am, tts, cands) if best_kill > self.near_trigger else None
            if near:
                rc = self.node_cost(FULL, am, K, near, exact_root=True)[0]
                options.append((rc + sum(self.estimate(mm, am, lb - 1) for mm, lb in near), near))
            if not options:
                raise ValueError(f"no lane dismisses input set {am}")
            est, lanes = min(options, key=lambda o: o[0])
            print(f"R{am} options={[(round(o[0]), len(o[1])) for o in options]}", file=self.log, flush=True)
            names = [self.prove(mm, am, lb - 1) for mm, lb in lanes]
            ws, m60 = wires(FULL, T, lanes, am)
            guard, binit = lc.packed_guard(len(lanes)), lc.packed_binit(K, lanes)
            cost = self.node_cost(FULL, am, K, lanes, exact_root=True)[0]
            self.sim_cost += cost
            print(f"R{am} lanes={lanes} root cost={cost} total={self.sim_cost}", file=self.log, flush=True)
            roots.append((am, lanes, names, guard, binit))
        return masks, roots

    def kill_options(self, am, tts, cands):
        """Dismissing lanes at the smallest two achievable bounds, at most kill_options of them."""
        K = self.K
        order = []
        for mm in cands:
            flat = sum(1 for w in tts if w & mm in (0, mm))
            order.append((max(K + 1 - flat, 1), popcount(mm), mm))
        order.sort()
        found, first = [], None
        for need, _, mm in order:
            if need > K or (first is not None and need > first + 1) or len(found) >= self.n_kill:
                break
            if self.at_least(mm, am & touch(mm), need):
                found.append((mm, need))
                first = need if first is None else first
        return found

    def near_lanes(self, am, tts, cands):
        """Lanes one or two short of dismissing the root that prune its search together.

        Pool every small lane whose bound plus flat count reaches 13 or 12, then drop lanes, largest
        first, while the root search grows by less than a rough cost of the dropped lane's sub-node."""
        K = self.K
        by = {13: [], 12: []}
        for mm in cands:
            if popcount(mm) > self.near_area:
                continue
            flat = sum(1 for w in tts if w & mm in (0, mm))
            if not 1 <= K - flat <= self.near_need:
                continue
            a2 = am & touch(mm)
            for s in (K, K - 1):
                lb = s - flat
                if 1 <= lb <= self.near_need and self.at_least(mm, a2, lb):
                    by[s].append((popcount(mm), mm, lb))
                    break
        pool = [(mm, lb) for _, mm, lb in sorted(by[K])[:self.near_pool13]] + \
               [(mm, lb) for _, mm, lb in sorted(by[K - 1])[:self.near_pool12]]
        if not pool:
            return None
        return self.prune(FULL, am, K, pool, exact_root=True, cap=self.root_cap)


class Over(Exception):
    pass


class CappedSim(Sim):
    def __init__(self, *args, cap=None):
        super().__init__(*args)
        self.cap = cap

    def b_one(self, *args):
        if self.cap is not None and self.pairs > self.cap:
            raise Over
        return super().b_one(*args)

    def u_one(self, *args):
        if self.cap is not None and self.pairs > self.cap:
            raise Over
        return super().u_one(*args)


def ball(names):
    term = "ball_nil"
    for n in reversed(names):
        term = f"(bc {n} {term})"
    return term


def generate(donor_bytes, planner, row, witness):
    if hashlib.sha256(donor_bytes).hexdigest() != DONOR_SHA256:
        raise ValueError("donor bytes differ from the pinned revision")
    donor = donor_bytes.decode("utf-8")
    T, V, K = planner.T, planner.V, planner.K
    unit = int(row["id"].rsplit("-", 1)[1])
    template = row["template"]
    if f"Nat.testBit {T} " not in template:
        raise ValueError("template is for another table")
    validate_witness(witness)
    if (witness["rows"], witness["cols"], witness["table"]) != (6, 6, T) or len(witness["gates"]) > V:
        raise ValueError("witness does not match the table and value")
    bound = re.search(r"notCount C ≤ (\d+)", template)
    if bound and sum(1 for g in witness["gates"] if g[0] == "!") > int(bound.group(1)):
        raise ValueError("witness uses more NOT gates than the statement allows")
    old, new = f"V_meta_{DONOR_UNIT}__k14", f"V_meta_{unit}__k{V}"
    head = donor[:donor.index("abbrev L0 :")]
    mid = donor[donor.index("theorem coverByRoots"):donor.index("abbrev MF :")]
    if head.count(str(DONOR_TABLE)) != 2 or str(DONOR_TABLE) in mid:
        raise ValueError("unexpected donor layout")
    head = head.replace(old + "_aux", new + "_aux").replace(str(DONOR_TABLE), str(T))
    if bound and "import PEqualNP.Defs.NotBracket" not in head:
        head = head.replace("import PEqualNP.Defs.NestedCoverCircuit\n",
                            "import PEqualNP.Defs.NestedCoverCircuit\nimport PEqualNP.Defs.NotBracket\n", 1)
    masks, roots = planner.final()
    ws, m60 = wires(FULL, T, [], ALL_INPUTS)
    ng = FULL ^ T
    mf = hex(m60)
    out = [head, *planner.lines, "", mid]
    out.append(f"abbrev MF : ℕ := {mf}")
    out.append(f"abbrev allMasks : List ℕ := [{', '.join(map(str, masks))}]")
    out.append(f"abbrev allRootW := mkInpwA {FULL} {T} [] INP_ALL")
    out.append(f"abbrev validRoots := allRootW.sublists.filter (fun l => reqIn {FULL} [] l && okRoot MF 0 0 {K} l)")
    fr = donor[donor.index("set_option maxRecDepth 100000 in\nset_option maxHeartbeats 0 in\nlemma rootsCovered"):
               donor.index("abbrev LR2015")]
    fr = (fr.replace(str(DONOR_TABLE), str(T)).replace("50526594967", str(ng))
          .replace(" 13 ", f" {K} ").replace(" 13)", f" {K})").replace("≤ 13", f"≤ {K}"))
    out.append(fr.rstrip("\n"))
    out.append("")
    for am, lanes, names, guard, binit in roots:
        lt = "[" + ",".join(f"({a},{b})" for a, b in lanes) + "]"
        out += [
            f"abbrev LR{am} : List (ℕ × ℕ) := {lt}",
            f"abbrev IR{am} : List W := mkInpwA {FULL} {T} LR{am} (inpA {am})",
            f"lemma cR{am} : checkNodeS {FULL} {T} {ng} MF {guard} {binit} {K} LR{am} = true := by decide +kernel",
            KOPT,
            f"lemma oR{am} : (!okRoot MF {guard} {binit} {K} IR{am} || !noptF {FULL} {T} {ng} MF {guard} {K} 0 (Nat.sub {binit} (sumC IR{am})) IR{am}) = true := by decide +kernel",
            f"lemma tR{am} : RootFree {FULL} (inpA {am}) {K} (inpA {am}) := prove_rootFreeExact cR{am} {ball(names)} oR{am}",
        ]
    out.append("open PEqualNP.CircuitLowerBounds PEqualNP.MetaComplexity")
    out.append("set_option maxRecDepth 100000 in")
    out.append(f"lemma main_refute : SubRefute {FULL} {K} := by")
    out.append("  apply fullRefute")
    for am in masks:
        out.append(f"  apply bc (P := fun m : ℕ => RootFree {FULL} (inpA m) {K} (inpA m)) tR{am}")
    out.append("  exact ball_nil")
    out.append("")
    core = donor[donor.index("theorem refute_core"):donor.index("def witness")]
    core = (core.replace(str(DONOR_TABLE), str(T)).replace(old + "_aux", new + "_aux")
            .replace("(hs : C.size ≤ 13)", f"(hs : C.size ≤ {K})").replace("14 ≤ C.size", f"{V} ≤ C.size"))
    if bound:
        core = core.replace("theorem lower (C : Circuit) (hf : FanInTwo C)\n    (_ : NestedCover.ReadsBack 12 C)\n",
                            "theorem lower (C : Circuit) (hf : FanInTwo C)\n    (_ : NestedCover.ReadsBack 12 C)\n")
    out.append(core.rstrip("\n"))
    ops = {"|": "or", "&": "and", "!": "not"}
    gates = ", ".join(f"⟨.{ops[g[0]]}, [{', '.join(map(str, g[1:]))}]⟩" for g in witness["gates"])
    n = len(witness["gates"])
    out.append(f"\ndef witness : PEqualNP.CircuitLowerBounds.Circuit := ⟨[{gates}], {witness['output']}⟩")
    out.append("theorem basis : PEqualNP.MetaComplexity.FanInTwo witness := by")
    out.append("  intro g hg")
    out.append("  simp only [witness, List.mem_cons, List.not_mem_nil, or_false] at hg")
    out.append("  rcases hg with " + " | ".join(["rfl"] * n) + " <;> simp")
    out.append(f"end PEqualNP.Outside.{new}_aux")
    statement = template.replace("@@VALUE@@", str(V))
    exists = statement.split(") ∧\n(∀", 1)[0]
    facts = exists.count(" ∧") + 1
    hyps = statement.split(") ∧\n(∀", 1)[1].count(" →")
    decides = ["?_"] * (facts - 1)
    out.append("")
    out.append(f"open PEqualNP.Outside.{new}_aux in")
    out.append(f"theorem PEqualNP.Outside.{new} : {statement} := by")
    if bound:
        out.append("  refine ⟨⟨witness, basis, " + ", ".join(decides) + "⟩, fun C hb hrb _ hr => lower C hb hrb hr⟩")
        out.append("  · unfold PEqualNP.MetaComplexity.NestedCover.ReadsBack\n    decide +kernel")
        out.append("  · decide +kernel")
        out.append("  · decide +kernel")
        out.append("  · unfold PEqualNP.Represents.Represents\n    decide +kernel")
    else:
        out.append("  refine ⟨⟨witness, basis, " + ", ".join(decides) + "⟩, fun C hb hrb hr => lower C hb hrb hr⟩")
        out.append("  · unfold PEqualNP.MetaComplexity.NestedCover.ReadsBack\n    decide +kernel")
        out.append("  · decide +kernel")
        out.append("  · unfold PEqualNP.Represents.Represents\n    decide +kernel")
    if hyps < 3:
        raise ValueError("unexpected statement shape")
    return "\n".join(out) + "\n"


def main():
    configure_lc()
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("search", type=Path, help="tools/circuits/search.cpp built with the INPUTS argument")
    ap.add_argument("donor", type=Path)
    ap.add_argument("row", type=Path, help="desk row JSON")
    ap.add_argument("value", type=int)
    ap.add_argument("witness", type=Path)
    ap.add_argument("--plan-only", action="store_true")
    ap.add_argument("--timeout", type=float, default=20)
    ap.add_argument("--cheap-need", type=int, default=9)
    ap.add_argument("--cache", type=Path, help="JSON file of native bounds, read and updated")
    ap.add_argument("--fast", type=Path, help="tools/circuits/lane_sim_fast.cpp built, for planning costs")
    ap.add_argument("--plan-mode", choices=["greedy", "prune"], default="prune")
    ap.add_argument("--direct-price", type=int, default=4000, help="planning cost charged per new direct lemma")
    ap.add_argument("--node-cap", type=int, default=180000, help="largest simulated work allowed in one lemma")
    ap.add_argument("--transport-price", type=int, default=1500, help="planning cost charged per transport lemma")
    args = ap.parse_args()
    row = json.loads(args.row.read_text())
    row = row["gaps"][0] if "gaps" in row else row
    table = int(re.search(r"Nat\.testBit (\d+) ", row["template"]).group(1))
    if args.value > 14:
        raise SystemExit("the donor engine checks budgets up to 13")
    planner = Planner(table, args.value, args.search)
    planner.timeout = args.timeout
    planner.cheap_need = args.cheap_need
    planner.load_cache(args.cache)
    planner.fast = str(args.fast) if args.fast else None
    planner.plan_mode = args.plan_mode
    planner.direct_price, planner.transport_price = args.direct_price, args.transport_price
    planner.node_cap = args.node_cap
    if args.plan_only:
        try:
            masks, roots = planner.final()
        finally:
            planner.save_cache(args.cache)
        print(f"# masks {len(masks)} direct {len(planner.direct)} lemmas {planner.count} sim {planner.sim_cost} "
              f"searches {planner.searches} timeouts {planner.timeouts}", file=sys.stderr)
        return
    try:
        text = generate(args.donor.read_bytes(), planner, row, json.loads(args.witness.read_text()))
    finally:
        planner.save_cache(args.cache)
    print(f"# direct {len(planner.direct)} lemmas {planner.count} sim {planner.sim_cost} searches {planner.searches}",
          file=sys.stderr)
    sys.stdout.write(text)


if __name__ == "__main__":
    main()
