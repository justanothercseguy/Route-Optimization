#include "vrp/local_search/local_search.hpp"

#include <algorithm>
#include <numeric>

namespace vrp {

std::vector<Move> candidate_moves(int u, int v, const LocalSearchOptions& opt) {
    std::vector<Move> ms;
    if (opt.relocate) {
        ms.push_back({MoveType::Relocate, u, v, 1, false});
        ms.push_back({MoveType::Relocate, u, v, 1, true});
    }
    if (opt.or_opt)
        for (int len = 2; len <= 3; ++len) {
            ms.push_back({MoveType::Relocate, u, v, len, false});
            ms.push_back({MoveType::Relocate, u, v, len, true});
        }
    if (opt.swap) ms.push_back({MoveType::Swap, u, v});
    if (opt.two_opt_star) ms.push_back({MoveType::TwoOptStar, u, v});
    if (opt.two_opt) ms.push_back({MoveType::TwoOpt, u, v});
    return ms;
}

Solution local_search(const Instance& inst, const Solution& start, const LocalSearchOptions& opt,
                      Clock::time_point deadline, std::mt19937_64& rng) {
    SearchState st(inst, start, opt.neighbors);
    std::vector<int> order(inst.size() - 1);
    std::iota(order.begin(), order.end(), 1);
    constexpr double kEps = 1e-7;
    bool improved = true;
    long long evals = 0;
    while (improved) {
        improved = false;
        std::shuffle(order.begin(), order.end(), rng);
        for (int u : order) {
            for (int v : st.neighbors()[u]) {
                for (const Move& m : candidate_moves(u, v, opt)) {
                    const EvalResult ev = st.evaluate(m);
                    if (ev.valid && ev.feasible && ev.delta < -kEps) {
                        st.apply(m);
                        improved = true;
                    }
                }
            }
            if ((++evals & 63) == 0 && Clock::now() >= deadline) return st.solution();
        }
    }
    return st.solution();
}

}  // namespace vrp
