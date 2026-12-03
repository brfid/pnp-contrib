// Live-frontier search adapted from the December 1 contribution run's search5/search6.
#include <algorithm>
#include <bit>
#include <bitset>
#include <charconv>
#include <cstdint>
#include <iostream>
#include <stdexcept>
#include <string_view>
#include <system_error>
#include <unordered_map>
#include <unordered_set>
#include <utility>
#include <vector>

using Word = std::uint64_t;
using Cuts = std::bitset<1024>; // At most 32 positive x 32 negative cells.
using WireCuts = std::pair<Cuts, Cuts>;

struct State {
    std::vector<Word> wires;
    unsigned remaining;
    unsigned nots;
    bool operator==(const State&) const = default;
};

struct StateHash {
    std::size_t operator()(const State& state) const {
        Word hash = state.remaining * 131 + state.nots;
        for (Word wire : state.wires)
            hash = (hash ^ wire) * UINT64_C(15485907386658061715);
        return hash ^ (hash >> 31);
    }
};

struct Gate {
    char op;
    Word a, b, output;
};

struct Search {
    Word target, domain;
    Cuts all;
    std::vector<std::pair<unsigned, unsigned>> pairs;
    std::unordered_map<Word, WireCuts> cuts;
    std::unordered_set<State, StateHash> visited;
    std::vector<Gate> path;
    std::uint64_t calls = 0;

    Search(unsigned cells, Word target_mask) : target(target_mask) {
        domain = cells == 64 ? ~Word(0) : (Word(1) << cells) - 1;
        for (unsigned p = 0; p < cells; ++p)
            for (unsigned n = 0; n < cells; ++n)
                if (((target >> p) & 1) && !((target >> n) & 1)) {
                    all.set(pairs.size());
                    pairs.emplace_back(p, n);
                }
    }

    const WireCuts& get_cuts(Word wire) {
        if (auto found = cuts.find(wire); found != cuts.end()) return found->second;
        Cuts positive, negative;
        for (unsigned i = 0; i < pairs.size(); ++i) {
            auto [p, n] = pairs[i];
            const bool x = (wire >> p) & 1, y = (wire >> n) & 1;
            if (x && !y) positive.set(i);
            if (!x && y) negative.set(i);
        }
        return cuts.emplace(wire, std::pair{positive, negative}).first->second;
    }

    static bool signed_cover(const std::vector<const WireCuts*>& cuts,
                             const std::vector<Cuts>& suffix, Cuts missing, unsigned i) {
        if (missing.none()) return true;
        if ((missing & ~suffix[i]).any()) return false;
        const auto& [positive, negative] = *cuts[i];
        Cuts after_positive = missing & ~positive;
        Cuts after_negative = missing & ~negative;
        if (after_positive == missing) return signed_cover(cuts, suffix, after_negative, i + 1);
        if (after_negative == missing) return signed_cover(cuts, suffix, after_positive, i + 1);
        return signed_cover(cuts, suffix, after_positive, i + 1) ||
               signed_cover(cuts, suffix, after_negative, i + 1);
    }

    bool feasible(const State& state) {
        auto count = state.wires.size();
        if (!count || count > state.remaining + 1) return false;
        Cuts positive, either;
        for (Word wire : state.wires) {
            const auto& [p, n] = get_cuts(wire);
            positive |= p;
            either |= p | n;
        }
        if (positive == all) return true;
        if (!state.nots || count == state.remaining + 1 || either != all) return false;
        if (count < state.remaining) return true;

        // With one spare gate, a NOT still gives a formula with one polarity per input.
        std::vector<const WireCuts*> cover;
        for (Word wire : state.wires) cover.push_back(&get_cuts(wire));
        std::vector<Cuts> suffix(count + 1);
        for (std::size_t i = count; i > 0; --i)
            suffix[i - 1] = suffix[i] | cover[i - 1]->first | cover[i - 1]->second;
        return signed_cover(cover, suffix, all, 0);
    }

