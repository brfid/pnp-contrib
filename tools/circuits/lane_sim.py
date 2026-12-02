#!/usr/bin/env python3
"""Python transcription of the donor's noptF and kidsL searches, counting work to plan splits.

W tuple: (tt, lo, hi, s0, s1, a, b, c)
"""

TT, LO, HI, S0, S1, A, B, C = range(8)


class Sim:
    def __init__(self, cell, target, ngoal, m60, guard):
        self.cell, self.target, self.ngoal, self.m60, self.guard = cell, target, ngoal, m60, guard
        self.calls = 0      # noptF evaluations
        self.pairs = 0      # bOne / uOne evaluations

    def ncuts(self, d, ws):
        x = 0
        idx = S1 if d else S0
        for w in ws:
            x |= w[idx]
        return x

    def disj_pair(self, ws):
        if self.ncuts(False, ws) == self.m60:
            return True
        return self.disj_go(ws, 0, 0, 0)

    def disj_go(self, ws, i, r0, sA):
        m60 = self.m60
        if i == len(ws):
            return (r0 | sA) == m60
        if (r0 | sA) == m60:
            return True
        w = ws[i]
        wA = w[HI] & w[S1]
        suf = 0
        for x in ws[i + 1:]:
            suf |= x[S1]
        r1 = r0 | w[S0]
        s1 = sA | wA
        if r1 == r0:
            return ((r0 | s1 | suf) == m60) and self.disj_go(ws, i + 1, r0, s1)
        if s1 == sA:
            return ((r1 | sA | suf) == m60) and self.disj_go(ws, i + 1, r1, sA)
        return (((r1 | sA | suf) == m60) and self.disj_go(ws, i + 1, r1, sA)) or \
               (((r0 | s1 | suf) == m60) and self.disj_go(ws, i + 1, r0, s1))

    def is_goal(self, ws):
        return len(ws) == 1 and ws[0][TT] == self.target

    def reach1(self, ws):
        t = self.target
        if len(ws) == 1:
            return ws[0][TT] == t or ws[0][TT] == self.ngoal
        if len(ws) == 2:
            a, b = ws[0][TT], ws[1][TT]
            return (a & b) == t or (a | b) == t
        return False

    def reach2(self, ws):
        t, ng, cell = self.target, self.ngoal, self.cell
        if len(ws) == 1:
            return ws[0][TT] == t or ws[0][TT] == ng
        if len(ws) == 2:
            a, b = ws[0][TT], ws[1][TT]
            ab, aob = a & b, a | b
            if a == t or b == t or ab == t or aob == t or ab == ng or aob == ng:
                return True
            na, nb = cell ^ a, cell ^ b
            return (na & b) == t or (na | b) == t or (a & nb) == t or (a | nb) == t
        if len(ws) == 3:
            a, b, c = ws[0][TT], ws[1][TT], ws[2][TT]
            ab, aob = a & b, a | b
            return (a == t or b == t or c == t or (ab & c) == t or (aob | c) == t or (ab | c) == t
                    or (aob & c) == t or ((a & c) | b) == t or ((a | c) & b) == t
                    or ((b & c) | a) == t or ((b | c) & a) == t)
        return False

    def nopt(self, k, ls, pz, ws):
        self.calls += 1
        if k == 0:
            return self.is_goal(ws)
        if k == 1:
            return self.reach1(ws)
        if k == 2:
            return self.reach2(ws)
        return self.step(k - 1, ls, pz, ws)

    def call_chk(self, chkT, chkS, nk, ls, pz, c):
        if chkT:
            return self.ncuts(False, c) == self.m60 and self.nopt(nk, ls, pz, c)
        if chkS:
            return self.disj_pair(c) and self.nopt(nk, ls, pz, c)
        return self.nopt(nk, ls, pz, c)

    def step(self, nk, ls, pz, ws):
        sz = len(ws)
        maxNext = nk + 1
        if self.is_goal(ws):
            return True
        if sz == maxNext + 1:
            if self.ncuts(False, ws) != self.m60:
                return False
            return self.b_outer(False, maxNext, sz, ls, pz, nk, ws)
        return self.b_outer(True, maxNext, sz, ls, pz, nk, ws) or self.u_aux(True, maxNext, sz, ls, pz, nk, ws)

    def fresh(self, z, ws):
        return z != 0 and z != self.cell and all(w[TT] != z for w in ws)

    def b_outer(self, d, maxNext, sz, ls, pz, nk, ws):
        sidx = S1 if d else S0
        n = len(ws)
        preCut = 0
        for i in range(n):
            a = ws[i]
            sa = a[sidx]
            pmCut = preCut
            for j in range(i + 1, n):
                b = ws[j]
                sb = b[sidx]
                if self.b_one(d, maxNext, sz, ls, pz, nk, ws, i, j, a, b, sa, sb, pmCut, False):
                    return True
                if self.b_one(d, maxNext, sz, ls, pz, nk, ws, i, j, a, b, sa, sb, pmCut, True):
                    return True
                pmCut |= sb
            preCut |= sa
        return False

    def b_one(self, d, maxNext, sz, ls, pz, nk, ws, i, j, a, b, sa, sb, pmCut, isOr):
        self.pairs += 1
        guard, m60 = self.guard, self.m60
        tt = (a[TT] | b[TT]) if isOr else (a[TT] & b[TT])
        if not (ls == 0 or a[TT] == ls or b[TT] == ls or ls < tt):
            return False
        x = (a[A] & b[A]) if isOr else (a[A] | b[A])
        y = (a[B] | b[B]) if isOr else (a[B] & b[B])
        zc = x | y
        pz0 = max(pz + (a[C] & b[C]) - zc, 0)
        if pz0 & guard != guard:
            return False
        if not self.fresh(tt, ws):
            return False
        zlo = (a[LO] | b[LO]) if isOr else (a[LO] & b[LO])
        zhi = (a[HI] | b[HI]) if isOr else (a[HI] & b[HI])
        zs1 = zlo ^ zhi
        zs0 = zlo & zs1
        post = ws[j + 1:]
        baseZ = pmCut | self.ncuts(d, post) | (zs1 if d else zs0)
        # r = pre.reverse ++ mid.reverse ++ post, where pre/mid were accumulated reversed:
        r = ws[:i] + ws[i + 1:j] + post
        z = (tt, zlo, zhi, zs0, zs1, x, y, zc)
        if sz - 1 <= maxNext and baseZ == m60:
            if self.call_chk(False, d and sz == maxNext, nk, tt, pz0, [z] + r):
                return True
        if sz <= maxNext:
            pza = max(pz0 - a[C], 0)
            if pza & guard == guard and (baseZ | sa) == m60:
                if self.call_chk(d and sz == maxNext, d and sz + 1 == maxNext, nk, tt, pza, [z, a] + r):
                    return True
            pzb = max(pz0 - b[C], 0)
            if pzb & guard == guard and (baseZ | sb) == m60:
                if self.call_chk(d and sz == maxNext, d and sz + 1 == maxNext, nk, tt, pzb, [z, b] + r):
                    return True
        if sz + 1 <= maxNext:
            pzab = max(max(pz0 - a[C], 0) - b[C], 0)
            if pzab & guard == guard:
                if self.call_chk(d and sz + 1 == maxNext, d and sz + 2 == maxNext, nk, tt, pzab, [z, a, b] + r):
                    return True
        return False

    def u_aux(self, d, maxNext, sz, ls, pz, nk, ws):
        sidx = S1 if d else S0
        preCut = 0
        for i, a in enumerate(ws):
            if self.u_one(d, maxNext, sz, ls, pz, nk, ws, i, a, preCut):
                return True
            preCut |= a[sidx]
        return False

    def u_one(self, d, maxNext, sz, ls, pz, nk, ws, i, a, preCut):
        self.pairs += 1
        guard, m60 = self.guard, self.m60
        tt = self.cell ^ a[TT]
        if not (ls == 0 or a[TT] == ls or ls < tt):
            return False
        pz0 = max(pz - a[C], 0)
        if pz0 & guard != guard:
            return False
        if not self.fresh(tt, ws):
            return False
        zlo = m60 ^ a[LO]
        zhi = m60 ^ a[HI]
        zs0 = a[HI] & a[S1]
        post = ws[i + 1:]
        baseZ = preCut | self.ncuts(d, post) | (a[S1] if d else zs0)
        r = ws[:i] + post
        z = (tt, zlo, zhi, zs0, a[S1], a[B], a[A], a[C])
        if sz <= maxNext and baseZ == m60:
            if self.call_chk(d and sz == maxNext, d and sz + 1 == maxNext, nk, tt, pz0, [z] + r):
                return True
        if sz + 1 <= maxNext:
            pza = max(pz0 - a[C], 0)
            if pza & guard == guard:
                if self.call_chk(d and sz + 1 == maxNext, d and sz + 2 == maxNext, nk, tt, pza, [z, a] + r):
                    return True
        return False


class KidSim(Sim):
    """Collect the children kidsL would list (same order as the step enumeration)."""
    def kids(self, nk, ls, pz, ws):
        self.collect = []
        self._collecting = True
        sz = len(ws)
        maxNext = nk + 1
        if sz == maxNext + 1:
            if self.ncuts(False, ws) == self.m60:
                self.b_outer(False, maxNext, sz, ls, pz, nk, ws)
        else:
            self.b_outer(True, maxNext, sz, ls, pz, nk, ws)
            self.u_aux(True, maxNext, sz, ls, pz, nk, ws)
        self._collecting = False
        return self.collect

    def call_chk(self, chkT, chkS, nk, ls, pz, c):
        if getattr(self, '_collecting', False):
            if chkT and self.ncuts(False, c) != self.m60:
                return False
            if not chkT and chkS and not self.disj_pair(c):
                return False
            self.collect.append((ls, pz, list(c)))
            return False
        return super().call_chk(chkT, chkS, nk, ls, pz, c)
