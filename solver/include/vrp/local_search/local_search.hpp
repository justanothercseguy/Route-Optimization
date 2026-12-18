// Local search: repeatedly apply improving moves until none is left
// (a local optimum) or the deadline passes.
//
// Neighbourhoods (all evaluated with SearchState):
//   Relocate  move one stop elsewhere (same or other route)
//   Or-opt    move a block of 2–3 consecutive stops
//   Swap      exchange two stops
//   2-opt*    exchange the tails of two routes
//   2-opt     reverse a segment inside one route (removes crossings)
// Granular search: for customer u we only try moves that make u adjacent to
// one of its k nearest neighbours v, so one pass is O(n·k) evaluations
// instead of O(n^2). First-improvement: a move is applied as soon as it is found.
#pragma once

#include <chrono>
#include <random>

#include "vrp/local_search/search_state.hpp"

namespace vrp {

using Clock = std::chrono::steady_clock;

struct LocalSearchOptions {
    int neighbors = 20;
    bool relocate = true, or_opt = true, swap = true, two_opt_star = true, two_opt = true;
};

// Returns the improved solution. `rng` shuffles the customer order.
Solution local_search(const Instance& inst, const Solution& start, const LocalSearchOptions& opt,
                      Clock::time_point deadline, std::mt19937_64& rng);

// Candidate moves for (u, v) under the enabled neighbourhoods.
std::vector<Move> candidate_moves(int u, int v, const LocalSearchOptions& opt);

}  // namespace vrp
