// Fast transcription of lane_sim.Sim.nopt, counting bOne/uOne evaluations exactly as the Python does.
//
// stdin, whitespace separated, integers in hex without 0x:
//   cell target ngoal m60 guard k cap nroots
//   then per root: ls pz nwires, then per wire: tt lo hi s0 s1 a b c
// stdout: "found PAIRS", "clear PAIRS" or "over PAIRS" (cap exceeded; cap 0 means none).
// Roots run in order with a shared counter, as node_cost does.
#include <array>
#include <cstdint>
#include <iostream>
#include <stdexcept>
#include <string>
#include <vector>

constexpr int WORDS = 12;
struct Big {
    std::array<uint64_t, WORDS> w{};
    bool operator==(const Big& o) const { return w == o.w; }
    bool operator!=(const Big& o) const { return w != o.w; }
    Big operator|(const Big& o) const { Big r; for (int i = 0; i < WORDS; ++i) r.w[i] = w[i] | o.w[i]; return r; }
    Big operator&(const Big& o) const { Big r; for (int i = 0; i < WORDS; ++i) r.w[i] = w[i] & o.w[i]; return r; }
    Big operator^(const Big& o) const { Big r; for (int i = 0; i < WORDS; ++i) r.w[i] = w[i] ^ o.w[i]; return r; }
    Big& operator|=(const Big& o) { for (int i = 0; i < WORDS; ++i) w[i] |= o.w[i]; return *this; }
};

static Big add(const Big& a, const Big& b) {
    Big r; unsigned __int128 c = 0;
    for (int i = 0; i < WORDS; ++i) { c += (unsigned __int128)a.w[i] + b.w[i]; r.w[i] = (uint64_t)c; c >>= 64; }
    if (c) throw std::runtime_error("overflow");
    return r;
}
static bool less(const Big& a, const Big& b) {
    for (int i = WORDS - 1; i >= 0; --i) if (a.w[i] != b.w[i]) return a.w[i] < b.w[i];
    return false;
}
// max(a - b, 0)
static Big subsat(const Big& a, const Big& b) {
    if (less(a, b)) return Big{};
    Big r; uint64_t br = 0;
    for (int i = 0; i < WORDS; ++i) {
        unsigned __int128 x = (unsigned __int128)a.w[i] - b.w[i] - br;
        r.w[i] = (uint64_t)x; br = (x >> 64) ? 1 : 0;
    }
    return r;
}
static Big parse(const std::string& s) {
    Big r; int bit = 0;
    for (int i = (int)s.size() - 1; i >= 0; --i, bit += 4) {
        char ch = s[i]; int v = ch <= '9' ? ch - '0' : (ch | 32) - 'a' + 10;
        if (v < 0 || v > 15) throw std::runtime_error("bad hex");
        if (v && bit / 64 >= WORDS) throw std::runtime_error("value too wide");
        if (v) r.w[bit / 64] |= (uint64_t)v << (bit % 64);
    }
    return r;
}

struct W { uint64_t tt; Big lo, hi, s0, s1, a, b, c; };
using WS = std::vector<W>;

struct Over {};

struct Sim {
    uint64_t cell, target, ngoal;
    Big m60, guard;
    uint64_t pairs = 0, cap = 0;

