// The pipeline behind the CLI: construction -> (local search) -> (simulated annealing).
// Algorithm strings look like "savings+ls+sa":
//   construction: nn | savings | sweep | cheapest | regret2 | regret3 | initial
//   improvement : ls (local search), sa (simulated annealing; includes a final ls)
#pragma once

#include <optional>
#include <string>

#include "vrp/solution.hpp"

namespace vrp {

struct SolveOptions {
    std::string algo = "savings+ls+sa";
    double time_limit_s = 5.0;
    unsigned long long seed = 1;
    int neighbors = 20;
    long long sa_iterations = -1;
    std::optional<Solution> initial;  // used by "initial" (re-optimisation)
};

struct SolveResult {
    Solution solution;
    RunInfo info;
};

SolveResult solve(const Instance& inst, const SolveOptions& opt);

// Keeps the routes of `initial` that are still valid for `inst` (drops customers
// that no longer exist / duplicates) and inserts any unrouted customers with
// regret insertion. Used when orders are added or cancelled mid-day.
Solution repair_initial(const Instance& inst, const Solution& initial);

}  // namespace vrp
