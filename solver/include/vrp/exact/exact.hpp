// Exact methods for the single-vehicle TSP (capacity and time windows ignored).
// They act as test oracles: heuristics must never beat them, and Held–Karp
// must always agree with brute force.
#pragma once

#include <vector>

#include "vrp/instance.hpp"

namespace vrp {

struct TspResult {
    double length = 0;
    std::vector<int> tour;  // customers in order (depot implicit at both ends)
};

// Tries all (n-1)! orders with std::next_permutation. O(n!·n). Use for n <= 9.
TspResult tsp_brute_force(const Instance& inst);

// Held–Karp dynamic programming. dp[mask][j] = shortest path that starts at the
// depot, visits exactly the customers in `mask`, and ends at customer j.
// dp[mask | bit(k)][k] = min_j dp[mask][j] + d(j, k).
// Time O(n^2 · 2^n), memory O(n · 2^n). Practical up to ~16 customers.
TspResult tsp_held_karp(const Instance& inst);

// Minimum spanning tree weight over all nodes (Kruskal + union-find).
// Any TSP tour minus one edge is a spanning tree, so MST <= optimal tour.
// O(E log E) with E = n(n-1)/2. Uses symmetric distance min(d_ij, d_ji).
double mst_lower_bound(const Instance& inst);

}  // namespace vrp
