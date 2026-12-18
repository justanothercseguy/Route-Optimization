// Independent feasibility checker. Every algorithm's output is run through this
// before we trust its numbers. It deliberately re-simulates each route from
// scratch (no shared code with the fast O(1) checks in local search), so a bug
// in the optimised code cannot hide itself.
#pragma once

#include <string>
#include <vector>

#include "vrp/instance.hpp"
#include "vrp/solution.hpp"

namespace vrp {

struct ValidationResult {
    bool ok = true;
    std::vector<std::string> errors;
    double distance = 0;
    int vehicles = 0;
    std::vector<int> unserved;  // customers in no route (each is also an error)
    bool routes_ok = true;      // true when unserved customers are the only problem
};

// O(n) — walks every route once.
ValidationResult validate(const Instance& inst, const Solution& sol, double eps = 1e-6);

}  // namespace vrp
