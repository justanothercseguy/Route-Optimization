// Makes the number of vehicles a hard limit.
//
// Construction heuristics may open more routes than there are vehicles, and the
// improvement steps minimise distance, so they never close a route on purpose.
// fit_to_fleet() fixes that. With inst.multi_trip, extra routes become second and third trips
// of the same vehicles (return, reload, go out again); without it, only the fullest
// `num_vehicles` routes are kept. Stops that did not make it go into a pool, and it tries to work the pool back in with ruin and recreate:
//   ruin      take some stops near a pooled stop (close in space and time) out of the routes
//   recreate  put them and the pool back greedily, each at its cheapest feasible position
// A stop that keeps being left out becomes more expensive to leave out (its "absence
// count" grows), so the search concentrates on the hard stops. This is the fleet
// minimisation idea of SISR (Christiaens & Vanden Berghe, 2020).
// One round costs O(q * n) for q removed stops, thanks to O(1) insertion checks.
#pragma once

#include <vector>

#include "vrp/instance.hpp"
#include "vrp/local_search/local_search.hpp"
#include "vrp/solution.hpp"

namespace vrp {

struct FleetFit {
    Solution solution;            // at most inst.num_vehicles routes, all feasible
    std::vector<int> unassigned;  // stops that did not fit
};

// Returns `start` unchanged (and at once) when it already respects the fleet size and
// every route is feasible. Otherwise searches until everything fits or the deadline.
// Goal order: fewest stops left out, then leave out later deadlines rather than earlier
// ones, then distance. Being a heuristic, it can miss a packing that exists.
FleetFit fit_to_fleet(const Instance& inst, const Solution& start, Clock::time_point deadline,
                      unsigned long long seed);

// Inserts what fits (earliest deadline first) without exceeding the fleet. Stops that
// were placed are removed from `left`.
void insert_leftovers(const Instance& inst, Solution& sol, std::vector<int>& left);

}  // namespace vrp
