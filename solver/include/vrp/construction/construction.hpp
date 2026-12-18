// Construction heuristics: build a first feasible solution from scratch.
// All of them respect capacity and time windows. If the fleet is too small to
// serve everyone, they still return a solution with extra routes; fit_to_fleet()
// (fleet_limit.hpp) then enforces the limit.
#pragma once

#include "vrp/instance.hpp"
#include "vrp/solution.hpp"

namespace vrp {

// Greedy: from the current position go to the nearest stop that can still be
// served on time and fits in the vehicle; when none fits, return to the depot
// and start a new route. O(n^2). This is our "driver plans from memory" baseline.
Solution nearest_neighbor(const Instance& inst);

// Clarke–Wright savings (parallel version). Start with one route per customer;
// joining routes ending in i and starting in j saves s_ij = d(0,i) + d(0,j) - d(i,j).
// Process savings from largest to smallest and merge when feasible.
// O(n^2 log n) for sorting the n^2 savings; each merge check is O(1) using
// segment concatenation, and each merge splices routes in O(n).
Solution clarke_wright(const Instance& inst);

// Sweep: sort customers by polar angle around the depot (O(n log n)), then
// fill vehicles in angle order. Inside a route each stop is placed at its
// cheapest feasible position (so time windows are respected); when it fits
// nowhere, the route is closed and a new one opened.
Solution sweep(const Instance& inst);

// Regret-k insertion. Every unrouted customer computes its cheapest feasible
// insertion in every route. Its "regret" is how much worse its 2nd..k-th best
// routes are than its best. The customer with the largest regret is inserted
// first (it has the most to lose by waiting). We cache per (customer, route)
// best costs and only recompute the route that changed, giving roughly
// O(n^2 · L) overall instead of the naive O(n^3 · L).  k = 1 gives cheapest insertion.
Solution regret_insertion(const Instance& inst, int k = 3);

// Insert the given customers into an existing (partial) solution with regret-k.
// Used for re-optimisation when orders are added mid-day.
void regret_insert_into(const Instance& inst, Solution& sol, std::vector<int> customers, int k = 3);

}  // namespace vrp