    bool visit(const State& state) {
        ++calls;
        if (state.wires.size() == 1 && state.wires.front() == target) return true;
        if (!state.remaining) return false;
        // Eviction only gives up memoization, so it cannot discard an unexplored branch.
        if (visited.size() >= 400000) visited.clear();
        if (!visited.insert(state).second) return false;
        if (cuts.size() >= 250000) cuts.clear();
        if (!feasible(state)) return false;
        const auto& wires = state.wires;
        for (unsigned i = 0; i < wires.size(); ++i) {
            for (unsigned j = i; j < wires.size(); ++j) {
                bool unary = i == j;
                if (unary && (!state.nots || wires.size() > state.remaining)) continue;
                const Word a = wires[i], b = wires[j];
                for (char op : unary ? std::string_view("!") : std::string_view("&|")) {
                    Word z = op == '&' ? a & b : op == '|' ? a | b : domain ^ a;
                    if (!z || z == domain || std::binary_search(wires.begin(), wires.end(), z))
                        continue;
                    for (unsigned keep = 0; keep < (unary ? 2U : 4U); ++keep) {
                        auto next_size = wires.size() - (unary ? 1 : 2) + 1 + std::popcount(keep);
                        if (next_size > state.remaining) continue;
                        State next{{}, state.remaining - 1, state.nots - unsigned(unary)};
                        for (unsigned h = 0; h < wires.size(); ++h) {
                            if (h == i && !(keep & 1)) continue;
                            if (!unary && h == j && !(keep & 2)) continue;
                            next.wires.push_back(wires[h]);
                        }
                        next.wires.push_back(z);
                        std::sort(next.wires.begin(), next.wires.end());
                        path.push_back({op, a, b, z});
                        if (visit(next)) return true;
                        path.pop_back();
                    }
                }
            }
        }
        return false;
    }
};

Word read_unsigned(std::string_view text) {
    Word value;
    auto [end, error] = std::from_chars(text.data(), text.data() + text.size(), value);
    if (error != std::errc{} || end != text.data() + text.size())
        throw std::runtime_error("parameters must be unsigned decimal integers");
    return value;
}

int main(int argc, char** argv) {
    try {
        if (argc != 6 && argc != 7)
            throw std::runtime_error("usage: circuit-search ROWS COLS TABLE GATES NOTS [INPUTS]");
        auto rows = read_unsigned(argv[1]), cols = read_unsigned(argv[2]);
        auto target = read_unsigned(argv[3]), budget = read_unsigned(argv[4]);
        auto nots = read_unsigned(argv[5]);
        // Optional bit mask over the input wires (rows first, then columns) a root may use.
        Word allowed = argc == 7 ? read_unsigned(argv[6]) : ~Word(0);
        if (rows < 2 || rows > 14 || cols < 2 || cols > 14 || rows + cols > 16 ||
            rows * cols > 64 || budget > 31 || nots > budget)
            throw std::runtime_error("unsupported dimensions or gate budget; see README");
        Search search(rows * cols, target);
        if (!target || target >= search.domain)
            throw std::runtime_error("table must be nonconstant and fit the grid");

        std::vector<Word> inputs(rows + cols);
        for (unsigned r = 0; r < rows; ++r)
            for (unsigned c = 0; c < cols; ++c) {
                Word cell = Word(1) << (cols * r + c);
                inputs[r] |= cell;
                inputs[rows + c] |= cell;
            }
        std::vector<State> roots;
        for (unsigned mask = 1; mask < (1U << inputs.size()); ++mask) {
            if (unsigned(std::popcount(mask)) > budget + 1 || (mask & ~allowed)) continue;
            State state{{}, unsigned(budget), unsigned(nots)};
            for (unsigned i = 0; i < inputs.size(); ++i)
                if ((mask >> i) & 1) state.wires.push_back(inputs[i]);
            std::sort(state.wires.begin(), state.wires.end());
            if (search.feasible(state)) roots.push_back(std::move(state));
        }
        std::stable_sort(roots.begin(), roots.end(), [](const State& a, const State& b) {
            return a.wires.size() > b.wires.size();
        });
        bool found = false;
        unsigned tried = 0;
        for (const auto& root : roots) {
            ++tried;
            if ((found = search.visit(root))) break;
        }
        std::cout << "{\"rows\":" << rows << ",\"cols\":" << cols << ",\"table\":" << target
                  << ",\"gate_budget\":" << budget << ",\"not_budget\":" << nots
                  << ",\"roots_tried\":" << tried << ",\"viable_roots\":" << roots.size()
                  << ",\"calls\":" << search.calls;
        if (found) {
            std::unordered_map<Word, unsigned> indices;
            for (unsigned i = 0; i < inputs.size(); ++i) indices.emplace(inputs[i], i);
            unsigned next = inputs.size();
            std::cout << ",\"status\":\"witness\",\"gates\":[";
            for (const auto& gate : search.path) {
                if (next != inputs.size()) std::cout << ',';
                std::cout << "[\"" << gate.op << "\"," << indices.at(gate.a);
                if (gate.op != '!') std::cout << ',' << indices.at(gate.b);
                std::cout << ']';
                indices[gate.output] = next++;
            }
            std::cout << "],\"output\":" << indices.at(target);
        } else {
            std::cout << ",\"status\":\"exhausted\"";
        }
        std::cout << "}\n";
    } catch (const std::exception& error) {
        std::cerr << error.what() << '\n';
        return 2;
    }
}
