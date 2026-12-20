// Ruin and recreate (a simplified version of SISR, Christiaens & Vanden Berghe 2020).
//
// Simulated annealing changes one or two stops at a time. With tight time windows many
// small moves are infeasible, so it gets stuck. Ruin and recreate makes bigger steps:
//   ruin:     pick a random stop, then remove short strings of consecutive stops around
//             it and around its nearest neighbours (stops that are close on the map);
//   recreate: put every removed stop back at its cheapest feasible place, one by one, in a
//             random-ish order (random, farthest from the depot first, or tightest window
//             first). Each position is skipped with a small "blink" probability, so the
//             rebuild is not always the same.
// The new solution is accepted like in annealing: always if shorter, and if longer with
// probability exp(-increase / T), T cooling over the time budget. The best one is kept.
// If a removed stop fits nowhere (windows, capacity, fleet size), the attempt is dropped.
#pragma once

#include <random>
#include <utility>
#include <vector>

#include "vrp/local_search/local_search.hpp"

namespace vrp {

struct RROptions {
    double time_limit_s = 5.0;
    long long max_iterations = -1;  // > 0 overrides the time limit (fully reproducible)
    int avg_removed = 10;           // average number of stops removed per attempt
    int max_string = 10;            // longest string of consecutive stops removed
    double blink = 0.01;            // chance to skip a position while reinserting
    double t0_ratio = 1.0;          // starting temperature = ratio * average edge length
    double t_end_ratio = 0.005;     // final temperature = ratio * average edge length
};

Solution ruin_recreate(const Instance& inst, const Solution& start, const RROptions& opt,
                       std::mt19937_64& rng, std::vector<std::pair<double, double>>* history);

}  // namespace vrp