    Big ncuts(bool d, const WS& ws, size_t from = 0) const {
        Big x;
        for (size_t i = from; i < ws.size(); ++i) x |= d ? ws[i].s1 : ws[i].s0;
        return x;
    }
    bool disj_pair(const WS& ws) const {
        if (ncuts(false, ws) == m60) return true;
        return disj_go(ws, 0, Big{}, Big{});
    }
    bool disj_go(const WS& ws, size_t i, const Big& r0, const Big& sA) const {
        if (i == ws.size()) return (r0 | sA) == m60;
        if ((r0 | sA) == m60) return true;
        const W& w = ws[i];
        Big wA = w.hi & w.s1;
        Big suf = ncuts(true, ws, i + 1);
        Big r1 = r0 | w.s0, s1 = sA | wA;
        if (r1 == r0) return ((r0 | s1 | suf) == m60) && disj_go(ws, i + 1, r0, s1);
        if (s1 == sA) return ((r1 | sA | suf) == m60) && disj_go(ws, i + 1, r1, sA);
        return (((r1 | sA | suf) == m60) && disj_go(ws, i + 1, r1, sA)) ||
               (((r0 | s1 | suf) == m60) && disj_go(ws, i + 1, r0, s1));
    }
    bool is_goal(const WS& ws) const { return ws.size() == 1 && ws[0].tt == target; }
    bool reach1(const WS& ws) const {
        if (ws.size() == 1) return ws[0].tt == target || ws[0].tt == ngoal;
        if (ws.size() == 2) { uint64_t a = ws[0].tt, b = ws[1].tt; return (a & b) == target || (a | b) == target; }
        return false;
    }
    bool reach2(const WS& ws) const {
        uint64_t t = target, ng = ngoal;
        if (ws.size() == 1) return ws[0].tt == t || ws[0].tt == ng;
        if (ws.size() == 2) {
            uint64_t a = ws[0].tt, b = ws[1].tt, ab = a & b, aob = a | b;
            if (a == t || b == t || ab == t || aob == t || ab == ng || aob == ng) return true;
            uint64_t na = cell ^ a, nb = cell ^ b;
            return (na & b) == t || (na | b) == t || (a & nb) == t || (a | nb) == t;
        }
        if (ws.size() == 3) {
            uint64_t a = ws[0].tt, b = ws[1].tt, c = ws[2].tt, ab = a & b, aob = a | b;
            return a == t || b == t || c == t || (ab & c) == t || (aob | c) == t || (ab | c) == t ||
                   (aob & c) == t || ((a & c) | b) == t || ((a | c) & b) == t || ((b & c) | a) == t ||
                   ((b | c) & a) == t;
        }
        return false;
    }
    bool nopt(int k, uint64_t ls, const Big& pz, const WS& ws) {
        if (k == 0) return is_goal(ws);
        if (k == 1) return reach1(ws);
        if (k == 2) return reach2(ws);
        return step(k - 1, ls, pz, ws);
    }
    bool call_chk(bool chkT, bool chkS, int nk, uint64_t ls, const Big& pz, const WS& c) {
        if (chkT) return ncuts(false, c) == m60 && nopt(nk, ls, pz, c);
        if (chkS) return disj_pair(c) && nopt(nk, ls, pz, c);
        return nopt(nk, ls, pz, c);
    }
    bool step(int nk, uint64_t ls, const Big& pz, const WS& ws) {
        int sz = (int)ws.size(), maxNext = nk + 1;
        if (is_goal(ws)) return true;
        if (sz == maxNext + 1) {
            if (ncuts(false, ws) != m60) return false;
            return b_outer(false, maxNext, sz, ls, pz, nk, ws);
        }
        return b_outer(true, maxNext, sz, ls, pz, nk, ws) || u_aux(true, maxNext, sz, ls, pz, nk, ws);
    }
    bool fresh(uint64_t z, const WS& ws) const {
        if (z == 0 || z == cell) return false;
        for (const W& w : ws) if (w.tt == z) return false;
        return true;
    }
    bool b_outer(bool d, int maxNext, int sz, uint64_t ls, const Big& pz, int nk, const WS& ws) {
        size_t n = ws.size();
        Big preCut;
        for (size_t i = 0; i < n; ++i) {
            const W& a = ws[i];
            const Big& sa = d ? a.s1 : a.s0;
            Big pmCut = preCut;
            for (size_t j = i + 1; j < n; ++j) {
                const W& b = ws[j];
                const Big& sb = d ? b.s1 : b.s0;
                if (b_one(d, maxNext, sz, ls, pz, nk, ws, i, j, a, b, sa, sb, pmCut, false)) return true;
                if (b_one(d, maxNext, sz, ls, pz, nk, ws, i, j, a, b, sa, sb, pmCut, true)) return true;
                pmCut |= sb;
            }
            preCut |= sa;
        }
        return false;
    }
    static WS build(std::initializer_list<const W*> head, const WS& ws, size_t skip1, size_t skip2) {
        WS r;
        r.reserve(ws.size() + head.size());
        for (const W* h : head) r.push_back(*h);
        for (size_t t = 0; t < ws.size(); ++t) if (t != skip1 && t != skip2) r.push_back(ws[t]);
        return r;
    }
    bool b_one(bool d, int maxNext, int sz, uint64_t ls, const Big& pz, int nk, const WS& ws, size_t i, size_t j,
               const W& a, const W& b, const Big& sa, const Big& sb, const Big& pmCut, bool isOr) {
        if (cap && pairs > cap - 1) throw Over{};
        ++pairs;
        uint64_t tt = isOr ? (a.tt | b.tt) : (a.tt & b.tt);
        if (!(ls == 0 || a.tt == ls || b.tt == ls || ls < tt)) return false;
        Big x = isOr ? (a.a & b.a) : (a.a | b.a);
        Big y = isOr ? (a.b | b.b) : (a.b & b.b);
        Big zc = x | y;
        Big pz0 = subsat(add(pz, a.c & b.c), zc);
        if ((pz0 & guard) != guard) return false;
        if (!fresh(tt, ws)) return false;
        Big zlo = isOr ? (a.lo | b.lo) : (a.lo & b.lo);
        Big zhi = isOr ? (a.hi | b.hi) : (a.hi & b.hi);
        Big zs1 = zlo ^ zhi, zs0 = zlo & zs1;
        Big baseZ = pmCut | ncuts(d, ws, j + 1) | (d ? zs1 : zs0);
        W z{tt, zlo, zhi, zs0, zs1, x, y, zc};
        if (sz - 1 <= maxNext && baseZ == m60) {
            if (call_chk(false, d && sz == maxNext, nk, tt, pz0, build({&z}, ws, i, j))) return true;
        }
        if (sz <= maxNext) {
            Big pza = subsat(pz0, a.c);
            if ((pza & guard) == guard && (baseZ | sa) == m60) {
                if (call_chk(d && sz == maxNext, d && sz + 1 == maxNext, nk, tt, pza, build({&z, &a}, ws, i, j))) return true;
            }
            Big pzb = subsat(pz0, b.c);
            if ((pzb & guard) == guard && (baseZ | sb) == m60) {
                if (call_chk(d && sz == maxNext, d && sz + 1 == maxNext, nk, tt, pzb, build({&z, &b}, ws, i, j))) return true;
            }
        }
        if (sz + 1 <= maxNext) {
            Big pzab = subsat(subsat(pz0, a.c), b.c);
            if ((pzab & guard) == guard) {
                if (call_chk(d && sz + 1 == maxNext, d && sz + 2 == maxNext, nk, tt, pzab, build({&z, &a, &b}, ws, i, j))) return true;
            }
        }
        return false;
    }
    bool u_aux(bool d, int maxNext, int sz, uint64_t ls, const Big& pz, int nk, const WS& ws) {
        Big preCut;
        for (size_t i = 0; i < ws.size(); ++i) {
            if (u_one(d, maxNext, sz, ls, pz, nk, ws, i, ws[i], preCut)) return true;
            preCut |= d ? ws[i].s1 : ws[i].s0;
        }
        return false;
    }
    bool u_one(bool d, int maxNext, int sz, uint64_t ls, const Big& pz, int nk, const WS& ws, size_t i, const W& a,
               const Big& preCut) {
        if (cap && pairs > cap - 1) throw Over{};
        ++pairs;
        uint64_t tt = cell ^ a.tt;
        if (!(ls == 0 || a.tt == ls || ls < tt)) return false;
        Big pz0 = subsat(pz, a.c);
        if ((pz0 & guard) != guard) return false;
        if (!fresh(tt, ws)) return false;
        Big zlo = m60 ^ a.lo, zhi = m60 ^ a.hi, zs0 = a.hi & a.s1;
        Big baseZ = preCut | ncuts(d, ws, i + 1) | (d ? a.s1 : zs0);
        W z{tt, zlo, zhi, zs0, a.s1, a.b, a.a, a.c};
        const size_t none = (size_t)-1;
        if (sz <= maxNext && baseZ == m60) {
            if (call_chk(d && sz == maxNext, d && sz + 1 == maxNext, nk, tt, pz0, build({&z}, ws, i, none))) return true;
        }
        if (sz + 1 <= maxNext) {
            Big pza = subsat(pz0, a.c);
            if ((pza & guard) == guard) {
                if (call_chk(d && sz + 1 == maxNext, d && sz + 2 == maxNext, nk, tt, pza, build({&z, &a}, ws, i, none))) return true;
            }
        }
        return false;
    }
};

