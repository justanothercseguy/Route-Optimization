// Simulated annealing (SA).
//
// Local search stops at the first local optimum. SA escapes it by sometimes
// accepting a worse move: a move with cost change delta > 0 is accepted with
// probability exp(-delta / T). The temperature T starts high (accept a lot,
// explore) and decays geometrically with elapsed time to near zero (accept only
// improvements, exploit):   T(t) = T0 · (T_end / T0)^(t / time_limit).
//
// Anytime: we always keep the best solution seen and return it when time is up.
// Seeded: the same seed + same time budget + same machine gives the same run;
// with an iteration budget instead of time, runs are fully reproducible.
#pragma once

#include <random>
#include <utility>
#include <vector>

#include "vrp/local_search/local_search.hpp"

namespace vrp {

struct SAOptions {
    double time_limit_s = 5.0;
    long long max_iterations = -1;  // > 0 overrides the time limit (fully reproducible)
    double t0 = -1;                 // < 0: calibrate automatically from sampled moves
    double t_end_ratio = 1e-3;      // T_end = T0 * ratio
    LocalSearchOptions ls;
};

Solution simulated_annealing(const Instance& inst, const Solution& start, const SAOptions& opt,
                             std::mt19937_64& rng, std::vector<std::pair<double, double>>* history);

}  // namespace vrp
