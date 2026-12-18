#include "vrp/metaheuristics/simulated_annealing.hpp"

#include <cmath>

namespace vrp {

namespace {
Move random_move(const SearchState& st, int n, std::mt19937_64& rng) {
    std::uniform_int_distribution<int> pick_u(1, n - 1);
    const int u = pick_u(rng);
    const auto& nb = st.neighbors()[u];
    const int v = nb[std::uniform_int_distribution<int>(0, static_cast<int>(nb.size()) - 1)(rng)];
    switch (std::uniform_int_distribution<int>(0, 5)(rng)) {
        case 0: return {MoveType::Relocate, u, v, 1, false};
        case 1: return {MoveType::Relocate, u, v, 1, true};
        case 2: return {MoveType::Relocate, u, v, 2 + static_cast<int>(rng() % 2), rng() % 2 == 0};
        case 3: return {MoveType::Swap, u, v};
        case 4: return {MoveType::TwoOptStar, u, v};
        default: return {MoveType::TwoOpt, u, v};
    }
}
}  // namespace

Solution simulated_annealing(const Instance& inst, const Solution& start, const SAOptions& opt,
                             std::mt19937_64& rng, std::vector<std::pair<double, double>>* history) {
    const int n = inst.size();
    if (n < 3) return start;
    const auto t_start = Clock::now();
    const auto deadline = t_start + std::chrono::duration_cast<Clock::duration>(
                                        std::chrono::duration<double>(opt.time_limit_s));
    auto elapsed_ms = [&] {
        return std::chrono::duration<double, std::milli>(Clock::now() - t_start).count();
    };

    SearchState st(inst, start, opt.ls.neighbors);
    Solution best = st.solution();
    double best_d = st.distance();
    if (history) history->emplace_back(elapsed_ms(), best_d);

    // Calibrate T0: average worsening of random feasible moves, chosen so such a
    // move is accepted with probability 0.5 at the start.
    double t0 = opt.t0;
    if (t0 <= 0) {
        double sum = 0;
        int cnt = 0;
        for (int i = 0; i < 2000 && cnt < 200; ++i) {
            EvalResult ev = st.evaluate(random_move(st, n, rng));
            if (ev.valid && ev.feasible && ev.delta > 0) sum += ev.delta, ++cnt;
        }
        t0 = cnt ? (sum / cnt) / std::log(2.0) : 1.0;
    }
    const double t_end = t0 * opt.t_end_ratio;
    std::uniform_real_distribution<double> unif(0.0, 1.0);

    double T = t0;
    for (long long it = 0;; ++it) {
        if (opt.max_iterations > 0) {
            if (it >= opt.max_iterations) break;
            if ((it & 1023) == 0) T = t0 * std::pow(t_end / t0, double(it) / opt.max_iterations);
        } else if ((it & 255) == 0) {
            const double frac = elapsed_ms() / (opt.time_limit_s * 1000.0);
            if (frac >= 1.0) break;
            T = t0 * std::pow(t_end / t0, frac);
        }
        const Move m = random_move(st, n, rng);
        const EvalResult ev = st.evaluate(m);
        if (!ev.valid || !ev.feasible) continue;
        if (ev.delta < 0 || unif(rng) < std::exp(-ev.delta / T)) {
            st.apply(m);
            if (st.distance() < best_d - 1e-7) {
                best_d = st.distance();
                best = st.solution();
                if (history) history->emplace_back(elapsed_ms(), best_d);
            }
        }
    }
    // Final polish: SA ends at a low temperature but not necessarily at a local optimum.
    std::mt19937_64 ls_rng(rng());
    Solution polished = local_search(inst, best, opt.ls, deadline + std::chrono::seconds(1), ls_rng);
    if (polished.distance(inst) < best_d - 1e-7) {
        best = polished;
        if (history) history->emplace_back(elapsed_ms(), best.distance(inst));
    }
    return best;
}

}  // namespace vrp