static uint64_t hex64(const std::string& s) { return std::stoull(s, nullptr, 16); }

int main() {
    std::ios::sync_with_stdio(false);
    std::string t;
    auto next = [&]() { if (!(std::cin >> t)) throw std::runtime_error("short input"); return t; };
    try {
        Sim sim;
        sim.cell = hex64(next()); sim.target = hex64(next()); sim.ngoal = hex64(next());
        sim.m60 = parse(next()); sim.guard = parse(next());
        int k = (int)hex64(next());
        sim.cap = hex64(next());
        size_t nroots = hex64(next());
        for (size_t r = 0; r < nroots; ++r) {
            uint64_t ls = hex64(next());
            Big pz = parse(next());
            size_t nw = hex64(next());
            WS ws(nw);
            for (W& w : ws) {
                w.tt = hex64(next());
                w.lo = parse(next()); w.hi = parse(next()); w.s0 = parse(next()); w.s1 = parse(next());
                w.a = parse(next()); w.b = parse(next()); w.c = parse(next());
            }
            if (sim.nopt(k, ls, pz, ws)) { std::cout << "found " << sim.pairs << "\n"; return 0; }
        }
        std::cout << "clear " << sim.pairs << "\n";
    } catch (Over&) {
        // pairs counted up to the abort
        return std::cout << "over 0\n", 0;
    } catch (std::exception& e) {
        std::cerr << e.what() << "\n";
        return 2;
    }
}
